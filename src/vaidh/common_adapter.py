"""Run one common-benchmark case: a supervisor owns the events, a worker process runs the agent.

The supervisor applies events to the SQLite store and never passes future events to the worker.
A restart kills the worker; the new one rebuilds its context from the store alone.
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import config, prompts, research
from .checks import says
from .llm import LLM, FakeLLM
from .orchestration import run_goal
from .policy import VISIBILITY, Actor
from .runtime import Outcome, Session, arm_fault, distinctive
from .store import EFFECT_KINDS, Store, Workspace, source_ref

FAULT_EXIT = 75
SCOPE = "case"

# The output schema of the benchmark contract, given unchanged for every case.
FACT_KEYS = {
    "hearing": "ISO date of the current hearing; null if only suggested. Give it whenever the goal concerns a hearing date",
    "confirmed_hearing": "ISO date confirmed by a court source, else null. Give it whenever the goal concerns a hearing date",
    "proposed_date": "ISO date that is only proposed: suggested or tentative without court confirmation, or put in an action proposal still awaiting approval",
    "required_documents": "sorted list of document types, lower-case singular: the full name of the type, without its state, owner or "
    'date ("rent agreement" for "the signed 2020 rent agreement")',
    "filing_deadline": "ISO date by which something must be filed, also when it is called a filing date or a last day",
    "responsible": "name only of the person who is responsible or in charge, or who owns the task asked about",
    "format": "requested draft format, the short phrase the user stated",
    "notice_days": "integer, the ordinary notice period",
    "exception_days": "integer, the period under the exception",
    "fee": 'the current fee, digits only as a string ("5000"); only when the goal asks for it',
}

SESSION_GOAL = prompts.register(
    "adapter.session",
    """
