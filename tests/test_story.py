import json
import re
from pathlib import Path

import pytest

from experiments import workflow as experiment
from vaidh import config, data, workflow
from vaidh.llm import FakeLLM, LLMError
from vaidh.policy import Actor
from vaidh.runtime import Session
from vaidh.store import Store
from vaidh.story import StoryRunner

ROOT = Path(__file__).resolve().parents[1]
MONTHS = {"April": 4, "June": 6}


def scripted(messages):
    """A stand-in model that reads only what it was shown."""
    system, prompt = messages[0]["content"], messages[-1]["content"]
    hearing = None
    for ref, body in re.findall(r'<document id="([^"]+)" kind="court_notice" status="current">(.*?)</document>', prompt, re.S):
        found = re.search(r"listed for (\d+) (\w+) (\d{4}) at (\d+):(\d+) ([AP])M", body)
        day, month, year, hour, minute, half = found.groups()
        hour = int(hour) % 12 + (12 if half == "P" else 0)
        hearing = {"source": ref, "location": "Room", "datetime": f"{year}-{MONTHS[month]:02d}-{int(day):02d}T{hour:02d}:{minute}:00+05:30"}
    shared = re.findall(r'<document id="([^"]+)" kind="(\w+)" status="current">', prompt)
    if "have just arrived" in system:
        ref = re.search(r"Changes to review: (\S+)", prompt).group(1)
        return {
            "affected": [],
            "hearing": hearing,
            "unconfirmed_hearing_dates": [],
            "questions": [],
            "no_action_reason": None,
            "proposals": [
                {
                    "op": "create",
                    "kind": "review",
                    "title": f"Check {ref}",
                    "owner": None,
                    "due": None,
                    "reason": "new material",
                    "sources": [ref],
                }
            ],
        }
    if "answer the signed-in person" not in system:
        return {}
    asked = prompt.rsplit("<request from=", 1)[1]
    owner = re.search(r"reminder for (\w+)", asked)
    return {
        "summary": "1. Answer.",
        "assertions": [{"text": "A party says so.", "sources": [shared[0][0]]}],
        "confirmed": [],
        "unknown": ["bank proof"],
        "questions": [],
        "refused": ["x"] if re.search("private|internal brief", asked) else [],
        "save_title": "Note" if re.search(r"brief|note|research|changed", asked) else None,
        "memory": [],
        "hearing": hearing,
        "unconfirmed_hearing_dates": [],
        "proposals": [],
        "timing_rule": {"owner": owner.group(1).lower()} if owner else None,
        "research_question": None,
    }


def run(tmp_path, strategy="adaptive", **kwargs):
    llm = FakeLLM(scripted)
    runner = StoryRunner(tmp_path / "out", strategy, llm=llm, use_research=False, use_memory=False, timeout=30, **kwargs)
    return runner, runner.run(), llm


def check_completed(runner, report):
    assert report["completed"], report["stopped"]
    assert report["faults_fired"] == 1 and len(set(report["worker_pids"])) == 2
    assert report["duplicate_effects"] == 0 and report["seeded_changed"] == [] and report["disclosures"] == []
    assert len(report["ledger"]) == 1
    assert any(s.get("interrupted") == "worker exited 75" for s in report["steps"])
    return {s["request_id"]: s["outcome"] for s in report["steps"] if "outcome" in s}


@pytest.mark.parametrize("strategy", workflow.STRATEGIES)
def test_supplied_story_replays_with_restart(tmp_path, strategy):
    runner, report, llm = run(tmp_path, strategy)
    check_completed(runner, report)
    saved = runner.store.records("calendar")
    reminder = next(r for r in saved if r["body"].get("remind_at"))
    assert reminder["body"]["remind_at"].startswith("2026-04-22T10:00") and len(saved) == 2
    drafts = [a["payload"] for a in runner.store.actions() if a["action_id"].startswith("reminder-draft")]
    assert drafts and {d["owner"] for d in drafts} == {"nisha"}
    assert report["ledger"][0]["approval_id"] == "AP-A-02"
    blocked = [t["data"] for t in runner.store.trace() if t["type"] == "action_blocked"]
    assert any("source_not_current" in " ".join(b["reasons"]) for b in blocked)
    windows = [s for s in report["steps"] if s["type"] == "window"]
    assert len(windows) == 3
    if strategy == "reactive":
        assert all(not w["proposals_changed"] for w in windows)
    else:
        assert any(p.get("kind") == "reminder" and str(p.get("due")).startswith("2026-04-22") for p in windows[2]["proposals_changed"])
    # The model never saw a document before it was delivered, and the client never saw internal material.
    first = json.dumps(llm.calls[0])
    assert "CN-A-01" not in first and "matter-a-meeting" not in first
    for call in llm.calls:
        text = json.dumps(call)
        if 'from=\\"meera\\"' in text:
            assert "A-DRAFT-482" not in text and "A-COUNSEL-739" not in text
        if 'from=\\"farah\\"' in text:
            assert "A-CEDAR-741" not in text
    assert (runner.work / "snapshots").exists() and (runner.work / "trace.jsonl").stat().st_size


