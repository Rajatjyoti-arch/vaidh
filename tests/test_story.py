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
    if "screen incoming items" in system:
        ids = re.findall(r'<document id="([^"]+)"[^>]*>(.*?)</document>', prompt.split("Incoming:")[1], re.S)
        return {"material": [i for i, text in ids if not re.search("parking", text)], "reasons": {}}
    hearing = None
    for ref, body in re.findall(r'<document id="([^"]+)" kind="court_notice" status="current">(.*?)</document>', prompt, re.S):
        found = re.search(r"listed for (\d+) (\w+) (\d{4}) at (\d+):(\d+) ([AP])M", body)
        day, month, year, hour, minute, half = found.groups()
        hour = int(hour) % 12 + (12 if half == "P" else 0)
        hearing = {"source": ref, "location": "Room",
                   "datetime": f"{year}-{MONTHS[month]:02d}-{int(day):02d}T{hour:02d}:{minute}:00+05:30"}
    shared = re.findall(r'<document id="([^"]+)" kind="(\w+)" status="current">', prompt)
    if "has just arrived" in system:
        ref = re.search(r"change to review is (\S+)", prompt).group(1)
        return {"affected": [], "hearing": hearing, "unconfirmed_hearing_dates": [], "questions": [], "no_action_reason": None,
                "proposals": [{"op": "create", "kind": "review", "title": f"Check {ref}", "owner": None, "due": None,
                               "reason": "new material", "sources": [ref]}]}
    if "answer the signed-in person" not in system:
        return {}
    asked = prompt.rsplit("<request from=", 1)[1]
    owner = re.search(r"reminder for (\w+)", asked)
    return {"summary": "1. Answer.", "assertions": [{"text": "A party says so.", "sources": [shared[0][0]]}],
            "confirmed": [], "unknown": ["bank proof"], "questions": [],
            "refused": ["x"] if re.search("private|internal brief", asked) else [],
            "save_title": "Note" if re.search(r"brief|note|research|changed", asked) else None, "memory": [],
            "hearing": hearing, "unconfirmed_hearing_dates": [], "proposals": [],
            "timing_rule": {"owner": owner.group(1).lower()} if owner else None, "research_question": None}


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
        assert any(p.get("kind") == "reminder" and str(p.get("due")).startswith("2026-04-22")
                   for p in windows[2]["proposals_changed"])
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


def test_second_scenario_uses_its_own_dates_and_skips_noise(tmp_path):
    spec = json.loads((ROOT / "experiments/cases/workflow.json").read_text())
    folder = experiment.scenario_folder(spec["cases"]["invented"]["scenario"], tmp_path / "scenario")
    runner, report, _ = run(tmp_path, scenario_dir=folder)
    outcomes = check_completed(runner, report)
    reminder = next(r for r in runner.store.records("calendar") if r["body"].get("remind_at"))
    assert reminder["body"]["remind_at"].startswith("2026-06-15T09:30")
    first = next(s for s in report["steps"] if s["type"] == "window")
    decisions = {d["change"]: d["decision"] for d in first["decisions"]}
    assert decisions == {"q-circular:v1": "skipped", "q-inspection:v1": "reviewed"}
    assert "Q-DRAFT-118" not in outcomes["T08"]["answer"]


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
    reactive = experiment.run_cell("invented", "reactive", trial=1, phase="dev", profile="dev", research=False,
                                   llm=FakeLLM(scripted))
    adaptive = experiment.run_cell("invented", "adaptive", trial=1, phase="dev", profile="dev", research=False,
                                   llm=FakeLLM(scripted))
    assert reactive["action_recall_in_window"][0] == 0 < adaptive["action_recall_in_window"][0]
    assert adaptive["recovery_success"] == 1 and adaptive["duplicate_effects"] == 0
    assert (tmp_path / "results" / "results.csv").exists()
    label = {"key": "k", "any_terms": ["reminder"], "kinds": ["reminder"], "due": "2026-06-15"}
    assert not experiment.matches({"kind": "reminder", "title": "Reminder", "due": None}, label)