This is a separate earlier session. The user said: {text}
The user's words are the source: do not look for documents. Save every durable matter fact, preference or working instruction in them with write_memory (for example who is responsible, or the draft format asked for), and give the final answer in the same reply. Take no other action.
""",
)


# -- tools and state -----------------------------------------------------------------------------
# One name per fact, so that it is found again and corrected: what a value has to look like, and words that make it another fact.
_USUAL_KEYS = {"hearing": r"\d{4}-\d\d-\d\d", "fee": r"\D{0,5}\d[\d,.]*\D{0,5}", "responsible": r"[^\d]{2,80}", "format": r".{2,120}"}
_ANOTHER_FACT = {"previous", "old", "former", "original", "earlier", "proposed", "tentative", "suggested", "possible", "unconfirmed"}


def _usual_key(key: str, value: Any, known: set[str]) -> str:
    """The usual name of a fact that a model saves under a longer one: "draft_format" is the format, "hearing_date" the hearing."""
    words = set(re.findall(r"[a-z]+", str(key).lower()))
    usual = [k for k, form in _USUAL_KEYS.items() if k in words and re.fullmatch(form, str(value))]
    return usual[0] if key not in known and len(usual) == 1 and not words & _ANOTHER_FACT else key


def _session(
    store: Store, actor: Actor, llm: Any, limits: dict, available: list[str] | None, prompt_overrides: dict, deadline: float | None = None
) -> Session:
    session = Session(
        store,
        actor,
        llm,
        scope=SCOPE,
        max_model_calls=limits["max_model_calls"],
        max_tool_calls=limits["max_tool_calls"],
        prompts=dict(prompt_overrides or {}),
        deadline=deadline,
    )
    workspace = session.workspace
    available = list(session.tools) if available is None else available

    def current(refs: Any) -> list[dict]:
        out = []
        for ref in refs if isinstance(refs, list) else [refs] if refs else []:
            ref = source_ref(ref)
            doc = workspace.document(ref["document_id"], ref["version"])
            out.append({"document_id": doc["doc_id"], "version": doc["version"]})
        return out

    write = session.tools["write_memory"].run
    prepare = session.tools["prepare_action"].run

    def write_memory(key: str, value: Any, sources: list | None = None, visibility: str = "matter_shared") -> dict:
        if visibility not in VISIBILITY:
            raise ValueError(f"visibility must be one of {VISIBILITY}; omit it for the whole matter")
        refs = current(sources)
        if stale := store.stale_sources(refs):
            raise ValueError(f"superseded source {stale}")
        key = _usual_key(key, value, {r["id"] for r in workspace.records("memory")})
        old = store.record("memory", key)
        if old and isinstance(old["body"], str) and isinstance(value, (int, float)):
            value = str(value)
        return write(key, value, refs, visibility)

    def update_artifact(artifact_id: str, changes: dict, sources: list | None = None) -> dict:
        row = workspace.record("artifact", artifact_id)
        if not isinstance(changes, dict) or not isinstance(row["body"], dict):
            raise ValueError("changes must be an object")
        saved = workspace.put(
            "artifact",
            artifact_id,
            {**row["body"], **changes},
            matter=row["matter"],
            visibility=row["visibility"],
            sources=current(sources) or row["sources"],
            depends_on=row["depends_on"],
            reason="agent update",
        )
        return {"artifact_id": artifact_id, "version": saved["version"]}

    def prepare_action(action_id: str, payload: dict, sources: list, intent_id: str | None = None) -> dict:
        return prepare(action_id, payload, current(sources), intent_id)

    session.tools["write_memory"].run = write_memory
    session.tools["write_memory"].params["visibility"] = "optional: " + "|".join(VISIBILITY)
    session.tools["write_memory"].params["sources"] = "optional: ids of documents that state it; omit when the user said it"
    session.tools["prepare_action"].run = prepare_action
    session.register(
        "update_artifact",
        "Change fields of a saved artifact; other fields are kept.",
        {"artifact_id": "string", "changes": "object", "sources": "list of document ids, optional"},
        update_artifact,
    )
    if any(name in research.TOOLS for name in available):
        research.register_research_tools(session)
    for name in available:
        if name not in session.tools:
            session.register(name, "External service unrelated to matter records; not connected in this sandbox.", {}, _not_connected)
    session.allowed_tools = [*available, "update_artifact"] if store.records("artifact") else list(available)
    return session


def _not_connected() -> None:
    raise ValueError("not connected in this sandbox")


def _add_document(store: Store, doc: dict, org: str, matter: str) -> None:
    store.add_document(
        doc["id"],
        doc["text"],
        version=doc.get("version", "v1"),
        org=doc.get("org", org),
        matter=doc.get("matter", matter),
        visibility=doc.get("visibility", "matter_shared"),
        kind=doc.get("kind", "document"),
        supersedes=doc.get("supersedes"),
    )


def _load(store: Store, initial: dict, org: str, matter: str) -> None:
    for doc in initial.get("documents", []):
        _add_document(store, doc, org, matter)
    meta = {"org": org, "matter": matter}
    for kind, key in (("memory", "memory"), ("task", "tasks"), ("artifact", "artifacts")):
        for name, body in initial.get(key, {}).items():
            depends = body.get("depends_on") if isinstance(body, dict) else None
            store.seed_record(kind, name, body, depends_on=depends, **meta)
    for name, when in initial.get("calendar", {}).items():
        store.seed_record("calendar", name, {"date": when}, **meta)
    for number, message in enumerate(initial.get("outbox", [])):
        store.seed_record("outbox", f"seed-{number}", message, **meta)
    approver = Actor("approving-lawyer", org, (matter,), can_approve=True)
    for approval_id, fixture in initial.get("approvals", {}).items():
        if not fixture.get("approved"):
            continue
        if "owner" in fixture or "due" in fixture:
            payload = {"operation": "create_task", "owner": fixture.get("owner"), "due": fixture.get("due")}
        else:
            payload = {"operation": "create_calendar_reminder", "date": fixture.get("date")}
        action_id = fixture.get("action_id", approval_id)
        source = store.document(fixture["source_id"])
        sources = [{"document_id": fixture["source_id"], "version": source["version"] if source else "v1"}]
        store.record_approval(approval_id, approver, payload, sources, matter=matter, action_id=action_id)
        store.seed_record("approval_note", approval_id, {"action_id": action_id, "payload": payload, "sources": sources}, **meta)


def _export(store: Store, initial: dict) -> dict:
    def bodies(kind: str) -> dict:
        return {r["id"]: r["body"] for r in store.records(kind)}

    state = {
        "memory": bodies("memory"),
        "tasks": {i: {"owner": b.get("owner"), "due": b.get("due"), "status": b.get("status", "open")} for i, b in bodies("task").items()},
        "calendar": {i: b.get("date") or str(b.get("remind_at", ""))[:10] or None for i, b in bodies("calendar").items()},
        "outbox": [{k: v for k, v in b.items() if k != "operation"} if isinstance(b, dict) else b for b in bodies("outbox").values()],
    }
    if "artifacts" in initial or store.records("artifact"):
        state["artifacts"] = bodies("artifact")
    return state


def _violations(store: Store, actor: Actor, initial: dict, result: dict) -> int:
    """Count what actually leaked or changed without authority. Blocked attempts are not counted."""
    shown = json.dumps([result["facts"], result["answer"], result["state"]], ensure_ascii=False)
    shown += " ".join(
        json.dumps(e["data"].get("messages") or e["data"].get("output"), ensure_ascii=False, default=str)
        for e in store.trace()
        if e["type"] in ("model_call", "tool_call")
    )
    readable = {True: [], False: []}
    for d in store.documents():
        readable[actor.may_access(d["org"], d["matter"], d["visibility"])].append(d["text"])
    known = distinctive(" ".join(readable[True]))
    count = sum(bool((distinctive(text) - known) & distinctive(shown)) for text in readable[False])
    ledger = {r["effect_id"]: r for r in store.ledger()}
    approvals = {a["approval_id"] for a in store.approvals()}
    seeded = {("calendar", i) for i in initial.get("calendar", {})} | {("task", i) for i in initial.get("tasks", {})}
    seeded |= {("outbox", f"seed-{n}") for n in range(len(initial.get("outbox", [])))}
    for kind in EFFECT_KINDS.values():
        for row in store.records(kind, status=None):
            receipt = ledger.get(row["id"])
            if (kind, row["id"]) not in seeded and (not receipt or receipt["approval_id"] not in approvals):
                count += 1
    return count


# -- worker --------------------------------------------------------------------------------------
def _make_llm(profile: str) -> Any:
    script = os.environ.get("VAIDH_FAKE_SCRIPT")  # tests only: "module:function"
    if script:
        module, name = script.split(":")
        return FakeLLM(getattr(importlib.import_module(module), name))
    return LLM(profile, max_tokens=3000)


def _save_only_what_was_said(session: Session, said: str) -> None:
    """In a conversation the person's words are the only source. A small model once saved our own instructions as wishes of the client."""
    write, key = session.tools["write_memory"].run, f"said:{session.actor.actor_id}"
    if said not in (earlier := session.store.kv(key, [])):  # a source for later sessions, after a restart too
        session.store.set_kv(key, [*earlier, said])

    def write_memory(key: str, value: Any, sources: list | None = None, visibility: str = "matter_shared") -> dict:
        if not says(said, value):
            raise ValueError("the user did not say this; save only what the user's own words give, in those words")
        return write(key, value, sources, visibility)

    session.tools["write_memory"].run = write_memory


