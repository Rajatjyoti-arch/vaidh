"""Non-visual helpers for the app. No web code, and no second copy of any agent or policy logic."""
from __future__ import annotations

import copy
from dataclasses import replace
from datetime import date, datetime
import json
import os
from pathlib import Path
import re
import time
from typing import Any, Callable

from . import citations, config, data, orchestration, prompts, research, workflow
from .llm import LLM
from .policy import Actor, payload_hash
from .runtime import Session, arm_fault
from .store import Store, Workspace
from .story import StoryRunner


def source_title(doc_id: str, matter: str | None = None, version: str | None = None) -> str:
    """Turn a document id, matter, and version into a readable title without hardcoding names."""
    raw_id = str(doc_id or "").strip()
    raw_ver = "" if version is None else str(version).strip()
    if not raw_ver and ":" in raw_id:
        left, _, right = raw_id.rpartition(":")
        if left and right and " " not in right:
            raw_id, raw_ver = left, right
    stem = raw_id
    if matter:
        prefix = f"matter-{str(matter).strip()}-"
        if stem.lower().startswith(prefix.lower()) and len(stem) > len(prefix):
            stem = stem[len(prefix):]
    words = re.sub(r"\s+", " ", re.sub(r"[-_]+", " ", stem)).strip()
    title = words[0].upper() + words[1:].lower() if words else raw_id
    if raw_ver:
        match = re.fullmatch(r"v?(\d+)", raw_ver, flags=re.IGNORECASE)
        ver_label = f"version {match.group(1)}" if match else re.sub(r"[-_]+", " ", raw_ver)
        return f"{title}, {ver_label}" if title else ver_label
    return title


def format_datetime(value: Any) -> str:
    """Format an ISO date or datetime as '23 April 2026, 11:00 AM'; return original text if unparseable."""
    if value is None:
        return ""
    original = str(value)
    text = original.strip()
    if not text:
        return ""
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            day = date.fromisoformat(text)
            return f"{day.day} {day.strftime('%B %Y')}"
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|z|[+-]\d{2}:?\d{2})?", text):
            candidate = text[:-1] + "+00:00" if text[-1] in ("Z", "z") else text
            dt = datetime.fromisoformat(candidate)
            hour12 = dt.hour % 12 or 12
            period = "AM" if dt.hour < 12 else "PM"
            return f"{dt.day} {dt.strftime('%B %Y')}, {hour12}:{dt.minute:02d} {period}"
    except ValueError:
        pass
    return original


# How answers read on this page. The measured runs keep the instructions they were measured with.
STYLE = """
How to write "summary". You are a sharp colleague at the next desk, not a form.
Match the person. Read how the request is written and answer in kind: their language or mix of languages, their level of
formality, their own words for things. A quick casual question gets a quick plain answer. A formal request, a brief, a review or
a comparison gets a finished memo. Vary how you open and build sentences; never fall back on stock phrases.
Shape. The first one or two sentences are the answer itself, without a heading. A short question ends there, or a few sentences
later. A memo goes on in parts, each headed by its own line "## Title", with titles that say something about this case. Where
two sides or several items are compared, use a table: every line starts and ends with "|", cells are separated by "|", the first
line names the columns, and cells are short. Mark at most five decisive words, amounts or dates in the whole answer with **two stars**.
Freedom is for wording and shape only. Facts, amounts, dates, names and who said what come from the papers. Always say whose
account it is. Write that both sides agree only if a paper of each side says so. Say plainly what is not known.
Never use a dash to join clauses, never a semicolon, and no ids, version codes or field names. Name a paper the way a colleague
would, such as "the court notice" or "the tenant's corrected reply". Say nothing about yourself, your rules or your method."""

# A question about the law needs the court library, which only the planning approach can search and read.
_NEEDS_LAW = re.compile(r"\b(judge?ments?|case[ -]law|precedents?|authorit(?:y|ies)|rulings?|supreme court|legal position"
                        r"|(?:courts?|law) (?:has |have )?(?:held|says?|said)|argue|arguments?)\b", re.I)

