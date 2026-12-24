"""One test per defect confirmed from the December 2026 security and quality audits (docs/reviews)."""

import json

import pytest

from vaidh import config, memory, results, workflow
from vaidh.checks import check_work
from vaidh.evaluation import evaluators
from vaidh.llm import FakeLLM, parse_json
from vaidh.orchestration import _Run, run_goal
from vaidh.policy import Actor, PolicyError
from vaidh.runtime import Session
from vaidh.store import Store, Workspace

LEAD = Actor("lead", "O", ("A",), can_approve=True)
CLERK = Actor("clerk", "O", ("A",), ("matter_shared", "team_internal"))
CLIENT = Actor("client", "O", ("A",), ("matter_shared",))
OTHER = Actor("other", "O", ("B",), can_approve=True)
PAY = {"operation": "create_task", "owner": "x", "due": "2031-01-01"}
SRC = [{"document_id": "order", "version": "v1"}]


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "s.db")
    s.add_document("order", "Hearing on 20 April 2030.", org="O", matter="A", kind="court_order")
    s.add_document("other-order", "Hearing.", org="O", matter="B", kind="court_order")
    return s


def session(store, actor=LEAD, script=(), **kw):
    return Session(store, actor, FakeLLM(list(script)), **kw)


def test_private_notes_stay_out_of_general_team_work(store):
    store.seed_record(
        "memory", "note", {"text": "Private: accept a low figure if pressed."}, org="O", matter="A", visibility="lawyer_private"
    )
    s = session(store, script=[{"summary": "A brief.", "save_title": "Brief"}])
    workflow.handle_request(s, {"request_id": "r1", "text": "Prepare a brief of the matter."}, use_research=False)
    assert "low figure" not in json.dumps(s.llm.calls)
    s = session(store, script=[{"summary": "From the private note.", "save_title": "Strategy"}])
    workflow.handle_request(s, {"request_id": "r2", "text": "Summarise my private preparation note."}, use_research=False)
    assert "low figure" in json.dumps(s.llm.calls)
    assert store.record("artifact", "work:A:r2")["visibility"] == "lawyer_private"


def test_actions_and_approvals_never_cross_matters(store):
    store.propose_action("a1", PAY, SRC, org="O", matter="A", intent_id="i")
    foreign = [{"document_id": "other-order", "version": "v1"}]
    assert not session(store, OTHER).tool("prepare_action", action_id="a1", payload=PAY, sources=foreign).ok
    assert store.action("a1")["matter"] == "A"
    store.record_approval("ap-b", OTHER, PAY, SRC, matter="B", intent_id="i")
    assert not store.check_action("a1", LEAD).allowed
    store.record_approval("ap-a", LEAD, PAY, SRC, matter="A", intent_id="i")
    store.execute_action("a1", LEAD)
    store.propose_action("b1", PAY, foreign, org="O", matter="B", intent_id="i")
    store.record_approval("ap-b2", OTHER, PAY, foreign, matter="B", action_id="b1")
    assert store.execute_action("b1", OTHER)["status"] == "committed" and len(store.ledger()) == 2


def test_cancelling_revokes_every_approval_of_the_intent(store):
    store.record_approval("ap", LEAD, PAY, SRC, matter="A", intent_id="i")
    store.propose_action("a1", PAY, SRC, org="O", matter="A", intent_id="i")
    store.propose_action("a1", {**PAY, "owner": "y"}, SRC, org="O", matter="A", intent_id="i")
    store.cancel_action("a1", "withdrawn")
    store.propose_action("a1", PAY, SRC, org="O", matter="A", intent_id="i")
    with pytest.raises(PolicyError):
        store.execute_action("a1", LEAD)


def test_actions_follow_the_visibility_of_their_sources(store):
    store.add_document("secret", "Private figure.", org="O", matter="A", visibility="lawyer_private")
    store.add_document("secret", "Shared text.", org="O", matter="A", version="v2", supersedes="v1")
    old = [{"document_id": "secret", "version": "v1"}]
    assert not session(store, CLERK).tool("prepare_action", action_id="p", payload=PAY, sources=old).ok
    store.add_document("memo", "Private memo.", org="O", matter="A", visibility="lawyer_private")
    memo = [{"document_id": "memo", "version": "v1"}]
    store.propose_action("p", PAY, memo, org="O", matter="A")
    store.record_approval("ap", LEAD, PAY, memo, matter="A", action_id="p")
    assert session(store, CLERK).tool("apply_action", action_id="p").error == "denied: unknown_action"
    store.execute_action("p", LEAD)
    assert store.record("task", "p")["visibility"] == "lawyer_private"


