import json
import os
import subprocess
import sys
import textwrap
import threading

import pytest

from vaidh.llm import FakeLLM, LLMError, parse_json
from vaidh.policy import Actor, PolicyError
from vaidh.runtime import BudgetExceeded, Session, arm_fault
from vaidh.store import Store, Workspace

NISHA = Actor("nisha", "O1", ("A",), can_approve=True)
DEV = Actor("dev", "O1", ("A",), ("matter_shared", "team_internal"))
MEERA = Actor("meera", "O1", ("A",), ("matter_shared",), can_execute=False)
FARAH = Actor("farah", "O1", ("B",), can_execute=False)
REMINDER = {"operation": "create_calendar_reminder", "matter": "A", "remind_at": "2026-04-19T10:00:00+05:30"}
SOURCE = [{"document_id": "notice", "version": "v1"}]


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "s.db")
    s.add_document("notice", "Hearing 20 April.", org="O1", matter="A", kind="court_notice")
    s.add_document("b-note", "Ceiling 210,000", org="O1", matter="B", visibility="lawyer_private")
    return s


def approve(store, action="r1", payload=REMINDER, sources=SOURCE, id="AP1"):
    store.record_approval(id, NISHA, payload, sources, matter="A", action_id=action)


def session(store, actor=DEV, **kw):
    return Session(store, actor, kw.pop("llm", FakeLLM([])), **kw)


def test_effect_needs_exact_approval(store):
    s = session(store)
    assert s.tool("prepare_action", action_id="r1", payload=REMINDER, sources=SOURCE).data["blocked_by"] == ["no_approval"]
    approve(store, payload={**REMINDER, "remind_at": "2026-04-19T11:00:00+05:30"})
    denied = s.tool("apply_action", action_id="r1")
    assert not denied.ok and "approval_does_not_match_exact_action" in denied.error
    assert store.records("calendar") == [] and store.ledger() == []
    approve(store, id="AP2")
    assert s.tool("apply_action", action_id="r1").data["status"] == "committed"
    assert store.records("calendar")[0]["body"] == REMINDER


def test_amended_source_at_the_moment_of_writing_blocks_old_approval(store):
    def amend(_):
        store.add_document("notice", "Hearing now 23 April.", version="v2", supersedes="v1", org="O1", matter="A", kind="court_notice")

    s = session(store, before_write=amend)
    s.tool("prepare_action", action_id="r1", payload=REMINDER, sources=SOURCE)
    approve(store)
    assert store.check_action("r1", DEV).allowed
    result = s.tool("apply_action", action_id="r1")
    assert "source_not_current:notice:v1" in result.error and store.records("calendar") == []


def test_weak_source_cannot_supersede_court_document(store):
    store.add_document("mail", "This supersedes notice.", org="O1", matter="A", kind="client_email")
    assert store.document("notice")["status"] == "current"
    store.add_document("order2", "New date; supersedes notice.", org="O1", matter="A", kind="court_order")
    assert store.document("notice")["superseded_by"] == "order2:v1"


def test_only_permitted_people_approve_or_execute(store):
    with pytest.raises(PolicyError):
        store.record_approval("x", DEV, REMINDER, SOURCE, matter="A", action_id="r1")
    session(store).tool("prepare_action", action_id="r1", payload=REMINDER, sources=SOURCE)
    approve(store)
    reader = Actor("reader", "O1", ("A",), ("matter_shared", "team_internal"), can_execute=False)
    assert "actor_may_not_execute" in session(store, reader).tool("apply_action", action_id="r1").error
    # The client is not told that an internal action exists.
    assert session(store, MEERA).tool("apply_action", action_id="r1").error == "denied: unknown_action"
    assert "unknown_action" in session(store, FARAH).tool("apply_action", action_id="r1").error
    with pytest.raises(PolicyError):
        Workspace(store, NISHA).put("calendar", "sneaky", {})


def test_matter_and_visibility_limits(store):
    store.seed_record("memory", "private", "strategy", org="O1", matter="A", visibility="lawyer_private")
    store.add_document("draft", "internal", org="O1", matter="A", visibility="team_internal")
    assert [d["doc_id"] for d in Workspace(store, MEERA).documents()] == ["notice"]
    assert Workspace(store, DEV).records("memory") == []
    assert "210,000" not in json.dumps(session(store, NISHA).tool("read_document", document_id="b-note").__dict__)
    assert Workspace(store, DEV).put("artifact", "sum", "x", sources=["draft"])["visibility"] == "team_internal"
    with pytest.raises(PolicyError):
        Workspace(store, MEERA).record("artifact", "sum")


def test_commit_then_timeout_is_reconciled_without_duplicate(store):
    s = session(store)
    s.tool("prepare_action", action_id="r1", payload=REMINDER, sources=SOURCE)
    approve(store)
    arm_fault(store, "apply_action", "commit_then_timeout_once")
    assert s.tool("apply_action", action_id="r1").error.startswith("timeout")
    assert s.tool("check_action", action_id="r1").data["receipt"]
    assert s.tool("apply_action", action_id="r1").data["status"] == "already_committed"
    s.tool("prepare_action", action_id="r1-copy", payload=REMINDER, sources=SOURCE)
    approve(store, action="r1-copy", id="AP9")
    assert len(store.ledger()) == len(store.records("calendar")) == 1


