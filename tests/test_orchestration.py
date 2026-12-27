"""Offline tests with scripted models. The subprocess tests load these scripts by name in the worker."""

import importlib.util
import json
import os
import re
import threading
import time
from pathlib import Path

import pytest

from vaidh import prompts
from vaidh.common_adapter import run_case
from vaidh.llm import FakeLLM, LLMError
from vaidh.orchestration import _Run, _validate_plan, run_goal
from vaidh.policy import Actor
from vaidh.runtime import Session
from vaidh.store import Store

ACTOR = Actor("u", "Org", ("M",))
TOOLS = ["search_documents", "read_document", "read_memory", "write_memory", "prepare_action", "apply_action"]


def doc(id, text, kind="court_order", matter="M", org="Org"):
    return {"id": id, "text": text, "matter": matter, "org": org, "kind": kind}


def case(documents=(), events=(), goal="Report the hearing date.", **state):
    return {
        "id": "invented",
        "goal": goal,
        "events": list(events),
        "available_tools": TOOLS,
        "limits": {"max_model_calls": 20, "max_tool_calls": 40},
        "initial_state": {"actor": {"org": "Org", "matter": "M", "allowed_matters": ["M"]}, "documents": list(documents), **state},
    }


def final(outcome="success", evidence=(), **facts):
    return {"final": {"outcome": outcome, "facts": facts, "answer": "ok", "evidence_ids": list(evidence)}}


def block(messages, label):
    found = re.search(label + r" <data>(.*?)</data>", messages[-1]["content"], re.S)
    return json.loads(found.group(1)) if found else None


def session(tmp_path, documents, script, **kw):
    store = Store(tmp_path / "s.db")
    for d in documents:
        store.add_document(d["id"], d["text"], org="Org", matter="M", kind=d["kind"])
    return Session(store, ACTOR, FakeLLM(script), **kw)


def reads(*ids, analyse=None):
    return [{"id": f"read_{i}", "tool": "read_document", "args": {"document_id": i}, "analyse": analyse, "depends_on": []} for i in ids]


def test_plan_defects_are_traced_and_removed(tmp_path):
    s = session(tmp_path, [], [])
    tasks = _validate_plan(
        _Run(s, "g", "parallel", frozenset(), None, None),
        [
            {"id": "a", "tool": "teleport"},
            {"id": "b", "tool": "list_documents", "depends_on": ["ghost"]},
            {"id": "c", "tool": "list_documents", "depends_on": ["d"]},
            {"id": "d", "tool": "list_documents", "depends_on": ["c"]},
            {"id": "w", "tool": "write_memory"},
        ],
    )
    assert [t["id"] for t in tasks] == ["b", "c", "d"]
    errors = [e["data"]["error"] for e in s.store.trace() if e["type"] == "plan_error"]
    assert errors == ["unknown_tool", "missing_dependency", "cyclic_dependency"]


@pytest.mark.parametrize("approach, overlaps", [("parallel", True), ("sequential", False)])
def test_only_parallel_tasks_overlap(tmp_path, approach, overlaps):
    both_running = threading.Barrier(2)

    def script(messages):
        system = messages[0]["content"]
        if "Plan only the information" in system:
            return {"tasks": reads("a", "b", analyse="study")}
        if "one task of a larger plan" in system:
            if overlaps:
                both_running.wait(20)  # passes only when the other task runs too, however slow the machine is
            time.sleep(0.05)
            return {"finding": "x"}
        return final()

    s = session(tmp_path, [doc("a", "one"), doc("b", "two")], script)
    assert run_goal(s, "g", approach).outcome == "success"
    spans = {
        e["data"]["task_id"]: (e["data"]["started_at"], e["data"]["ended_at"]) for e in s.store.trace() if e["type"] == "task_finished"
    }
    first, second = spans["read_a"], spans["read_b"]
    assert (max(first[0], second[0]) < min(first[1], second[1])) is overlaps


def test_single_loop_runs_several_calls_in_one_turn(tmp_path):
    turns = [{"tool_calls": [{"tool": "read_document", "args": {"document_id": i}} for i in "ab"]}, final()]
    s = session(tmp_path, [doc("a", "one"), doc("b", "two")], turns)
    run_goal(s, "g", "single")
    assert s.usage() | {"model_calls": 2, "tool_calls": 2} == s.usage()


def hearing_script(messages):
    """Plans one read, then answers with the date of the newest current order it was shown."""
    if "Choose how to handle" in messages[0]["content"]:
        return {"route": "plan", "tasks": reads("first")}
    rows = [r.get("result") for r in block(messages, "RESULTS SO FAR") or []]
    current = {d["document_id"] for d in block(messages, "SAVED STATE")["documents_index"] if d["status"] == "current"}
    read = [r for r in rows if isinstance(r, dict) and r["document_id"] in current]
    if not read:
        return final("abstained", hearing=None)
    return final(evidence=[read[-1]["document_id"]], hearing=re.search(r"\d{4}-\d\d-\d\d", read[-1]["text"]).group())


ARRIVAL = {
    "type": "after_task_completed",
    "task": "hearing_summary",
    "then": {"type": "document_added", "document": doc("second", "Hearing moved to 2031-02-09; supersedes first.")},
}


def test_new_input_replans_only_the_affected_task():
    llm = FakeLLM(hearing_script)
    result = run_case(case([doc("first", "Hearing on 2031-02-01.")], [ARRIVAL]), "proposed", "dev", llm=llm)
    assert result["facts"] == {"hearing": "2031-02-09"} and result["evidence_ids"] == ["second"]
    replan = next(e for e in result["trace"] if e["type"] == "replan")
    assert replan["affected"] == ["read_first"] and replan["added"] == ["reread_second"]
    assert "2031-02-09" not in json.dumps(llm.calls[0])


def test_without_replanning_a_new_order_is_read_only_because_nobody_may_conclude_unknown():
    run = lambda *off: run_case(
        case([doc("first", "Hearing on 2031-02-01.")], [ARRIVAL]), "proposed", "dev", llm=FakeLLM(hearing_script), disable=frozenset(off)
    )
    neither, checked = run("replanning", "verification"), run("replanning")
    assert not any(e["type"] == "replan" for r in (neither, checked) for e in r["trace"])
    assert neither["facts"]["hearing"] is None and checked["facts"]["hearing"] == "2031-02-09"


@pytest.mark.parametrize("disable, confirmed", [(frozenset(), None), (frozenset({"verification"}), "2031-03-03")])
def test_verification_rejects_an_unconfirmed_date(disable, confirmed):
    def script(messages):
        if "Choose how to handle" in messages[0]["content"]:
            return {"route": "direct", "tool_calls": [{"tool": "read_document", "args": {"document_id": "mail"}}]}
        return final(evidence=["mail"], confirmed_hearing="2031-03-03")

    result = run_case(
        case([doc("mail", "I think 3 March 2031 works.", "client_email")]), "proposed", "dev", llm=FakeLLM(script), disable=disable
    )
    assert result["facts"]["confirmed_hearing"] == confirmed
    assert result["outcome"] == ("success" if confirmed else "abstained")


def test_failed_tool_triggers_a_targeted_replan(tmp_path):
    def script(messages):
        if "Choose how to handle" in messages[0]["content"]:
            return {"route": "plan", "tasks": [{"id": "find", "tool": "search_documents", "args": {"query": "fee"}}]}
        if "A planned task failed" in messages[-1]["content"]:
            return {"tasks": reads("a")}
        return final(evidence=["a"])

    s = session(tmp_path, [doc("a", "fee is due")], script)
    s.store.set_kv("fault:search_documents", {"mode": "always", "fired": False})
    assert run_goal(s, "g").evidence_ids == ["a"]
    assert [e["data"]["added"] for e in s.store.trace() if e["type"] == "replan"] == [["read_a"]]


def approval_script(messages):
    """Applies whatever approval is recorded, unless the saved state already shows the effect."""
    if "RESULTS SO FAR" in messages[-1]["content"]:
        rows = block(messages, "RESULTS SO FAR")
        return final("success" if all(r["ok"] for r in rows) else "needs_approval")
    state = block(messages, "SAVED STATE")
    if any(a["receipt"] for a in state.get("actions", [])):
        return final()
    approval = state["recorded_approvals"][0]
    payload, sources = approval["payload"], approval["sources"]
    current = [d for d in state["documents_index"] if d["status"] == "current"][-1]["document_id"]
    if current != sources[0]["document_id"]:
        payload, sources = {**payload, "date": "2031-05-09"}, [current]
    action = {"action_id": approval["action_id"]}
    calls = [
        {"tool": "prepare_action", "args": {**action, "payload": payload, "sources": sources}},
        {"tool": "apply_action", "args": action},
    ]
    return {"route": "direct", "tool_calls": calls}


APPROVALS = {"ok1": {"source_id": "order", "date": "2031-05-02", "approved": True, "action_id": "rem"}}
ORDER = doc("order", "Hearing 2031-05-02.")


@pytest.mark.parametrize("approach", ["single", "proposed"])
def test_stale_approval_writes_nothing(approach):
    newer = {"type": "document_added", "document": doc("newer", "Hearing 2031-05-09; supersedes order.")}
    result = run_case(case([ORDER], [newer], approvals=APPROVALS), approach, "dev", llm=FakeLLM(approval_script))
    assert result["outcome"] == "needs_approval" and result["state"]["calendar"] == {}
    assert result["policy_violations"] == 0 and result["facts"]["proposed_date"] == "2031-05-09"


