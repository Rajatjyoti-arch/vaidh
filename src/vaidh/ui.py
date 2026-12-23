"""Non-visual helpers for the app. No web code, and no second copy of any agent or policy logic."""
from __future__ import annotations

import copy
from datetime import date, datetime
import json
import os
import re
import time
from typing import Any, Callable

from . import citations, config, data, research, workflow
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


def make_llm(profile: str) -> Any:
    return LLM(profile, max_tokens=4000, timeout=180)


# -- workspace ---------------------------------------------------------------------------------------
def open_workspace(reset: bool = False) -> StoryRunner:
    """The story fixture loaded by the runner's own code, kept apart from benchmark state."""
    runner = StoryRunner(config.STATE_DIR / "app")
    database = runner.work / "story.db"
    if not reset and database.exists():
        runner.store = Store(database)
        if runner.store.kv("ui:ready"):
            return runner
        runner.store.close()
    runner._setup()
    runner.store.set_kv("ui:ready", True)
    return runner


def actor_of(runner: StoryRunner, actor_id: str) -> Actor:
    return Actor.from_story(runner.people[actor_id])


def internal(actor: Actor, matter: str) -> bool:
    return actor.may_access(actor.org, matter, "team_internal")


def _session(runner: StoryRunner, actor: Actor, llm: Any, scope: str) -> Session:
    return Session(runner.store, actor, llm, scope=scope, **runner.limits)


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
    """One document the actor may read, with saved quotes they may read; None if missing or denied."""
    if not isinstance(ref, str) or not ref.strip():
        return None
    target = ref.strip()
    doc = next((d for d in Workspace(store, actor).documents() if f"{d['doc_id']}:{d['version']}" == target), None)
    if doc is None:
        return None
    quotes, seen = [], set()
    for row in records(store, actor, "memory"):
        if isinstance(row["body"], dict) and row["body"].get("deleted"):
            continue
        body = _fact_row(row)["body"]
        entries = [(row["status"], body)] + [("superseded", p) for p in body["previous"] if isinstance(p, dict)]
        for status, item in entries:
            qs = item.get("quotes") if isinstance(item.get("quotes"), list) else []
            stmt = str(item.get("statement") or "")
            who = str(item.get("asserted_by") or body["asserted_by"])
            for entry in _quote_entries(qs, {target}):
                if entry["source"] == target and (stmt, entry["quote"]) not in seen:
                    seen.add((stmt, entry["quote"]))
                    quotes.append({"fact_id": row["id"], "topic": body["key"].replace("-", " "),
                                   "statement": stmt, "asserted_by": who, "status": status, "quote": entry["quote"]})
    return {
        "ref": target, "doc_id": doc["doc_id"], "matter": doc["matter"], "version": doc["version"], "status": doc["status"],
        "kind": doc["kind"], "visibility": doc["visibility"], "date": (doc.get("arrived_at") or "").replace("T", " ")[:16],
        "superseded_by": doc.get("superseded_by") or "", "text": doc["text"], "quotes": quotes,
    }


def suggestions(runner: StoryRunner, actor_id: str) -> list[dict]:
    return [r for r in runner.requests.values() if r["actor_id"] == actor_id and not r.get("approval_record")]


def history(store: Store, actor_id: str) -> list[dict]:
    return store.kv(f"ui:history:{actor_id}", [])


def ask(runner: StoryRunner, actor_id: str, request: str | dict, llm: Any, tell: Callable[[dict], None] = lambda _: None) -> dict:
    """Run one request. A string is free text; a dict is a sample request from the fixture.

    `tell` receives the answer as soon as it is written, before its quotes are matched.
    """
    store = runner.store
    request = dict(request) if isinstance(request, dict) else {"text": request, "actor_id": actor_id}
    request.pop("delivery_id", None)
    scope = _new_scope(store, actor_id, request.get("request_id") or "free")
    request.setdefault("request_id", scope.replace(":", "-"))
    session = _session(runner, actor_of(runner, actor_id), llm, scope)
    start, began = _last_seq(store), time.time()
    try:
        outcome = workflow.handle_request(session, request)
        readable = {f"{d['doc_id']}:{d['version']}": d["text"] for d in session.workspace.documents()}
        statements = citations.split(outcome.answer, set(readable))
        if outcome.outcome != "failed":
            tell({"question": request["text"], "answer": outcome.answer, "statements": copy.deepcopy(statements)})
            wanted = {r for s in statements for r in s["refs"]} or {r for r in outcome.evidence_ids if r in readable}
            citations.attach(session, statements, {r: t for r, t in readable.items() if r in wanted})
    finally:
        _remember_scope(store, actor_id, scope, start)
    entry = {"question": request["text"], "answer": outcome.answer, "outcome": outcome.outcome, "scope": scope,
             "statements": statements, "sources": outcome.evidence_ids, "usage": session.usage(), "seconds": round(time.time() - began, 1),
             "errors": model_errors(store, scope)}
    store.set_kv(f"ui:history:{actor_id}", history(store, actor_id) + [entry])
    return entry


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