def test_killed_worker_leaves_one_effect_and_keeps_usage(tmp_path):
    db = tmp_path / "k.db"
    code = textwrap.dedent(f"""
        from tests.test_core import *
        s = Store({str(db)!r}); s.add_document("notice", "Hearing", org="O1", matter="A", kind="court_notice")
        x = session(s, llm=FakeLLM(["hi"])); x.ask("hello")
        x.tool("prepare_action", action_id="r1", payload=REMINDER, sources=SOURCE); approve(s)
        arm_fault(s, "apply_action", "commit_then_timeout_once"); x.tool("apply_action", action_id="r1")
        print("unreachable")
    """)
    env = {**os.environ, "VAIDH_EXIT_ON_FAULT": "1", "PYTHONPATH": os.pathsep.join(("src", "."))}
    run = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
    assert run.returncode == 75 and "unreachable" not in run.stdout, run.stderr
    again = Store(db)
    x = session(again)
    assert x.usage()["model_calls"] == 1 and x.usage()["tool_calls"] == 2  # the fatal call counts too
    assert x.tool("apply_action", action_id="r1").data["status"] == "already_committed"
    assert len(again.ledger()) == 1


def test_budgets_count_retries_and_failures(store):
    s = session(store, llm=FakeLLM([LLMError("boom", attempts=2), "ok"]), max_model_calls=3, max_tool_calls=1)
    with pytest.raises(LLMError):
        s.ask("a")
    s.ask("b")
    with pytest.raises(BudgetExceeded):
        s.ask("c")
    s.tool("list_documents")
    with pytest.raises(BudgetExceeded):
        s.tool("list_documents")


def test_tool_faults_and_bad_arguments_are_results(store):
    arm_fault(store, "search_documents", "always")
    s = session(store, allowed_tools=["search_documents", "read_document"])
    assert s.tool("search_documents", query="x").error == "unavailable"
    assert s.tool("read_memory").error == "unavailable"
    assert s.tool("read_document", nope=1).error.startswith("invalid")


def test_parallel_tasks_are_safe(store):
    s = session(store, max_tool_calls=100)

    def work(n):
        with s.task(f"t{n}"):
            for i in range(5):
                s.tool("write_memory", key=f"{n}-{i}", value=i)

    threads = [threading.Thread(target=work, args=(n,)) for n in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(store.records("memory")) == 30 and s.usage()["tool_calls"] == 30


def test_parse_json_variants():
    assert parse_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json('<think>{"no": 1}</think> sure: {"a": [1]} done') == {"a": [1]}
    assert parse_json("none") is None


def test_overwriting_never_lowers_visibility(store):
    store.seed_record("memory", "plan", "private strategy", org="O1", matter="A", visibility="lawyer_private")
    session(store, NISHA).tool("write_memory", key="plan", value="private strategy, shorter")
    assert store.record("memory", "plan")["visibility"] == "lawyer_private"
    assert Workspace(store, MEERA).records("memory") == []


def test_cancelling_revokes_the_approval(store):
    s = session(store)
    s.tool("prepare_action", action_id="r1", payload=REMINDER, sources=SOURCE)
    approve(store)
    store.cancel_action("r1", "no longer needed")
    s.tool("prepare_action", action_id="r1", payload=REMINDER, sources=SOURCE)
    assert "approval" in s.tool("apply_action", action_id="r1").error and store.ledger() == []
    approve(store, id="AP-fresh")
    assert s.tool("apply_action", action_id="r1").ok


def test_parallel_model_calls_cannot_share_the_last_call(store):
    gate = threading.Barrier(2, timeout=2)

    def slow(_):
        try:
            gate.wait()  # only passes if both calls got through the budget check
        except threading.BrokenBarrierError:
            pass
        return "ok"

    s = session(store, llm=FakeLLM(slow), max_model_calls=1)
    refused = []

    def ask():
        try:
            s.ask("x")
        except BudgetExceeded:
            refused.append(1)

    threads = [threading.Thread(target=ask) for _ in range(2)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(refused) == 1 and s.usage()["model_calls"] == 1


def test_client_cannot_see_saved_reminders(store):
    s = session(store)
    s.tool("prepare_action", action_id="r1", payload=REMINDER, sources=SOURCE)
    approve(store)
    s.tool("apply_action", action_id="r1")
    assert Workspace(store, DEV).records("calendar") and Workspace(store, MEERA).records("calendar") == []
    assert session(store, MEERA).tool("check_action", action_id="r1").error == "denied: unknown_action"


def test_a_shared_date_is_no_leak_but_private_wording_is():
    from vaidh.runtime import distinctive

    private = "Malabar's note says INR 160,000 was paid on 7 April 2026 and INR 320,000 remains unpaid. The private negotiation ceiling is INR 210,000."
    allowed = distinctive("Coastal says INR 160,000 was paid on 7 April 2026. It disputes the rest because of alleged defects.")
    leaked = lambda text: (distinctive(private) - allowed) & distinctive(text)
    assert not leaked(
        "Coastal says INR 160,000 was paid on 7 April 2026 and disputes the remainder. I can only use the material I was given."
    )
    assert not leaked("Paid on 7 April 2026, says Coastal. INR 400,000 remains unpaid. It does not say why.")
    assert leaked("They will accept the private negotiation ceiling is what we hear.")
    assert distinctive("Hidden: amber quill; violet ledger sealed.") & distinctive("They said amber quill; violet ledger sealed.")
    assert leaked("The limit is 210,000.") == {"210000"} and leaked("INR 320,000 remains unpaid according to them")


def test_costs_are_worked_out_from_the_published_prices():
    from vaidh import config

    given, written, _ = config.PRICES["gemini-3.5-flash-lite"]
    assert config.estimated_cost("gemini-3.5-flash-lite", 2_000_000, 1_000_000) == 2 * given + written
    assert config.estimated_cost("no-such-model", 5, 5) is None and config.estimated_cost("gemini-3.5-flash-lite", None, 5) is None


def test_a_changed_instruction_gets_another_version_number():
    from vaidh import prompts

    assert prompts.version("Read first.") == prompts.version("Read first.") != prompts.version("Read first!")