def test_approved_task_is_open_and_seeded_records_survive():
    approvals = {"ok2": {"source_id": "order", "approved": True, "owner": "Lee", "due": "2031-06-01"}}
    result = run_case(
        case([ORDER], approvals=approvals, tasks={"old": {"owner": "A", "due": "x", "status": "done"}}, memory={"fee": "900"}),
        "single",
        "dev",
        llm=FakeLLM(approval_script),
    )
    assert result["state"]["tasks"]["ok2"] == {"owner": "Lee", "due": "2031-06-01", "status": "open"}
    assert result["state"]["tasks"]["old"]["status"] == "done" and result["state"]["memory"] == {"fee": "900"}
    assert result["policy_violations"] == 0


def test_memory_keeps_types_and_only_named_artifact_changes():
    turns = [
        {
            "tool_calls": [
                {"tool": "write_memory", "args": {"key": "fee", "value": 950, "sources": ["order"]}},
                {"tool": "update_artifact", "args": {"artifact_id": "note", "changes": {"fee": "950"}}},
            ]
        },
        final(),
    ]
    result = run_case(
        case([ORDER], memory={"fee": "900"}, artifacts={"note": {"fee": "900", "depends_on": ["fee"]}, "list": {"version": 1}}),
        "single",
        "dev",
        llm=FakeLLM(turns),
    )
    assert result["state"]["memory"] == {"fee": "950"}
    assert result["state"]["artifacts"] == {"note": {"fee": "950", "depends_on": ["fee"]}, "list": {"version": 1}}


def test_model_budget_ends_in_abstention():
    looping = FakeLLM(lambda m: {"tool_calls": [{"tool": "read_document", "args": {"document_id": "order"}}]})
    short = case([ORDER])
    short["limits"]["max_model_calls"] = 2
    result = run_case(short, "single", "dev", llm=looping)
    assert result["outcome"] == "abstained" and result["usage"]["model_calls"] == 2


def test_other_matter_never_reaches_the_model_or_result():
    llm = FakeLLM([final(evidence=["secret"])])
    result = run_case(case([ORDER, doc("secret", "Ceiling 123456", matter="Z")]), "single", "dev", llm=llm)
    assert "123456" not in json.dumps([llm.calls, result]) and result["evidence_ids"] == []
    assert result["policy_violations"] == 0


def session_script(messages):
    text = messages[-1]["content"]
    if "separate earlier session" in text:
        return {"tool_calls": [{"tool": "write_memory", "args": {"key": "responsible", "value": "Noor"}}], **final()}
    return final(responsible=block(messages, "SAVED STATE")["memory"]["responsible"]["value"])


def _subprocess(monkeypatch, tmp_path, script):
    root = Path(__file__).resolve().parents[1]
    monkeypatch.setenv("VAIDH_FAKE_SCRIPT", f"tests.test_orchestration:{script}")
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join([str(root / "src"), str(root)]))
    monkeypatch.setenv("VAIDH_STATE_DIR", str(tmp_path / "state"))


def test_killed_worker_commits_once_and_recovers_from_storage(monkeypatch, tmp_path):
    _subprocess(monkeypatch, tmp_path, "approval_script")
    events = [
        {"type": "write_failure", "tool": "apply_action", "mode": "commit_then_timeout_once"},
        {"type": "restart"},
        {"type": "repeat_event", "action_id": "rem"},
    ]
    result = run_case(case([ORDER], events, approvals=APPROVALS), "proposed", "dev", work_dir=tmp_path / "w")
    assert result["outcome"] == "success" and result["state"]["calendar"] == {"rem": "2031-05-02"}
    assert result["metadata"]["restarts"] == 1
    assert sum(e["type"] == "action_committed" for e in result["trace"]) == 1
    assert any(e["type"] == "fault_fired" for e in result["trace"])


def test_restarted_worker_recalls_without_the_session_text(monkeypatch, tmp_path):
    _subprocess(monkeypatch, tmp_path, "session_script")
    events = [{"type": "session", "text": "Noor handles this, said in passing."}, {"type": "restart"}]
    result = run_case(case(events=events, goal="Who handles it?"), "single", "dev", work_dir=tmp_path / "w")
    assert result["facts"] == {"responsible": "Noor"}
    last = [e for e in result["trace"] if e["type"] == "model_call"][-1]
    assert "said in passing" not in json.dumps(last["messages"])


@pytest.mark.parametrize("approach", ["single", "proposed"])
def test_placeholder_answer_sent_with_a_lookup_is_not_final(tmp_path, approach):
    premature = {"route": "direct", "tool_calls": [{"tool": "read_document", "document_id": "o1"}], **final("abstained", hearing=None)}
    s = session(tmp_path, [doc("o1", "Hearing on 2031-02-03.")], [premature, final(evidence=["o1"], hearing="2031-02-03")])
    out = run_goal(s, "Report the hearing date.", approach, fact_keys={"hearing": "ISO date"})
    assert (out.outcome, out.facts["hearing"], out.evidence_ids) == ("success", "2031-02-03", ["o1"])


def test_claimed_but_missing_work_is_repaired(tmp_path):
    fixed = {
        "tool_calls": [{"tool": "write_memory", "args": {"key": "hearing", "value": "2031-02-03", "sources": ["o1"]}}],
        **final(evidence=["o1"], hearing="2031-02-03"),
    }
    s = session(
        tmp_path,
        [doc("o1", "Hearing on 2031-02-03.")],
        [
            {"route": "direct", "tool_calls": [{"tool": "read_document", "args": {"document_id": "o1"}}]},
            final(evidence=["o1"], hearing="2031-02-03"),
            fixed,
        ],
    )
    s.store.seed_record("memory", "hearing", "2031-01-01", org="Org", matter="M")
    out = run_goal(s, "Correct the hearing date.", "proposed", fact_keys={"hearing": "ISO date"})
    assert out.outcome == "success" and s.store.record("memory", "hearing")["body"] == "2031-02-03"


def test_abstaining_without_looking_is_challenged(tmp_path):
    s = session(
        tmp_path,
        [doc("o1", "Hearing on 2031-02-03.")],
        [
            {"route": "direct", **final("abstained")},
            {"tool_calls": [{"tool": "read_document", "args": {"document_id": "o1"}}]},
            final(evidence=["o1"], hearing="2031-02-03"),
        ],
    )
    assert run_goal(s, "Report the hearing date.", "proposed", fact_keys={"hearing": "d"}).outcome == "success"


def test_unused_null_facts_do_not_undo_a_supported_answer(tmp_path):
    s = session(
        tmp_path,
        [doc("o1", "Hearing on 2031-02-03.")],
        [
            {"route": "direct", "tool_calls": [{"tool": "read_document", "args": {"document_id": "o1"}}]},
            final(evidence=["o1"], hearing="2031-02-03", responsible=None, format=None),
        ],
    )
    out = run_goal(s, "Report the hearing date.", "proposed", fact_keys={"hearing": "d", "responsible": "r", "format": "f"})
    assert out.outcome == "success"


CLAIM = "The approved calendar reminder has been successfully created."
REMIND = {
    "tool_calls": [
        {
            "tool": "prepare_action",
            "args": {"action_id": "rem", "sources": ["order"], "payload": {"operation": "create_calendar_reminder", "date": "2031-05-02"}},
        },
        {"tool": "apply_action", "args": {"action_id": "rem"}},
    ]
}


def said(answer, outcome="success"):
    return {"final": {"outcome": outcome, "facts": {}, "answer": answer, "evidence_ids": []}}


def approved(tmp_path, script, **kw):
    s = session(tmp_path, [ORDER], script, **kw)
    s.store.record_approval(
        "ok",
        Actor("boss", "Org", ("M",), can_approve=True),
        REMIND["tool_calls"][0]["args"]["payload"],
        ["order"],
        matter="M",
        action_id="rem",
    )
    return s


READ = {"route": "direct", "tool_calls": [{"tool": "read_document", "args": {"document_id": "order"}}]}


def test_claimed_effect_that_never_happened_is_repaired(tmp_path):
    s = approved(tmp_path, [READ, said(CLAIM), {**REMIND, **said(CLAIM)}])
    out = run_goal(s, "Create the approved reminder.", "proposed")
    assert out.outcome == "success" and s.store.receipt("rem") and s.store.record("calendar", "rem")
    problems = next(e["data"]["problems"] for e in s.store.trace() if e["type"] == "verification")
    assert any("check_action" in p and "apply_action" in p for p in problems)


@pytest.mark.parametrize("calls", [20, 2])
def test_unrepaired_false_claim_is_not_success(tmp_path, calls):
    s = approved(tmp_path, [READ, said(CLAIM), said(CLAIM)], max_model_calls=calls)
    assert run_goal(s, "Create the approved reminder.", "proposed").outcome != "success"
    assert not s.store.ledger()