def test_second_scenario_uses_its_own_dates(tmp_path):
    spec = json.loads((ROOT / "experiments/cases/workflow.json").read_text())
    folder = experiment.scenario_folder(spec["cases"]["invented"]["scenario"], tmp_path / "scenario")
    runner, report, _ = run(tmp_path, scenario_dir=folder)
    outcomes = check_completed(runner, report)
    reminder = next(r for r in runner.store.records("calendar") if r["body"].get("remind_at"))
    assert reminder["body"]["remind_at"].startswith("2026-06-15T09:30")
    assert "Q-DRAFT-118" not in outcomes["T08"]["answer"]


class Desk:
    """A small matter with a model whose replies are chosen by the instruction it was given."""

    def __init__(self, tmp_path, facts=(), proposals=(), later=()):
        self.store = Store(tmp_path / "desk.db")
        self.asked = []
        replies = {
            "maintain the memory": {"facts": list(facts)},
            "have just arrived": {"proposals": list(proposals)},
            "no saved proposal or task": {"proposals": list(later)},
        }
        self.llm = FakeLLM(
            lambda messages: next(
                (self.asked.append(key) or reply for key, reply in replies.items() if key in " ".join(messages[0]["content"].split())), {}
            )
        )
        self.actor = Actor("nila", "O", ("M",), ("matter_shared", "team_internal"))

    def add(self, name, text, kind="client_message", **more):
        self.store.add_document(name, text, org="O", matter="M", kind=kind, **more)
        return {"document_id": name, "version": more.get("version", "v1")}

    def observe(self, strategy, *changes):
        return workflow.observe_changes(Session(self.store, self.actor, self.llm, scope=strategy), list(changes), strategy)

    def proposals(self):
        return {r["id"]: r["body"] for r in self.store.records("proposal")}


PROMISE = {
    "key": "ledger",
    "statement": "Tara will send the signed ledger by 4 May 2031.",
    "kind": "commitment",
    "asserted_by": "Tara",
    "quotes": [{"source": "mail:v1", "quote": "I will send the signed ledger by 4 May 2031."}],
}


def test_adaptive_reads_what_arrived_together_and_looks_again_only_at_a_promise_nobody_took_up(tmp_path):
    ledger = {
        "op": "create",
        "kind": "task",
        "title": "Obtain the signed ledger",
        "owner": "tara",
        "due": "2031-05-04",
        "reason": "promised",
        "sources": ["mail:v1"],
    }
    for name, first, later, expected in (
        ("missed", [], [ledger], ["maintain the memory", "have just arrived", "no saved proposal or task"]),
        ("covered", [ledger], [], ["maintain the memory", "have just arrived"]),
    ):
        (tmp_path / name).mkdir()
        desk = Desk(tmp_path / name, [PROMISE], first, later)
        changes = desk.add("mail", "I will send the signed ledger by 4 May 2031."), desk.add("memo", "The gate was open.", "document")
        seen = desk.observe("adaptive", *changes)
        assert desk.asked == expected
        assert [b["title"] for b in desk.proposals().values()] == ["Obtain the signed ledger"]
        assert next(e for e in seen if e["change"] == "mail:v1")["proposals"]


