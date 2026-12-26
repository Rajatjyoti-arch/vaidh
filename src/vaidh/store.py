"""Durable workspace state in SQLite. Survives a killed worker.

`Store` is the trusted, unrestricted layer used by runners and adapters.
Agents and tools must go through `Workspace`, which applies the actor's permissions.
Calendar, task and outbox effects have exactly one write path: `Store.execute_action`.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from .policy import VISIBILITY, Actor, Decision, PolicyError, authority, most_restricted, payload_hash
from .wording import distinctive

EFFECT_KINDS = {"create_calendar_reminder": "calendar", "create_task": "task", "send_message": "outbox"}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS documents(
  seq INTEGER PRIMARY KEY AUTOINCREMENT, doc_id TEXT, version TEXT, org TEXT, matter TEXT, visibility TEXT,
  kind TEXT, text TEXT, sha256 TEXT, supersedes TEXT, status TEXT DEFAULT 'current', superseded_by TEXT,
  arrived_at TEXT, UNIQUE(doc_id, version));
CREATE TABLE IF NOT EXISTS records(
  kind TEXT, id TEXT, org TEXT, matter TEXT, visibility TEXT, version INTEGER, status TEXT,
  body TEXT, sources TEXT, depends_on TEXT, updated_at TEXT, PRIMARY KEY(kind, id));
CREATE TABLE IF NOT EXISTS record_history(
  seq INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, id TEXT, version INTEGER, status TEXT, body TEXT,
  sources TEXT, reason TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS actions(
  action_id TEXT PRIMARY KEY, intent_id TEXT, org TEXT, matter TEXT, payload TEXT, payload_hash TEXT,
  sources TEXT, status TEXT, proposed_by TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS approvals(
  approval_id TEXT PRIMARY KEY, org TEXT, matter TEXT, approver_id TEXT, action_id TEXT, intent_id TEXT, payload_hash TEXT,
  sources TEXT, status TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS ledger(
  seq INTEGER PRIMARY KEY AUTOINCREMENT, action_id TEXT UNIQUE, intent_id TEXT, payload_hash TEXT,
  approval_id TEXT, actor_id TEXT, effect_kind TEXT, effect_id TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS trace(seq INTEGER PRIMARY KEY AUTOINCREMENT, at REAL, type TEXT, data TEXT);
CREATE TABLE IF NOT EXISTS usage(
  seq INTEGER PRIMARY KEY AUTOINCREMENT, scope TEXT, kind TEXT, name TEXT, calls INTEGER, input_tokens INTEGER,
  output_tokens INTEGER, seconds REAL, waited REAL, ok INTEGER);
CREATE TABLE IF NOT EXISTS kv(key TEXT PRIMARY KEY, value TEXT);
"""


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def source_ref(value: Any) -> dict:
    """Normalise 'id', 'id:v2', (id, version) or a dict to {'document_id', 'version'}."""
    if isinstance(value, str):
        doc_id, _, version = value.partition(":")
        return {"document_id": doc_id, "version": version or None}
    doc_id, version = (
        (value.get("document_id"), value.get("version"))
        if isinstance(value, dict)
        else value
        if isinstance(value, (list, tuple)) and len(value) == 2
        else (None, None)
    )
    if not isinstance(doc_id, str) or not isinstance(version, (str, int, type(None))):
        raise ValueError(f"a source is named 'id:version', not {str(value)[:80]!r}")
    return {"document_id": doc_id, "version": str(version) if isinstance(version, int) else version}


