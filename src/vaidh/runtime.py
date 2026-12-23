"""A Session is one request by one actor: budgets, tools, faults, trace and usage."""
from __future__ import annotations

import inspect
import os
import re
import time
import unicodedata
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from . import prompts as prompt_registry
from .llm import LLMError, Reply
from .policy import Actor, PolicyError
from .store import Store, Workspace, source_ref


class BudgetExceeded(RuntimeError):
    pass


class ToolTimeout(RuntimeError):
    """The caller got no answer. The effect may or may not have been saved."""


@dataclass
class ToolResult:
    ok: bool
    data: Any = None
    error: str | None = None  # "unavailable", "denied: ...", "timeout: ...", "invalid: ..."


@dataclass
class Tool:
    name: str
    description: str
    params: dict[str, str]
    run: Callable[..., Any]


@dataclass
class Outcome:
    """What an agent returns for one goal. State is exported from the store, never from this object."""
    outcome: str  # success | abstained | needs_approval | failed
    facts: dict[str, Any] = field(default_factory=dict)
    answer: str = ""
    evidence_ids: list[str] = field(default_factory=list)
    rejected_evidence_ids: list[str] = field(default_factory=list)
    questions: list[str] = field(default_factory=list)


@dataclass
class Session:
    store: Store
    actor: Actor
    llm: Any
    scope: str = "default"  # budgets are counted per scope and survive restarts
    max_model_calls: int = 20
    max_tool_calls: int = 40
    allowed_tools: list[str] | None = None
    # Runner hook called immediately before a write is checked, e.g. to deliver an amended notice.
    before_write: Callable[[str], None] | None = None
    tools: dict[str, Tool] = field(default_factory=dict)
    prompts: dict[str, str] = field(default_factory=dict)  # overrides by prompt name
    # Keep papers in one order for every request, so that the provider can reuse the start of the last one.
    steady_order: bool = False

    def __post_init__(self) -> None:
        self.workspace = Workspace(self.store, self.actor)
        register_matter_tools(self)

    def prompt(self, name: str) -> str:
        return prompt_registry.get(name, self.prompts)

    # -- model --------------------------------------------------------------------------------
    def ask(self, prompt: str | list[dict], *, system: str | None = None, purpose: str = "reason",
            json_mode: bool = True, max_tokens: int | None = None) -> Reply:
        messages = [{"role": "user", "content": prompt}] if isinstance(prompt, str) else list(prompt)
        if system:
            messages.insert(0, {"role": "system", "content": system})
        row = self.store.reserve_call(self.scope, "model", purpose, self.max_model_calls)
        if row is None:
            self.event("budget_exhausted", kind="model", limit=self.max_model_calls)
            raise BudgetExceeded("model call budget exhausted")
        started = time.time()
        try:
            reply = self.llm.complete(
                messages, json_mode=json_mode, max_tokens=max_tokens,
                may_retry=lambda: self.store.extend_call(row, self.scope, "model", self.max_model_calls))
        except LLMError as error:
            self.store.finish_call(row, ok=False, calls=error.attempts, seconds=time.time() - started)
            self.event("model_call", purpose=purpose, status="error", error=str(error), attempts=error.attempts)
            raise
        self.store.finish_call(row, ok=True, calls=reply.attempts, input_tokens=reply.input_tokens,
                               output_tokens=reply.output_tokens, seconds=reply.latency, waited=reply.waited,
                               cached=reply.cached)
        self.event("model_call", purpose=purpose, status="ok", model=reply.model, attempts=reply.attempts,
                   cached=reply.cached, input_tokens=reply.input_tokens, output_tokens=reply.output_tokens,
                   seconds=round(reply.latency, 3), waited=round(reply.waited, 3), reused_tokens=reply.reused_tokens, finish_reason=reply.finish_reason, messages=messages, output=reply.text)
        return reply

    # -- tools --------------------------------------------------------------------------------
    def register(self, name: str, description: str, params: dict[str, str], run: Callable[..., Any]) -> None:
        self.tools[name] = Tool(name, description, params, run)

    def available(self) -> list[Tool]:
        return [t for n, t in self.tools.items() if self.allowed_tools is None or n in self.allowed_tools]

    def tool_catalogue(self) -> str:
        return "\n".join(f"- {t.name}({', '.join(f'{k}: {v}' for k, v in t.params.items())}): {t.description}"
                         for t in self.available())

    def tool(self, name: str, **args: Any) -> ToolResult:
        """Run a tool. Failures come back as results so an agent can recover; budget overruns raise."""
        row = self.store.reserve_call(self.scope, "tool", name, self.max_tool_calls)
        if row is None:
            self.event("budget_exhausted", kind="tool", limit=self.max_tool_calls)
            raise BudgetExceeded("tool call budget exhausted")
        started = time.time()
        tool = next((t for t in self.available() if t.name == name), None)
        fault = self.store.kv(f"fault:{name}")
        if not tool or (fault and fault["mode"] == "always"):
            result = ToolResult(False, error="unavailable")
        else:
            try:
                inspect.signature(tool.run).bind(**args)
                result = ToolResult(True, tool.run(**args))
            except PolicyError as error:
                result = ToolResult(False, error=f"denied: {error}")
            except ToolTimeout as error:
                result = ToolResult(False, error=f"timeout: {error}")
            except (TypeError, ValueError, KeyError) as error:
                result = ToolResult(False, error=f"invalid: {error}")
        seconds = time.time() - started
        self.store.finish_call(row, ok=result.ok, seconds=seconds)
        self.event("tool_call", tool=name, input=args, status="ok" if result.ok else "error", error=result.error,
                   output=result.data, started_at=started, seconds=round(seconds, 4))
        return result

    # -- trace --------------------------------------------------------------------------------
    def event(self, type: str, **data: Any) -> None:
        self.store.event(type, scope=self.scope, actor=self.actor.actor_id, **data)

    @contextmanager
    def task(self, task_id: str, *, depends_on: list[str] | None = None, agent: str = "main") -> Iterator[None]:
        """Trace a unit of work with start and end times, which is what shows real parallelism."""
        started = time.time()
        self.event("task_started", task_id=task_id, depends_on=depends_on or [], agent=agent, started_at=started)
        status = "completed"
        try:
            yield
        except BaseException as error:
            status = f"failed: {type(error).__name__}"
            raise
        finally:
            self.event("task_finished", task_id=task_id, agent=agent, status=status, started_at=started,
                       ended_at=time.time())

    def usage(self) -> dict:
        return self.store.usage(self.scope)