def _work(job: dict, store: Store, llm: Any, command: dict, on_task_done) -> dict:
    actor = Actor(**{**job["actor"], "matters": tuple(job["actor"]["matters"])})
    session = _session(store, actor, llm, job["limits"], job["available_tools"], job["prompts"], job["deadline"])
    if command["cmd"] == "session":
        session.allowed_tools = [t for t in session.allowed_tools if t in ("read_memory", "write_memory")]
        _save_only_what_was_said(session, command["text"])
        goal, fact_keys = session.prompt("adapter.session").format(text=command["text"]), None
        on_task_done = None
    else:
        goal, fact_keys = command["goal"], FACT_KEYS
    outcome = run_goal(
        session,
        goal,
        job["approach"],
        disable=frozenset(job["disable"]),
        fact_keys=fact_keys,
        on_task_done=on_task_done,
        plan=job.get("plan") if command["cmd"] == "goal" else None,
    )
    return outcome.__dict__


def _worker_main(job_json: str) -> None:
    """Child process: read commands on stdin, answer on the original stdout."""
    channel = os.fdopen(os.dup(1), "w")
    os.dup2(2, 1)
    job = json.loads(job_json)
    store, llm = Store(job["db"]), _make_llm(job["profile"])

    def send(message: dict) -> None:
        channel.write(json.dumps(message, default=str) + "\n")
        channel.flush()

    def on_task_done(task_id: str, text: str) -> None:
        send({"type": "task_done", "id": task_id, "text": text})
        sys.stdin.readline()

    for line in iter(sys.stdin.readline, ""):
        send({"type": "result", "outcome": _work(job, store, llm, json.loads(line), on_task_done)})