# Greetings and questions about the assistant need no papers and no model.
_SMALL_TALK = re.compile(r"(?:hi|hello|hey|namaste|good (?:morning|afternoon|evening)|thanks?|thank (?:you|u)|ok(?:ay)?|who (?:are|r) (?:you|u)"
                         r"|what (?:are|r) (?:you|u)|what can (?:you|u) do|how can (?:you|u) help(?: me)?|help)[\s!.?]*", re.I)
_HELLO = ("I am the assistant for this case. I can find a date or a fact, compare what the two sides say, prepare a brief, and suggest "
          "the next task. I show the exact words behind each claim. I never save anything without approval.")


def make_llm(profile: str) -> Any:
    # A little freedom in wording. Quotes are still looked up letter for letter, and the measured runs stay at zero.
    return LLM(profile, max_tokens=4000, timeout=180, temperature=.4)


# -- workspace ---------------------------------------------------------------------------------------
def open_workspace(reset: bool = False) -> StoryRunner:
    """The story fixture loaded by the runner's own code, kept apart from benchmark state."""
    runner = StoryRunner(config.STATE_DIR / "app")
    database = runner.work / "story.db"
    if not reset and database.exists():
        runner.store = Store(database)
        if runner.store.kv("ui:ready"):
            if runner.store.kv("ui:cases") is None:
                _add_samples(runner)
            return runner
        runner.store.close()
    runner._setup()
    runner.store.set_kv("ui:ready", True)
    _add_samples(runner)
    return runner


def actor_of(runner: StoryRunner, actor_id: str, case: str | None = None) -> Actor:
    """The person at work on one case. Whatever they do there, only that case is in reach."""
    actor = Actor.from_story(runner.people[actor_id])
    home = runner.people[actor_id]["matter"]
    if not case or case == home:
        return replace(actor, matters=(home,))
    if case not in {c["id"] for c in cases_of(runner, actor_id)}:
        raise KeyError(case)
    role = re.sub(r"\s*\b(?:(?:leading|for)\s+)?matter \w+", "", actor.role)  # the title held on the supplied case
    return replace(actor, matters=(case,), role=role)


def cases_of(runner: StoryRunner, actor_id: str) -> list[dict]:
    """The supplied case of this person, then the cases they opened or were given. Titles of others never appear."""
    home = {"id": runner.people[actor_id]["matter"], "title": None, "sample": False}
    return [home] + [c for c in runner.store.kv("ui:cases") if actor_id in c["members"]]


def new_case(runner: StoryRunner, actor_id: str, title: str, *, sample: bool = False) -> dict:
    with runner.store.transaction():  # two at once must not take the same number
        held = runner.store.kv("ui:cases", [])
        case = {"id": f"N{len(held) + 1}", "title": title, "members": [actor_id], "sample": sample}
        runner.store.set_kv("ui:cases", held + [case])
    return case


def _add_samples(runner: StoryRunner) -> None:
    """Two small invented cases for the lead, so that the shelf shows what it is for."""
    lead = next(i for i, p in runner.people.items() if p["may_approve_story_sandbox_actions"])
    runner.store.set_kv("ui:cases", [])
    for sample in json.loads((Path(__file__).parent / "samples.json").read_text()):
        case = new_case(runner, lead, sample["title"], sample=True)
        for d in sample["documents"]:
            runner.store.set_kv(f"ui:title:{d['id']}", d["title"])
            runner.store.add_document(d["id"], d["text"], org=runner.people[lead]["org"], matter=case["id"], kind=d["kind"], read_wording=False)


def internal(actor: Actor, matter: str) -> bool:
    return actor.may_access(actor.org, matter, "team_internal")


def _session(runner: StoryRunner, actor: Actor, llm: Any, scope: str) -> Session:
    return Session(runner.store, actor, llm, scope=scope, steady_order=True, **runner.limits,
                   prompts={"workflow.answer": prompts.get("workflow.answer") + STYLE})