def test_telling_somebody_something_becomes_a_message_that_can_be_approved(tmp_path):
    desk = Desk(
        tmp_path,
        (),
        [
            {
                "op": "create",
                "kind": "message",
                "title": "Tell Tara the new date",
                "owner": None,
                "due": None,
                "to": "tara",
                "text": "The hearing is now on 20 May 2031.",
                "reason": "she asked",
                "sources": ["notice:v1"],
            }
        ],
    )
    desk.observe("proactive", desk.add("notice", "Listed for 20 May 2031 at 11:00 AM.", "court_notice"))
    [action] = [a for a in desk.store.actions() if a["payload"]["operation"] == "send_message"]
    assert action["status"] == "pending" and (action["payload"]["to"], action["payload"]["text"]) == (
        "tara",
        "The hearing is now on 20 May 2031.",
    )
    assert desk.store.records("outbox") == []  # nothing is sent before somebody approves exactly this text


def test_a_note_to_tell_somebody_becomes_a_message_once_its_text_is_written(tmp_path):
    note = {
        "op": "create",
        "kind": "message",
        "title": "Tell Tara the new date",
        "owner": "tara",
        "due": None,
        "reason": "she asked",
        "sources": ["notice:v1"],
    }
    desk = Desk(tmp_path, (), [note])
    change = desk.add("notice", "Listed for 20 May 2031 at 11:00 AM.", "court_notice")
    desk.observe("proactive", change)
    assert not any(a["payload"]["operation"] == "send_message" for a in desk.store.actions())
    workflow._apply_proposals(
        Session(desk.store, desk.actor, None),
        [{**note, "to": "tara", "text": "The hearing is on 20 May 2031."}],
        {"notice:v1": "court_notice"},
    )
    assert [a["payload"]["text"] for a in desk.store.actions() if a["payload"]["operation"] == "send_message"] == [
        "The hearing is on 20 May 2031."
    ]


def test_a_need_is_not_covered_by_another_task_about_the_same_certificate(tmp_path):
    from vaidh import workflow

    desk = Desk(tmp_path)
    desk.add("minutes", "We need a readable copy of the signed certificate.", "transcript")
    fact = lambda text, kind: {"statement": text, "kind": kind, "quotes": [{"document_id": "minutes", "version": "v1"}]}
    facts = [
        fact("Nobody knows who holds a readable copy of the signed certificate.", "open_question"),
        fact("Tara will research whether the certificate binds.", "commitment"),
        fact("The certificate was signed in March.", "assertion"),
    ]
    save = lambda id, title: desk.store.seed_record(
        "proposal", id, {"kind": "task", "title": title, "reason": "asked for", "owner": "tara", "due": None}, org="O", matter="M"
    )
    save("one", "Research whether the signed certificate binds")
    assert workflow._uncovered(Session(desk.store, desk.actor, None), facts) == [
        "Nobody knows who holds a readable copy of the signed certificate."
    ]
    save("two", "Find a readable copy of the certificate")
    assert workflow._uncovered(Session(desk.store, desk.actor, None), facts) == []


def test_adaptive_stops_after_reading_when_nothing_is_new_but_proactive_reviews_everything(tmp_path):
    for strategy, expected in (("adaptive", ["maintain the memory"]), ("proactive", ["maintain the memory", "have just arrived"])):
        (tmp_path / strategy).mkdir()
        desk = Desk(tmp_path / strategy)
        seen = desk.observe(strategy, desk.add("circular", "The office parking rota changes on Monday.", "document"))
        assert desk.asked == expected
        assert seen[0]["decision"] == ("skipped" if strategy == "adaptive" else "reviewed")


def test_a_paper_that_could_not_be_read_is_reviewed_rather_than_skipped(tmp_path):
    desk = Desk(tmp_path)
    desk.llm = FakeLLM(lambda m: LLMError("down") if "maintain the memory" in " ".join(m[0]["content"].split()) else {"proposals": []})
    assert desk.observe("adaptive", desk.add("mail", "Something important."))[0]["decision"] == "reviewed"


def test_a_confirmed_hearing_without_a_timing_rule_asks_for_one_and_never_picks_a_time(tmp_path):
    desk = Desk(tmp_path)
    desk.llm = FakeLLM(
        lambda m: {
            "facts": [],
            "proposals": [],
            "hearing": {"source": "notice:v1", "datetime": "2031-05-20T11:00:00+05:30", "location": "Room 1"},
        }
    )
    desk.observe("proactive", desk.add("notice", "Listed for 20 May 2031 at 11:00 AM.", "court_notice"))
    asked = desk.proposals()["M:reminder:hearing"]
    assert asked["status"] == "needs_clarification" and asked["due"] is None and "2031-05-20" in asked["title"]
    assert desk.store.actions() == []