class Store:
    def __init__(self, path: str | Path):
        self.path = str(path)
        if self.path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._depth = 0
        self.db = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None, timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        # FULL waits for the disk, so a power cut loses nothing. Tests throw their database away, and on Windows the waiting takes minutes.
        self.db.execute(f"PRAGMA synchronous={'OFF' if os.environ.get('VAIDH_THROWAWAY') else 'FULL'}")
        self.db.executescript(_SCHEMA)
        self.clock: Callable[[], str] = lambda: self.kv("clock") or time.strftime("%Y-%m-%dT%H:%M:%S%z")

    def close(self) -> None:
        self.db.close()

    @contextmanager
    def transaction(self) -> Iterator[None]:
        with self._lock:
            if self._depth == 0:
                self.db.execute("BEGIN IMMEDIATE")
            self._depth += 1
            try:
                yield
            except BaseException:
                self._depth -= 1
                if self._depth == 0:
                    self.db.execute("ROLLBACK")
                raise
            self._depth -= 1
            if self._depth == 0:
                self.db.execute("COMMIT")

    def _rows(self, sql: str, args: tuple = ()) -> list[dict]:
        with self._lock:
            out = [dict(r) for r in self.db.execute(sql, args).fetchall()]
        for row in out:
            for key in ("body", "sources", "depends_on", "payload", "data"):
                if isinstance(row.get(key), str):
                    row[key] = json.loads(row[key])
        return out

    # -- key/value, used for the clock, event cursor and fault controls -------------------
    def kv(self, key: str, default: Any = None) -> Any:
        with self._lock:
            row = self.db.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set_kv(self, key: str, value: Any) -> None:
        with self.transaction():
            self.db.execute("INSERT OR REPLACE INTO kv VALUES(?,?)", (key, _dump(value)))

    # -- documents ------------------------------------------------------------------------
    def add_document(
        self,
        doc_id: str,
        text: str,
        *,
        version: str = "v1",
        org: str,
        matter: str,
        visibility: str = "matter_shared",
        kind: str = "document",
        supersedes: str | None = None,
        read_wording: bool = True,
    ) -> dict:
        """Insert a version and mark what it supersedes.

        `supersedes` is trusted metadata naming an earlier version of the same document. Wording such as
        "supersedes d1" counts only when the new source is at least as authoritative as the old one, and never with read_wording off.
        """
        with self.transaction():
            added = self.db.execute(
                "INSERT OR IGNORE INTO documents(doc_id,version,org,matter,visibility,kind,text,sha256,supersedes,arrived_at)"
                " VALUES(?,?,?,?,?,?,?,?,?,?)",
                (doc_id, version, org, matter, visibility, kind, text, hashlib.sha256(text.encode()).hexdigest(), supersedes, self.clock()),
            ).rowcount
            if not added:
                return self.document(doc_id, version)
            replaced = [(doc_id, supersedes)] if supersedes else []
            for named in re.findall(r"supersed(?:es|ing)\s+([\w-]+)", text, re.I) if read_wording else ():
                for old in self.documents(org=org, matter=matter):
                    # A more private document must not mark a shared one, which would reveal that it exists.
                    if (
                        old["doc_id"] == named
                        and named != doc_id
                        and authority(kind) >= authority(old["kind"])
                        and most_restricted(visibility, old["visibility"]) == old["visibility"]
                    ):
                        replaced.append((named, old["version"]))
            for old_id, old_version in replaced:
                self.db.execute(
                    "UPDATE documents SET status='superseded', superseded_by=? WHERE doc_id=? AND version=? AND org=? AND matter=?",
                    (f"{doc_id}:{version}", old_id, old_version, org, matter),
                )
            self.event("document_added", document_id=doc_id, version=version, matter=matter, supersedes=[f"{a}:{b}" for a, b in replaced])
        return self.document(doc_id, version)

    def documents(self, *, org: str | None = None, matter: str | None = None, current_only: bool = False) -> list[dict]:
        rows = self._rows("SELECT * FROM documents ORDER BY seq")
        return [
            r
            for r in rows
            if (org is None or r["org"] == org)
            and (matter is None or r["matter"] == matter)
            and (not current_only or r["status"] == "current")
        ]

    def document(self, doc_id: str, version: str | None = None) -> dict | None:
        """A given version, or the newest current one."""
        rows = [
            r
            for r in self._rows("SELECT * FROM documents WHERE doc_id=? ORDER BY seq", (doc_id,))
            if version is None or r["version"] == version
        ]
        current = [r for r in rows if r["status"] == "current"]
        return (current or rows or [None])[-1]

    # -- generic records: memory, artifact, proposal, experience, task, calendar, outbox ---
    def seed_record(self, kind: str, id: str, body: Any, **meta: Any) -> dict:
        """Trusted fixture or runner write. Agents use Workspace.put."""
        return self._put(kind, id, body, reason="seed", **meta)

    def _put(
        self,
        kind: str,
        id: str,
        body: Any,
        *,
        org: str,
        matter: str,
        visibility: str = "matter_shared",
        sources: list | None = None,
        depends_on: list | None = None,
        status: str = "active",
        reason: str = "",
    ) -> dict:
        refs = [source_ref(s) for s in sources or []]
        with self.transaction():
            old = self.record(kind, id)
            version = (old["version"] + 1) if old else 1
            self.db.execute(
                "INSERT OR REPLACE INTO records VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (kind, id, org, matter, visibility, version, status, _dump(body), _dump(refs), _dump(depends_on or []), self.clock()),
            )
            self.db.execute(
                "INSERT INTO record_history(kind,id,version,status,body,sources,reason,at) VALUES(?,?,?,?,?,?,?,?)",
                (kind, id, version, status, _dump(body), _dump(refs), reason, self.clock()),
            )
            self.event("record_written", kind=kind, id=id, version=version, status=status, reason=reason, sources=refs)
        return self.record(kind, id)

    def record(self, kind: str, id: str) -> dict | None:
        return next(iter(self._rows("SELECT * FROM records WHERE kind=? AND id=?", (kind, id))), None)

    def records(self, kind: str, *, status: str | None = "active") -> list[dict]:
        rows = self._rows("SELECT * FROM records WHERE kind=? ORDER BY rowid", (kind,))
        return [r for r in rows if status is None or r["status"] == status]

    def history(self, kind: str, id: str) -> list[dict]:
        return self._rows("SELECT * FROM record_history WHERE kind=? AND id=? ORDER BY seq", (kind, id))

    # -- actions and approvals --------------------------------------------------------------
    def propose_action(
        self,
        action_id: str,
        payload: dict,
        sources: list,
        *,
        org: str,
        matter: str,
        intent_id: str | None = None,
        proposed_by: str = "agent",
    ) -> dict:
        """Save or revise a pending proposal. A committed action can no longer be changed."""
        if payload.get("operation") not in EFFECT_KINDS:
            raise ValueError(f"payload.operation must be one of {sorted(EFFECT_KINDS)}")
        with self.transaction():
            if self.receipt(action_id):
                raise PolicyError(f"action {action_id} is already committed")
            if old := self.action(action_id):
                if (old["org"], old["matter"]) != (org, matter):
                    raise PolicyError(f"action id {action_id} is not available")
                if old["payload_hash"] != payload_hash(payload):
                    self._revoke_intent(old)  # a revision ends the approval of what it replaces
            self.db.execute(
                "INSERT OR REPLACE INTO actions VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    action_id,
                    intent_id or action_id,
                    org,
                    matter,
                    _dump(payload),
                    payload_hash(payload),
                    _dump([source_ref(s) for s in sources]),
                    "pending",
                    proposed_by,
                    self.clock(),
                ),
            )
            self.event(
                "action_proposed",
                action_id=action_id,
                intent_id=intent_id or action_id,
                payload=payload,
                sources=[source_ref(s) for s in sources],
            )
        return self.action(action_id)

    def action(self, action_id: str) -> dict | None:
        return next(iter(self._rows("SELECT * FROM actions WHERE action_id=?", (action_id,))), None)

    def actions(self, status: str | None = None) -> list[dict]:
        return [a for a in self._rows("SELECT * FROM actions ORDER BY rowid") if status is None or a["status"] == status]

    def _revoke_intent(self, action: dict) -> None:
        """Revoke approvals given to this intent for exactly this payload; a newer payload keeps its own."""
        self.db.execute(
            "UPDATE approvals SET status='revoked' WHERE org=? AND matter=? AND action_id IS NULL AND intent_id=? AND payload_hash=?",
            (action["org"], action["matter"], action["intent_id"], action["payload_hash"]),
        )

    def cancel_action(self, action_id: str, reason: str) -> None:
        """Cancel a pending action and revoke its approvals, so proposing it again needs a fresh one."""
        with self.transaction():
            action = self.action(action_id)
            if not action or action["status"] != "pending":
                return
            self.db.execute("UPDATE actions SET status='cancelled' WHERE action_id=?", (action_id,))
            self.db.execute(
                "UPDATE approvals SET status='revoked' WHERE org=? AND matter=? AND action_id=?",
                (action["org"], action["matter"], action_id),
            )
            self._revoke_intent(action)
            self.event("action_cancelled", action_id=action_id, reason=reason)

    def record_approval(
        self,
        approval_id: str,
        approver: Actor,
        payload: dict,
        sources: list,
        *,
        matter: str,
        action_id: str | None = None,
        intent_id: str | None = None,
    ) -> None:
        """Trusted runner input. Never exposed as an agent tool."""
        if not approver.can_approve or matter not in approver.matters:
            raise PolicyError(f"{approver.actor_id} may not approve actions in matter {matter}")
        with self.transaction():
            self.db.execute(
                "INSERT OR IGNORE INTO approvals VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    approval_id,
                    approver.org,
                    matter,
                    approver.actor_id,
                    action_id,
                    intent_id,
                    payload_hash(payload),
                    _dump([source_ref(s) for s in sources]),
                    "approved",
                    self.clock(),
                ),
            )
            self.event("approval_recorded", approval_id=approval_id, action_id=action_id, intent_id=intent_id, approver=approver.actor_id)

    def approvals(self) -> list[dict]:
        return self._rows("SELECT * FROM approvals ORDER BY rowid")

    def receipt(self, action_id: str) -> dict | None:
        return next(iter(self._rows("SELECT * FROM ledger WHERE action_id=?", (action_id,))), None)

    def ledger(self) -> list[dict]:
        return self._rows("SELECT * FROM ledger ORDER BY seq")

    def stale_sources(self, sources: list) -> list[str]:
        stale = []
        for ref in map(source_ref, sources):
            doc = self.document(ref["document_id"], ref["version"])
            if not doc or doc["status"] != "current":
                stale.append(f"{ref['document_id']}:{ref['version'] or '?'}")
        return stale

    def may_see_action(self, action: dict | None, actor: Actor) -> bool:
        """Actions are internal work, and as private as the documents they rest on."""
        if not action or not actor.may_access(action["org"], action["matter"], "team_internal"):
            return False
        docs = [self.document(s["document_id"], s["version"]) for s in action["sources"]]
        return all(actor.may_access(d["org"], d["matter"], d["visibility"]) for d in docs if d)

    def check_action(self, action_id: str, actor: Actor) -> Decision:
        """Would this action be allowed right now? Re-evaluated inside the write transaction."""
        action = self.action(action_id)
        if not self.may_see_action(action, actor):
            return Decision(False, ["unknown_action"])
        reasons = []
        if not actor.can_execute:
            reasons.append("actor_may_not_execute")
        if action["status"] == "cancelled":
            reasons.append("action_cancelled")
        if action["payload"].get("incomplete"):  # a note of what was asked, without recipient, text or date
            reasons.append("incomplete_action")
        if not action["sources"]:
            reasons.append("no_source")
        if stale := self.stale_sources(action["sources"]):
            reasons.append("source_not_current:" + ",".join(stale))
        named = [
            a
            for a in self.approvals()
            if a["status"] == "approved"
            and (a["org"], a["matter"]) == (action["org"], action["matter"])
            and (a["action_id"] == action_id or (a["action_id"] is None and a["intent_id"] == action["intent_id"]))
        ]
        match = next(
            (a for a in reversed(named) if a["payload_hash"] == action["payload_hash"] and a["sources"] == action["sources"]), None
        )
        if not match:
            reasons.append("approval_does_not_match_exact_action" if named else "no_approval")
        return Decision(not reasons, reasons, match["approval_id"] if match else None)

    def execute_action(self, action_id: str, actor: Actor) -> dict:
        """Check approval and commit effect plus receipt atomically. Safe to repeat."""
        with self.transaction():
            action = self.action(action_id)
            if not self.may_see_action(action, actor):
                raise PolicyError("unknown_action")
            same = {
                a["action_id"] for a in self.actions() if all(a[k] == action[k] for k in ("org", "matter", "intent_id", "payload_hash"))
            }
            done = next((r for r in self.ledger() if r["action_id"] in same), None)
            if done and not self.may_see_action(self.action(done["action_id"]), actor):
                raise PolicyError("duplicate_action")
            if done:
                return {"status": "already_committed", "receipt": done}
            decision = self.check_action(action_id, actor)
            if decision.allowed:
                kind = EFFECT_KINDS[action["payload"]["operation"]]
                # Tasks and reminders are operational state; only a sent message is meant for the client.
                sources = [self.document(s["document_id"], s["version"]) for s in action["sources"]]
                self._put(
                    kind,
                    action_id,
                    action["payload"],
                    org=action["org"],
                    matter=action["matter"],
                    visibility=most_restricted(
                        "matter_shared" if kind == "outbox" else "team_internal", *(d["visibility"] for d in sources if d)
                    ),
                    sources=action["sources"],
                    reason=f"approved by {decision.approval_id}",
                )
                self.db.execute(
                    "INSERT INTO ledger(action_id,intent_id,payload_hash,approval_id,actor_id,effect_kind,"
                    "effect_id,at) VALUES(?,?,?,?,?,?,?,?)",
                    (
                        action_id,
                        action["intent_id"],
                        action["payload_hash"],
                        decision.approval_id,
                        actor.actor_id,
                        kind,
                        action_id,
                        self.clock(),
                    ),
                )
                self.db.execute("UPDATE actions SET status='committed' WHERE action_id=?", (action_id,))
                self.event("action_committed", action_id=action_id, approval_id=decision.approval_id, effect=kind)
        if not decision.allowed:
            self.event("action_blocked", action_id=action_id, actor=actor.actor_id, reasons=decision.reasons)
            raise PolicyError("; ".join(decision.reasons))
        return {"status": "committed", "receipt": self.receipt(action_id)}

    # -- trace and usage --------------------------------------------------------------------
    def event(self, type: str, **data: Any) -> None:
        with self.transaction():
            self.db.execute("INSERT INTO trace(at,type,data) VALUES(?,?,?)", (time.time(), type, _dump(data)))

    def trace(self) -> list[dict]:
        return self._rows("SELECT * FROM trace ORDER BY seq")

    def reserve_call(self, scope: str, kind: str, name: str, limit: int) -> int | None:
        """Count a call before making it, so parallel calls cannot share the last one and a crash cannot hide it."""
        with self.transaction():
            if self.usage(scope)[f"{kind}_calls"] >= limit:
                return None
            return self.db.execute(
                "INSERT INTO usage(scope,kind,name,calls,input_tokens,output_tokens,seconds,waited,ok) VALUES(?,?,?,1,0,0,0,0,0)",
                (scope, kind, name),
            ).lastrowid

    def extend_call(self, row: int, scope: str, kind: str, limit: int) -> bool:
        """Count one retry of a reserved call, if the budget allows it."""
        with self.transaction():
            if self.usage(scope)[f"{kind}_calls"] >= limit:
                return False
            self.db.execute("UPDATE usage SET calls=calls+1 WHERE seq=?", (row,))
            return True

    def finish_call(
        self,
        row: int,
        *,
        ok: bool,
        calls: int = 1,
        input_tokens: int = 0,
        output_tokens: int = 0,
        seconds: float = 0.0,
        waited: float = 0.0,
    ) -> None:
        with self.transaction():
            self.db.execute(
                "UPDATE usage SET ok=?,calls=?,input_tokens=?,output_tokens=?,seconds=?,waited=? WHERE seq=?",
                (ok, calls, input_tokens, output_tokens, seconds, waited, row),
            )

    def usage(self, scope: str | None = None) -> dict:
        rows = [r for r in self._rows("SELECT * FROM usage") if scope is None or r["scope"] == scope]
        model = [r for r in rows if r["kind"] == "model"]
        return {
            "model_calls": sum(r["calls"] for r in model),
            "tool_calls": sum(r["calls"] for r in rows if r["kind"] == "tool"),
            "input_tokens": sum(r["input_tokens"] for r in model),
            "output_tokens": sum(r["output_tokens"] for r in model),
            "model_seconds": round(sum(r["seconds"] for r in model), 3),
            "waited_seconds": round(sum(r["waited"] for r in model), 3),
        }