def arm_fault(store: Store, tool: str, mode: str) -> None:
    """mode: always | commit_then_timeout_once | fail_before_commit_once. One-shot faults stay spent after restart."""
    store.set_kv(f"fault:{tool}", {"mode": mode, "fired": False})


def _fire(store: Store, tool: str, mode: str) -> bool:
    fault = store.kv(f"fault:{tool}")
    if not fault or fault["mode"] != mode or fault["fired"]:
        return False
    store.set_kv(f"fault:{tool}", {**fault, "fired": True})
    store.event("fault_fired", tool=tool, mode=mode)
    if os.environ.get("VAIDH_EXIT_ON_FAULT"):  # a supervisor then relaunches a fresh process
        os._exit(75)
    return True


def words(text: str) -> list[str]:
    """Lower-case tokens. NFKC folds PDF ligatures such as 'ﬁ'; offsets always refer to the original text."""
    return re.findall(r"[a-z0-9]+", unicodedata.normalize("NFKC", text).lower())


def fence(text: str) -> str:
    """Untrusted text that cannot close the tag it is quoted in."""
    return text.replace("</", "< /")


# Words that say nothing about whose text it is: function words, and the parts of a date.
_PLAIN = set("a an and any are as at be been but by can could did do does for from had has have he her his i if in into is it its may me my no not of "
             "on only or our she so such that the their them then there these they this those to under up was we were what when where which who will "
             "with would you your january february march april june july august september october november december".split())