# -- trace bookkeeping -------------------------------------------------------------------------------
def _last_seq(store: Store) -> int:
    rows = store.trace()
    return rows[-1]["seq"] if rows else 0


def _new_scope(store: Store, actor_id: str, label: str) -> str:
    number = store.kv("ui:counter", 0) + 1
    store.set_kv("ui:counter", number)
    return f"app:{actor_id}:{number}:{label}"


def _remember_scope(store: Store, actor_id: str, scope: str, start: int) -> None:
    key = f"ui:scopes:{actor_id}"
    store.set_kv(key, store.kv(key, []) + [{"scope": scope, "start": start, "end": _last_seq(store)}])


def scopes(store: Store, actor_id: str) -> list[dict]:
    return store.kv(f"ui:scopes:{actor_id}", [])


def timeline(store: Store, actor_id: str, scope: str) -> list[dict]:
    """Events of one of this person's own scopes, plus refusals of their access while it ran."""
    mine = next((s for s in scopes(store, actor_id) if s["scope"] == scope), None)
    if not mine:
        return []
    out = []
    for row in store.trace():
        event = row["data"]
        if event.get("scope") == scope or (
                mine["start"] < row["seq"] <= mine["end"] and event.get("actor") == actor_id
                and row["type"] in ("access_blocked", "action_blocked")):
            out.append(row)
    return out


def describe(row: dict) -> str:
    """One readable line per trace event."""
    kind, event = row["type"], row["data"]
    if kind == "model_call":
        tail = (f"{event.get('input_tokens')} in / {event.get('output_tokens')} out tokens, {event.get('seconds')} s"
                if event.get("status") == "ok" else f"error: {event.get('error')}")
        return f"model call ({event.get('purpose')}): {tail}"
    if kind == "tool_call":
        return f"tool {event.get('tool')}: {event.get('error') or 'ok'}"
    detail = ", ".join(f"{k}={v}" for k, v in event.items()
                       if k not in ("scope", "actor", "started_at", "ended_at", "messages", "output"))
    return f"{kind.replace('_', ' ')}: {detail}"[:300]


def model_errors(store: Store, scope: str) -> list[str]:
    """The agent code degrades quietly on a model failure; surface the reason to the person."""
    found = [str(r["data"].get("error")) for r in store.trace() if r["type"] == "model_call"
             and r["data"].get("scope") == scope and r["data"].get("status") == "error"]
    found += ["budget exhausted: " + str(r["data"].get("kind")) + " calls" for r in store.trace()
              if r["type"] == "budget_exhausted" and r["data"].get("scope") == scope]
    return list(dict.fromkeys(found))


# -- ask ---------------------------------------------------------------------------------------------
def source_view(store: Store, actor: Actor, ref: str) -> dict | None:
    """One document the actor may read. None when it is missing or denied, without saying which."""
    return next((d for d in Workspace(store, actor).documents() if f"{d['doc_id']}:{d['version']}" == ref), None)


def suggestions(runner: StoryRunner, actor: Actor) -> list[dict]:
    if actor.matters[0] != runner.people[actor.actor_id]["matter"]:
        return []
    return [r for r in runner.requests.values() if r["actor_id"] == actor.actor_id and not r.get("approval_record")]


def _shelf(runner: StoryRunner, actor: Actor) -> str:
    home = runner.people[actor.actor_id]["matter"]
    return f"ui:history:{actor.actor_id}" + ("" if actor.matters[0] == home else f":{actor.matters[0]}")


def history(runner: StoryRunner, actor: Actor) -> list[dict]:
    """What this person asked on this case."""
    return runner.store.kv(_shelf(runner, actor), [])


def _name_judgments(statements: list[dict]) -> None:
    """A research finding inside an answer ends in "(verdict; places)": show the verdict and link the places."""
    for s in statements:
        if s["section"] in ("Findings", "The record") and (
                tail := re.search(r" \((accepted|rejected|uncertain); ([^()]*)\)$", s["text"])):
            s.update(text=s["text"][:tail.start()], verdict=tail.group(1), cites=[
                {"ref": f"{i}:{v}", "start": int(a), "end": int(b)}
                for i, v, a, b in re.findall(r"([\w-]+):(\w+)@(\d+)-(\d+)", tail.group(2))])
        for c in s["cites"]:
            if judgment := data.judgments().get(c["ref"].rpartition(":")[0]):
                c["title"] = judgment["title"]