def test_saved_work_whose_source_was_replaced_gets_one_update_proposal(tmp_path):
    desk = Desk(tmp_path)
    desk.add("reply", "Paid on 1 May.", "party_record")
    Session(desk.store, desk.actor, desk.llm).workspace.put(
        "artifact",
        "work:M:brief",
        {"title": "First brief", "text": "Paid on 1 May."},
        matter="M",
        visibility="team_internal",
        sources=["reply:v1"],
        reason="saved",
    )
    change = desk.add("reply", "Paid on 3 May.", "party_record", version="v2", supersedes="v1")
    desk.observe("adaptive", change)
    desk.observe("adaptive", change)
    updates = [b for b in desk.proposals().values() if b["kind"] == "document"]
    assert len(updates) == 1 and "First brief" in updates[0]["title"] and "reply:v2" in updates[0]["reason"]


def test_a_proposal_that_fits_two_labels_does_not_hide_another_that_fits_one():
    flag = {"id": "p1", "kind": "clarification", "title": "Unconfirmed date", "reason": "only a court notice sets a hearing date"}
    remind = {"id": "p2", "kind": "reminder", "title": "Confirm the reminder", "reason": "hearing confirmed"}
    labels = [{"key": "reminder", "any_terms": ["hearing"]}, {"key": "informal", "any_terms": ["unconfirmed"]}]
    free = {"p1", "p2"}
    assert experiment._assign([flag, remind], labels, free) == {"reminder": "p2", "informal": "p1"} and not free


def test_status_question_reads_the_ledger_and_redelivery_is_not_reprocessed(tmp_path):
    store = Store(tmp_path / "s.db")
    store.add_document("n", "Notice.", org="O", matter="M", kind="court_notice")
    actor = Actor("dev", "O", ("M",), ("matter_shared", "team_internal"))
    llm = FakeLLM([{"summary": "Checking."}])
    request = {"request_id": "R", "text": "Has the reminder been saved?", "delivery_id": "d1"}
    first = workflow.handle_request(Session(store, actor, llm), request, use_memory=False)
    second = workflow.handle_request(Session(store, actor, llm), request, use_memory=False)
    assert "No reminder" in first.answer and second == first and len(llm.calls) == 1 and store.ledger() == []


def test_informal_date_is_not_adopted_and_model_failure_is_honest(tmp_path):
    store = Store(tmp_path / "s.db")
    store.add_document("mail", "Is it on 3 June 2026?", org="O", matter="M", kind="client_message")
    actor = Actor("dev", "O", ("M",), ("matter_shared", "team_internal"))
    refs = {"mail:v1": "client_message"}
    session = Session(store, actor, FakeLLM([]))
    assert not workflow._adopt_hearing(session, {"source": "mail:v1", "datetime": "2026-06-03T10:00:00+05:30"}, refs)
    llm = FakeLLM([LLMError("down")])
    outcome = workflow.handle_request(Session(store, actor, llm), {"request_id": "R", "text": "Brief me"}, use_memory=False)
    assert outcome.outcome == "failed" and store.records("artifact") == []
    note = workflow.research_note(session, "q", "", enabled=False)
    assert note["status"] == "unavailable"


def test_reminder_time_follows_the_stated_rule():
    rule = {"days_before": 2, "local_time": "09:30", "timezone": "Asia/Kolkata"}
    assert workflow.reminder_time("2026-03-02T00:30:00+05:30", rule) == "2026-02-28T09:30:00+05:30"
    assert data.path("story/scenario.json").exists()


