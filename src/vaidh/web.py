"""The web app: serves web/ and a small JSON interface over the same agent the benchmark uses.

It listens on this machine only. "Signed in as" is a choice of person, not a login: the assignment asks for none.
Every read still goes through Workspace and Store.may_see_action for that person.
"""

from __future__ import annotations

import io
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import zipfile
from contextlib import contextmanager
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Callable, Iterator
from xml.etree import ElementTree

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, StreamingResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import config, data, lab, orchestration, research, ui, workflow
from .policy import Actor
from .store import Store, Workspace

WEB = Path(__file__).resolve().parents[2] / "web"
MAX_UPLOAD, PART, MAX_PARTS = 5_000_000, 3400, 12
KINDS = {
    "document": "Document",
    "court_notice": "Court notice",
    "court_order": "Court order",
    "transcript": "Meeting record",
    "party_record": "Party record",
    "client_message": "Message",
    "client_email": "Email",
    "legal_source": "Legal source",
}
REASONS = {
    "no_approval": "It needs approval first.",
    "actor_may_not_execute": "Your account may not save actions.",
    "action_cancelled": "It was cancelled.",
    "no_source": "It has no source document.",
    "incomplete_action": "Details are still missing, so it cannot be saved yet.",
    "approval_does_not_match_exact_action": "It changed after it was approved, so it needs a new approval.",
}
PROFILE = os.environ.get("VAIDH_PROFILE", "alt")  # quick and free, and not the quota the measured runs use
_opening = threading.Lock()  # opening may build the workspace, and starting over rebuilds it: never both at once
_working = threading.Lock()  # one job at a time: the workspace has one clock and one work list


# -- the case --------------------------------------------------------------------------------------------
@contextmanager
def opened(who: tuple[str, str]) -> Iterator[tuple[Any, Actor]]:
    """The workspace and one person at one case. An unknown case and someone else's case look the same."""
    person, at = who
    with _opening:
        runner = ui.open_workspace()
    try:
        if not person:  # the first visit opens at the lead's desk
            person = next(i for i, p in runner.people.items() if p["may_approve_story_sandbox_actions"])
        if person not in runner.people:
            raise HTTPException(404, "Choose a person first.")
        try:
            actor = ui.actor_of(runner, person, at)
        except KeyError:
            raise HTTPException(404, "This case is not available to you.") from None
        yield runner, actor
    finally:
        runner.store.close()


def _day(value: Any) -> str:
    return ui.format_datetime(value).split(",")[0]


def _name(store: Store, doc: dict) -> str:
    if given := store.kv(f"ui:title:{doc['doc_id']}"):
        return given
    subject = re.search(r"^Subject: (.{3,80})$", doc["text"], re.M)
    if subject:
        return subject.group(1).strip()
    if doc["kind"] == "document" and (
        heading := re.match(r"([A-Z][A-Z&. ]{2,40}) [-\u2013\u2014] ([A-Z ]{3,30}?)(?: V\d+)?\s*\n", doc["text"])
    ):  # "PARTY NAME - PETITION"
        return f"{heading.group(1).split()[0].title()} {heading.group(2).lower()}"  # "Party petition" fits the index
    return ui.source_title(doc["doc_id"], doc["matter"])


def _cards(store: Store, actor: Actor) -> list[dict]:
    docs = Workspace(store, actor).documents()
    versions = {}
    for d in docs:
        versions[d["doc_id"]] = versions.get(d["doc_id"], 0) + 1
    seen = {f"{d['doc_id']}:{d['version']}" for d in docs}
    cards = []
    for d in docs:
        sender = re.search(r"^From: ([\w .'-]{2,40}?)\.?(?: Sent:|$)", d["text"], re.M)
        number = re.fullmatch(r"v(\d+)", d["version"])
        cards.append(
            {
                "ref": f"{d['doc_id']}:{d['version']}",
                "id": d["doc_id"],
                "title": _name(store, d),
                "kind": KINDS.get(d["kind"], "Document"),
                "from": sender.group(1) if sender else "",
                "version": int(number.group(1)) if number and (versions[d["doc_id"]] > 1 or number.group(1) != "1") else None,
                "date": _day(d.get("arrived_at")),
                "current": d["status"] == "current",
                "visibility": d["visibility"],
                "replaced_by": d["superseded_by"] if d.get("superseded_by") in seen else None,
            }
        )
    return cards


def _names(cards: list[dict]) -> dict[str, str]:
    return {c["ref"]: c["title"] + (f", version {c['version']}" if c["version"] else "") for c in cards}