def _judgments_read(store: Store, scope: str, ids: list[str]) -> dict[str, str]:
    """The passages of these judgments that the library tools returned while this answer was prepared."""
    parts: dict[str, list[str]] = {}
    for row in store.trace():
        event = row["data"]
        if row["type"] != "tool_call" or event.get("scope") != scope or event.get("tool") not in ("search_courts", "read_judgment"):
            continue
        for hit in event["output"] if isinstance(event.get("output"), list) else [event.get("output") or {}]:
            text = (hit.get("passage") or hit).get("text")
            if hit.get("document_id") in ids and text and text not in parts.get(hit["document_id"], []):
                parts.setdefault(hit["document_id"], []).append(text)
    return {f"{i}:clean_v1": "\n\n".join(texts) for i, texts in parts.items()}


# An orchestrated answer is a preliminary brief: these tools read, and none of them writes.
_READING = ["list_documents", "search_documents", "read_document", "read_memory", "list_tasks"]


def _orchestrated(session: Session, goal: str, approach: str) -> workflow.Outcome:
    team = internal(session.actor, session.actor.matters[0])
    if team:  # the team may also use the court library; the assistant decides whether the question needs it
        research.register_research_tools(session)
    session.allowed_tools = _READING + (list(research.TOOLS) if team else [])
    session.prompts["orchestration.rules"] = prompts.get("orchestration.rules") + STYLE.replace('"summary"', '"answer"')
    out = orchestration.run_goal(session, goal, approach)
    current = {d["doc_id"]: f"{d['doc_id']}:{d['version']}" for d in session.workspace.documents(current_only=True)}
    body = out.answer + "".join(f"\n{line}" for line in (["", "Questions"] + [f"- {q}" for q in out.questions] if out.questions else []))
    return replace(out, answer=body, evidence_ids=[current.get(i) or f"{i}:clean_v1" for i in out.evidence_ids
                                                   if i in current or i in data.judgments()])


def _timeline_of(store: Store, scope: str) -> list[dict]:
    """The planned tasks as they really ran, in seconds from the first start."""
    events = [r for r in store.trace() if r["data"].get("scope") == scope]
    planned = {t["id"]: t for r in events if r["type"] == "plan" for t in r["data"].get("tasks", [])}
    ran = [r["data"] for r in events if r["type"] == "task_finished" and r["data"]["task_id"] in {*planned, "synthesis"}] if planned else []
    zero = min((e["started_at"] for e in ran), default=0)
    def named(e: dict) -> dict:
        if not str(e.get("agent")).startswith("worker"):
            return {"name": "Write the answer"}
        task = planned.get(e["task_id"], {})
        read = task.get("args", {}).get("document_id") if task.get("tool") == "read_document" else None
        return {"name": e["task_id"].replace("_", " ").replace("-", " ").capitalize(), "reads": read, "why": task.get("reason") or ""}
    return [{**named(e), "start": round(e["started_at"] - zero, 2), "end": round(e["ended_at"] - zero, 2)}
            for e in sorted(ran, key=lambda e: e["started_at"])]