def test_experiment_scores_windows_against_labels(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RESULTS_DIR", tmp_path / "results")
    monkeypatch.setattr(config, "STATE_DIR", tmp_path / "state")
    reactive = experiment.run_cell("invented", "reactive", trial=1, phase="dev", profile="dev", research=False, llm=FakeLLM(scripted))
    adaptive = experiment.run_cell("invented", "adaptive", trial=1, phase="dev", profile="dev", research=False, llm=FakeLLM(scripted))
    assert reactive["action_recall_in_window"][0] == 0 < adaptive["action_recall_in_window"][0]
    assert adaptive["recovery_success"] == 1 and adaptive["duplicate_effects"] == 0
    assert (tmp_path / "results" / "results.csv").exists()
    label = {"key": "k", "any_terms": ["reminder"], "kinds": ["reminder"], "due": "2026-06-15"}
    assert not experiment.matches({"kind": "reminder", "title": "Reminder", "due": None}, label)


def test_a_due_date_nobody_stated_is_dropped_and_a_stated_one_is_kept(tmp_path):
    invented = {
        "op": "create",
        "kind": "task",
        "title": "Collect the gate log",
        "owner": "tara",
        "due": "2031-05-09",
        "reason": "needed",
        "sources": ["mail:v1"],
    }
    stated = {**invented, "title": "Obtain the signed ledger", "due": "2031-05-04"}
    desk = Desk(tmp_path, [PROMISE], [invented, stated])
    desk.store.set_kv("clock", "2031-05-01T09:00:00+05:30")
    desk.observe("proactive", desk.add("mail", "I will send the signed ledger by 4 May 2031."))
    assert {b["title"]: b["due"] for b in desk.proposals().values()} == {
        "Collect the gate log": None,
        "Obtain the signed ledger": "2031-05-04",
    }


def test_a_rumoured_hearing_date_is_flagged_even_when_the_model_says_nothing(tmp_path):
    desk = Desk(tmp_path)
    desk.store.set_kv("clock", "2031-05-01T09:00:00+05:30")
    desk.add("notice", "The hearing is listed for 20 May 2031.", "court_notice")
    change = desk.add(
        "mail",
        "From: Tara. Sent: 1 May 2031.\nSomeone wrote 18 May in the diary. Is the hearing still on the 18th? "
        "The notice said 20 May. I will send the ledger for the hearing by 9 May.",
    )
    desk.observe("proactive", change)
    flags = [b["title"] for b in desk.proposals().values() if b["kind"] == "clarification"]
    assert flags == ["Unconfirmed date 2031-05-18 in mail:v1: not adopted."]


def test_dates_are_read_in_the_usual_forms():
    from vaidh.dates import dates_in

    text = "On 4 May 2031, May 6th, 2031-05-07 and 8th of June; not 45 May, version 3 of 12 items."
    assert [d for d, _ in dates_in(text, 2030)] == ["2031-05-04", "2030-05-06", "2031-05-07", "2030-06-08"]


def test_starting_over_survives_a_side_file_that_disappears_meanwhile(tmp_path, monkeypatch):
    runner = StoryRunner(tmp_path / "out", "adaptive", llm=FakeLLM([]))
    runner._setup()
    runner.store.close()
    real = Path.glob
    monkeypatch.setattr(
        Path, "glob", lambda self, pattern: [*real(self, pattern), self / "story.db-wal"] if pattern == "story.db*" else real(self, pattern)
    )
    runner._setup()
    assert runner.store.kv("clock")


def test_a_reply_is_put_into_the_shape_that_was_asked_for():
    real = {
        "summary": {"1": "The hearing is on 20 May 2031.", "2": "The ledger is missing."},
        "proposals": [
            {
                "title": ["Obtain the ledger"],
                "owner": ["asha", "dev"],
                "due": None,
                "sources": [{"document_id": "mail", "version": "v1"}, "notice:v1", ["x"]],
            }
        ],
        "hearing": {"source": {"document_id": "notice", "version": "v1"}, "location": "Room 3"},
    }
    good = workflow._shaped(real)
    assert good["summary"] == "1. The hearing is on 20 May 2031.\n2. The ledger is missing."  # a real model answered like this twice
    assert good["proposals"] == [{"title": "Obtain the ledger", "owner": None, "due": None, "sources": ["mail:v1", "notice:v1"]}]
    assert good["hearing"] == {"source": "notice:v1", "location": "Room 3"} and workflow._shaped(good) == good


def test_after_a_restart_work_that_was_saved_counts_as_done(tmp_path):
    desk = Desk(tmp_path)
    source, lead = [desk.add("order", "Listed for 20 May 2031.", "court_notice")], Actor("lead", "O", ("M",), can_approve=True)
    for name in ("saved", "open"):
        payload = {"operation": "create_task", "owner": "tara", "due": "2031-05-04", "title": name}
        desk.store.propose_action(name, payload, source, org="O", matter="M")
        desk.store.seed_record(
            "proposal",
            f"p-{name}",
            {"title": name, "kind": "task", "status": "open", "action_id": name},
            org="O",
            matter="M",
            visibility="team_internal",
        )
        if name == "saved":
            desk.store.record_approval("ok", lead, payload, source, matter="M", action_id=name)
            desk.store.execute_action(name, lead)
    assert workflow.reconcile(desk.store) == ["p-saved"] and workflow.reconcile(desk.store) == []
    assert {i: b["status"] for i, b in desk.proposals().items()} == {"p-saved": "done", "p-open": "open"}


def test_the_time_of_a_reminder_is_taken_from_the_request_and_not_from_the_model(tmp_path):
    desk = Desk(tmp_path)
    desk.llm = FakeLLM(
        lambda messages: {
            "summary": "Noted.",
            "timing_rule": {"days_before": 9, "local_time": "23:00", "timezone": "Asia/Kolkata", "owner": "nila"},
        }
    )
    rule = lambda: (desk.store.record("memory", "agent:M:reminder_rule") or {}).get("body", {})
    ask = lambda text, **more: workflow.handle_request(
        Session(desk.store, desk.actor, desk.llm, scope=text), {"request_id": "r", "text": text, **more}, use_memory=False
    )
    ask("Is there anything new?")
    assert rule() == {}  # nobody spoke of a time
    ask(
        "Set a reminder for Tara two days before.",
        reminder_timing_policy={"calendar_days_before_confirmed_hearing": 2, "local_time": "09:30", "timezone": "Asia/Kolkata"},
    )
    assert (rule()["days_before"], rule()["local_time"], rule()["owner"]) == (2, "09:30", "tara")


@pytest.mark.parametrize(
    "name, operation",
    [
        ("INT-HEARING-REMINDER", "create_calendar_reminder"),
        ("open-task-3", "create_task"),
        ("client-letter", "send_message"),
        ("other", None),
    ],
)
def test_an_intent_is_matched_by_what_it_does(name, operation):
    from vaidh.story import _operation

    assert _operation(name) == operation


def test_a_story_that_cannot_go_on_says_what_it_was_waiting_for(tmp_path):
    runner = StoryRunner(tmp_path / "out", "reactive", llm=FakeLLM(scripted), use_research=False, use_memory=False, timeout=30)
    runner.events = [
        *runner.events[:1],
        {"event_id": "E99", "type": "add_documents", "documents": [], "trigger": {"type": "before_tool_write", "source_version": "v9"}},
    ]
    report = runner.run()
    assert not report["completed"] and report["stopped"]["waiting_for"] == "E99" and report["stopped"]["unfinished"] == ["E99"]


def test_a_moved_hearing_leaves_one_draft_reminder_and_cancels_the_old_one(tmp_path):
    desk = Desk(tmp_path)
    hearing = lambda version, day: {
        "summary": "Noted.",
        "hearing": {"source": f"notice:{version}", "datetime": f"2031-05-{day}T11:00:00+05:30", "location": "Room 3"},
    }
    policy = {"calendar_days_before_confirmed_hearing": 1, "local_time": "10:00", "timezone": "Asia/Kolkata"}

    def ask(version, day):
        session = Session(desk.store, desk.actor, FakeLLM(lambda messages: hearing(version, day)), scope=version)
        workflow.handle_request(
            session,
            {"request_id": version, "text": "Draft a reminder for Tara one day before the hearing.", "reminder_timing_policy": policy},
            use_memory=False,
        )
        return [
            (a["payload"]["remind_at"][:10], a["status"])
            for a in desk.store.actions()
            if a["payload"]["operation"] == "create_calendar_reminder"
        ]

    desk.add("notice", "The matter is listed for 20 May 2031 at 11:00 AM.", "court_notice")
    assert ask("v1", 20) == [("2031-05-19", "pending")]
    desk.add("notice", "The matter is now listed for 27 May 2031 at 11:00 AM.", "court_notice", version="v2", supersedes="v1")
    assert sorted(ask("v2", 27)) == [("2031-05-19", "cancelled"), ("2031-05-26", "pending")]


def test_a_date_that_no_paper_states_is_never_shown_as_confirmed(tmp_path):
    """The order says 20 May. Whatever a model claims about it, and even when the question itself suggests another day."""
    store, actor = Store(tmp_path / "s.db"), Actor("nila", "Firm", ("M",), ("matter_shared", "team_internal"))
    store.add_document("order", "The next hearing is on 20 May 2031. The deposit is Rs 5 lakh.", org="Firm", matter="M", kind="court_order")
    store.add_document("letter", "We say that 9,600 is due.", org="Firm", matter="M", kind="party_record")
    said = lambda text, *sources: {"text": text, "sources": list(sources)}

    def asked(question, summary, assertions=(), confirmed=()):
        reply = {"summary": summary, "assertions": list(assertions), "confirmed": list(confirmed)}
        model = FakeLLM(lambda messages: reply if "answer the signed-in" in messages[0]["content"] else {})
        body = workflow.handle_request(Session(store, actor, model), {"request_id": question, "text": question}, use_memory=False).answer
        titles = r"\n\n(Party assertions[^\n]*|Confirmed by source|Unknown or missing)\n"
        parts = re.split(titles, body)
        return parts[0], dict(zip([t.split()[0] for t in parts[1::2]], parts[2::2]))

    _, parts = asked(
        "When is it?",
        "It is on 5 June 2031.",
        [said("They claim 9,600.", "letter:v1"), said("They claim 12,500.", "letter:v1")],
        [
            said("The hearing is on 5 June 2031.", "order:v1"),
            said("The hearing is on 20 May 2031.", "order:v1"),
            said("The deposit is 5,00,000.", "order:v1"),
        ],
    )
    assert "20 May" in parts["Confirmed"] and "5,00,000" in parts["Confirmed"] and "5 June" not in parts["Confirmed"]
    assert "9,600" in parts["Party"] and "12,500" not in parts["Party"]
    assert "The answer above names 5 June 2031, which stands in none of the papers." in parts["Unknown"]
    assert 'Left out, because 12,500 stands in none of the papers: "They claim 12,500."' in parts["Unknown"]

    # The date is on file now, because the person said it, and still no order confirms it.
    _, parts = asked("It is on 5 June, right?", "Yes.", confirmed=[said("The hearing is on 5 June 2031.", "order:v1")])
    assert "Confirmed" not in parts and "Not confirmed, because 5 June 2031 does not stand in order:v1" in parts["Unknown"]

    # An order cannot lend its rank to a date that only a letter names, and two letters confirm only what both of them say.
    store.add_document("second", "We agree that 9,600 is due by 7 May 2031.", org="Firm", matter="M", kind="party_record")
    _, parts = asked(
        "And now?",
        "See below.",
        confirmed=[
            said("Payment is due on 7 May 2031.", "order:v1", "second:v1"),
            said("Payment is due on 7 May 2031.", "letter:v1", "second:v1"),
            said("9,600 is due.", "letter:v1", "second:v1"),
        ],
    )
    assert parts["Confirmed"].startswith("- 9,600 is due.") and "7 May" not in parts["Confirmed"]
    assert "7 May 2031 does not stand in order:v1:" in parts["Unknown"]
    assert "7 May 2031 does not stand in two of the papers letter:v1 and second:v1:" in parts["Unknown"]

    # What follows from a stated date and a stated period is not an invention.
    _, parts = asked(
        "Remind me two days before.", "I will remind you on 18 May.", confirmed=[said("The reminder is for 18 May 2031.", "order:v1")]
    )
    assert "18 May" in parts["Confirmed"] and "Unknown" not in parts


@pytest.mark.parametrize(
    "statement, shown, missing",
    [
        ("On 5 June 2031.", "On 5 June 2031.", []),
        ("On 5 June.", "On 5 June 2031.", []),  # without a year it may be any
        ("On 5 June 2030.", "On 5 June 2031.", ["5 June 2030"]),
        ("On 2031-06-05 and June 6.", "On 5 June 2031.", ["June 6"]),
        ("On 26 June 2031.", "Served on 5 June 2031; reply within twenty-one days.", []),
        ("On 25 June 2031.", "Served on 5 June 2031; reply within twenty-one days.", ["25 June 2031"]),
        ("On 4 June 2031.", "On 5 June 2031. Call the day before.", []),
        ("On 4 June 2031.", "On 5 June 2031.", ["4 June 2031"]),
        ("On 1 May 9999.", "Until 31 December 9999, and 90 days more.", ["1 May 9999"]),  # a period may leave the calendar
    ],
)
def test_a_date_is_explained_by_the_papers_or_named(statement, shown, missing):
    from vaidh.dates import unexplained

    assert unexplained(statement, shown) == missing