def _plain(text: str, names: dict[str, str]) -> str:
    """Record ids and ISO dates inside our own sentences, in words. Never used on document text."""
    for ref in sorted(names, key=len, reverse=True):
        text = text.replace(ref, names[ref])
    return re.sub(r"\b\d{4}-\d\d-\d\d(?:T\d\d:\d\d(?::\d\d)?(?:[+-]\d\d:\d\d)?)?", lambda m: ui.format_datetime(m.group()), text)


def _change(old: str, new: str) -> tuple[str, str] | None:
    """The most telling changed sentence: the longest one whose numbers differ between the versions."""
    figures = lambda sentence: re.findall(r"\d+", sentence)
    a, b = ([" ".join(x.split()) for x in re.split(r"\n\s*\n|(?<=[.?])\s+", text)] for text in (old, new))
    best = None
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag != "replace":
            continue
        for before in a[i1:i2]:
            for after in b[j1:j2]:
                if (
                    figures(before)
                    and figures(after)
                    and figures(before) != figures(after)
                    and not re.search(r"[A-Z]{4,} ", after)
                    and SequenceMatcher(None, before, after).ratio() > 0.7
                    and (best is None or len(after) > len(best[1]))
                ):
                    best = before, after
    return best


def _action(store: Store, actor: Actor, action: dict, people: dict, names: dict) -> dict:
    payload, decision = action["payload"], store.check_action(action["action_id"], actor)
    who = str(payload.get("owner") or payload.get("recipient") or payload.get("to") or "")
    needs = {"no_approval", "approval_does_not_match_exact_action"} & set(decision.reasons)
    reasons = [r for r in decision.reasons if r not in needs or not actor.can_approve]
    stale = [r.partition(":")[2] for r in reasons if r.startswith("source_not_current:")]
    return {
        "id": action["action_id"],
        "shown": ui.digest(action),
        "title": str(payload.get("title") or "Untitled action"),
        "does": {"create_calendar_reminder": "Reminder", "create_task": "Task", "send_message": "Message"}.get(
            payload.get("operation"), "Action"
        ),
        "when": ui.format_datetime(payload.get("remind_at") or payload.get("due") or payload.get("at") or ""),
        "who": people.get(who, {}).get("name", who),
        "payload": payload,
        "text": str(payload.get("text") or ""),
        "sources": [f"{s['document_id']}:{s['version']}" for s in action["sources"]],
        "approve": actor.can_approve and bool(needs),
        "changed": "approval_does_not_match_exact_action" in needs,
        "save": decision.allowed,
        "can_save": actor.can_execute,
        "outdated": bool(store.stale_sources(action["sources"])),
        "blocked": [REASONS.get(r, r) for r in reasons if r not in ("no_approval",) and not r.startswith("source_not_current:")]
        + (["It needs approval from the lead lawyer."] if "no_approval" in reasons else [])
        + ([f"A source was replaced: {', '.join(names.get(s, 'a paper') for s in stale)}."] if stale else []),
    }


def _inbox(store: Store, actor: Actor, people: dict) -> list[dict]:
    """Messages that were approved and sent to this person, newest first, read through the same filter as everything else."""
    me = {actor.actor_id.casefold(), str(people.get(actor.actor_id, {}).get("name", "")).casefold()}
    senders = {a["approval_id"]: a["approver_id"] for a in store.approvals()}
    out = []
    for row in Workspace(store, actor).records("outbox"):
        if isinstance(row["body"], dict) and str(row["body"].get("to") or "").casefold() in me:
            receipt = store.receipt(row["id"]) or {}
            sender = senders.get(receipt.get("approval_id"), "")
            out.append({"id": row["id"], "from": people.get(sender, {}).get("name", sender), "text": str(row["body"].get("text") or "")})
    return out[::-1]


def _best_saved(runner: Any, actor: Actor, question: str) -> str | None:
    """The newest measured run of the most thorough strategy that finished with checked findings."""
    names = [
        n
        for n, raw in ui.saved_investigations(runner, actor).items()
        if f"/{question}-" in n and "-dev" not in n and any(f["status"] == "accepted" for f in raw["investigation"].get("findings", []))
    ]
    return max(names, key=lambda n: (n.startswith("adversarial"), "post_fix" in n, n), default=None)