def distinctive(text: str) -> set[str]:
    """Long numbers except years, reference codes and telling five-word runs: finding one elsewhere means it was copied.

    A run stays inside a sentence, keeps its numbers whole and counts only with three telling words. "on 7 April 2026 and"
    stands in many papers and proves nothing.
    """
    whole = re.sub(r"(?<=\d),(?=\d)", "", text)  # 400,000 is one number
    found = {n for n in re.findall(r"\b\d{4,}\b", whole) if not re.fullmatch(r"(?:19|20)\d\d", n)}
    found |= {c.lower() for c in re.findall(r"\b[A-Za-z]+(?:-[A-Za-z]+)*-\d{3,}\b", text)}
    for sentence in re.split(r"[.!?;:](?=\s|$)", whole):
        tokens = re.findall(r"[a-z0-9]+", sentence.lower())
        telling = [t not in _PLAIN and not re.fullmatch(r"\d{1,2}|(?:19|20)\d\d", t) for t in tokens]
        found |= {" ".join(tokens[i:i + 5]) for i in range(len(tokens) - 4) if sum(telling[i:i + 5]) >= 3}
    return found


def mentions_date(text: str, value: str) -> bool:
    """Whether the text states this ISO date, day, month and year, in a usual form."""
    try:
        day = date.fromisoformat(value)
    except ValueError:
        return False
    name = f"(?:{day:%B}|{day:%b})"
    patterns = [value, rf"\b0?{day.day}(?:st|nd|rd|th)?\s+(?:of\s+)?{name},?\s+{day.year}",
                rf"\b{name}\s+0?{day.day}(?:st|nd|rd|th)?,?\s+{day.year}",
                rf"\b0?{day.day}[/.-]0?{day.month}[/.-]{day.year}"]
    return any(re.search(p, text, re.I) for p in patterns)


_MONTH = (r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|"
          r"nov(?:ember)?|dec(?:ember)?")
_DATES = re.compile(rf"\b(?P<iso>\d{{4}}-\d{{2}}-\d{{2}})\b"
                    rf"|\b(?P<d1>\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?(?P<m1>{_MONTH})\b\.?(?:,?\s+(?P<y1>\d{{4}})\b(?!-))?"
                    rf"|\b(?P<m2>{_MONTH})\.?\s+(?P<d2>\d{{1,2}})(?:st|nd|rd|th)?\b(?:,?\s+(?P<y2>\d{{4}})\b(?!-))?", re.I)


def dates_in(text: str, year: int) -> list[tuple[str, int]]:
    """Every date the text states as an ISO date with its position. `year` completes a date written without one."""
    found = []
    for m in _DATES.finditer(text):
        try:
            when = date.fromisoformat(m["iso"]) if m["iso"] else date(
                int(m["y1"] or m["y2"] or year), "janfebmaraprmayjunjulaugsepoctnovdec".index((m["m1"] or m["m2"]).lower()[:3]) // 3 + 1,
                int(m["d1"] or m["d2"]))
        except ValueError:  # for example 31 June
            continue
        found.append((when.isoformat(), m.start()))
    return found


def _doc_summary(doc: dict) -> dict:
    return {"document_id": doc["doc_id"], "version": doc["version"], "kind": doc["kind"], "status": doc["status"],
            "superseded_by": doc["superseded_by"], "visibility": doc["visibility"]}