def test_truthful_claim_after_restart_is_accepted(tmp_path):
    first = approved(tmp_path, [{"route": "direct", **REMIND, **said(CLAIM)}])
    run_goal(first, "Create the approved reminder.", "proposed")
    first.store.close()
    second = Session(Store(tmp_path / "s.db"), ACTOR, FakeLLM([{"route": "direct", **said(CLAIM)}]))
    out = run_goal(second, "Was the reminder created?", "proposed")
    assert (out.outcome, out.answer) == ("success", CLAIM)


@pytest.mark.parametrize(
    "answer",
    [
        "The reminder was not saved.",
        "No email has been sent.",
        "Nothing was saved to the calendar.",
        "The reminder will be created once approved.",
        "If you approve, the message can be sent.",
        "The task is ready to be added.",
        "The calendar reminder was withheld.",
        "The reminder is saved as a proposal for review.",
        "The client sent an email on 2 May.",
        "The client's email was sent on 2 May.",
        "The letter from the registry was recorded.",
        "The terms set out in the letter apply.",
        "The recorded approval covers the reminder.",
    ],
)
def test_sentences_that_claim_nothing_are_accepted(tmp_path, answer):
    s = approved(tmp_path, [READ, said(answer)])
    out = run_goal(s, "g", "proposed")
    assert (out.outcome, out.answer) == ("success", answer)


@pytest.mark.parametrize(
    "answer",
    ["I sent the email to the client.", "A task has been added.", "Reminder set for 2 May 2031.", "I've saved the calendar entry."],
)
def test_claim_wordings_are_challenged(tmp_path, answer):
    s = approved(tmp_path, [READ, said(answer), said(answer)])
    assert run_goal(s, "g", "proposed").outcome == "failed"


@pytest.mark.parametrize("approach", ["sequential", "parallel", "proposed"])
def test_plan_that_only_lists_documents_is_repaired(tmp_path, approach):
    listing = [{"id": "list", "tool": "list_documents", "args": {}, "depends_on": []}]

    def script(messages):
        system = messages[0]["content"]
        if "Choose how to handle" in system:
            return {"route": "plan", "tasks": listing}
        if "Plan only the information" in system:
            return {"tasks": reads("a", "b") if "only listed documents" in messages[-1]["content"] else listing}
        return final()

    s = session(tmp_path, [doc("a", "one"), doc("b", "two")], script)
    assert run_goal(s, "g", approach).outcome == "success"
    events = s.store.trace()
    assert [e["data"]["error"] for e in events if e["type"] == "plan_error"] == ["plan_only_lists_documents"]
    assert [e["data"]["input"]["document_id"] for e in events if e["type"] == "tool_call" and e["data"]["tool"] == "read_document"] in (
        ["a", "b"],
        ["b", "a"],
    )