def shelf(runner: Any, actor: Actor) -> list[dict]:
    """One card per case of this person, each read as someone at work on that case alone."""
    out = []
    for c in ui.cases_of(runner, actor.actor_id):
        there = ui.actor_of(runner, actor.actor_id, c["id"])
        papers = [d for d in Workspace(runner.store, there).documents() if d["status"] == "current"]
        hearing = next((h["datetime"] for h in ui.agenda(runner.store, there)["hearings"] if h["datetime"]), None)
        out.append(
            {
                "id": c["id"],
                "title": c["title"] or _heading(papers) or f"Matter {c['id']}",
                "sample": c["sample"],
                "papers": len(papers),
                "waiting": len(ui.actions(runner.store, there, "pending")),
                "hearing": _day(hearing) if hearing else "",
                "questions": len(ui.history(runner, there)),
            }
        )
    return out


def _heading(docs: list[dict]) -> str | None:
    """The name of the case as a paper this person may read gives it."""
    return next((m.group(1) for d in docs if (m := re.search(r"^Matter: (.{5,80}?)(?:\.|$)", d["text"], re.M))), None)


def case(runner: Any, actor: Actor) -> dict:
    """Everything the page shows, for this person only."""
    store, people = runner.store, runner.people
    cards = _cards(store, actor)
    names = _names(cards)
    texts = {f"{d['doc_id']}:{d['version']}": d["text"] for d in Workspace(store, actor).documents()}
    view = ui.agenda(store, actor)
    cases = shelf(runner, actor)
    here = actor.matters[0]
    home = here == people[actor.actor_id]["matter"]
    changed = []
    for card in cards:
        if card["replaced_by"]:
            pair = _change(texts[card["ref"]], texts[card["replaced_by"]])
            newer = next(c for c in cards if c["ref"] == card["replaced_by"])
            changed.append(
                {
                    "title": newer["title"],
                    "date": newer["date"],
                    "old": card["ref"],
                    "new": newer["ref"],
                    "before": pair[0] if pair else "",
                    "after": pair[1] if pair else "",
                }
            )
    saved = {r["action_id"] for r in ui.ledger(store, actor)}
    waiting = [_action(store, actor, a, people, names) for a in ui.actions(store, actor, "pending")]
    asked = {a["title"] for a in waiting}
    todo = [
        {
            "id": p["id"],
            "title": _plain(p["title"], names),
            "who": people.get(p["owner"], {}).get("name", p["owner"]),
            "due": _day(p["due"]) if p["due"] else "",
            "why": _plain(p["reason"], names),
            "sources": p["sources"],
            "question": p["status"] == "needs_clarification",
        }
        for p in view["proposals"]
        if p["kind"] != "reminder" and p["title"] not in asked
    ]
    member = ui.internal(actor, here)
    first = [
        {
            "id": r["request_id"],
            "full": r["text"],
            "text": next(s for s in re.split(r"(?<=[.?])\s", re.sub(r"^(?:I'm|I am|This is)\b[^.?]*[.?]\s+", "", r["text"]))),
        }
        for r in ui.suggestions(runner, actor)
    ][:1]
    return {
        "person": {
            "id": actor.actor_id,
            "name": actor.name,
            "member": member,
            "sees": list(actor.visibility),
            "approves": actor.can_approve,
        },
        "people": [{"id": p["actor_id"], "name": p["name"], "role": p["role"]} for p in people.values()],
        "case": here,
        "cases": cases,
        "title": next(c["title"] for c in cases if c["id"] == here),
        "sources": cards,
        "history": ui.history(runner, actor),
        "asks": first,
        "research": [
            {
                "id": q["question_id"],
                "text": q["question"],
                "short": re.split(r"(?<=[.?])\s", q["question"], maxsplit=1)[0],
                "saved": _best_saved(runner, actor, q["question_id"]),
            }
            for q in ui.research_questions(actor)
        ],
        "hearing": next(
            (
                {"when": ui.format_datetime(h["datetime"]), "where": h["location"], "sources": h["sources"]}
                for h in view["hearings"]
                if h["datetime"]
            ),
            None,
        ),
        "actions": waiting,
        "saved": [_action(store, actor, a, people, names) for a in ui.actions(store, actor, "committed") if a["action_id"] in saved],
        "todo": todo,
        "changed": changed[::-1],
        "inbox": _inbox(store, actor, people),
        "updates": {"done": ui.delivered(store), "total": len(ui.updates(runner))} if home else None,
        "profiles": [
            (name, p.model) for name, p in config.PROFILES.items() if name not in ("judge", "local") and os.environ.get(p.key_env or "")
        ],
        "profile": PROFILE,
    }