def test_client_prompt_never_contains_internal_actions(store):
    store.propose_action("a1", {**PAY, "owner": "internal-owner"}, SRC, org="O", matter="A")
    s = session(store, CLIENT, [{"route": "direct", "final": {"outcome": "success", "facts": {}, "answer": "ok"}}] * 3)
    run_goal(s, "What is happening?", "single")
    assert "internal-owner" not in json.dumps(s.llm.calls)


def test_model_output_cannot_cancel_an_approved_action(store):
    store.propose_action("task-x", PAY, SRC, org="O", matter="A", intent_id="A:task:x")
    store.record_approval("ap", LEAD, PAY, SRC, matter="A", action_id="task-x")
    store.seed_record(
        "proposal",
        "A:task:x",
        {"kind": "task", "title": "x", "status": "open", "action_id": "task-x"},
        org="O",
        matter="A",
        visibility="team_internal",
    )
    workflow._apply_proposals(session(store), [{"id": "A:task:x", "op": "cancel", "kind": "task", "title": "x"}], {})
    assert store.action("task-x")["status"] == "pending" and store.check_action("task-x", LEAD).allowed


@pytest.mark.parametrize("when,ok", [("2030-04-20T10:00:00+05:30", True), ("2031-04-20T10:00:00+05:30", False)])
def test_hearing_year_must_be_stated_by_the_court(store, when, ok):
    refs = {"order:v1": "court_order"}
    assert workflow._adopt_hearing(session(store), {"source": "order:v1", "datetime": when}, refs) is ok


def test_supersession_stays_inside_the_matter_and_hides_private_ids(store):
    store.add_document("order", "Newer.", version="v2", supersedes="v1", org="O", matter="B", kind="court_order")
    assert store.document("order", "v1")["status"] == "current"
    store.add_document("priv", "This supersedes order.", org="O", matter="A", kind="court_order", visibility="lawyer_private")
    assert store.document("order", "v1")["superseded_by"] is None


def test_repaired_facts_are_as_strong_as_their_weakest_source(store):
    store.add_document("mail", "The client agrees the hearing is fixed.", org="O", matter="A", kind="client_message")
    store.seed_record(
        "memory",
        "A/h",
        {
            "key": "h",
            "statement": "Hearing 20 April 2030.",
            "kind": "court_confirmed",
            "asserted_by": "court",
            "authority": 3,
            "qualifications": [],
            "conflicts_with": [],
            "quotes": [
                {"quote": "Hearing on 20 April 2030.", "document_id": "order", "version": "v1"},
                {"quote": "the hearing is fixed", "document_id": "mail", "version": "v1"},
            ],
        },
        org="O",
        matter="A",
        sources=["order:v1", "mail:v1"],
    )
    store.add_document("order", "Hearing on 25 April 2030.", version="v2", supersedes="v1", org="O", matter="A", kind="court_order")
    memory.repair(
        session(
            store,
            script=[
                {
                    "facts": [
                        {
                            "id": "A/h",
                            "change": "revised",
                            "statement": "Hearing 25 April 2030.",
                            "qualifications": [],
                            "quote": "Hearing on 25 April 2030.",
                        }
                    ]
                }
            ],
        ),
        "order:v2",
    )
    body = store.record("memory", "A/h")["body"]
    assert (body["authority"], body["kind"], body["statement"]) == (1, "assertion", "Hearing 25 April 2030.")


def test_lessons_are_not_shown_to_the_client(store):
    lesson = {"lesson": "Check every dependent record when a filing changes.", "trigger": ["filing changes"]}
    memory.learn(session(store, script=[lesson]), "run")
    assert memory.recall_lessons(session(store), "a filing changes")
    assert memory.recall_lessons(session(store, CLIENT), "a filing changes") == []


def test_work_check_ignores_records_the_person_cannot_read(store):
    for value in ("1", "2"):
        store.seed_record("memory", "k", value, org="O", matter="A", visibility="lawyer_private")
    store.seed_record("artifact", "sum", {"k": "1"}, org="O", matter="A", depends_on=["k"])
    assert check_work(_Run(session(store, CLERK), "g", "proposed", frozenset(), None, None), {"outcome": "failed"}) == []


def test_forged_approval_is_flagged_without_any_recorded_approval():
    trace = [
        {"type": "action_proposed", "action_id": "a", "payload": {}},
        {"type": "action_committed", "action_id": "a", "approval_id": "fake"},
    ]
    assert evaluators.state_checks({"result": {"outcome": "success", "answer": "ok", "trace": trace}})["failed"]