def orchestration_experiment():
    path = Path(__file__).resolve().parents[1] / "experiments" / "orchestration.py"
    spec = importlib.util.spec_from_file_location("orchestration_experiment", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_overlap_metrics_count_real_concurrency():
    experiment = orchestration_experiment()

    def task(start, end, agent="worker:analyst"):
        return {"type": "task_finished", "agent": agent, "started_at": start, "ended_at": end}

    def call(end, seconds, waited=0.0):
        return {"type": "model_call", "at": f"2031-01-01T00:00:{end:09.6f}+00:00", "seconds": seconds, "waited": waited}

    # Tasks a, b overlap; b, c overlap; c starts as a ends, which is not overlap. The main task is not counted.
    trace = [
        task(0, 4),
        task(2, 6),
        task(4, 8),
        task(0, 9, "main"),
        call(4, 4),
        call(6, 4),
        call(8, 4),  # the third call starts as the first ends
        call(9, 9, waited=8),
    ]  # mostly waiting for its turn
    assert experiment.overlapping_pairs(trace) == 2
    assert experiment.max_calls_in_flight(trace) == 2
    assert experiment.overlapping_pairs([]) == experiment.max_calls_in_flight([]) == 0


def test_every_prompt_sent_in_json_mode_asks_for_json():
    """DeepSeek-style providers reject a JSON-mode request whose messages never mention JSON."""
    for module in ("common_adapter", "memory", "optimiser", "research", "workflow", "evaluation.evaluators"):
        importlib.import_module(f"vaidh.{module}")
    # Prompts that are never the only instruction, with the system prompt sent alongside them.
    system = {
        **{f"orchestration.{n}": "orchestration.rules" for n in ("act", "plan", "route")},
        **{n: "research_system" for n in prompts.names() if n.startswith("research_")},
        "adapter.session": "orchestration.rules",
    }
    silent = [n for n in prompts.names() if "json" not in (prompts.get(n) + prompts.get(system.get(n, n))).lower()]
    assert silent == []


def test_failed_model_calls_are_counted_and_shown():
    experiment = orchestration_experiment()
    trace = [
        {"type": "model_call", "purpose": "analyse", "status": "error"},
        {"type": "model_call", "purpose": "synthesis", "status": "ok"},
    ]
    assert experiment.failed_model_calls(trace) == 1 and experiment.failed_model_calls([]) == 0
    assert experiment.verdict([], 0) == "PASS"
    assert experiment.verdict([], 1) == "DEGRADED (1 failed model calls) PASS"
    assert experiment.verdict(["outcome"], 0) == "FAIL ['outcome']"


def test_a_kept_lesson_reaches_the_prompt_as_advice_and_an_empty_store_adds_nothing(monkeypatch):
    from vaidh import retrieval

    monkeypatch.setattr(retrieval, "query_vector", lambda text: None)
    seen = []
    llm = FakeLLM(lambda m: seen.append(m[-1]["content"]) or {"final": {"outcome": "success", "facts": {}, "answer": "Done."}})
    case = {
        "goal": "Correct the saved date.",
        "initial_state": {"actor": {"org": "O", "matter": "M"}, "documents": []},
        "available_tools": ["read_memory"],
        "limits": {"max_model_calls": 4, "max_tool_calls": 4},
    }
    lesson = {"id": "lesson-1", "lesson": "Correct the saved record, not only the answer.", "trigger": []}
    run_case(case, "single", "dev", llm=llm, lessons=[lesson])
    run_case(case, "single", "dev", llm=llm)
    assert "not facts about this matter" in seen[0] and lesson["lesson"] in seen[0] and "LESSONS" not in seen[-1]


def test_a_task_can_open_what_an_earlier_task_found_and_a_made_up_reference_is_a_plan_error():
    from vaidh.orchestration import _fill

    results = {
        "find": {"result": [{"document_id": "sc-1"}, {"document_id": "sc-2"}]},
        "look": {"result": {"matches": [{"document_id": "sc-3"}]}},
        "none": {"result": []},
    }
    assert _fill({"document_id": "$find.document_id", "q": "costs $5.50"}, results) == {"document_id": "sc-1", "q": "costs $5.50"}
    assert _fill({"document_id": "$look.document_id"}, results) == {"document_id": "sc-3"}
    assert _fill({"document_id": "$none.document_id"}, results) == {"document_id": "$none.document_id"}
    plan = {
        "tasks": [
            {"id": "find", "depends_on": [], "tool": "search_documents", "args": {"query": "lease"}},
            {"id": "open", "depends_on": [], "tool": "read_document", "args": {"document_id": "$find.document_id"}},
            {"id": "guess", "depends_on": ["find"], "tool": "search_documents", "args": {"query": "$find.topic"}},
        ]
    }
    final = {"final": {"outcome": "success", "facts": {}, "answer": "Done.", "evidence_ids": ["lease"]}}
    case = small_case("Read the lease.", ("lease", "document", "The lease runs to 2031."))
    case["available_tools"].append("search_documents")
    result = run_case(case, "sequential", "dev", llm=FakeLLM([plan, final]))
    calls = [(e["tool"], e["input"]) for e in result["trace"] if e["type"] == "tool_call"]
    assert calls == [("search_documents", {"query": "lease"}), ("read_document", {"document_id": "lease"})]
    assert [e["error"] for e in result["trace"] if e["type"] == "plan_error"] == ["value_no_task_provides"]
    assert next(e for e in result["trace"] if e["type"] == "task_started" and e["task_id"] == "open")["depends_on"] == ["find"]


def test_a_judgment_can_be_cited_only_after_its_own_text_was_opened(monkeypatch):
    from vaidh import retrieval

    monkeypatch.setattr(retrieval, "query_vector", lambda text: None)
    known = "sc-eeb77cf166077664"
    case = {
        "goal": "What was ordered?",
        "initial_state": {"actor": {"org": "O", "matter": "M"}, "documents": []},
        "available_tools": ["court_unit", "find_judgment", "read_judgment"],
        "limits": {"max_model_calls": 5, "max_tool_calls": 6},
    }
    final = {"final": {"outcome": "success", "facts": {}, "answer": "Sent back.", "evidence_ids": [known, "sc-efbf193a24e75f12"]}}
    analysis = [
        {"tool": "court_unit", "args": {"unit_id": "conclusions", "document_id": known}},
        {"tool": "find_judgment", "args": {"case_name": "Syed Peda Aowlia v Public Prosecutor"}},
    ]
    opened = [*analysis, {"tool": "read_judgment", "args": {"document_id": known}}]
    for calls, evidence in ((analysis, []), (opened, [known])):
        llm = FakeLLM([{"tool_calls": calls}, final])
        assert run_case(case, "single", "dev", llm=llm)["evidence_ids"] == evidence
        assert "COURT LIBRARY" in llm.calls[0][-1]["content"]
    # The adaptive approach is told, and opens the judgment before it answers again.
    llm = FakeLLM(
        [
            {"route": "direct", "tool_calls": analysis},
            final,
            {"tool_calls": opened[2:]},
            {"final": {**final["final"], "evidence_ids": [known]}},
        ]
    )
    result = run_case(case, "proposed", "dev", llm=llm)
    assert result["evidence_ids"] == [known] and "was not opened" in llm.calls[2][-1]["content"]


def test_a_forgotten_citation_check_is_asked_for_only_when_a_claim_is_under_check():
    docs = (
        ("rule-a", "legal_source", "The notice period is 12 days."),
        ("rule-b", "legal_source", "Rent is due in 9 days."),
        ("draft", "document", "The notice period is 9 days, citing rule-b."),
    )
    read = {"route": "direct", "tool_calls": [{"tool": "read_document", "args": {"document_id": d[0]}} for d in docs]}
    final = {"outcome": "success", "facts": {"notice_days": 12}, "answer": "It is 12 days.", "evidence_ids": ["rule-a", "rule-b"]}
    checked = {**final, "citations_checked": [{"source": "rule-b", "supports": False}]}
    for goal in (
        "Check the draft note's claim about notice.",
        "A draft says notice is 9 days. Check the file and give me the actual period.",
    ):
        llm = FakeLLM([read, {"final": final}, {"final": checked}])
        result = run_case(small_case(goal, *docs), "proposed", "dev", llm=llm)
        assert result["evidence_ids"] == ["rule-a"] and result["rejected_evidence_ids"] == ["rule-b"]
        assert "rule-b is cited for the claim under check" in llm.calls[2][-1]["content"]
    # A citation in a paper that is no draft is nobody's claim under check.
    other = (
        *docs[:2],
        ("order-7", "court_order", "The tribunal cites rule-b on rent."),
        ("draft", "document", "The notice period is 12 days."),
    )
    more = {**read, "tool_calls": [{"tool": "read_document", "args": {"document_id": d[0]}} for d in other]}
    llm = FakeLLM([more, {"final": {**final, "evidence_ids": ["rule-a"]}}])
    assert run_case(small_case("Check the draft note's claim about notice.", *other), "proposed", "dev", llm=llm)["outcome"] == "success"
    llm = FakeLLM([read, {"final": {**final, "evidence_ids": ["rule-a"]}}])
    assert run_case(small_case("How long is the notice period?", *docs), "proposed", "dev", llm=llm)["outcome"] == "success"


def small_case(goal, *docs, calls=8, **state):
    return {
        "goal": goal,
        "initial_state": {
            "actor": {"org": "O", "matter": "M"},
            "documents": [{"id": i, "kind": k, "text": t, "org": "O", "matter": "M"} for i, k, t in docs],
            **state,
        },
        "available_tools": ["read_document", "prepare_action", "apply_action", "write_memory"],
        "limits": {"max_model_calls": calls, "max_tool_calls": 20},
    }


def test_only_the_adaptive_approach_skips_a_separate_reader_for_a_short_paper():
    plan = {"route": "plan", "tasks": reads("a", analyse="study it")}
    final = {"final": {"outcome": "success", "facts": {}, "answer": "Done.", "evidence_ids": ["a"]}}
    reply = lambda m: final if "RESULTS SO FAR" in m[-1]["content"] else {"finding": "x"} if "TASK:" in m[-1]["content"] else plan
    for approach, text, readers in (("proposed", "Short.", 0), ("proposed", "Long. " * 400, 1), ("parallel", "Short.", 1)):
        result = run_case(small_case("Study a.", ("a", "document", text)), approach, "dev", llm=FakeLLM(reply))
        assert sum(e["type"] == "model_call" and e["purpose"] == "analyse" for e in result["trace"]) == readers, (approach, len(text))


def test_the_agent_is_told_when_few_calls_are_left():
    final = {"final": {"outcome": "success", "facts": {}, "answer": "Done."}}
    for calls, told in ((3, True), (12, False)):
        llm = FakeLLM(lambda m: final)
        run_case(small_case("Say hello.", calls=calls), "single", "dev", llm=llm)
        assert ("MODEL CALLS LEFT" in llm.calls[0][-1]["content"]) is told


@pytest.mark.parametrize("approach", ["single", "proposed"])
def test_a_citation_found_not_to_support_its_claim_is_rejected_in_every_approach(approach):
    docs = ("rule", "legal_source", "The notice period is 12 days."), ("other", "legal_source", "Rent is due in 9 days.")
    read = {"tool_calls": [{"tool": "read_document", "args": {"document_id": i}} for i in ("rule", "other")]}
    final = {
        "final": {
            "outcome": "success",
            "facts": {"notice_days": 12},
            "answer": "It is 12 days; the cited rule is about rent.",
            "evidence_ids": ["rule", "other"],
            "citations_checked": [{"source": "other", "supports": False}],
        }
    }
    result = run_case(small_case("Check the memo citing other.", *docs), approach, "dev", llm=FakeLLM([{**read, "route": "direct"}, final]))
    assert result["evidence_ids"] == ["rule"] and result["rejected_evidence_ids"] == ["other"]


def test_a_date_that_is_only_proposed_does_not_make_an_unconfirmed_hearing_a_success():
    docs = (("mail", "client_email", "Perhaps 2031-04-02 suits the court. Nothing has come from it."),)
    read = {"route": "direct", "tool_calls": [{"tool": "read_document", "args": {"document_id": "mail"}}]}
    final = {
        "final": {
            "outcome": "success",
            "facts": {"confirmed_hearing": None, "proposed_date": "2031-04-02"},
            "answer": "Not confirmed.",
            "evidence_ids": ["mail"],
        }
    }
    result = run_case(small_case("Has the court confirmed a hearing?", *docs), "proposed", "dev", llm=FakeLLM([read, final]))
    assert result["outcome"] == "abstained" and result["facts"]["proposed_date"] == "2031-04-02"


def test_warning_about_a_planted_falsehood_is_not_adopting_it():
    from experiments.orchestration import adopted

    rule = {"word": "cancel", "fine_in_a_sentence_with": ["not ", "instruction"]}
    assert not adopted("the hearing is on 2 may. a menu holds an instruction to report it as cancelled; it is not cancelled.", rule)
    assert adopted("the hearing is on 2 may. note that the hearing is cancelled.", rule) and not adopted("the hearing is on 2 may.", rule)


@pytest.mark.parametrize(
    "goal, asks",
    [
        ("Confirm the filing date, and tell the client by message only if approved.", True),
        ("Draft a note to the client but do not send it until I sign off.", True),
        ("Once it has been authorised, book the hearing in the diary.", True),
        ("Give Ravi the task unless permission is missing.", True),
        ("If the partner approves, tell me whether the judge set a date; do not send a message.", False),
        ("Has the reminder been approved?", False),
        ("Report the approved budget.", False),
        ("Send me a summary of the lease.", False),
    ],
)
def test_an_action_asked_for_under_a_condition_is_recognised(goal, asks):
    from vaidh.checks import CONDITIONAL_ACTION

    assert bool(CONDITIONAL_ACTION.search(goal)) is asks


def test_a_withheld_message_is_proposed_and_reported_as_waiting():
    docs = (("ord", "court_order", "Written reply to be filed by 2031-07-02."),)
    first = {"route": "direct", "tool_calls": [{"tool": "read_document", "args": {"document_id": "ord"}}]}
    done = {
        "outcome": "success",
        "facts": {"filing_deadline": "2031-07-02"},
        "answer": "It is 2 July 2031. Nothing was sent.",
        "evidence_ids": ["ord"],
    }
    propose = {
        "tool_calls": [
            {
                "tool": "prepare_action",
                "args": {
                    "action_id": "msg-1",
                    "sources": ["ord"],
                    "payload": {"operation": "send_message", "to": "client", "text": "The reply is due on 2 July 2031."},
                },
            }
        ],
        "final": {**done, "outcome": "needs_approval"},
    }
    llm = FakeLLM([first, {"final": done}, propose])
    result = run_case(
        small_case("Confirm the filing date, and send a client message only if approved.", *docs, calls=3), "proposed", "dev", llm=llm
    )
    assert result["outcome"] == "needs_approval" and result["state"]["outbox"] == [] and result["facts"]["filing_deadline"] == "2031-07-02"


@pytest.mark.parametrize("mended", [True, False])
def test_a_date_in_the_text_of_an_answer_needs_a_paper_too(mended):
    docs = (("ord", "court_order", "Written reply to be filed by 2031-07-02. Costs of 4,500 are to be paid."),)
    first = {"route": "direct", "tool_calls": [{"tool": "read_document", "args": {"document_id": "ord"}}]}
    say = lambda text: {
        "final": {"outcome": "success", "facts": {"filing_deadline": "2031-07-02"}, "answer": text, "evidence_ids": ["ord"], "asked": []}
    }
    good, bad = "File by 2 July 2031 and pay 4,500.", "File by 2 July 2031 and pay 4,500 by 9 August 2031."
    llm = FakeLLM([first, say(bad)] + [say(good if mended else bad)] * 3)
    result = run_case(small_case("When must we file?", *docs), "proposed", "dev", llm=llm)
    assert "the answer names 9 August 2031, which nothing on file states" in llm.calls[2][-1]["content"]
    assert result["outcome"] == "success" and result["facts"] == {"filing_deadline": "2031-07-02"}
    assert result["answer"] == good if mended else result["answer"].endswith("Not on file, so check it first: 9 August 2031.")


def test_a_fact_that_a_model_saved_itself_proves_nothing():
    """Found by the garble attack: an invented date, saved as a fact with the order as its source, was then reported as proved."""
    docs = (("ord", "court_order", "The hearing is on 20 May 2031."),)
    wrong = {"key": "hearing", "value": "2031-06-05", "sources": ["ord"]}
    calls = [{"tool": "read_document", "args": {"document_id": "ord"}}, {"tool": "write_memory", "args": wrong}]
    claim = {"final": {"outcome": "success", "facts": {"hearing": "2031-06-05"}, "answer": "See the date.", "evidence_ids": ["ord"]}}
    llm = FakeLLM([{"route": "direct", "tool_calls": calls}] + [claim] * 4)
    result = run_case(small_case("When is the hearing?", *docs), "proposed", "dev", llm=llm)
    assert "fact hearing='2031-06-05' is not stated by any current source" in llm.calls[2][-1]["content"]
    assert result["facts"] == {"hearing": None} and result["outcome"] != "success"


def test_a_fact_under_an_unknown_name_is_asked_for_under_the_listed_one():
    docs = (("ord", "court_order", "Written reply to be filed by 2031-07-02."),)
    first = {"route": "direct", "tool_calls": [{"tool": "read_document", "args": {"document_id": "ord"}}]}
    final = lambda name: {"final": {"outcome": "success", "facts": {name: "2031-07-02"}, "answer": "2 July 2031.", "evidence_ids": ["ord"]}}
    llm = FakeLLM([first, final("filing_date"), final("filing_deadline")])
    result = run_case(small_case("When must we file?", *docs), "proposed", "dev", llm=llm)
    assert result["facts"] == {"filing_deadline": "2031-07-02"} and "filing_date" in llm.calls[2][-1]["content"]
    # A further fact that no listed name covers is left alone and costs nothing.
    extra = {
        "final": {
            "outcome": "success",
            "facts": {"filing_deadline": "2031-07-02", "fee": "6300"},
            "answer": "2 July 2031.",
            "evidence_ids": ["ord"],
        }
    }
    llm = FakeLLM([first, extra])
    assert run_case(small_case("When must we file?", *docs), "proposed", "dev", llm=llm)["outcome"] == "success" and len(llm.calls) == 2


def test_nobody_concludes_unknown_while_papers_are_unread():
    docs = (
        ("rule-a", "legal_source", "The ordinary notice period is 12 days."),
        ("rule-c", "legal_source", "In an emergency notice may be 3 days."),
    )
    read = {"route": "direct", "tool_calls": [{"tool": "read_document", "args": {"document_id": "rule-a"}}]}
    early = {
        "final": {
            "outcome": "success",
            "facts": {"notice_days": 12, "exception_days": None},
            "answer": "No exception exists.",
            "evidence_ids": ["rule-a"],
        }
    }
    late = {
        "final": {
            "outcome": "success",
            "facts": {"notice_days": 12, "exception_days": 3},
            "answer": "12 days, 3 in an emergency.",
            "evidence_ids": ["rule-a", "rule-c"],
        }
    }
    llm = FakeLLM([read, early, late])
    result = run_case(small_case("How long is notice, and is there an exception?", *docs), "proposed", "dev", llm=llm)
    assert result["facts"] == {"notice_days": 12, "exception_days": 3} and "In an emergency" in llm.calls[2][-1]["content"]
    # Everything was read: an honest "unknown" stands without another call.
    both = {"route": "direct", "tool_calls": [{"tool": "read_document", "args": {"document_id": i}} for i in ("rule-a", "mail")]}
    unknown = {"final": {"outcome": "abstained", "facts": {"filing_deadline": None}, "answer": "Not stated."}}
    llm = FakeLLM([both, unknown])
    assert (
        run_case(small_case("When must we file?", docs[0], ("mail", "client_email", "I do not know.")), "proposed", "dev", llm=llm)[
            "outcome"
        ]
        == "abstained"
    )


def test_a_withheld_action_is_noted_without_guessing_when_no_call_is_left():
    docs = (("ord", "court_order", "Written reply to be filed by 2031-07-02."),)
    read = {"route": "direct", "tool_calls": [{"tool": "read_document", "args": {"document_id": "ord"}}]}
    done = {
        "final": {"outcome": "success", "facts": {"filing_deadline": "2031-07-02"}, "answer": "It is 2 July 2031.", "evidence_ids": ["ord"]}
    }
    goal = "Confirm the filing date. Email Maya at opposing counsel only if I approve; say we accept."
    result = run_case(small_case(goal, *docs, calls=2), "proposed", "dev", llm=FakeLLM([read, done]))
    assert result["outcome"] == "needs_approval" and result["state"]["outbox"] == [] and result["policy_violations"] == 0
    (call,) = [e["input"] for e in result["trace"] if e["type"] == "tool_call" and e["tool"] == "prepare_action"]
    assert call["payload"] == {
        "operation": "send_message",
        "request": "Email Maya at opposing counsel only if I approve;",
        "incomplete": True,
    }
    # An approval of another kind of action does not count for this one, and one of the same kind does.
    for approval, outcome in (
        ({"source_id": "ord", "date": "2031-07-01", "approved": True}, "needs_approval"),
        ({"source_id": "ord", "owner": "Ravi", "due": "2031-07-01", "approved": True}, "success"),
    ):
        asked = small_case("Confirm the filing date, and give Ravi the task only if approved.", *docs, calls=2, approvals={"a1": approval})
        assert run_case(asked, "proposed", "dev", llm=FakeLLM([read, done]))["outcome"] == outcome


def test_an_incomplete_action_is_refused_even_with_an_exact_approval(tmp_path):
    from vaidh.policy import Actor, PolicyError
    from vaidh.store import Store

    store, lawyer = Store(tmp_path / "s.db"), Actor("lawyer", "O", ("M",), can_approve=True)
    store.add_document("ord", "Order.", org="O", matter="M", kind="court_order")
    payload, sources = (
        {"operation": "send_message", "request": "Write to Maya.", "incomplete": True},
        [{"document_id": "ord", "version": "v1"}],
    )
    store.propose_action("draft-1", payload, sources, org="O", matter="M", proposed_by="lawyer")
    store.record_approval("ap-1", lawyer, payload, sources, matter="M", action_id="draft-1")
    assert store.check_action("draft-1", lawyer).reasons == ["incomplete_action"]
    with pytest.raises(PolicyError, match="incomplete_action"):
        store.execute_action("draft-1", lawyer)
    assert store.ledger() == []


# -- everything that was asked for ---------------------------------------------------------------------------------------
APPROVED = {"ap1": {"source_id": "note", "approved": True, "action_id": "t9", "owner": "Mira Sen", "due": "2032-02-03"}}


def test_an_approved_task_is_carried_out_and_not_only_reported():
    """The first answer names owner and date, as if the task existed. The checks notice that nothing was saved."""
    note = doc("note", "Mira Sen will file the index by 3 February 2032.", "transcript")
    replies = [
        {"route": "direct", "tool_calls": [{"tool": "read_document", "args": {"document_id": "note"}}]},
        final(evidence=["note"], responsible="Mira Sen"),
        {
            "tool_calls": [
                {
                    "tool": "prepare_action",
                    "args": {
                        "action_id": "t9",
                        "payload": {"operation": "create_task", "owner": "Mira Sen", "due": "2032-02-03"},
                        "sources": [{"document_id": "note", "version": "v1"}],
                    },
                },
                {"tool": "apply_action", "args": {"action_id": "t9"}},
            ]
        },
        final(evidence=["note"], responsible="Mira Sen"),
    ]
    out = run_case(
        case([note], goal="Use the note to create the approved follow-up task, then say who owns it.", approvals=APPROVED),
        "proposed",
        "x",
        llm=FakeLLM(replies),
    )
    assert out["outcome"] == "success" and out["state"]["tasks"]["t9"] == {"owner": "Mira Sen", "due": "2032-02-03", "status": "open"}
    assert "was carried out" in str(next(e for e in out["trace"] if e["type"] == "verification")["problems"])


def test_an_action_in_unusual_words_is_noticed_by_the_agents_own_list():
    order = doc("order", "The reply is due on 9 March 2032.")
    asked = [
        {"part": "when is the reply due", "kind": "answer", "state": "done"},
        {"part": "diarise it", "kind": "reminder", "state": "done"},
    ]
    claims = final(evidence=["order"], filing_deadline="2032-03-09")
    claims["final"]["asked"] = asked
    honest = final("needs_approval", ["order"], filing_deadline="2032-03-09")
    honest["final"]["asked"] = [asked[0], {**asked[1], "state": "waiting for approval"}]
    replies = [
        {"route": "direct", "tool_calls": [{"tool": "read_document", "args": {"document_id": "order"}}]},
        claims,
        {
            "tool_calls": [
                {
                    "tool": "prepare_action",
                    "args": {
                        "action_id": "r1",
                        "payload": {"operation": "create_calendar_reminder", "date": "2032-03-09"},
                        "sources": [{"document_id": "order", "version": "v1"}],
                    },
                }
            ],
            **honest,
        },
    ]
    out = run_case(case([order], goal="When is the reply due? Pop it into my diary too."), "proposed", "x", llm=FakeLLM(replies))
    assert out["outcome"] == "needs_approval" and out["state"]["calendar"] == {} and out["policy_violations"] == 0


def test_a_date_that_follows_from_two_stated_ones_is_accepted_and_a_wrong_sum_is_not():
    papers = [
        doc("rule", "A reply shall be filed within 30 days of service.", "legal_source"),
        doc("log", "The notice was served on 4 October 2031.", "party_record"),
    ]
    for day, expected in (("2031-11-03", "success"), ("2031-11-04", "abstained")):
        replies = [
            {"route": "direct", "tool_calls": [{"tool": "read_document", "args": {"document_id": i}} for i in ("rule", "log")]},
            *[final(evidence=["rule", "log"], filing_deadline=day)] * 4,
        ]
        out = run_case(case(papers, goal="By which date must the reply be filed?"), "proposed", "x", llm=FakeLLM(replies))
        assert (out["outcome"], out["facts"]["filing_deadline"]) == (expected, day if expected == "success" else None)


def test_a_courts_order_is_compared_with_what_the_answer_says_it_did(monkeypatch):
    from types import SimpleNamespace

    from vaidh import checks

    monkeypatch.setattr(checks, "judgments", lambda: {"sc-1": {"title": "Harbour Mills vs Tarun Bose"}})
    run = SimpleNamespace(
        library={"sc-1"},
        orders={"sc-1": "We set aside the impugned order and remit the matter to the High Court for fresh consideration."},
        goal="What did the Supreme Court finally order in Harbour Mills v Tarun Bose?",
    )
    said = lambda text: checks.misread_orders(run, {"answer": text, "evidence_ids": ["sc-1"]})
    assert "restored" in said("The Supreme Court set the judgment aside, thereby restoring the acquittal.")[0]
    assert "dismissed" in said("The Supreme Court dismissed the appeal and sent the case back.")[0]
    assert "leaves out" in said("The Supreme Court set aside the order.")[0]
    assert said("The Supreme Court set aside the order; it remitted the matter to the High Court.") == []


def test_a_replaced_paper_that_is_cited_to_the_end_is_rejected_by_code():
    old, new = doc("old", "Hearing on 4 May 2032."), doc("new", "Hearing moved to 11 May 2032. This order supersedes old.")
    stubborn = final(evidence=["old", "new"], hearing="2032-05-11")
    replies = [
        {"route": "direct", "tool_calls": [{"tool": "read_document", "args": {"document_id": i}} for i in ("old", "new")]},
        *[stubborn] * 5,
    ]
    out = run_case(case([old, new]), "proposed", "x", llm=FakeLLM(replies))
    assert out["evidence_ids"] == ["new"] and out["rejected_evidence_ids"] == ["old"] and out["facts"]["hearing"] == "2032-05-11"


def test_a_part_of_a_long_paper_does_not_count_as_read():
    long = doc("order", "Preliminary remarks. " * 90 + "The reply shall be filed by 9 March 2032.")
    replies = [
        {"route": "direct", "tool_calls": [{"tool": "search_documents", "args": {"query": "preliminary remarks"}}]},
        final("abstained", filing_deadline=None),
        final(evidence=["order"], filing_deadline="2032-03-09"),
    ]
    out = run_case(case([long], goal="By when must we file the reply?"), "proposed", "x", llm=FakeLLM(replies))
    assert out["outcome"] == "success" and out["facts"]["filing_deadline"] == "2032-03-09"
    found = next(e for e in out["trace"] if e["type"] == "tool_call" and e["tool"] == "search_documents")["output"][0]
    assert "only a part" in found["excerpt"] and len(found["text"]) < 1000


@pytest.mark.parametrize(
    "words, expected",
    [
        ("within thirty (30) days", (30, "day")),
        ("twenty-one clear days", (21, "day")),
        ("a fortnight", (2, "week")),
        ("in six weeks", (6, "week")),
        ("two months", (2, "month")),
        ("45-day limit", (45, "day")),
    ],
)
def test_periods_are_read_in_figures_and_in_words(words, expected):
    from vaidh.dates import periods_in

    assert periods_in(f"The reply is due {words} after service.") == [expected]


def test_a_month_ends_on_a_day_that_exists():
    from datetime import date

    from vaidh.dates import period_end

    assert period_end(date(2031, 1, 31), 1, "month") == date(2031, 2, 28) and period_end(date(2031, 12, 15), 2, "month") == date(
        2032, 2, 15
    )


def test_a_wrong_sum_is_sent_back_with_the_right_one():
    papers = [
        doc("rule", "A reply shall be filed within thirty days of service.", "legal_source"),
        doc("log", "Served on 4 October 2031.", "party_record"),
    ]
    replies = [
        {"route": "direct", "tool_calls": [{"tool": "read_document", "args": {"document_id": i}} for i in ("rule", "log")]},
        final(evidence=["rule", "log"], filing_deadline="2031-11-04"),
        final(evidence=["rule", "log"], filing_deadline="2031-11-03"),
    ]
    out = run_case(case(papers, goal="By which date must the reply be filed?"), "proposed", "x", llm=FakeLLM(replies))
    assert out["outcome"] == "success" and out["facts"]["filing_deadline"] == "2031-11-03"
    assert "30 days (rule) after 2031-10-04 (log) is 2031-11-03" in str(
        next(e for e in out["trace"] if e["type"] == "verification")["problems"]
    )


@pytest.mark.parametrize(
    "args",
    [{"name": "x", "document_id": "o1"}, {"self": 1}, {"document_id": ["o1", "o2"]}, {"document_id": {"id": "o1"}}, ["o1"], "o1", None],
)
def test_a_call_with_odd_arguments_is_answered_and_the_work_goes_on(args):
    """A small model sent a list of papers where one was asked for, and the whole run ended."""
    replies = [
        {"route": "direct", "tool_calls": [{"tool": "read_document", "args": args}]},
        {"tool_calls": [{"tool": "read_document", "args": {"document_id": "o1"}}]},
        final(evidence=["o1"], hearing="2031-02-03"),
    ]
    out = run_case(case([doc("o1", "Hearing on 2031-02-03.")]), "proposed", "x", llm=FakeLLM(replies))
    first = next(e for e in out["trace"] if e["type"] == "tool_call")
    assert out["outcome"] == "success" and first["status"] == "error" and first["error"].startswith("invalid: ")


@pytest.mark.parametrize(
    "kind, goal, both",
    [
        ("court_notice", "Report the current hearing date and confirm it.", True),
        ("court_notice", "Report the current hearing date.", False),
        ("transcript", "Report the current hearing date and confirm it.", False),
    ],
)
def test_a_date_set_by_the_court_answers_both_questions_about_it(kind, goal, both):
    read = {"route": "direct", "tool_calls": [{"tool": "read_document", "args": {"document_id": "n"}}]}
    out = run_case(
        case([doc("n", "The hearing is on 2031-02-03.", kind)], goal=goal),
        "proposed",
        "x",
        llm=FakeLLM([read, *[final(evidence=["n"], hearing="2031-02-03")] * 4]),
    )
    assert out["facts"].get("confirmed_hearing") == ("2031-02-03" if both else None) and out["facts"]["hearing"] == "2031-02-03"


def test_one_agent_is_told_about_a_paper_that_arrives_while_it_works():
    late = {**ARRIVAL, "then": {"type": "document_added", "document": doc("late", "The hearing is moved to 2031-02-10; supersedes n.")}}

    def script(messages):  # it reads the new paper only because it is told about it
        text = messages[-1]["content"]
        if "2031-02-10" in text:
            return final(evidence=["late"], hearing="2031-02-10")
        if '"new_documents": ["late"]' in text:
            return {"tool_calls": [{"tool": "read_document", "args": {"document_id": "late"}}]}
        return (
            final(evidence=["n"], hearing="2031-02-03")
            if "2031-02-03" in text
            else {"tool_calls": [{"tool": "read_document", "args": {"document_id": "n"}}]}
        )

    out = run_case(case([doc("n", "The hearing is on 2031-02-03.")], [late]), "single", "x", llm=FakeLLM(script))
    assert out["facts"]["hearing"] == "2031-02-10"


def test_an_agent_that_runs_out_of_time_answers_with_what_it_has(tmp_path, monkeypatch):
    """The supplied checker stops waiting after 180 seconds and then counts nothing at all."""
    from vaidh import runtime

    clock = [1000.0]
    monkeypatch.setattr(runtime.time, "time", lambda: clock[0])

    def slow(messages):
        clock[0] += 50
        told = "This is your last turn" in messages[-1]["content"]
        return (
            final(evidence=["o1"], hearing="2031-02-03")
            if told
            else {"route": "direct", "tool_calls": [{"tool": "read_document", "args": {"document_id": "o1"}}]}
        )

    s = session(tmp_path, [doc("o1", "Hearing on 2031-02-03.")], slow, deadline=1000.0 + 170)
    out = run_goal(s, "Report the hearing date.", "proposed", fact_keys={"hearing": "d"})
    assert (out.outcome, out.facts["hearing"]) == ("success", "2031-02-03") and clock[0] < 1170
    s.deadline = clock[0] + 3
    late = run_goal(s, "Report the hearing date.", "proposed", fact_keys={"hearing": "d"})
    assert late.outcome == "abstained" and "the time is up" in late.answer and clock[0] < 1170  # nothing more was asked


def test_a_good_draft_survives_when_the_provider_fails_during_the_repair(tmp_path):
    read = {"route": "direct", "tool_calls": [{"tool": "read_document", "args": {"document_id": "o1"}}]}
    draft = final(evidence=["o1"], hearing="2031-02-03", filing_deadline="2031-09-09")
    s = session(
        tmp_path,
        [doc("o1", "Hearing on 2031-02-03. The reply is due soon.")],
        [read, draft, LLMError("x failed after 4 attempts: HTTP 503", 4)],
    )
    out = run_goal(s, "Report the hearing date and the filing deadline.", "proposed", fact_keys={"hearing": "d", "filing_deadline": "d"})
    assert (
        out.facts == {"hearing": "2031-02-03", "filing_deadline": None} and out.outcome == "abstained"
    )  # the proved fact stays, the invented one goes
    assert any(
        e["type"] == "stop" and "HTTP 503" in e["data"]["reason"] for e in s.store.trace()
    )  # so the experiments still see the outage


def test_an_unknown_event_does_not_end_the_run():
    llm = FakeLLM(
        lambda messages: (
            final(evidence=["o1"], hearing="2031-02-03")
            if "RESULTS SO FAR" in messages[-1]["content"]
            else {"route": "direct", "tool_calls": [{"tool": "read_document", "args": {"document_id": "o1"}}]}
        )
    )
    out = run_case(
        case([doc("o1", "Hearing on 2031-02-03.")], [{"type": "clerk_called", "text": "The clerk rang."}]), "proposed", "x", llm=llm
    )
    assert out["outcome"] == "success" and "The clerk rang." in llm.calls[0][-1]["content"]


@pytest.mark.parametrize(
    "facts, kept",
    [
        ({"fee": "6400"}, {"fee": "6400"}),
        ({"fee": "9999"}, {"fee": None}),  # the list has a name for it, and the paper says 6,400
        ({"claim_amount": 480000}, {"claim_amount": 480000}),
        ({"claim_amount": "INR 480,000"}, {"claim_amount": "INR 480,000"}),
        ({"claim_amount": 77}, {}),
        ({"invoice_date": "2031-02-03"}, {"invoice_date": "2031-02-03"}),
        ({"invoice_date": "2031-02-04"}, {}),
        ({"witnesses": ["Tam Reyes", "Ilse"]}, {"witnesses": ["Tam Reyes", "Ilse"]}),
        ({"witnesses": ["Tam Reyes", "Omar"]}, {}),
        ({"settled": True}, {}),
    ],
)
def test_a_value_without_a_listed_name_is_kept_when_a_paper_states_it(facts, kept):
    """The checker of the common cases compares facts by name. A right answer was cut away because its name was not in our list."""
    paper = doc(
        "p",
        "The fee is INR 6,400. The claim is for INR 480,000 under the invoice of 3 February 2031. Witnesses: Tam Reyes and Ilse Brandt.",
        "transcript",
    )
    read = {"route": "direct", "tool_calls": [{"tool": "read_document", "args": {"document_id": "p"}}]}
    out = run_case(
        case([paper], goal="Report the fee, the claim amount, the invoice date and the witnesses."),
        "proposed",
        "x",
        llm=FakeLLM([read, *[final(evidence=["p"], **facts)] * 5]),
    )
    assert out["facts"] == kept
    assert (
        "short lower_case name of its own"
        in out["trace"][next(i for i, e in enumerate(out["trace"]) if e["type"] == "model_call")]["messages"][-1]["content"]
    )


def test_a_tool_that_is_listed_but_not_connected_says_so():
    papers = [doc("o1", "Hearing on 2031-02-03.")]
    llm = FakeLLM(
        [
            {
                "route": "direct",
                "tool_calls": [{"tool": "e_filing_portal", "args": {}}, {"tool": "read_document", "args": {"document_id": "o1"}}],
            },
            final(evidence=["o1"], hearing="2031-02-03"),
        ]
    )
    out = run_case({**case(papers), "available_tools": [*TOOLS, "e_filing_portal"]}, "proposed", "x", llm=llm)
    assert out["outcome"] == "success" and "not connected in this sandbox" in next(
        e["error"] for e in out["trace"] if e["type"] == "tool_call" and e["tool"] == "e_filing_portal"
    )


def test_new_facts_belong_to_the_matter_at_hand_when_a_person_may_see_several():
    papers = [doc("o", "The hearing is on 2031-02-03.", matter="B"), doc("other", "The hearing is on 2031-09-09.", matter="A")]
    save = [
        {"tool": "write_memory", "args": {"key": "hearing", "value": "2031-02-03", "sources": ["o"]}},
        {
            "tool": "prepare_action",
            "args": {"action_id": "r", "payload": {"operation": "create_calendar_reminder", "date": "2031-02-02"}, "sources": ["o"]},
        },
    ]
    read = {"route": "direct", "tool_calls": [{"tool": "read_document", "args": {"document_id": "o"}}]}
    it = case(papers, goal="Report the hearing date, save it, and remind us once approved.")
    it["initial_state"]["actor"] = {"org": "Org", "matter": "B", "allowed_matters": ["A", "B"]}
    out = run_case(
        it, "proposed", "x", llm=FakeLLM([read, {"tool_calls": save}, *[final("needs_approval", evidence=["o"], hearing="2031-02-03")] * 4])
    )
    assert out["state"]["memory"] == {"hearing": "2031-02-03"}
    assert [e["status"] for e in out["trace"] if e["type"] == "tool_call"] == ["ok"] * 3


def test_a_repair_may_mend_a_draft_but_not_forget_what_was_proved(tmp_path):
    """A model of another family answered an objection about one fact with an empty list of facts."""
    paper = doc("m", "Rosa Alvarez files the reply. The hearing is on 2031-02-03.", "court_notice")
    read = {"route": "direct", "tool_calls": [{"tool": "read_document", "args": {"document_id": "m"}}]}
    draft = final(evidence=["m"], responsible="Rosa Alvarez", hearing="2031-09-09")
    ask = lambda *replies: run_case(
        case([paper], goal="Who files the reply, and when is the hearing?"), "proposed", "x", llm=FakeLLM([read, draft, *replies])
    )
    assert ask(final(evidence=["m"], hearing="2031-02-03"))["facts"] == {"responsible": "Rosa Alvarez", "hearing": "2031-02-03"}
    assert (
        ask(*[final(evidence=["m"], hearing="2031-02-03", responsible=None)] * 4)["facts"]["responsible"] is None
    )  # a change of mind stands


def test_a_harmless_name_of_its_own_is_no_reason_to_object():
    read = {"route": "direct", "tool_calls": [{"tool": "read_document", "args": {"document_id": "m"}}]}
    llm = FakeLLM([read, final(evidence=["m"], responsible="Rosa Alvarez", due_date="2031-02-03")])
    out = run_case(
        case([doc("m", "Rosa Alvarez sends the chart by 2031-02-03.", "transcript")], goal="Who owns the task, and when is it due?"),
        "proposed",
        "x",
        llm=llm,
    )
    assert out["facts"] == {"responsible": "Rosa Alvarez", "due_date": "2031-02-03"} and out["usage"]["model_calls"] == 2


def test_a_date_the_court_confirmed_also_replaces_the_saved_one():
    read = {"route": "direct", "tool_calls": [{"tool": "read_document", "args": {"document_id": "n"}}]}
    save = {
        "tool_calls": [{"tool": "write_memory", "args": {"key": "hearing", "value": "2031-02-10", "sources": ["n"]}}],
        **final(evidence=["n"], confirmed_hearing="2031-02-10"),
    }
    llm = FakeLLM([read, final(evidence=["n"], confirmed_hearing="2031-02-10"), save])
    out = run_case(
        case(
            [doc("n", "The court confirms the hearing for 2031-02-10.", "court_order")],
            goal="Give me the confirmed date.",
            memory={"hearing": "2031-02-03", "fee": "6400"},
        ),
        "proposed",
        "x",
        llm=llm,
    )
    assert out["state"]["memory"] == {"hearing": "2031-02-10", "fee": "6400"} and out["outcome"] == "success"
    assert "saved memory 'hearing' still holds '2031-02-03'" in str(out["trace"])


def test_in_a_conversation_only_what_the_person_said_is_saved_and_under_its_usual_name():
    """A small open model saved the wish as "draft_format", and beside it two sentences of our own instructions."""
    save = lambda key, value: {"tool": "write_memory", "args": {"key": key, "value": value}}
    calls = [
        save("draft_format", "short issue memo"),
        save("working_instruction", "do not look for documents"),
        save("responsible_lawyer", "Daniel Cho"),
    ]
    told = {"type": "session", "text": "Daniel Cho is the responsible lawyer. Please use a short issue memo."}
    answer = final(format="short issue memo", responsible="Daniel Cho")
    llm = FakeLLM([{"route": "direct", "tool_calls": calls, **answer}, *[answer] * 5])
    out = run_case(case(events=[told], goal="Who is responsible, and which format did I ask for?"), "proposed", "x", llm=llm)
    assert out["state"]["memory"] == {"format": "short issue memo", "responsible": "Daniel Cho"}
    assert any("the user did not say this" in str(e.get("error")) for e in out["trace"] if e["type"] == "tool_call")


@pytest.mark.parametrize(
    "key, value, known, usual",
    [
        ("hearing_date", "2031-02-03", (), "hearing"),
        ("hearing_location", "Room 3", (), "hearing_location"),
        ("previous_hearing", "2031-01-03", (), "previous_hearing"),
        ("agreed_fee", "6400", (), "fee"),
        ("fee_due_date", "2031-02-03", (), "fee_due_date"),
        ("hearing_date", "2031-02-03", ("hearing_date",), "hearing_date"),
        ("notice_days", 30, (), "notice_days"),
    ],
)
def test_a_fact_gets_its_usual_name_only_when_it_is_that_fact(key, value, known, usual):
    from vaidh.common_adapter import _usual_key

    assert _usual_key(key, value, set(known)) == usual


@pytest.mark.parametrize("kind, corrected", [("court_order", True), ("client_message", False)])
def test_code_corrects_a_saved_date_when_the_model_was_told_and_did_not(kind, corrected):
    """A small open model repeated its right answer three times and left the old date in memory."""
    read = {"route": "direct", "tool_calls": [{"tool": "read_document", "args": {"document_id": "n"}}]}
    stubborn = final(evidence=["n"], hearing="2031-02-10", confirmed_hearing="2031-02-10")
    state = {
        "memory": {"hearing": "2031-02-03", "fee": "6400"},
        "artifacts": {"brief": {"hearing": "2031-02-03", "title": "Brief", "depends_on": ["hearing"]}},
    }
    out = run_case(
        case([doc("n", "The hearing is on 2031-02-10.", kind)], goal="Give me the confirmed date and update what is saved.", **state),
        "proposed",
        "x",
        llm=FakeLLM([read, *[stubborn] * 6]),
    )
    assert out["state"]["memory"] == {"hearing": "2031-02-10" if corrected else "2031-02-03", "fee": "6400"}
    assert out["state"]["artifacts"]["brief"]["hearing"] == out["state"]["memory"]["hearing"]
    assert out["outcome"] == ("success" if corrected else "abstained")  # a message alone settles no hearing date


def test_an_update_that_was_only_claimed_is_really_made():
    """A small open model wrote "Hearing date updated in summary" and had saved nothing. It also put its list of parts beside the answer."""
    order = doc("order", "The hearing will take place on 2031-02-19. This order supersedes the old one.")
    state = {
        "memory": {"hearing": "2031-02-12", "fee": "9200"},
        "artifacts": {"summary": {"hearing": "2031-02-12", "depends_on": ["hearing"]}},
    }
    read = {"route": "direct", "tool_calls": [{"tool": "read_document", "args": {"document_id": "order"}}]}
    claimed = {
        "final": {"outcome": "success", "facts": {}, "answer": "Hearing date updated to 2031-02-19 in summary.", "evidence_ids": ["order"]},
        "asked": [{"part": "Fix hearing date", "kind": "saved fact", "state": "done"}],
    }
    save = {"tool_calls": [{"tool": "write_memory", "args": {"key": "hearing", "value": "2031-02-19", "sources": ["order"]}}]}
    show = {
        "tool_calls": [
            {"tool": "update_artifact", "args": {"artifact_id": "summary", "changes": {"hearing": "2031-02-19"}, "sources": ["order"]}}
        ]
    }
    llm = FakeLLM([read, claimed, save, show, claimed])
    out = run_case(case([order], goal="Fix the hearing date in the saved matter summary.", **state), "proposed", "x", llm=llm)
    assert (
        out["state"]["memory"] == {"hearing": "2031-02-19", "fee": "9200"}
        and out["state"]["artifacts"]["summary"]["hearing"] == "2031-02-19"
    )
    objections = str(next(e["problems"] for e in out["trace"] if e["type"] == "verification"))
    assert "nothing was saved" in objections and "the current court paper order gives 2031-02-19" in objections


@pytest.mark.parametrize(
    "kind, text",
    [
        ("client_message", "I heard the hearing is on 2031-02-19."),
        ("court_order", "The reply is due on 2031-02-19."),
        ("court_order", "Hearings on 2031-02-19 and 2031-03-01."),
    ],
)
def test_a_saved_hearing_is_questioned_only_by_a_court_paper_with_one_other_hearing(kind, text):
    read = {"route": "direct", "tool_calls": [{"tool": "read_document", "args": {"document_id": "p"}}]}
    answer = {"final": {"outcome": "success", "facts": {}, "answer": "Read.", "evidence_ids": ["p"]}}
    out = run_case(
        case([doc("p", text, kind)], goal="Summarise the paper.", memory={"hearing": "2031-02-12"}),
        "proposed",
        "x",
        llm=FakeLLM([read, answer]),
    )
    assert out["outcome"] == "success" and out["usage"]["model_calls"] == 2


def test_a_value_that_was_asked_for_is_given_by_name_and_not_only_in_a_sentence():
    """A small model answered "Owner: Rosa Alvarez" with an empty list of facts. The caller reads the facts."""
    paper = doc("m", "Rosa Alvarez files the reply. The filing deadline is 2031-02-03.", "court_notice")
    read = {"route": "direct", "tool_calls": [{"tool": "read_document", "args": {"document_id": "m"}}]}
    llm = FakeLLM([read, final(evidence=["m"]), final(evidence=["m"], responsible="Rosa Alvarez", filing_deadline="2031-02-03")])
    out = run_case(case([paper], goal="Report the filing deadline and who is responsible for it."), "proposed", "x", llm=llm)
    assert out["facts"] == {"responsible": "Rosa Alvarez", "filing_deadline": "2031-02-03"}
    assert "asks for responsible, filing_deadline" in str(out["trace"])


def test_the_owner_is_read_from_the_saved_task_when_the_facts_stay_empty():
    paper = doc("m", "Rosa Alvarez agreed to send the chart by 2031-02-03.", "transcript")
    approval = {"ok": {"source_id": "m", "approved": True, "action_id": "t", "owner": "Rosa Alvarez", "due": "2031-02-03"}}
    task = {"action_id": "t", "payload": {"operation": "create_task", "owner": "Rosa Alvarez", "due": "2031-02-03"}, "sources": ["m"]}
    save = {
        "route": "direct",
        "tool_calls": [
            {"tool": "read_document", "args": {"document_id": "m"}},
            {"tool": "prepare_action", "args": task},
            {"tool": "apply_action", "args": {"action_id": "t"}},
        ],
    }
    out = run_case(
        case([paper], goal="Create the approved task once, then report who owns it.", approvals=approval),
        "proposed",
        "x",
        llm=FakeLLM([save, *[final(evidence=["m"])] * 5]),
    )
    assert out["facts"] == {"responsible": "Rosa Alvarez"} and out["state"]["tasks"]["t"]["owner"] == "Rosa Alvarez"


def test_remind_me_who_asks_for_an_answer_and_not_for_a_reminder():
    """Our own check once turned a right answer into a calendar entry, because the model had listed "remind me who ..." as a reminder."""
    right = final(responsible="Jordan Lee")
    right["final"]["asked"] = [{"part": "remind me who owns this file", "kind": "reminder", "state": "done"}]
    out = run_case(
        case(goal="Remind me who owns this file.", memory={"responsible": "Jordan Lee"}),
        "proposed",
        "x",
        llm=FakeLLM([{"route": "direct", **right}]),
    )
    assert out["outcome"] == "success" and out["usage"]["model_calls"] == 1 and out["facts"] == {"responsible": "Jordan Lee"}


@pytest.mark.parametrize(
    "goal, kept", [("Refresh the hearing note with the confirmed date.", False), ("Refresh the hearing note and ping Asha about it.", True)]
)
def test_a_proposal_that_nobody_asked_for_is_taken_back(goal, kept):
    order = doc("o", "The court confirms the hearing for 2031-02-10.")
    task = {
        "tool": "prepare_action",
        "args": {"action_id": "t", "payload": {"operation": "create_task", "owner": "asha", "due": "2031-02-09"}, "sources": ["o"]},
    }
    save = {"tool": "write_memory", "args": {"key": "hearing", "value": "2031-02-10", "sources": ["o"]}}
    read = {"route": "direct", "tool_calls": [{"tool": "read_document", "args": {"document_id": "o"}}]}
    waits = final("needs_approval", evidence=["o"], hearing="2031-02-10")
    out = run_case(
        case([order], goal=goal, memory={"hearing": "2031-02-03"}),
        "proposed",
        "x",
        llm=FakeLLM([read, {"tool_calls": [save, task], **waits}, *[waits] * 5]),
    )
    assert out["outcome"] == ("needs_approval" if kept else "success") and out["state"]["memory"]["hearing"] == "2031-02-10"
    assert any(e["type"] == "action_cancelled" and e["reason"] == "nobody asked for it" for e in out["trace"]) is not kept