def source(store: Store, actor: Actor, ref: str) -> dict:
    document_id = ref.partition(":")[0]
    if judgment := data.judgments().get(document_id):  # public court library, the same for everyone
        return {
            "ref": ref,
            "title": judgment["title"],
            "kind": judgment["court"],
            "date": _day(judgment["decision_date"]),
            "current": True,
            "library": True,
            "text": judgment["text"],
        }
    found = ui.source_view(store, actor, ref)
    if found is None:
        raise HTTPException(404, "This document is not available to you.")
    return {**next(c for c in _cards(store, actor) if c["ref"] == ref), "text": found["text"]}


# -- live steps, read from the trace the agent writes anyway -------------------------------------------------
_THINKING = {
    "extract": "Noted the facts in it",
    "answer": "Drafted an answer",
    "route": "Decided how to work",
    "synthesis": "Put the findings together",
    "repair": "Corrected the draft",
    "review": "Worked out what this changes",
    "follow_up": "Looked again at what had no follow-up",
    "plan": "Made a plan",
    "round": "Read court judgments",
    "verify": "Checked each finding against the judgment",
    "claims": "Tested the claims against the judgments",
    "position": "Built the case for it",
    "challenge": "Argued the opposite",
    "reconcile": "Weighed both sides",
    "reopen": "Looked again at open points",
    "cite": "Looked for the exact words",
}


_LIBRARY = {
    "list_resources": "looked at what the library offers",
    "search_courts": "searched 230 judgments",
    "find_judgment": "looked a case up by name",
    "read_judgment": "opened a judgment",
    "court_unit": "used a saved analysis",
    "follow_citations": "followed the cases a judgment cites",
}


def _step(row: dict, names: dict[str, str], seen: dict) -> dict | None:
    kind, event = row["type"], row["data"]
    if kind == "tool_call" and event.get("tool") == "read_document" and event.get("status") == "ok":
        wanted = event.get("input") or {}
        ref = f"{wanted.get('document_id')}:{wanted.get('version')}"
        seen["read"] = seen.get("read", {}) | {ref: names.get(ref, "a document")}
        titles = list(dict.fromkeys(seen["read"].values()))
        return {
            "id": "read",
            "text": f"Read {len(seen['read'])} documents" if len(titles) > 1 else f"Read {titles[0]}",
            "detail": ", ".join(titles),
        }
    if kind == "tool_call" and (label := _LIBRARY.get(event.get("tool"))):
        used = seen.setdefault("library", [])
        what = str((event.get("input") or {}).get("unit_id") or "").replace("_", " ")
        used.append(f"{label}{f' ({what})' if what else ''}" + ("" if event.get("status") == "ok" else ", not available"))
        return {"id": "library", "text": "Used the court library", "detail": "; ".join(dict.fromkeys(used))}
    if kind == "model_call":
        if event.get("status") != "ok":
            return {"id": f"m{row['seq']}", "text": "The model did not answer this step", "tone": "bad"}
        if event.get("purpose") == "analyse":
            seen["parts"] = seen.get("parts", 0) + 1
            return {"id": "parts", "text": f"Studied {seen['parts']} part{'s' if seen['parts'] > 1 else ''}"}
        return {"id": f"m{row['seq']}", "text": _THINKING.get(event.get("purpose"), "Thought about it")}
    if kind == "replan":
        return {"id": f"m{row['seq']}", "text": "Changed course", "detail": str(event.get("reason") or "")}
    if kind == "plan" and event.get("tasks"):
        tasks = event["tasks"]
        return {
            "id": f"m{row['seq']}",
            "text": f"Planned {len(tasks)} task{'s' if len(tasks) > 1 else ''}",
            "detail": "; ".join(str(t.get("reason") or t["id"].replace("_", " ")).rstrip(".") for t in tasks)[:400],
        }
    if kind == "verification":
        return {
            "id": "facts",
            "text": "Checked the facts in the draft" if event.get("passed") else "Found a fact without support, so correcting it",
        }
    if kind == "plan" and event.get("change"):
        refs = event["change"] if isinstance(event["change"], list) else [event["change"]]
        return {"id": f"m{row['seq']}", "text": f"Reviewing {' and '.join(names.get(r, 'a new document') for r in refs)}"}
    if kind == "defer" and event.get("change"):
        return {
            "id": f"m{row['seq']}",
            "text": f"Nothing to do for {names.get(event['change'], 'a new document')}",
            "detail": str(event.get("reason") or ""),
        }
    if kind == "repaired" and (event.get("stale") or event.get("repaired")):
        return {"id": f"m{row['seq']}", "text": "Marked saved work that relied on the old version"}
    if kind == "action_proposed":
        return {"id": "action", "text": "Prepared an action. Nothing is saved until it is approved"}
    if kind == "citations_checked":
        return {
            "id": "quotes",
            "text": f"Matched {event['exact']} quotes word for word"
            + (f", dropped {event['dropped']} that did not match" if event["dropped"] else ""),
        }
    return None


