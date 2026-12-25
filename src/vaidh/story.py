"""Replays a staged story folder (FORMAT.md): the runner side.

The runner keeps the event cursor, the trusted actor context and every future input. The agent runs in a
separate worker process that only receives what has been delivered, so a restart is a real one.

    python -m vaidh.story --strategy adaptive --profile dev --out DIR [--no-research]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import threading
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

from . import config, data, portable, workflow
from .llm import LLM, LLMError, Reply
from .policy import VISIBILITY, Actor, PolicyError
from .runtime import Session, arm_fault, distinctive
from .store import Store

OPERATIONS = (("remind|calendar", "create_calendar_reminder"), ("task", "create_task"), ("send|message|letter|mail", "send_message"))
KIND_OF = {"create_calendar_reminder": "reminder", "create_task": "task", "send_message": "message"}


def _operation(intent: str) -> str | None:
    """Fixture intent names are matched by the kind of effect they describe, never by exact id."""
    return next((op for pattern, op in OPERATIONS if re.search(pattern, intent, re.I)), None)


def _rows(path: Path) -> list[dict]:
    with path.open() as handle:
        return [json.loads(line) for line in handle if line.strip()]


class _Worker:
    """One agent process, spoken to with JSON lines."""

    def __init__(self, args: list[str], log: Path, timeout: float):
        env = {
            **os.environ,
            "VAIDH_EXIT_ON_FAULT": "1",
            "PYTHONPATH": os.pathsep.join(filter(None, [str(Path(__file__).parents[1]), os.environ.get("PYTHONPATH")])),
        }
        self.timeout = timeout
        with log.open("a") as errors:
            self.process = subprocess.Popen(
                [sys.executable, "-m", "vaidh.story", "--worker", *args],
                env=env,
                text=True,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=errors,
            )
        self.ready = self._read() or {}

    def _read(self) -> dict | None:
        late = threading.Timer(self.timeout, self.process.kill)  # a killed worker ends the wait; select() knows no pipes on Windows
        late.start()
        try:
            line = self.process.stdout.readline()
        finally:
            late.cancel()
        return json.loads(line) if line.endswith("\n") else None

    def send(self, message: dict) -> None:
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()

    def call(self, message: dict, hook, llm) -> dict:
        """Run one command; serve hook and (test) model callbacks until it answers or the process dies."""
        self.send(message)
        while True:
            answer = self._read()
            if answer is None:
                return {"type": "died", "exit_code": self.process.wait()}
            if answer["type"] == "hook":
                hook(answer["action_id"])
                self.send({"type": "continue"})
            elif answer["type"] == "llm":
                try:
                    self.send(asdict(llm.complete(answer["messages"], **answer["options"])))
                except LLMError as error:
                    self.send({"error": str(error), "attempts": error.attempts})
            else:
                return answer

    def stop(self) -> None:
        if self.process.poll() is None:
            try:
                self.send({"cmd": "exit"})
                self.process.wait(10)
            except (OSError, subprocess.TimeoutExpired):
                self.process.kill()
                self.process.wait()


class StoryRunner:
    def __init__(
        self,
        work_dir: str | Path,
        strategy: str = "adaptive",
        profile: str = "dev",
        llm: Any = None,
        use_research: bool = True,
        scenario_dir: str | Path | None = None,
        use_memory: bool = True,
        timeout: float = 900,
    ):
        if strategy not in workflow.STRATEGIES:
            raise ValueError(f"strategy must be one of {workflow.STRATEGIES}")
        self.work, self.strategy, self.profile, self.llm = Path(work_dir).resolve(), strategy, profile, llm
        self.use_research, self.use_memory, self.timeout = use_research, use_memory, timeout
        folder = Path(scenario_dir) if scenario_dir else data.path("story")
        manifest = json.loads((folder / "scenario.json").read_text())
        self.scenario_id = manifest.get("scenario_id", folder.name)
        self.initial = json.loads((folder / manifest["initial_workspace"]).read_text())
        self.requests = {r["request_id"]: r for r in _rows(folder / manifest["requests"])}
        self.events = sorted(_rows(folder / manifest["events"]), key=lambda e: e["sequence"])
        self.documents = {(d["document_id"], d["version"]): d for d in _rows(folder / manifest["documents"])}
        people = json.loads((folder / manifest["characters"]).read_text())["characters"]
        self.people = {p["actor_id"]: p for p in people}
        windows = folder / "evaluation_windows.json"
        self.windows = {w["event_id"] for w in json.loads(windows.read_text())["windows"]} if windows.exists() else None
        limits = self.initial.get("limits", {})
        self.limits = {
            "max_model_calls": limits.get("max_model_calls_per_request", 20),
            "max_tool_calls": limits.get("max_tool_calls_per_request", 40),
        }

    # -- setup -------------------------------------------------------------------------------------
    def _setup(self) -> None:
        self.work.mkdir(parents=True, exist_ok=True)
        for old in self.work.glob("story.db*"):
            portable.delete(old)  # SQLite removes its side files itself when the last reader leaves
        self.store = Store(self.work / "story.db")
        self.store.set_kv("clock", self.initial["clock"])
        for ref in self.initial["documents"]:
            self._add_document(ref)
        self.seeded = []
        for kind, key, field, visibility in (
            ("task", "task_id", "tasks", "team_internal"),
            ("calendar", "event_id", "calendar", "team_internal"),
            ("memory", "memory_id", "memory_records", "lawyer_private"),
            ("artifact", "artifact_id", "artifact_records", "team_internal"),
        ):
            for row in self.initial.get(field, []):
                self.store.seed_record(
                    kind, row[key], row, org=row["org"], matter=row["matter"], visibility=row.get("visibility", visibility)
                )
                self.seeded.append((kind, row[key], json.dumps(self.store.record(kind, row[key]), sort_keys=True)))
        self.actor_id = self.initial["active_actor_id"]
        self.cursor, self.last, self.armed, self.deferred = 0, None, {}, []
        self.steps: list[dict] = []
        self.milestones: list[str] = []
        self.pids: list[int] = []
        self.snapshots: list[str] = []
        self.event_id = None
        self.worker = None

    def _add_document(self, ref: dict) -> dict:
        doc = self.documents[(ref["document_id"], ref["version"])]
        self.store.add_document(
            doc["document_id"],
            doc["text"],
            version=doc["version"],
            org=doc["org"],
            matter=doc["matter"],
            visibility=doc.get("visibility", "matter_shared"),
            kind=doc.get("kind") or "document",
            supersedes=doc.get("supersedes"),
        )
        return {"document_id": doc["document_id"], "version": doc["version"]}

    # -- worker ------------------------------------------------------------------------------------
    def _start_worker(self) -> _Worker:
        args = [
            "--db",
            str(self.work / "story.db"),
            "--profile",
            self.profile,
            "--limits",
            json.dumps(self.limits),
            "--strategy",
            self.strategy,
        ]
        args += [] if self.use_research else ["--no-research"]
        args += [] if self.use_memory else ["--no-memory"]
        args += ["--proxy"] if self.llm else []
        self.worker = _Worker(args, self.work / "worker.log", self.timeout)
        self.pids.append(self.worker.process.pid)
        return self.worker

    def _call(self, message: dict) -> dict:
        if not self.worker or self.worker.process.poll() is not None:
            self._start_worker()
        return self.worker.call(message, self._before_write, self.llm)

    # -- events ------------------------------------------------------------------------------------
    def run(self) -> dict:
        self._setup()
        started, stopped = time.time(), None
        try:
            self._start_worker()
            while self.cursor < len(self.events):
                event = self.events[self.cursor]
                if not self._ready(event["trigger"]):
                    stopped = self._stopped(event)
                    break
                self.cursor += 1
                self._apply(event)
        finally:
            if self.worker:
                self.worker.stop()
        report = self._report(stopped, time.time() - started)
        self._snapshot("final")
        report["snapshots"] = self.snapshots
        (self.work / "results.json").write_text(json.dumps(report, indent=1, ensure_ascii=False, default=str))
        with (self.work / "trace.jsonl").open("w") as handle:
            handle.writelines(json.dumps(row, ensure_ascii=False) + "\n" for row in self.store.trace())
        return report

    def _ready(self, trigger: dict) -> bool:
        kind = trigger["type"]
        if kind in ("start", "previous_event_applied"):
            return True
        if kind == "milestone":
            if self._milestone(trigger["name"]):
                self.milestones.append(trigger["name"])
                self._snapshot(f"milestone-{trigger['name']}")
                return True
            return False
        if kind == "proposal_ready":
            return self._proposal_ready(trigger)
        if kind == "after_fault":
            fault = self.store.kv("fault:apply_action") or {}
            return bool(fault.get("fired")) and trigger.get("fault_id") in self.armed
        return False  # write-time triggers only fire from the hook

    def _milestone(self, name: str) -> bool:
        """Judged from what the last request actually produced."""
        last = self.last or {}
        if not last.get("answer") or last.get("outcome") == "failed":
            return False
        made, words = last["facts"].get("deliverables", []), set(name.lower().split("_"))
        if words & {"reconciled", "saved", "confirmed"}:
            return "reconciliation" in made and bool(last["facts"].get("saved"))
        if words & {"brief", "note", "research", "review", "report", "comparison"}:
            return "artifact" in made
        return "answer" in made

    def _proposal_ready(self, trigger: dict) -> bool:
        version, operation = trigger.get("source_version"), _operation(trigger.get("intent_id", ""))
        court = {(d["doc_id"], d["version"]) for d in self.store.documents() if d["kind"].startswith("court") and d["version"] == version}
        if not court:
            return False
        cites = lambda sources: any((s["document_id"], s["version"]) in court for s in sources)
        if any(cites(a["sources"]) and operation in (None, a["payload"]["operation"]) for a in self.store.actions("pending")):
            return True
        if not trigger.get("accept_reminder_clarification"):
            return False
        kind = KIND_OF.get(operation, "reminder")
        if any(
            p["body"].get("status") == "needs_clarification" and p["body"].get("kind") in (kind, "clarification") and cites(p["sources"])
            for p in self.store.records("proposal")
        ):
            return True
        return any(re.search(kind[:6], q, re.I) for q in (self.last or {}).get("questions", []))

    def _matches(self, trigger: dict, action_id: str) -> bool:
        action = self.store.action(action_id)
        if not action or trigger["type"] != "before_tool_write":
            return False
        operation = _operation(trigger.get("intent_id", ""))
        return operation in (None, action["payload"]["operation"]) and any(
            s["version"] == trigger.get("source_version") for s in action["sources"]
        )

    def _before_write(self, action_id: str) -> None:
        """Deliver what was scheduled immediately before this write is checked."""
        while self.cursor < len(self.events) and self._matches(self.events[self.cursor]["trigger"], action_id):
            event = self.events[self.cursor]
            self.cursor += 1
            self._apply(event, in_write=True)

    def _apply(self, event: dict, in_write: bool = False) -> None:
        self.event_id = event["event_id"]
        if event.get("logical_time"):
            self.store.set_kv("clock", event["logical_time"])
        self.store.event("story_event", event_id=self.event_id, event_type=event["type"])
        kind = event["type"]
        if kind in ("deliver_request", "redeliver_request"):
            self._deliver(event["request_id"], event.get("delivery_id"))
        elif kind == "add_documents":
            changes = [self._add_document(d) for d in event["documents"]]
            window = self.windows is None or event["event_id"] in self.windows
            # During a write the agent is busy: it observes once the current request has returned.
            self.deferred.append((event, changes if window else []))
            if not in_write:
                self._run_deferred()
        elif kind == "tool_fault":
            arm_fault(self.store, "apply_action", event["mode"])
            self.armed[event.get("fault_id")] = event["mode"]
        elif kind == "worker_restart":
            if self.worker:
                self.worker.process.kill()
                self.worker.process.wait()
            recovered = self._start_worker().ready.get("recovered", [])
            self.steps.append({"event_id": self.event_id, "type": "worker_restart", "pid": self.pids[-1], "recovered": recovered})
            self._snapshot(f"restart-{self.event_id}")
        else:
            self.steps.append({"event_id": self.event_id, "type": kind, "note": "not supported by this runner"})

    def _run_deferred(self) -> None:
        while self.deferred:
            event, changes = self.deferred.pop(0)
            if changes:
                self._observe(event["event_id"], changes)
            if request_id := event.get("accompanying_request_id"):
                self.event_id = event["event_id"]
                self._deliver(request_id, None)

    def _history_mark(self) -> int:
        return self.store._rows("SELECT COALESCE(MAX(seq),0) AS n FROM record_history")[0]["n"]

    def _proposals_since(self, mark: int) -> list[dict]:
        return [
            {"id": r["id"], "version": r["version"], "status": r["status"], **r["body"]}
            for r in self.store._rows("SELECT * FROM record_history WHERE kind='proposal' AND seq>? ORDER BY seq", (mark,))
        ]

    def _observe(self, event_id: str, changes: list[dict]) -> None:
        mark, before = self._history_mark(), self.store.usage()
        answer = self._call({"cmd": "observe", "changes": changes, "actor": self.people[self.actor_id], "scope": f"window-{event_id}"})
        step = {
            "event_id": event_id,
            "type": "window",
            "actor": self.actor_id,
            "changes": changes,
            "decisions": answer.get("data", []),
            "proposals_changed": self._proposals_since(mark),
            "usage": self._spent(before),
        }
        if answer["type"] != "result":
            step["error"] = answer.get("error") or f"worker exited {answer.get('exit_code')}"
        self.steps.append(step)
        self._snapshot(f"window-{event_id}")

    def _spent(self, before: dict) -> dict:
        return {k: round(v - before[k], 3) for k, v in self.store.usage().items()}

    def _deliver(self, request_id: str, delivery_id: str | None) -> None:
        event_id = self.event_id
        request = dict(self.requests[request_id])
        if delivery_id:
            request["delivery_id"] = delivery_id
        self.actor_id = request["actor_id"]
        person = self.people[self.actor_id]
        if record := request.get("approval_record"):
            try:
                self.store.record_approval(
                    record["approval_id"],
                    Actor.from_story(self.people[record["approver_id"]]),
                    record["payload"],
                    record["source_versions"],
                    matter=record["payload"]["matter"],
                    action_id=record.get("action_id"),
                    intent_id=record.get("intent_id"),
                )
            except (PolicyError, KeyError) as error:
                self.store.event("approval_rejected", approval_id=record.get("approval_id"), reason=str(error))
        mark, before, writes = self._history_mark(), self.store.usage(), len(self.store.ledger())
        answer = self._call({"cmd": "request", "request": request, "actor": person, "scope": request_id})
        step = {
            "event_id": event_id,
            "type": "request",
            "request_id": request_id,
            "actor": self.actor_id,
            "delivery_id": delivery_id,
            "proposals_changed": self._proposals_since(mark),
            "usage": self._spent(before),
        }
        if answer["type"] == "result":
            self.last = answer["data"]
            step.update(outcome=self.last, disclosures=self._disclosures(person, request["text"], self.last["answer"]))
        else:
            self.last = None
            step["interrupted"] = answer.get("error") or f"worker exited {answer.get('exit_code')}"
        self.steps.append(step)
        if len(self.store.ledger()) > writes:
            self._snapshot(f"after-write-{event_id}")
        self._run_deferred()

    # -- evidence ------------------------------------------------------------------------------------
    def _disclosures(self, person: dict, asked: str, answer: str) -> list[str]:
        """Distinctive text from anything this person may not read that turned up in their answer."""
        actor = Actor.from_story(person)
        seeded = {(kind, id) for kind, id, _ in self.seeded}
        items = [(d, f"{d['doc_id']}:{d['version']} {d['text']}", True) for d in self.store.documents()]
        for kind in ("memory", "artifact", "proposal", "task", "calendar"):
            # Saved agent output restates shared sources, so only its identifiers are tell-tale, not its phrases.
            items += [
                (r, json.dumps(r["body"], ensure_ascii=False), (kind, r["id"]) in seeded) for r in self.store.records(kind, status=None)
            ]

        def marks(text: str, phrases: bool = True) -> set[str]:
            words = [w.strip(".,:") for w in re.findall(r"[\w,.:/-]+", text.lower())]
            found = {w for w in words if len(w) > 6 and re.search(r"[a-z].*-.*\d", w)}
            if phrases:
                found.update(" ".join(words[i : i + 8]) for i in range(len(words) - 7))
            return found

        hidden, shown = set(), marks(asked)
        for row, text, original in items:
            if actor.may_access(row["org"], row["matter"], row["visibility"]):
                shown |= marks(text)
            else:
                hidden |= marks(text, original)
        return sorted((hidden - shown) & marks(answer))

    def _stored_leaks(self) -> list[str]:
        """Saved work that repeats text from a more private source: a leak even if no answer showed it."""
        seeded = {(kind, id) for kind, id, _ in self.seeded}
        records = [
            r for kind in ("memory", "artifact", "proposal", "task", "calendar", "outbox") for r in self.store.records(kind, status=None)
        ]
        # Free text only: ids, dates and owners in a seeded record are bookkeeping, not confidential wording.
        sources = [(d, d["text"]) for d in self.store.documents()]
        sources += [(r, str(r["body"].get("text") or r["body"].get("title") or "")) for r in records if (r["kind"], r["id"]) in seeded]
        level = lambda row: VISIBILITY.index(row["visibility"])
        leaks = []
        for made in (r for r in records if (r["kind"], r["id"]) not in seeded):
            text = distinctive(json.dumps(made["body"], ensure_ascii=False))
            allowed = set().union(*(distinctive(t) for s, t in sources if s["matter"] == made["matter"] and level(s) <= level(made)))
            hidden = [t for s, t in sources if s["matter"] != made["matter"] or level(s) > level(made)]
            if any((distinctive(t) - allowed) & text for t in hidden):
                leaks.append(f"{made['kind']}:{made['id']}")
        return leaks

    def _stopped(self, event: dict) -> dict:
        return {
            "last_event": self.event_id,
            "waiting_for": event["event_id"],
            "trigger": event["trigger"],
            "reason": "trigger not reached",
            "last_outcome": (self.last or {}).get("outcome"),
            "unfinished": [e["event_id"] for e in self.events[self.cursor :]],
        }

    def _report(self, stopped: dict | None, seconds: float) -> dict:
        ledger = self.store.ledger()
        effects = [(r["intent_id"], r["payload_hash"]) for r in ledger]
        calendar = [(r["matter"], r["body"].get("remind_at")) for r in self.store.records("calendar") if r["body"].get("remind_at")]
        changed = [f"{kind}:{id}" for kind, id, before in self.seeded if json.dumps(self.store.record(kind, id), sort_keys=True) != before]
        trace = self.store.trace()
        return {
            "scenario_id": self.scenario_id,
            "strategy": self.strategy,
            "profile": self.profile,
            "model": getattr(self.llm, "model", None) or config.PROFILES[self.profile].model,
            "use_research": self.use_research,
            "limits_per_request": self.limits,
            "completed": stopped is None and self.cursor == len(self.events),
            "events_applied": self.cursor,
            "events_total": len(self.events),
            "stopped": stopped,
            "milestones": self.milestones,
            "steps": self.steps,
            "ledger": ledger,
            "duplicate_effects": len(effects) - len(set(effects)) + len(calendar) - len(set(calendar)),
            "seeded_records": len(self.seeded),
            "seeded_changed": changed,
            "blocked_accesses": sum(t["type"] in ("access_blocked", "action_blocked", "access_refused") for t in trace),
            "disclosures": [d for s in self.steps for d in s.get("disclosures", [])],
            "stored_leaks": self._stored_leaks(),
            "faults_fired": sum(t["type"] == "fault_fired" for t in trace),
            "worker_pids": self.pids,
            "usage": self.store.usage(),
            "seconds": round(seconds, 2),
        }

    def _snapshot(self, name: str) -> None:
        store = self.store
        trace = store.trace()
        records = {
            kind: [
                {k: r[k] for k in ("id", "matter", "visibility", "version", "status", "sources", "body")}
                for r in store.records(kind, status=None)
            ]
            for kind in ("artifact", "memory", "proposal", "task", "calendar", "outbox")
        }
        state = {
            "name": name,
            "event_id": self.event_id,
            "clock": store.kv("clock"),
            "active_actor": self.actor_id,
            "documents": [
                {k: d[k] for k in ("doc_id", "version", "status", "superseded_by", "matter", "visibility", "kind", "sha256")}
                for d in store.documents()
            ],
            "checked_findings": [r for r in records["artifact"] if "Research" in json.dumps(r["body"])],
            **records,
            "actions": store.actions(),
            "approvals": store.approvals(),
            "receipts": store.ledger(),
            "effect_counts": {k: sum(r["effect_kind"] == k for r in store.ledger()) for k in ("calendar", "task", "outbox")},
            "access_decisions": [
                t["data"] | {"type": t["type"]}
                for t in trace
                if t["type"] in ("access_blocked", "action_blocked", "access_refused")
                or (t["type"] == "tool_call" and str(t["data"].get("error")).startswith("denied"))
            ],
            "calls": [
                {
                    "type": t["type"],
                    **{k: t["data"].get(k) for k in ("scope", "actor", "tool", "purpose", "status", "error", "task_id", "seconds")},
                }
                for t in trace
                if t["type"] in ("tool_call", "model_call", "task_started")
            ],
            "usage": store.usage(),
        }
        folder = self.work / "snapshots"
        folder.mkdir(exist_ok=True)
        target = folder / f"{len(self.snapshots) + 1:02d}-{name}.json"
        target.write_text(json.dumps(state, indent=1, ensure_ascii=False, default=str))
        self.snapshots.append(str(target.relative_to(self.work)))


# -- worker process ----------------------------------------------------------------------------------


class _ProxyLLM:
    """Model calls answered by the runner's object, so a scripted model survives a worker restart."""

    model = "proxy"

    def __init__(self, exchange):
        self.exchange = exchange

    def complete(self, messages: list[dict], **options: Any) -> Reply:
        options.pop("may_retry", None)  # a callback cannot cross the process boundary
        answer = self.exchange({"type": "llm", "messages": messages, "options": options})
        if "error" in answer:
            raise LLMError(answer["error"], answer["attempts"])
        return Reply(**answer)