def ask(runner: StoryRunner, actor: Actor, request: str | dict, llm: Any, approach: str = "", tell: Callable[[dict], None] = lambda _: None) -> dict:
    """Run one request. A string is free text; a dict is a sample request from the fixture.

    With an approach the orchestration of Task 1 plans and reads, and saves nothing. Without one the assistant answers and
    keeps the work list up to date; a team member's question about the law goes to the planning approach by itself. `tell` receives the answer as soon as it is written, before its quotes are matched.
    """
    store, actor_id = runner.store, actor.actor_id
    chosen = not approach and isinstance(request, str) and bool(_NEEDS_LAW.search(request)) and internal(actor, actor.matters[0])
    approach = "proposed" if chosen else approach
    request = dict(request) if isinstance(request, dict) else {"text": request, "actor_id": actor_id}
    request.pop("delivery_id", None)
    scope = _new_scope(store, actor_id, request.get("request_id") or "free")
    request.setdefault("request_id", scope.replace(":", "-"))
    if _SMALL_TALK.fullmatch(request["text"].strip()):
        return _keep(runner, actor, _entry(request["text"], _HELLO))
    state = _case_state(store, actor, llm)
    if same := next((e for e in reversed(history(runner, actor)) if e.get("state") == state and e["question"] == request["text"] and e.get("approach", "") == approach), None):
        return _keep(runner, actor, {**same, "again": True, "usage": None})  # nothing has changed, so neither has the answer
    session = _session(runner, actor, llm, scope)
    start, began, decided = _last_seq(store), time.time(), _decisions(store)
    try:
        outcome = _orchestrated(session, request["text"], approach) if approach else workflow.handle_request(session, request)
        readable = {f"{d['doc_id']}:{d['version']}": d["text"] for d in session.workspace.documents()}
        library = _judgments_read(store, scope, [r.rpartition(":")[0] for r in outcome.evidence_ids])
        whole = {r: data.source_text(r.rpartition(":")[0]) for r in library}
        readable |= library
        statements = citations.split(outcome.answer, set(readable))
        if outcome.outcome != "failed":
            tell({"question": request["text"], "answer": outcome.answer, "statements": copy.deepcopy(statements)})
            wanted = {r for s in statements for r in s["refs"]} or {r for r in outcome.evidence_ids if r in readable}
            citations.attach(session, statements, {r: t for r, t in readable.items() if r in wanted}, whole)
        _name_judgments(statements)
    finally:
        _remember_scope(store, actor_id, scope, start)
    entry = {"question": request["text"], "answer": outcome.answer, "outcome": outcome.outcome, "scope": scope, "approach": approach, "chosen": chosen, "plan": _timeline_of(store, scope),
             "statements": statements, "sources": outcome.evidence_ids, "usage": session.usage(), "seconds": round(time.time() - began, 1),
             "errors": model_errors(store, scope), "reused_tokens": sum(
                 r["data"].get("reused_tokens", 0) for r in store.trace() if r["type"] == "model_call" and r["data"].get("scope") == scope)}
    # Someone may approve or save while the answer is written. Such an answer is not kept for reuse.
    if outcome.outcome != "failed" and not entry["errors"] and decided == _decisions(store):
        entry["state"] = _case_state(store, actor, llm)
    return _keep(runner, actor, entry)


def _entry(question: str, answer: str) -> dict:
    return {"question": question, "answer": answer, "outcome": "success", "statements": citations.split(answer, set()), "sources": [],
            "usage": None, "errors": [], "seconds": 0}


def _keep(runner: StoryRunner, actor: Actor, entry: dict) -> dict:
    runner.store.set_kv(_shelf(runner, actor), history(runner, actor) + [entry])
    return entry


def _decisions(store: Store) -> tuple[int, int]:
    return len(store.approvals()), len(store.ledger())


def _case_state(store: Store, actor: Actor, llm: Any) -> str:
    """Changes whenever a paper, record or action this person may see changes, or the model does."""
    ws = Workspace(store, actor)
    seen = [[d["doc_id"], d["version"], d["status"]] for d in ws.documents()]
    seen += [[k, r["id"], r["version"], r["status"]] for k in ("memory", "proposal", "artifact", "task", "calendar") for r in ws.records(k, status=None)]
    seen += [[a["action_id"], a["status"], digest(a), store.check_action(a["action_id"], actor).reasons]
             for a in store.actions() if store.may_see_action(a, actor)]
    return payload_hash({"seen": seen, "clock": store.kv("clock"), "model": getattr(llm, "model", "")})


# -- updates -----------------------------------------------------------------------------------------
def updates(runner: StoryRunner) -> list[dict]:
    return [e for e in runner.events if e["type"] == "add_documents"]


