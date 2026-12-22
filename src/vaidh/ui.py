"""Non-visual helpers for app.py. No Streamlit imports, and no second copy of any agent or policy logic."""
from __future__ import annotations

import csv
import json
import os
import time
from typing import Any

from . import config, data, research, workflow
from .llm import LLM
from .policy import Actor, payload_hash
from .runtime import Session, arm_fault
from .store import Store, Workspace
from .story import StoryRunner

RECORD_KINDS = {"memory": "Saved facts", "proposal": "Proposals", "task": "Tasks", "calendar": "Reminders",
                "artifact": "Saved artifacts", "outbox": "Sent messages"}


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
def suggestions(runner: StoryRunner, actor_id: str) -> list[dict]:
    return [r for r in runner.requests.values() if r["actor_id"] == actor_id and not r.get("approval_record")]


def history(store: Store, actor_id: str) -> list[dict]:
    return store.kv(f"ui:history:{actor_id}", [])


def ask(runner: StoryRunner, actor_id: str, request: str | dict, llm: Any) -> dict:
    """Run one request. A string is free text; a dict is a sample request from the fixture."""
    store = runner.store
    request = dict(request) if isinstance(request, dict) else {"text": request, "actor_id": actor_id}
    request.pop("delivery_id", None)
    scope = _new_scope(store, actor_id, request.get("request_id") or "free")
    request.setdefault("request_id", scope.replace(":", "-"))
    session = _session(runner, actor_of(runner, actor_id), llm, scope)
    start, began = _last_seq(store), time.time()
    try:
        outcome = workflow.handle_request(session, request)
    finally:
        _remember_scope(store, actor_id, scope, start)
    entry = {"question": request["text"], "answer": outcome.answer, "outcome": outcome.outcome,
             "sources": outcome.evidence_ids, "usage": session.usage(), "seconds": round(time.time() - began, 1),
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
    scope = _new_scope(store, lead, f"update-{event['event_id']}")
    start = _last_seq(store)
    try:
        decisions = workflow.observe_changes(_session(runner, actor_of(runner, lead), llm, scope), changes, strategy)
    finally:
        _remember_scope(store, lead, scope, start)
    return {"changes": changes, "decisions": decisions, "observer": lead, "errors": model_errors(store, scope)}


# -- matter ------------------------------------------------------------------------------------------
def records(store: Store, actor: Actor, kind: str) -> list[dict]:
    return [r for r in Workspace(store, actor).records(kind, status=None) if r["status"] != "deleted"]


# -- approvals ---------------------------------------------------------------------------------------
def _may_see(store: Store, actor: Actor, action: dict) -> bool:
    if not actor.may_access(action["org"], action["matter"], "team_internal"):
        return False
    for ref in action["sources"]:
        doc = store.document(ref["document_id"], ref["version"])
        if doc and not actor.may_access(doc["org"], doc["matter"], doc["visibility"]):
            return False
    return True


def actions(store: Store, actor: Actor, status: str) -> list[dict]:
    return [a for a in store.actions(status) if _may_see(store, actor, a)]


def ledger(store: Store, actor: Actor) -> list[dict]:
    visible = {a["action_id"] for a in store.actions() if _may_see(store, actor, a)}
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


def last_research(store: Store, actor_id: str) -> dict | None:
    return store.kv(f"ui:research:{actor_id}")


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


# -- results -----------------------------------------------------------------------------------------
def results() -> tuple[str | None, list[dict]]:
    summary, table = config.RESULTS_DIR / "SUMMARY.md", config.RESULTS_DIR / "results.csv"
    rows = []
    if table.exists():
        with table.open(newline="") as handle:
            rows = list(csv.DictReader(handle))
    return summary.read_text() if summary.exists() else None, rows