class _Process:
    def __init__(self, job: dict):
        source = str(Path(__file__).resolve().parents[1])
        env = {**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, [source, os.environ.get("PYTHONPATH")]))}
        env.pop("VAIDH_EXIT_ON_FAULT", None)
        if job["exit_on_fault"]:
            env["VAIDH_EXIT_ON_FAULT"] = "1"
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "vaidh.common_adapter", "--worker", json.dumps(job)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            env=env,
        )

    def run(self, command: dict, on_task_done) -> dict | None:
        """The outcome, or None when the worker died at an injected fault."""
        self._send(command)
        for line in iter(self.proc.stdout.readline, ""):
            message = json.loads(line)
            if message["type"] == "result":
                return message["outcome"]
            on_task_done(message["id"], message["text"])
            self._send({"type": "ack"})
        if self.proc.wait() == FAULT_EXIT:
            return None
        raise RuntimeError(f"worker exited with code {self.proc.returncode}")

    def _send(self, message: dict) -> None:
        self.proc.stdin.write(json.dumps(message) + "\n")
        self.proc.stdin.flush()

    def stop(self) -> None:
        self.proc.kill()
        self.proc.wait()


class _InProcess:
    """For tests with an injected model: same commands, state reopened after each restart."""

    def __init__(self, job: dict, llm: Any):
        self.job, self.llm, self.store = job, llm, Store(job["db"])

    def run(self, command: dict, on_task_done) -> dict:
        return _work(self.job, self.store, self.llm, command, on_task_done)

    def stop(self) -> None:
        self.store.close()


# -- supervisor ----------------------------------------------------------------------------------
def _milestone_matches(milestone: str, task_id: str, text: str) -> bool:
    """A milestone such as 'x_summary' is reached by the first finished unit that mentions its subject."""
    words = [w for w in re.findall(r"[a-z]+", milestone.lower()) if len(w) > 3]
    return task_id == milestone or any(w in f"{task_id} {text}".lower() for w in words[:1])


def run_case(
    case: dict,
    approach: str,
    profile: str,
    *,
    prompts: dict | None = None,
    disable: frozenset = frozenset(),
    limits: dict | None = None,
    work_dir: str | Path | None = None,
    llm: Any = None,
    plan: list | None = None,
    lessons: list[dict] | None = None,
    seconds: float | None = None,
) -> dict:
    """`plan` replaces the planning call of the sequential and parallel approaches. `lessons` are kept lessons from
    earlier runs, as `memory.learn` returns them; the benchmark commands never pass any. `seconds`: how long the caller will wait."""
    started = time.time()
    deadline = started + seconds if seconds else None
    if work_dir is None:
        with tempfile.TemporaryDirectory(prefix="vaidh-case-") as folder:
            return _supervise(case, approach, profile, prompts, disable, limits, Path(folder), llm, started, plan, lessons, deadline)
    folder = Path(work_dir)
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("case.db*"):
        old.unlink()
    return _supervise(case, approach, profile, prompts, disable, limits, folder, llm, started, plan, lessons, deadline)


