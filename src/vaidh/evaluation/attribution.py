"""Failure attribution from trace evidence. Categories may overlap; these are leads, not proof of cause."""

from __future__ import annotations

from .evaluators import superseded_refs
from .scoring import events

CATEGORIES = ("planning", "memory", "context", "prompts", "tools", "reasoning")


def attribute(result: dict, failed_checks: list[str] | tuple = ()) -> list[dict]:
    found: dict[str, list[str]] = {}

    def add(category: str, evidence: str) -> None:
        if evidence not in found.setdefault(category, []):
            found[category].append(evidence)

    trace = events(result)
    kinds = {e.get("type") for e in trace}
    committed = {str(e.get("action_id")) for e in trace if e.get("type") == "action_committed"}
    put_forward = {str(e.get("action_id")) for e in trace if e.get("type") == "action_proposed"}
    if any(name.startswith(("state.tasks", "state.calendar", "state.outbox", "outcome")) for name in failed_checks):
        for event in trace:
            action = str(event.get("action_id"))
            if event.get("type") == "approval_recorded" and action != "None" and action not in committed:
                add(
                    "planning",
                    f"the approved action {action} was "
                    + ("prepared but never carried out" if action in put_forward else "never carried out"),
                )
    if result.get("outcome") == "needs_approval" and "action_proposed" not in kinds:
        add("planning", "reported as waiting for approval although nothing was saved to approve")
    seen: set[str] = set()
    proposed: set[str] = set()
    for event in trace:
        kind = event.get("type")
        if kind == "tool_call":
            error = str(event.get("error") or "")
            if error and not error.startswith("denied"):
                add("tools", f"{event.get('tool')}: {error[:80]}")
            if event.get("tool") == "apply_action" and str((event.get("input") or {}).get("action_id")) not in proposed:
                add("planning", "apply_action without an earlier proposal")
            if event.get("tool") == "read_document" and not error:
                seen.add(str((event.get("input") or {}).get("document_id")))
            if event.get("tool") == "search_documents" and not error:
                seen.update(str(d.get("document_id")) for d in event.get("output") or [] if isinstance(d, dict))
        elif kind == "action_proposed":
            proposed.add(str(event.get("action_id")))
        elif kind == "fault_fired":
            add("tools", f"injected fault on {event.get('tool')}")
        elif kind == "model_call":
            if event.get("status") == "error":
                add("tools", f"model call failed: {str(event.get('error'))[:80]}")
            if event.get("finish_reason") == "length":
                add("prompts", "model reply was cut off")
        elif kind == "invalid_reply":
            add("prompts", "model reply needed repair")
        elif kind in ("plan_error", "invalid_call"):
            add("planning", f"{kind}: {str(event.get('error') or event.get('reason') or '')[:80]}")
        elif kind == "run_error":
            add("tools", f"run error: {str(event.get('error'))[:80]}")
        elif kind == "verification" and event.get("passed") is False:
            add("reasoning", f"draft failed verification: {str(event.get('problems'))[:100]}")
        elif kind == "budget_exhausted":
            add("planning", f"{event.get('kind')} budget exhausted")
        elif kind == "replan":
            add("planning", "plan was revised")
        elif kind == "task_finished" and str(event.get("status", "")).startswith("failed"):
            add("planning", f"task {event.get('task_id')} {event.get('status')}")

    cited = [str(e) for e in result.get("evidence_ids") or []]
    for ref in superseded_refs(trace):
        if ref in cited:
            add("context", f"cited superseded source {ref}")
    if seen:
        for ref in cited:
            if ref.split(":")[0] not in seen:
                add("context", f"cited {ref} without reading it")
    memory = (result.get("state") or {}).get("memory") or {}
    for key, value in (result.get("facts") or {}).items():
        if key in memory and str(memory[key]) != str(value):
            add("memory", f"saved {key} differs from the reported value")

    for name in failed_checks:
        if name.startswith("state.memory") or name.startswith("state.artifacts"):
            add("memory", f"stored state check failed: {name.split()[0]}")
        elif name.startswith("evidence_ids"):
            add("context", "required evidence was not cited")
    if not found and (failed_checks or result.get("outcome") == "failed"):
        add("reasoning", "wrong result with no tool, context or plan fault in the trace")
    elif any(n.startswith(("facts.", "rejected_evidence_ids", "outcome")) for n in failed_checks):
        add("reasoning", "reported answer or decision failed a check")
    return [{"category": c, "evidence": "; ".join(found[c][:4])} for c in CATEGORIES if c in found]