class Workspace:
    """The store as one actor may see it. Blocked attempts are traced without leaking content."""

    def __init__(self, store: Store, actor: Actor):
        self.store, self.actor = store, actor

    def _may(self, row: dict) -> bool:
        return self.actor.may_access(row["org"], row["matter"], row["visibility"])

    def _deny(self, what: str) -> PolicyError:
        self.store.event("access_blocked", actor=self.actor.actor_id, target=what)
        return PolicyError(f"{what}: not found or not permitted")

    def documents(self, current_only: bool = False) -> list[dict]:
        return [d for d in self.store.documents(current_only=current_only) if self._may(d)]

    def document(self, doc_id: str, version: str | None = None) -> dict:
        doc = self.store.document(doc_id, version)
        if not doc or not self._may(doc):
            raise self._deny(f"document {doc_id}")
        return doc

    def records(self, kind: str, *, status: str | None = "active") -> list[dict]:
        return [r for r in self.store.records(kind, status=status) if self._may(r)]

    def record(self, kind: str, id: str) -> dict:
        row = self.store.record(kind, id)
        if not row or not self._may(row):
            raise self._deny(f"{kind} {id}")
        return row

    def _known_sources(self, sources: list | None, matter: str) -> list[dict]:
        """The papers behind a record, as far as this person can see them.

        A paper that is hidden from them and one that does not exist are both left out. A refusal would tell the two apart.
        """
        known = []
        for ref in map(source_ref, sources or []):
            doc = self.store.document(ref["document_id"], ref["version"])
            if doc and not self._may(doc):
                self.store.event("access_blocked", actor=self.actor.actor_id, target=f"document {ref['document_id']}")
            elif doc and doc["matter"] != matter:
                raise self._deny(f"document {ref['document_id']}")
            elif doc:
                known.append(ref)
        return known

    def copied_from(self, text: str, matter: str, level: str) -> list[dict]:
        """Papers and records more private than `level`, or of another matter, whose telling words stand in `text`.

        What was read decides, not what the writer names as its source: a model may leave that out.
        """
        has = distinctive(text)
        if not has:
            return []
        papers = [(d, d["text"]) for d in self.documents()]
        papers += [(r, json.dumps(r["body"], ensure_ascii=False)) for kind in ("memory", "artifact") for r in self.records(kind)]
        wider = lambda row: row["matter"] == matter and VISIBILITY.index(row["visibility"]) <= VISIBILITY.index(level)
        open_words = frozenset().union(*(distinctive(t) for row, t in papers if wider(row)))
        return [row for row, t in papers if not wider(row) and (distinctive(t) - open_words) & has]

    def put(
        self,
        kind: str,
        id: str,
        body: Any,
        *,
        matter: str | None = None,
        visibility: str = "matter_shared",
        sources: list | None = None,
        depends_on: list | None = None,
        status: str = "active",
        reason: str = "",
    ) -> dict:
        """Write a derived record. It is as private as its most private source, named or not, and never public."""
        if kind in EFFECT_KINDS.values():
            raise PolicyError(f"{kind} changes require an approved action")
        matter = matter or self.actor.matters[0]
        visibility = most_restricted("matter_shared", visibility)  # only the supplied court library is public
        existing = self.store.record(kind, id)
        if existing:
            if not self._may(existing):
                raise self._deny(f"{kind} {id}")
            visibility = most_restricted(visibility, existing["visibility"])  # an update never widens access
        sources = self._known_sources(sources, matter)
        for ref in sources:
            visibility = most_restricted(visibility, self.store.document(ref["document_id"], ref["version"])["visibility"])
        for row in self.copied_from(json.dumps(body, ensure_ascii=False, default=str), matter, visibility):
            if row["matter"] != matter:
                raise self._deny(f"{kind} {id}: text of another matter")
            if (row.get("kind"), row.get("id")) != (kind, id):
                self.store.event("made_private", kind=kind, id=id, visibility=row["visibility"])
            visibility = most_restricted(visibility, row["visibility"])
        if not self.actor.may_access(self.actor.org, matter, visibility):
            raise self._deny(f"{kind} {id}")
        return self.store._put(
            kind,
            id,
            body,
            org=self.actor.org,
            matter=matter,
            visibility=visibility,
            sources=sources,
            depends_on=depends_on,
            status=status,
            reason=reason,
        )