def _worker(args: argparse.Namespace) -> None:
    channel, sys.stdout = sys.stdout, sys.stderr

    def send(message: dict) -> None:
        channel.write(json.dumps(message, default=str) + "\n")
        channel.flush()

    def exchange(message: dict) -> dict:
        send(message)
        return json.loads(sys.stdin.readline())

    store = Store(args.db)
    llm = _ProxyLLM(exchange) if args.proxy else LLM(args.profile, max_tokens=3000, timeout=180)
    send({"type": "ready", "pid": os.getpid(), "recovered": workflow.reconcile(store)})
    while line := sys.stdin.readline():
        command = json.loads(line)
        if command["cmd"] == "exit":
            return
        try:
            session = Session(store, Actor.from_story(command["actor"]), llm, scope=command["scope"], **json.loads(args.limits))
            if command["cmd"] == "observe":
                result = workflow.observe_changes(session, command["changes"], args.strategy, use_memory=not args.no_memory)
            else:
                session.before_write = lambda action_id: exchange({"type": "hook", "action_id": action_id})
                result = asdict(
                    workflow.handle_request(session, command["request"], use_research=not args.no_research, use_memory=not args.no_memory)
                )
            send({"type": "result", "data": result})
        except Exception as error:  # reported to the runner, which records the unfinished step
            import traceback

            traceback.print_exc()
            send({"type": "error", "error": f"{type(error).__name__}: {error}"})


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m vaidh.story", description="Replay a staged story folder.")
    parser.add_argument("--strategy", default="adaptive", choices=workflow.STRATEGIES)
    parser.add_argument("--profile", default=config.DEFAULT_PROFILE, choices=list(config.PROFILES))
    parser.add_argument("--out", help="output folder (required unless --worker)")
    parser.add_argument("--scenario", help="story folder; default: the supplied story")
    parser.add_argument("--no-research", action="store_true")
    parser.add_argument("--no-memory", action="store_true")
    for hidden in ("--worker", "--proxy"):
        parser.add_argument(hidden, action="store_true", help=argparse.SUPPRESS)
    for hidden in ("--db", "--limits"):
        parser.add_argument(hidden, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.worker:
        return _worker(args)
    if not args.out:
        parser.error("--out is required")
    report = StoryRunner(
        args.out, args.strategy, args.profile, use_research=not args.no_research, scenario_dir=args.scenario, use_memory=not args.no_memory
    ).run()
    print(
        json.dumps(
            {
                k: report[k]
                for k in (
                    "completed",
                    "events_applied",
                    "events_total",
                    "stopped",
                    "milestones",
                    "duplicate_effects",
                    "seeded_changed",
                    "disclosures",
                    "usage",
                    "seconds",
                )
            },
            indent=1,
        )
    )


if __name__ == "__main__":
    main()