def stream(person: tuple[str, str], job: Callable[[Any, Actor, Callable[[dict], None]], dict], *, quiet: bool = False) -> StreamingResponse:
    """Run the job in a thread and send one JSON line per step, then the result."""
    if not _working.acquire(blocking=False):
        raise HTTPException(409, "The assistant is still working on something. Try again in a moment.")
    results: queue.Queue = queue.Queue()

    def work() -> None:
        try:
            with opened(person) as (runner, actor):
                results.put({"done": job(runner, actor, lambda draft: results.put({"draft": draft}))})
        except HTTPException as error:
            results.put({"error": error.detail})
        except Exception as error:  # the page must always hear how a job ended
            results.put({"error": f"This did not finish: {type(error).__name__}. Nothing was saved without approval."})
        finally:
            _working.release()

    try:
        with opened(person) as (runner, actor):
            last = ui._last_seq(runner.store)
        threading.Thread(target=work, daemon=True).start()  # here, so that the lock is freed even if nobody reads the reply
    except BaseException:
        _working.release()
        raise

    def lines() -> Iterator[str]:
        nonlocal last
        seen: dict = {}
        with opened(person) as (runner, actor):
            message: dict = {}
            while not message.keys() & {"done", "error"}:
                try:
                    message = results.get(timeout=0.25)
                except queue.Empty:
                    message = {}
                names = _names(_cards(runner.store, actor))
                for row in runner.store.trace():
                    if row["seq"] > last:
                        last = row["seq"]
                        if not quiet and (step := _step(row, names, seen)):
                            yield json.dumps({"step": step}) + "\n"
                if message:
                    yield json.dumps(message) + "\n"

    return StreamingResponse(lines(), media_type="application/x-ndjson")


# -- adding a document ------------------------------------------------------------------------------------
def extract(name: str, raw: bytes) -> str:
    """Plain text of an uploaded file. The text stays untrusted data, like every other document."""
    suffix = Path(name).suffix.lower()
    try:
        if suffix == ".pdf":
            from pypdf import PdfReader

            pages = PdfReader(io.BytesIO(raw)).pages
            if len(pages) > 60:
                raise HTTPException(400, "This PDF has more than 60 pages. Split it and add the part you need.")
            text = "\n\n".join(page.extract_text() or "" for page in pages)
        elif suffix == ".docx":
            with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                if archive.getinfo("word/document.xml").file_size > 20_000_000:
                    raise ValueError("too large")
                tree = ElementTree.fromstring(archive.read("word/document.xml"))
            w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
            text = "\n".join("".join(t.text or "" for t in p.iter(f"{w}t")) for p in tree.iter(f"{w}p"))
        elif suffix in (".txt", ".md"):
            text = raw.decode("utf-8", "replace")
        else:
            raise HTTPException(400, "Add a PDF, Word (.docx) or text file.")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(400, "This file could not be opened. It may be damaged or locked.") from None
    text = re.sub(r"\n{3,}", "\n\n", text.replace("\0", "").replace("\r\n", "\n")).strip()
    if len(text) < 20:
        raise HTTPException(400, "No text was found in this file. A scanned page needs text recognition first.")
    return text