def delivered(store: Store) -> int:
    return store.kv("ui:cursor", 0)


def deliver_next(runner: StoryRunner, strategy: str, llm: Any) -> dict | None:
    """Add the next batch of documents, then let the lead lawyer's assistant observe it."""
    store, batches = runner.store, updates(runner)
    cursor = delivered(store)
    if cursor >= len(batches):
        return None
    event = batches[cursor]
    if event.get("logical_time"):
        store.set_kv("clock", event["logical_time"])
    changes = [runner._add_document(d) for d in event["documents"]]
    store.set_kv("ui:cursor", cursor + 1)
    lead = next(i for i, p in runner.people.items() if p["may_approve_story_sandbox_actions"])
    decisions, errors = observe(runner, actor_of(runner, lead), changes, strategy, llm, f"update-{event['event_id']}")
    return {"changes": changes, "decisions": decisions, "observer": lead, "errors": errors}


def observe(runner: StoryRunner, observer: Actor, changes: list, strategy: str, llm: Any, label: str) -> tuple[list, list]:
    """Let one person's assistant react to new documents before anyone asks."""
    store = runner.store
    scope, start = _new_scope(store, observer.actor_id, label), _last_seq(store)
    try:
        decisions = workflow.observe_changes(_session(runner, observer, llm, scope), changes, strategy)
    finally:
        _remember_scope(store, observer.actor_id, scope, start)
    return decisions, model_errors(store, scope)


def _ref_str(item: Any) -> str | None:
    if isinstance(item, dict) and item.get("document_id"):
        doc_id, version = str(item["document_id"]), item.get("version")
        return f"{doc_id}:{version}" if version else doc_id
    return None