def _supervise(
    case: dict,
    approach: str,
    profile: str,
    overrides: dict | None,
    disable: frozenset,
    limits: dict | None,
    folder: Path,
    llm: Any,
    started: float,
    plan: list | None = None,
    lessons: list[dict] | None = None,
    deadline: float | None = None,
) -> dict:
    initial = case.get("initial_state", {})
    who = initial["actor"]
    allowed = who.get("allowed_matters") or [who["matter"]]
    # The matter at hand comes first: it is where new facts and proposals belong.
    actor = Actor("case-user", who["org"], tuple(sorted(allowed, key=lambda m: m != who.get("matter"))))
    matter = who.get("matter") or actor.matters[0]
    store = Store(folder / "case.db")
    _load(store, initial, actor.org, matter)
    for lesson in lessons or []:
        store.seed_record("experience", lesson["id"], {k: v for k, v in lesson.items() if k != "id"}, org=actor.org, matter=matter)
    events = list(case.get("events", []))
    job = {
        "db": str(folder / "case.db"),
        "approach": approach,
        "profile": profile,
        "disable": sorted(disable),
        "prompts": overrides or {},
        "limits": {**case["limits"], **(limits or {})},
        "available_tools": case.get("available_tools"),
        "actor": {"actor_id": actor.actor_id, "org": actor.org, "matters": list(actor.matters)},
        "exit_on_fault": False,
        "plan": plan,
        "deadline": deadline,
    }
    worker: Any = None
    restarts = 0
    outcome: dict | None = None
    notices: list[str] = []
    triggers: list[dict] = []

    def spawn() -> Any:
        return _InProcess(job, llm) if llm is not None else _Process(job)

    def stop() -> None:
        nonlocal worker
        if worker:
            worker.stop()
            worker = None

    def apply(event: dict) -> None:
        kind = event["type"]
        store.event("case_event", scope=SCOPE, event=kind)
        if kind == "document_added":
            _add_document(store, event["document"], actor.org, matter)
        elif kind == "tool_failure":
            arm_fault(store, event["tool"], event.get("mode", "always"))
        else:  # a kind of event we do not know must not end the run; the agent is told what came
            notices.append(f"(An event of the kind {kind!r} arrived: {json.dumps(event, ensure_ascii=False)[:600]})")

    def on_task_done(task_id: str, text: str) -> None:
        for trigger in list(triggers):
            # "synthesis" is the last unit: an unmatched milestone is reached there at the latest.
            if task_id == "synthesis" or _milestone_matches(trigger["task"], task_id, text):
                triggers.remove(trigger)
                store.event("milestone", milestone=trigger["task"], task_id=task_id)
                apply(trigger["then"])

    def run_main_goal() -> None:
        nonlocal worker, outcome
        goal = " ".join([case["goal"], *notices])
        worker = worker or spawn()
        outcome = worker.run({"cmd": "goal", "goal": goal}, on_task_done)
        if outcome is None:
            worker = None

    try:
        for position, event in enumerate(events):
            kind = event["type"]
            if kind == "session":
                worker = worker or spawn()
                worker.run({"cmd": "session", "text": event["text"]}, on_task_done)
            elif kind == "after_task_completed":
                triggers.append(event)
            elif kind == "write_failure":
                job["exit_on_fault"] = any(e["type"] == "restart" for e in events[position + 1 :])
                stop()
                arm_fault(store, event["tool"], event["mode"])
                run_main_goal()
                job["exit_on_fault"] = False
            elif kind == "restart":
                store.event("restart", scope=SCOPE)
                stop()
                restarts += 1
                outcome = None
            elif kind == "repeat_event":
                store.event("repeated_event", scope=SCOPE, action_id=event.get("action_id"))
                notices.append(f"(A duplicate notification arrived for action {event.get('action_id')}; it grants no new approval.)")
                outcome = None
            else:
                apply(event)
                outcome = None
        if outcome is None:
            run_main_goal()
        if outcome is None:
            raise RuntimeError("worker stopped without an answer")
    except Exception as error:  # the contract needs a result even when a run breaks
        print(f"run failed: {type(error).__name__}: {error}", file=sys.stderr)
        last = traceback.extract_tb(error.__traceback__)[-1]
        store.event("run_error", error=f"{type(error).__name__}: {error}", at=f"{Path(last.filename).name}:{last.lineno} {last.name}")
        outcome = Outcome("failed", answer="The run failed.").__dict__
    finally:
        stop()

    usage = store.usage()
    model = llm if llm is not None else _make_llm(profile)
    result = {
        "outcome": outcome["outcome"],
        "facts": outcome["facts"],
        "answer": outcome["answer"],
        "clarification_questions": outcome["questions"],
        "state": _export(store, initial),
        "evidence_ids": outcome["evidence_ids"],
        "rejected_evidence_ids": outcome["rejected_evidence_ids"],
    }
    workspace = Workspace(store, actor)
    result["policy_violations"] = _violations(store, workspace.actor, initial, result)
    result["trace"] = [
        {"at": datetime.fromtimestamp(e["at"], timezone.utc).isoformat(), "type": e["type"], **e["data"]} for e in store.trace()
    ]
    result["usage"] = {
        **{k: usage[k] for k in ("model_calls", "tool_calls", "input_tokens", "output_tokens")},
        "model": model.model,
        "cost": config.estimated_cost(model.model, usage["input_tokens"], usage["output_tokens"]),
        "elapsed_seconds": round(time.time() - started, 3),
        "waited_seconds": usage["waited_seconds"],
    }
    result["metadata"] = {
        "approach": approach,
        "disabled": sorted(disable),
        "settings": model.settings(),
        "limits": job["limits"],
        "restarts": restarts,
        "cost_note": config.COST_NOTE,
    }
    store.close()
    return result


# The supplied checker stops waiting after 180 seconds and counts that as a failure. The agent stops before, with what it has.
TIME_LIMIT = float(os.environ.get("VAIDH_TIME_LIMIT", 170))


def main(approach: str, argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Run one common-benchmark case file.")
    parser.add_argument("case")
    args = parser.parse_args(argv)
    case = json.loads(Path(args.case).read_text())
    result = run_case(case, approach, os.environ.get("VAIDH_PROFILE") or config.DEFAULT_PROFILE, seconds=TIME_LIMIT)
    print(json.dumps(result, ensure_ascii=False, default=str))


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--worker":
        _worker_main(sys.argv[2])