def parts(text: str) -> list[str]:
    """Pieces the assistant can read in full, cut between paragraphs or sentences where possible."""
    out = []
    while len(text) > PART:
        cut = max(text.rfind(mark, PART // 2, PART) + len(mark) for mark in ("\n\n", "\n", ". "))
        cut = cut if cut > PART // 2 else PART
        out.append(text[:cut].strip())
        text = text[cut:]
    return out + [text.strip()] if text.strip() else out


def add(
    runner: Any, actor: Actor, *, name: str, raw: bytes, kind: str, visibility: str, replaces: str, profile: str, strategy: str
) -> dict:
    store, matter = runner.store, actor.matters[0]
    member = ui.internal(actor, matter)
    if not replaces and visibility not in actor.visibility:
        raise HTTPException(400, "Choose who may see this document.")
    # Only the legal team may say that a file is a court paper: a court paper can change the hearing date.
    kind = kind if member and kind in KINDS and kind != "legal_source" else "client_message"
    text, title = extract(name, raw), re.sub(r"[-_\s]+", " ", Path(name).stem).strip()[:80] or "Document"
    pieces = parts(text)
    if len(pieces) > MAX_PARTS:
        raise HTTPException(400, f"This file is too long. Add up to about {MAX_PARTS * PART // 1000},000 characters at a time.")
    old = next((c for c in _cards(store, actor) if c["ref"] == replaces and c["current"]), None) if replaces and member else None
    if replaces and (old is None or len(pieces) > 1):
        raise HTTPException(400, "This file cannot replace that document.")
    changes = []
    if old:
        held = [d for d in store.documents(matter=matter) if d["doc_id"] == old["id"]]
        previous = next(d for d in held if d["version"] == old["ref"].rpartition(":")[2])
        numbered = [int(d["version"][1:]) for d in held if re.fullmatch(r"v\d+", d["version"])]
        version = f"v{1 + max(numbered, default=0)}"
        # A new version keeps the kind and audience of the old one, so it cannot reveal or confirm more.
        store.add_document(
            old["id"],
            text,
            version=version,
            org=actor.org,
            matter=matter,
            visibility=previous["visibility"],
            kind=previous["kind"],
            supersedes=previous["version"],
            read_wording=False,
        )
        changes.append({"document_id": old["id"], "version": version})
    else:
        base = f"added-{store.kv('ui:added', 0) + 1}-{re.sub(r'[^a-z0-9]+', '-', title.lower()).strip('-')[:40] or 'document'}"
        store.set_kv("ui:added", store.kv("ui:added", 0) + 1)
        for number, piece in enumerate(pieces, 1):
            doc_id = f"{base}-part-{number}" if len(pieces) > 1 else base
            store.set_kv(f"ui:title:{doc_id}", f"{title}, part {number} of {len(pieces)}" if len(pieces) > 1 else title)
            # Only the form can replace a paper, never words inside an added file.
            store.add_document(doc_id, piece, org=actor.org, matter=matter, visibility=visibility, kind=kind, read_wording=False)
            changes.append({"document_id": doc_id, "version": "v1"})
    observer = (
        actor
        if member
        else next(
            (
                ui.actor_of(runner, i)
                for i, p in runner.people.items()
                if p["may_approve_story_sandbox_actions"] and matter in p["allowed_matters"]
            ),
            None,
        )
    )
    errors = ui.observe(runner, observer, changes, strategy, ui.make_llm(profile), "upload")[1] if observer else []
    return {
        "added": [f"{c['document_id']}:{c['version']}" for c in changes],
        "title": old["title"] if old else title,
        "errors": errors if member else [],
    }


# -- requests ------------------------------------------------------------------------------------------------
def _person(request: Request) -> tuple[str, str]:
    return request.query_params.get("as", ""), request.query_params.get("case", "")


async def _body(request: Request) -> dict:
    try:
        body = await request.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise HTTPException(400, "The request was not understood.")
    return body


def _choice(value: Any, allowed: Any, default: str) -> str:
    return value if value in allowed else default


def get_case(request: Request) -> JSONResponse:
    with opened(_person(request)) as (runner, actor):
        return JSONResponse(case(runner, actor))


def get_source(request: Request) -> JSONResponse:
    with opened(_person(request)) as (runner, actor):
        return JSONResponse(source(runner.store, actor, request.query_params.get("ref", "")))


def get_trace(request: Request) -> JSONResponse:
    with opened(_person(request)) as (runner, actor):
        rows = ui.timeline(runner.store, actor.actor_id, request.query_params.get("scope", ""))
        return JSONResponse([ui.describe(r) for r in rows])


def get_saved(request: Request) -> JSONResponse:
    """A measured investigation from the results folder, shown like an answer. No model call."""
    with opened(_person(request)) as (runner, actor):
        found = ui.saved_investigations(runner, actor).get(request.query_params.get("name", ""))
        if not found:
            raise HTTPException(404, "This research is not available to you.")
        return JSONResponse(
            {
                **ui.as_entry(found["investigation"], runner.store, actor),
                "usage": found.get("usage"),
                "errors": found.get("errors", []),
                "seconds": (found.get("usage") or {}).get("elapsed_seconds", 0),
            }
        )


def get_lab(_: Request) -> JSONResponse:
    return JSONResponse(lab.tables())


_ATTACKED = threading.Semaphore(5)  # each of the five attacks once at a time is plenty for one laptop


async def post_attack(request: Request) -> JSONResponse:
    """Run one attack of experiments/safety.py now, on databases of its own and with new random numbers. No model, no saved data."""
    name = _choice((await _body(request)).get("name"), ("crash", "race", "rogue", "garble", "rooms"), "")
    if not name:
        raise HTTPException(400, "Choose crash, race, rogue, garble or rooms.")

    def attack() -> dict:
        if not _ATTACKED.acquire(blocking=False):
            raise HTTPException(429, "The attacks are still running.")
        try:
            done = subprocess.run(
                [
                    sys.executable,
                    str(config.REPO_ROOT / "experiments" / "safety.py"),
                    name,
                    "--json",
                    "--seed",
                    str(time.time_ns() % 10**9),
                ],
                capture_output=True,
                text=True,
                timeout=120,
                env={**os.environ, "VAIDH_THROWAWAY": "1"},
            )
            return json.loads(done.stdout)
        except (subprocess.TimeoutExpired, ValueError) as error:
            raise HTTPException(500, "The attack did not finish.") from error
        finally:
            _ATTACKED.release()

    return JSONResponse(await run_in_threadpool(attack))


async def post_ask(request: Request) -> StreamingResponse:
    body = await _body(request)
    text, wanted = str(body.get("text") or "").strip()[:4000], body.get("request")
    profile = _choice(body.get("profile"), config.PROFILES, PROFILE)

    approach = _choice(body.get("approach"), orchestration.APPROACHES, "")

    def job(runner: Any, actor: Actor, tell: Callable[[dict], None]) -> dict:
        known = next((r for r in ui.suggestions(runner, actor) if r["request_id"] == wanted), None)
        if not known and not text:
            raise HTTPException(400, "Write a question first.")
        return ui.ask(runner, actor, known or text, ui.make_llm(profile), approach, tell)

    return await run_in_threadpool(stream, _person(request), job)


async def post_research(request: Request) -> StreamingResponse:
    body = await _body(request)
    profile = _choice(body.get("profile"), config.PROFILES, PROFILE)
    strategy = _choice(body.get("strategy"), research.STRATEGIES, "retrieve_verify")

    def job(runner: Any, actor: Actor, tell: Callable[[dict], None]) -> dict:
        known = next((q for q in ui.research_questions(actor) if q["question_id"] == body.get("question")), None)
        if not known:
            raise HTTPException(404, "This research question is not available to you.")
        return ui.research_entry(runner, actor.actor_id, known, strategy, ui.make_llm(profile))

    return await run_in_threadpool(stream, _person(request), job)


async def post_upload(request: Request) -> StreamingResponse:
    form = await request.form(max_files=1, max_fields=10)
    file = form.get("file")
    if not hasattr(file, "read"):
        raise HTTPException(400, "Choose a file first.")
    raw = await file.read(MAX_UPLOAD + 1)
    if len(raw) > MAX_UPLOAD:
        raise HTTPException(400, "This file is larger than 5 MB.")
    fields = {k: str(form.get(k) or "") for k in ("kind", "visibility", "replaces")}
    profile = _choice(form.get("profile"), config.PROFILES, PROFILE)
    strategy = _choice(form.get("strategy"), workflow.STRATEGIES, "adaptive")
    person = _person(request)

    def member() -> bool:
        with opened(person) as (runner, actor):
            return ui.internal(actor, actor.matters[0])

    # A client may add a file but does not watch the team's reaction to it.
    quiet = not await run_in_threadpool(member)
    return await run_in_threadpool(
        lambda: stream(
            person,
            lambda runner, actor, tell: add(
                runner, actor, name=file.filename or "document.txt", raw=raw, profile=profile, strategy=strategy, **fields
            ),
            quiet=quiet,
        )
    )


async def post_update(request: Request) -> StreamingResponse:
    body = await _body(request)
    profile = _choice(body.get("profile"), config.PROFILES, PROFILE)
    strategy = _choice(body.get("strategy"), workflow.STRATEGIES, "adaptive")

    def job(runner: Any, actor: Actor, tell: Callable[[dict], None]) -> dict:
        if not actor.can_approve:
            raise HTTPException(403, "The story moves on from the lead lawyer's desk.")
        if actor.matters[0] != runner.people[actor.actor_id]["matter"]:
            raise HTTPException(400, "Only the supplied case has a story.")
        out = ui.deliver_next(runner, strategy, ui.make_llm(profile))
        if out is None:
            raise HTTPException(400, "The whole story has been delivered.")
        return {"added": [f"{c['document_id']}:{c['version']}" for c in out["changes"]], "errors": out["errors"]}

    return await run_in_threadpool(stream, _person(request), job)


async def post_action(request: Request) -> JSONResponse:
    body = await _body(request)
    step, action_id, shown = body.get("step"), str(body.get("id") or ""), str(body.get("shown") or "")

    def run() -> dict:
        with opened(_person(request)) as (runner, actor):
            action = runner.store.action(action_id)
            if not runner.store.may_see_action(action, actor):
                raise HTTPException(404, "This action is not available to you.")
            try:
                if step == "approve":
                    ui.approve(runner.store, actor, action_id, shown)
                    return {"state": "approved"}
                if ui.digest(action) != shown:
                    raise ValueError("The action changed since it was shown. Review it again.")
            except (PermissionError, ValueError) as error:
                raise HTTPException(409, str(error)) from None
            said = ui.execute(runner, actor, action_id, bool(body.get("lose_reply")))
            state = "lost" if said.startswith("timeout") else said.partition(":")[0]
            receipts = sum(r["action_id"] == action_id for r in ui.ledger(runner.store, actor))
            return {
                "state": state if state in ("lost", "committed", "already_committed") else "refused",
                "said": said,
                "receipts": receipts,
            }

    return JSONResponse(await run_in_threadpool(run))


async def post_case(request: Request) -> JSONResponse:
    title = " ".join(str((await _body(request)).get("title") or "").split())[:80]

    def run() -> dict:
        with opened(_person(request)) as (runner, actor):
            if "team_internal" not in actor.visibility:
                raise HTTPException(403, "Only the legal team can open a case.")
            if len(title) < 3:
                raise HTTPException(400, "Give the case a name.")
            return ui.new_case(runner, actor.actor_id, title)

    return JSONResponse(await run_in_threadpool(run))


def post_reset(request: Request) -> JSONResponse:
    if not _working.acquire(blocking=False):
        raise HTTPException(409, "The assistant is still working. Start over when it has finished.")
    try:
        with opened(_person(request)) as (_, actor):
            if not actor.can_approve:  # it erases everyone's work on the case
                raise HTTPException(403, "Only the lead lawyer can start the case over.")
        with _opening:
            ui.open_workspace(reset=True).store.close()
    finally:
        _working.release()
    return JSONResponse({"state": "reset"})


class Guard:
    """Refuse requests another website could send, and allow only this app's own files to run."""

    def __init__(self, app: Any):
        self.app = app

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        if scope["method"] not in ("GET", "HEAD"):
            if (b"x-vaidh", b"1") not in scope["headers"]:
                return await JSONResponse({"error": "Use the app's own page."}, 403)(scope, receive, send)
            size = dict(scope["headers"]).get(b"content-length", b"")  # refused before a single byte is read
            if not size.isdigit() or int(size) > MAX_UPLOAD + 10_000:
                return await JSONResponse({"error": "This file is larger than 5 MB."}, 413)(scope, receive, send)

        async def guarded(message: dict) -> None:
            if message["type"] == "http.response.start":
                message["headers"] = [
                    *message.get("headers", []),
                    (
                        b"content-security-policy",
                        b"default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'; "
                        b"require-trusted-types-for 'script'; trusted-types 'none'",
                    ),
                    (b"x-content-type-options", b"nosniff"),
                    # Case data is never kept on disk by the browser. The app's own files are, and are checked.
                    (b"cache-control", b"no-store" if scope["path"].startswith("/api/") else b"no-cache"),
                ]
            await send(message)

        await self.app(scope, receive, guarded)


async def _error(_: Request, error: Exception) -> JSONResponse:
    return JSONResponse({"error": getattr(error, "detail", "Something went wrong.")}, getattr(error, "status_code", 500))


app = Starlette(
    routes=[
        Route("/", lambda _: FileResponse(WEB / "index.html")),
        Route("/api/case", get_case),
        Route("/api/source", get_source),
        Route("/api/trace", get_trace),
        Route("/api/lab", get_lab),
        Route("/api/attack", post_attack, methods=["POST"]),
        Route("/api/saved", get_saved),
        Route("/api/ask", post_ask, methods=["POST"]),
        Route("/api/research", post_research, methods=["POST"]),
        Route("/api/upload", post_upload, methods=["POST"]),
        Route("/api/update", post_update, methods=["POST"]),
        Route("/api/action", post_action, methods=["POST"]),
        Route("/api/reset", post_reset, methods=["POST"]),
        Route("/api/cases", post_case, methods=["POST"]),
        Mount("/", StaticFiles(directory=WEB)),
    ],
    middleware=[Middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"]), Middleware(Guard)],
    exception_handlers={HTTPException: _error, 500: _error},
)