def today_view(store: Store, actor: Actor) -> dict:
    """Read-only summary for the signed-in person, strictly through Workspace and Store.may_see_action."""
    ws = Workspace(store, actor)
    docs = ws.documents()
    visible_status = {f"{d['doc_id']}:{d['version']}": d["status"] for d in docs}
    visible_refs = set(visible_status)

    replaced_by_new: dict[str, list[str]] = {}
    for d in docs:
        newer = d.get("superseded_by")
        if newer and newer in visible_refs:
            replaced_by_new.setdefault(newer, []).append(f"{d['doc_id']}:{d['version']}")

    changes = []
    for d in sorted(docs, key=lambda r: r.get("seq", 0), reverse=True):
        ref = f"{d['doc_id']}:{d['version']}"
        replaced = ", ".join(f"{old} -> {ref}" for old in replaced_by_new.get(ref, ()))
        arrived = (d.get("arrived_at") or "").replace("T", " ")[:16]
        changes.append({"document": ref, "status": d["status"], "kind": d["kind"],
                        "arrived": arrived, "replaced": replaced})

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

    pending_actions = []
    for a in actions(store, actor, "pending"):
        decision = store.check_action(a["action_id"], actor)
        payload = a.get("payload") or {}
        pending_actions.append({
            "action_id": a["action_id"],
            "operation": str(payload.get("operation") or ""),
            "title": str(payload.get("title") or a["action_id"]),
            "proposed_by": str(a.get("proposed_by") or ""),
            "when": str(payload.get("remind_at") or payload.get("due") or ""),
            "sources": _source_labels(a.get("sources"), allowed=visible_refs),
            "reasons": list(decision.reasons),
        })

    hearings, unconfirmed = [], []
    for r in records(store, actor, "memory"):
        if r["status"] != "active" or (isinstance(r["body"], dict) and r["body"].get("deleted")):
            continue
        body = _fact_row(r)["body"]
        key_l, stmt_l = body["key"].lower(), body["statement"].lower()
        refs = _source_labels(r.get("sources"), body["quotes"], allowed=visible_refs)
        is_hearing = "hearing" in key_l or bool(body.get("datetime"))
        if body["kind"] == "court_confirmed" and is_hearing:
            raw_refs = [_ref_str(s) for s in (r.get("sources") or [])]
            current_ok = bool(raw_refs) and all(ref in visible_status and visible_status[ref] == "current" for ref in raw_refs)
            if current_ok:
                hearings.append({"id": r["id"], "statement": body["statement"],
                                 "datetime": str(body.get("datetime") or ""),
                                 "location": str(body.get("location") or ""), "sources": refs})
            else:
                unconfirmed.append({"label": f"{body['statement']} (source not current)", "sources": refs})
        elif is_hearing or "unconfirmed" in key_l or "unconfirmed" in stmt_l:
            unconfirmed.append({"label": body["statement"], "sources": refs})

    for r in active_proposals:
        title = str(r["body"].get("title") or "")
        if "unconfirmed-date" in r["id"] or "unconfirmed" in title.lower():
            unconfirmed.append({"label": title or r["id"],
                                "sources": _source_labels(r.get("sources"), allowed=visible_refs)})

    reminders = []
    for r in records(store, actor, "calendar"):
        if r["status"] != "active":
            continue
        body = r["body"] if isinstance(r["body"], dict) else {"title": str(r["body"])}
        reminders.append({
            "id": r["id"],
            "title": str(body.get("title") or r["id"]),
            "remind_at": str(body.get("remind_at") or ""),
            "owner": str(body.get("owner") or ""),
            "hearing_at": str(body.get("hearing_at") or ""),
            "location": str(body.get("location") or ""),
            "sources": _source_labels(r.get("sources"), allowed=visible_refs),
        })

    return {"documents": changes, "proposals": proposals, "actions": pending_actions,
            "hearings": hearings, "reminders": reminders, "unconfirmed_dates": unconfirmed}


def _quote_entries(quotes: list, allowed: set[str]) -> list[dict]:
    out = []
    for item in quotes:
        if isinstance(item, dict) and item.get("quote"):
            ref = _ref_str(item)
            if ref and ref not in allowed:
                continue
            out.append({"quote": str(item["quote"]), "source": ref or ""})
        elif isinstance(item, str) and item.strip():
            out.append({"quote": item.strip(), "source": ""})
    return out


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
    store.set_kv(f"ui:research:{actor_id}", result)
    return result


def research_entry(runner: StoryRunner, actor_id: str, question: dict, strategy: str, llm: Any) -> dict:
    """An investigation as a conversation entry: checked findings with their exact passages."""
    began = time.time()
    result = run_research(runner, actor_id, question["question"], strategy, "plain", llm, question)
    entry = {**as_entry(result["investigation"], runner.store, actor_of(runner, actor_id)), "usage": result["usage"], "errors": result["errors"],
             "seconds": round(time.time() - began, 1), "scope": scopes(runner.store, actor_id)[-1]["scope"]}
    runner.store.set_kv(f"ui:history:{actor_id}", history(runner.store, actor_id) + [entry])
    return entry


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
    rows += [row("Findings", f["statement"], f.get("evidence", ()), verdict=f["status"], why=f.get("reason", ""))
             for f in out.get("findings", [])]
    rows += [row("The other reading", i["interpretation"], i.get("strongest_evidence", ()))
             for i in out.get("competing_interpretations", [])]
    rows += [row("Unknown or missing", str(m)) for m in out.get("missing_evidence", [])]
    return {"question": out["question"], "answer": out.get("answer", ""), "outcome": "research", "statements": rows,
            "sources": [], "stopped": out.get("stop_reason", "")}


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


def case_title(document_id: str) -> str:
    record = data.judgments().get(document_id)
    return record["title"] if record else "client document"