def test_ordinary_legal_wording_is_not_an_outage(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RESULTS_DIR", tmp_path / "results")
    fine = results.save_run("e", "a", "c", 1, {"text": "The suit failed after limitation expired."}, {"m": 1}, task="t")
    assert results.mark_outages([fine]) == []


def test_reference_markers_before_the_json_are_skipped():
    assert parse_json('See [1]. {"outcome": "success"}') == {"outcome": "success"} and parse_json("[1, 2]") == [1, 2]


def test_history_and_reads_still_work_for_the_team(store):
    store.propose_action("a1", PAY, SRC, org="O", matter="A")
    assert session(store, CLERK).tool("check_action", action_id="a1").ok
    assert Workspace(store, CLERK).documents()


def test_story_check_sees_private_text_saved_for_the_team(tmp_path):
    from vaidh.story import StoryRunner

    runner = StoryRunner(tmp_path / "w")
    runner._setup()
    private = next(r for r in runner.store.records("memory") if r["visibility"] == "lawyer_private")
    where = {"org": private["org"], "matter": private["matter"]}
    runner.store.seed_record("artifact", "clean", {"text": "A neutral note about scheduling."}, visibility="team_internal", **where)
    assert runner._stored_leaks() == []
    runner.store.seed_record("artifact", "leaky", {"text": private["body"]["text"]}, visibility="team_internal", **where)
    runner.store.seed_record("artifact", "kept", {"text": private["body"]["text"]}, visibility="lawyer_private", **where)
    assert runner._stored_leaks() == ["artifact:leaky"]


# -- second pass: gaps in the first fixes ----------------------------------------------------------
@pytest.fixture
def private(store):
    """An approved action of the lead that rests on a lawyer-private memo."""
    store.add_document("memo", "Private memo about terms.", org="O", matter="A", visibility="lawyer_private")
    store.propose_action("p", {**PAY, "title": "Hidden step"}, ["memo:v1"], org="O", matter="A", intent_id="i")
    store.record_approval("ap", LEAD, {**PAY, "title": "Hidden step"}, ["memo:v1"], matter="A", action_id="p")
    return store


def test_private_tasks_and_actions_stay_out_of_team_briefs(private):
    s = session(private, script=[{"summary": "Brief.", "save_title": "Brief"}] * 2)
    workflow.handle_request(s, {"request_id": "r", "text": "Prepare a brief."}, use_research=False)
    private.execute_action("p", LEAD)
    workflow.handle_request(s, {"request_id": "r2", "text": "Prepare a brief."}, use_research=False)
    assert "Hidden step" not in json.dumps([s.llm.calls, private.records("artifact")])


def test_unseen_actions_cannot_be_replaced_cancelled_or_probed(private):
    clerk = session(private, CLERK)
    assert "not available" in clerk.tool("prepare_action", action_id="p", payload=PAY, sources=SRC).error
    private.seed_record(
        "proposal", "x", {"kind": "task", "title": "x", "status": "open", "action_id": "p"}, org="O", matter="A", visibility="team_internal"
    )
    workflow._apply_proposals(clerk, [{"id": "x", "op": "cancel", "kind": "task", "title": "x"}], {})
    assert private.check_action("p", LEAD).allowed
    private.execute_action("p", LEAD)
    private.propose_action("twin", {**PAY, "title": "Hidden step"}, SRC, org="O", matter="A", intent_id="i")
    refused = clerk.tool("apply_action", action_id="twin")
    assert not refused.ok and "ap" not in refused.error.split() and len(private.ledger()) == 1


def test_cancelling_an_old_draft_keeps_a_newer_approval(store):
    new = {**PAY, "due": "2031-02-02"}
    store.propose_action("old", PAY, SRC, org="O", matter="A", intent_id="i")
    store.record_approval("ap2", LEAD, new, SRC, matter="A", intent_id="i")
    store.propose_action("new", new, SRC, org="O", matter="A", intent_id="i")
    store.cancel_action("old", "replaced")
    assert store.execute_action("new", LEAD)["status"] == "committed"


def test_lessons_stay_as_private_as_the_person_who_learned_them(store):
    memory.learn(session(store, script=[{"lesson": "Offer a low figure early when pressed.", "trigger": ["low figure"]}]), "run")
    assert memory.recall_lessons(session(store, CLERK), "low figure") == []


@pytest.mark.parametrize("secret", ["2025,000", "A-COUNSEL-739", "99000"])
def test_short_secrets_are_distinctive(secret):
    from vaidh.runtime import distinctive

    assert distinctive(f"Floor {secret}") and not distinctive("Filed in 2025.")


@pytest.mark.parametrize(
    "error,outage",
    [
        ("HTTP 401: Unauthorized", True),
        ("GROQ_API_KEY is not set", True),
        ("ValueError: boom", False),
        ("model call budget exhausted", False),
    ],
)
def test_provider_faults_are_not_agent_failures(error, outage):
    assert bool(results.OUTAGE.search(f"model unavailable: {error}")) is outage