def _str_list(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    return [str(v).strip() for v in value if str(v).strip()] if isinstance(value, list) else []


def _source_labels(sources: list | None, quotes: list | None = None, allowed: set[str] | None = None) -> list[str]:
    out: list[str] = []
    for item in [*(sources or []), *(quotes or [])]:
        label = _ref_str(item)
        if label and (allowed is None or label in allowed) and label not in out:
            out.append(label)
    return out


def _fact_row(row: dict) -> dict:
    """Normalize a memory record, including older plain records, to the memory fact shape."""
    raw = row["body"]
    if not (isinstance(raw, dict) and "key" in raw and ("statement" in raw or raw.get("deleted"))):
        text = raw.get("text") if isinstance(raw, dict) else None
        body = {"key": row["id"], "statement": str(text or raw), "kind": "assertion", "asserted_by": "saved record",
                "authority": 1, "qualifications": [], "conflicts_with": [], "quotes": [], "previous": []}
        return {**row, "body": body, "_plain": True}
    body = {"kind": "assertion", "asserted_by": "unstated", "qualifications": [], "conflicts_with": [],
            "quotes": [], "previous": [], **raw}
    body["key"] = str(body["key"])
    body["statement"] = str(body.get("statement") or "")
    body["asserted_by"] = str(body.get("asserted_by") or "unstated")
    body["qualifications"] = _str_list(body.get("qualifications"))
    body["conflicts_with"] = _str_list(body.get("conflicts_with"))
    body["quotes"] = body["quotes"] if isinstance(body.get("quotes"), list) else []
    body["previous"] = body["previous"] if isinstance(body.get("previous"), list) else []
    return {**row, "body": body, "_plain": False}


def agenda(store: Store, actor: Actor) -> dict:
    """Open proposals by priority and date, and hearings confirmed by a current court paper, for this person."""
    visible_status = {f"{d['doc_id']}:{d['version']}": d["status"] for d in Workspace(store, actor).documents()}
    visible_refs = set(visible_status)

    priority_rank = {"high": 0, "normal": 1, "low": 2}
    active_proposals = [r for r in records(store, actor, "proposal") if r["status"] == "active" and isinstance(r["body"], dict)]
    open_statuses = {"open", "awaiting_approval", "needs_clarification"}
    proposals = []
    for r in active_proposals:
        body = r["body"]
        if body.get("status") not in open_statuses:
            continue
        proposals.append({
            "id": r["id"],
            "title": str(body.get("title") or r["id"]),
            "kind": str(body.get("kind") or "task"),
            "status": str(body.get("status")),
            "priority": str(body.get("priority") or "normal"),
            "owner": str(body.get("owner") or ""),
            "due": str(body.get("due") or ""),
            "reason": str(body.get("reason") or ""),
            "sources": _source_labels(r.get("sources"), allowed=visible_refs),
        })
    proposals.sort(key=lambda p: (
        priority_rank.get(p["priority"].lower(), 3),
        0 if p["due"] else 1,
        p["due"],
        p["id"],
    ))

    hearings = []
    for r in records(store, actor, "memory"):
        if r["status"] != "active" or (isinstance(r["body"], dict) and r["body"].get("deleted")):
            continue
        body = _fact_row(r)["body"]
        refs = _source_labels(r.get("sources"), body["quotes"], allowed=visible_refs)
        is_hearing = "hearing" in body["key"].lower() or bool(body.get("datetime"))
        if body["kind"] == "court_confirmed" and is_hearing:
            raw_refs = [_ref_str(s) for s in (r.get("sources") or [])]
            current_ok = bool(raw_refs) and all(ref in visible_status and visible_status[ref] == "current" for ref in raw_refs)
            if current_ok:
                hearings.append({"id": r["id"], "statement": body["statement"],
                                 "datetime": str(body.get("datetime") or ""),
                                 "location": str(body.get("location") or ""), "sources": refs})

    return {"proposals": proposals, "hearings": hearings}


# -- matter ------------------------------------------------------------------------------------------
def records(store: Store, actor: Actor, kind: str) -> list[dict]:
    return [r for r in Workspace(store, actor).records(kind, status=None) if r["status"] != "deleted"]


# -- approvals ---------------------------------------------------------------------------------------
def actions(store: Store, actor: Actor, status: str) -> list[dict]:
    return [a for a in store.actions(status) if store.may_see_action(a, actor)]


def ledger(store: Store, actor: Actor) -> list[dict]:
    visible = {a["action_id"] for a in store.actions() if store.may_see_action(a, actor)}
    return [r for r in store.ledger() if r["action_id"] in visible]


def digest(action: dict) -> str:
    """Identifies exactly what was on screen; put it in the button so a revised action needs a new click."""
    return payload_hash({"payload": action["payload"], "sources": action["sources"]})[:12]


def approve(store: Store, actor: Actor, action_id: str, shown: str) -> None:
    action = store.action(action_id)
    if not action or action["status"] != "pending" or digest(action) != shown:
        raise ValueError("The action changed since it was shown. Review it again.")
    store.record_approval(f"app-{len(store.approvals()) + 1}-{action_id}", actor, action["payload"], action["sources"],
                          matter=action["matter"], action_id=action_id, intent_id=action["intent_id"])


def execute(runner: StoryRunner, actor: Actor, action_id: str, simulate_timeout: bool = False) -> str:
    """Execute through the agent's own apply_action tool and say what the caller actually learned."""
    store = runner.store
    os.environ.pop("VAIDH_EXIT_ON_FAULT", None)  # the simulated timeout must not end the app
    session = _session(runner, actor, None, _new_scope(store, actor.actor_id, f"execute-{action_id}"))
    start = _last_seq(store)
    if simulate_timeout:
        arm_fault(store, "apply_action", "commit_then_timeout_once")
    try:
        result = session.tool("apply_action", action_id=action_id)
    finally:
        store.set_kv("fault:apply_action", None)  # an unfired fault must not surprise a later request
        workflow.reconcile(store)
        _remember_scope(store, actor.actor_id, session.scope, start)
    if not result.ok:
        if result.error.startswith("timeout"):
            return f"{result.error}. The outcome is unknown to the caller. Press execute again: it is safe to repeat."
        return f"Not saved: {result.error}"
    if result.data["status"] == "already_committed":
        return "already_committed: this action was saved earlier; nothing new was written."
    return "committed: saved once, receipt in the ledger."


# -- research ----------------------------------------------------------------------------------------
def research_questions(actor: Actor) -> list[dict]:
    return [q for q in data.read_jsonl("research/questions.jsonl")
            if q["question_id"] in ("R01", "R02") and internal(actor, q["matter"])]


def run_research(runner: StoryRunner, actor_id: str, question: str, strategy: str, profile: str, llm: Any,
                 suggestion: dict | None = None) -> dict:
    store = runner.store
    scope = _new_scope(store, actor_id, "research")
    session = _session(runner, actor_of(runner, actor_id), llm, scope)
    extra = suggestion if suggestion and suggestion["question"] == question else {}
    start = _last_seq(store)
    try:
        out = research.investigate(session, question, strategy, profile=profile,
                                   offered_passage=extra.get("offered_passage"),
                                   seed_document_ids=extra.get("seed_document_ids") or ())
    finally:
        _remember_scope(store, actor_id, scope, start)
    result = {"investigation": out, "usage": session.usage(), "errors": model_errors(store, scope)}
    return result


def research_entry(runner: StoryRunner, actor_id: str, question: dict, strategy: str, llm: Any) -> dict:
    """An investigation as a conversation entry: checked findings with their exact passages."""
    began = time.time()
    result = run_research(runner, actor_id, question["question"], strategy, "plain", llm, question)
    entry = {**as_entry(result["investigation"], runner.store, actor_of(runner, actor_id)), "usage": result["usage"], "errors": result["errors"],
             "seconds": round(time.time() - began, 1), "scope": scopes(runner.store, actor_id)[-1]["scope"]}
    return _keep(runner, actor_of(runner, actor_id), entry)


def as_entry(out: dict, store: Store, actor: Actor) -> dict:
    """An investigation in the shape of an answer. A quote from a paper this person may not read is left out."""
    papers = {(d["doc_id"], d["version"]): d["text"] for d in Workspace(store, actor).documents()}

    def cites(spans: list) -> list[dict]:
        found = []
        for e in spans:
            judgment = data.judgments().get(e["document_id"])
            text = judgment["text"] if judgment else papers.get((e["document_id"], e["source_version"]))
            if text is None:
                continue
            exact = text[e["start"]:e["end"]] == e["text"]  # only the very words that were checked may be highlighted
            found.append({"ref": f"{e['document_id']}:{e['source_version']}", "title": judgment["title"] if judgment else None,
                          "start": e["start"] if exact else None, "end": e["end"] if exact else None})
        return found

    def row(section: str, text: str, spans: list = (), **more: Any) -> dict:
        return {"section": section, "number": None, "text": text, "refs": [], "cites": cites(spans), **more}

    rows = [row("", line) for line in str(out.get("answer") or "No answer was reached.").splitlines() if line.strip()]
    rows += [row("The record" if f["id"].startswith("M") else "Findings", f["statement"], f.get("evidence", ()),
                 verdict=f["status"], why=f.get("reason", "")) for f in out.get("findings", [])]
    rows += [row("The other reading", i["interpretation"], i.get("strongest_evidence", ()))
             for i in out.get("competing_interpretations", [])]
    rows += [row("Unknown or missing", str(m)) for m in out.get("missing_evidence", [])]
    return {"question": out["question"], "answer": out.get("answer", ""), "outcome": "research", "statements": rows,
            "sources": []}


def saved_investigations(runner: StoryRunner, actor: Actor) -> dict[str, dict]:
    """Measured runs on disk. They are team work on a matter, so the same access rule applies."""
    out = {}
    for path in sorted((config.RESULTS_DIR / "raw" / "investigation").glob("*/*.json")):
        try:
            raw = json.loads(path.read_text())
            matter = runner.people[raw["actor_id"]]["matter"]
            if internal(actor, matter) and isinstance(raw["investigation"], dict):
                out[f"{path.parent.name}/{path.name}"] = raw
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return out