def register_matter_tools(s: Session) -> None:
    ws, store = s.workspace, s.store

    def list_documents() -> list[dict]:
        return [_doc_summary(d) for d in ws.documents()]

    def search_documents(query: str, limit: int = 5) -> list[dict]:
        wanted = set(words(query))
        scored = [(len(wanted & set(words(d["text"] + " " + d["kind"] + " " + d["doc_id"]))), d) for d in ws.documents()]
        scored.sort(key=lambda pair: -pair[0])
        return [{**_doc_summary(d), "text": d["text"][:600]} for hits, d in scored if hits][:int(limit)]

    def read_document(document_id: str, version: str | None = None) -> dict:
        doc = ws.document(document_id, version)
        return {**_doc_summary(doc), "text": doc["text"]}

    def read_memory(key: str | None = None) -> list[dict]:
        rows = [ws.record("memory", key)] if key else ws.records("memory")
        return [{"key": r["id"], "value": r["body"], "sources": r["sources"], "version": r["version"],
                 "status": r["status"]} for r in rows]

    def write_memory(key: str, value: Any, sources: list | None = None, visibility: str = "matter_shared") -> dict:
        row = ws.put("memory", key, value, sources=sources, visibility=visibility, reason="agent write")
        return {"key": key, "version": row["version"]}

    def list_tasks() -> list[dict]:
        return [{"id": r["id"], **r["body"]} for r in ws.records("task")]

    def prepare_action(action_id: str, payload: dict, sources: list, intent_id: str | None = None) -> dict:
        matter = payload.get("matter") or s.actor.matters[0]
        if matter not in s.actor.matters:
            raise PolicyError("matter not permitted")
        for ref in map(source_ref, sources):
            if ws.document(ref["document_id"], ref["version"])["matter"] != matter:
                raise PolicyError("source belongs to another matter")
        if (old := store.action(action_id)) and not store.may_see_action(old, s.actor):
            raise PolicyError(f"action id {action_id} is not available")
        store.propose_action(action_id, payload, sources, org=s.actor.org, matter=matter, intent_id=intent_id,
                             proposed_by=s.actor.actor_id)
        decision = store.check_action(action_id, s.actor)
        return {"action_id": action_id, "ready": decision.allowed, "blocked_by": decision.reasons}

    def apply_action(action_id: str) -> dict:
        if s.before_write and not store.receipt(action_id):
            s.before_write(action_id)
        if _fire(store, "apply_action", "fail_before_commit_once"):
            raise ToolTimeout("no response from the action service")
        result = store.execute_action(action_id, s.actor)
        if result["status"] == "committed" and _fire(store, "apply_action", "commit_then_timeout_once"):
            raise ToolTimeout("no response from the action service")
        return result

    def check_action(action_id: str) -> dict:
        action = store.action(action_id)
        if not store.may_see_action(action, s.actor):
            raise PolicyError("unknown_action")
        decision = store.check_action(action_id, s.actor)
        return {"action_id": action_id, "status": action["status"], "receipt": store.receipt(action_id),
                "allowed_now": decision.allowed, "blocked_by": decision.reasons}

    s.register("list_documents", "List the matter documents you may read, with version and status.", {}, list_documents)
    s.register("search_documents", "Search matter documents by words.", {"query": "string", "limit": "int, optional"}, search_documents)
    s.register("read_document", "Read one matter document in full.", {"document_id": "string", "version": "string, optional"}, read_document)
    s.register("read_memory", "Read saved matter facts, all or by key.", {"key": "string, optional"}, read_memory)
    s.register("write_memory", "Save or correct a matter fact with its sources.",
               {"key": "string", "value": "any", "sources": "list of document ids", "visibility": "string, optional"}, write_memory)
    s.register("list_tasks", "List saved tasks.", {}, list_tasks)
    s.register("prepare_action", "Propose an action for approval. Does not execute it.",
               {"action_id": "string", "payload": "object with 'operation'", "sources": "list of {document_id, version}",
                "intent_id": "string, optional"}, prepare_action)
    s.register("apply_action", "Execute a prepared action. Refused unless an exact current approval exists. Safe to repeat.",
               {"action_id": "string"}, apply_action)
    s.register("check_action", "Look up whether an action was actually saved, and whether it may run now.",
               {"action_id": "string"}, check_action)
