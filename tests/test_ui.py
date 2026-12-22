import json
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from vaidh import config, ui
from vaidh.llm import FakeLLM, LLMError

APP = str(Path(__file__).resolve().parents[1] / "app.py")
PEOPLE = ("nisha", "arjun", "meera", "kavya", "dev", "farah")
SECRET = "A-COUNSEL-739"  # lawyer_private fixture text
DRAFT = "A-DRAFT-482"  # team_internal fixture text
REPLY = {"summary": "PRIVATE-ANSWER-MARK", "material": [], "reasons": {}, "proposals": [], "affected": []}


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "STATE_DIR", tmp_path / "state")
    monkeypatch.setattr(config, "RESULTS_DIR", tmp_path / "results")
    monkeypatch.setattr(ui, "make_llm", lambda profile: FakeLLM(lambda messages: dict(REPLY)))


def app(actor="nisha"):
    at = AppTest.from_file(APP, default_timeout=60).run()
    if actor != "nisha":
        sign_in(at, actor)
    return at


def sign_in(at, actor):
    at.sidebar.selectbox(key="actor").set_value(actor).run()
    assert not at.exception


def page(at):
    """Every piece of text the page holds, including tables, JSON and select options."""
    seen = []

    def walk(node):
        proto = getattr(node, "proto", None)
        if proto is not None:
            seen.append(str(proto))
        if type(node).__name__ == "Dataframe":
            seen.append(node.value.to_string())
        for child in getattr(node, "children", {}).values():
            walk(child)

    walk(at._tree)
    return "\n".join(seen)


def button(at, start):
    return next(b for b in at.button if (b.key or "").startswith(start) or b.label.startswith(start))


def prepare():
    runner = ui.open_workspace()
    session = ui._session(runner, ui.actor_of(runner, "dev"), None, "setup")
    result = session.tool("prepare_action", action_id="demo-reminder",
                          payload={"operation": "create_calendar_reminder", "matter": "A", "title": "PAYLOAD-MARK",
                                   "owner": "nisha", "remind_at": "2026-04-19T10:00:00+05:30"},
                          sources=[{"document_id": "matter-a-petition", "version": "v1"}])
    assert result.ok, result.error
    runner.store.close()


def ledger():
    runner = ui.open_workspace()
    rows = runner.store.ledger()
    runner.store.close()
    return rows


@pytest.mark.parametrize("actor", PEOPLE)
def test_loads_for_everyone(actor):
    at = app(actor)
    assert not at.exception and not at.error


def test_restricted_content_absent():
    prepare()
    at = app("nisha")
    assert SECRET in page(at) and DRAFT in page(at) and "PAYLOAD-MARK" in page(at)
    for actor in ("meera", "farah"):
        sign_in(at, actor)
        text = page(at)
        for mark in (SECRET, DRAFT, "PAYLOAD-MARK", "demo-reminder", "Archive March", "Use R01"):
            assert mark not in text, (actor, mark)
    assert "matter-a-petition" not in text  # Farah has no matter A access at all


def test_history_stays_with_its_person():
    at = app("nisha")
    at.text_area(key="ask_text_nisha").input("NISHA-QUESTION")
    button(at, "Ask").click().run()
    assert "PRIVATE-ANSWER-MARK" in page(at) and "NISHA-QUESTION" in page(at)
    for actor in ("kavya", "meera", "farah"):
        sign_in(at, actor)
        assert "PRIVATE-ANSWER-MARK" not in page(at) and "NISHA-QUESTION" not in page(at), actor
    sign_in(at, "nisha")
    assert "PRIVATE-ANSWER-MARK" in page(at)


def test_suggestion_click_and_model_error(monkeypatch):
    def fail(messages):
        raise LLMError("quota gone")

    monkeypatch.setattr(ui, "make_llm", lambda profile: FakeLLM(fail))
    at = app("meera")
    button(at, "suggest_meera_").click().run()
    assert not at.exception and any("quota gone" in e.value for e in at.error)


def test_approve_and_execute_once():
    prepare()
    at = app("dev")
    assert not [b for b in at.button if (b.key or "").startswith(("approve_", "execute_"))]
    sign_in(at, "nisha")
    button(at, "execute_demo").click().run()  # not yet approved
    assert ledger() == [] and any("no_approval" in i.value for i in at.info)
    button(at, "approve_demo").click().run()
    button(at, "execute_demo").click().run()
    assert not at.exception and len(ledger()) == 1
    assert any("committed: saved once" in i.value for i in at.info)


def test_timeout_then_retry_has_one_effect():
    prepare()
    at = app("nisha")
    button(at, "approve_demo").click().run()
    at.toggle(key="timeout_nisha").set_value(True).run()
    button(at, "execute_demo").click().run()
    assert any("timeout" in i.value for i in at.info) and len(ledger()) == 1
    button(at, "execute_demo").click().run()  # the switch stays on: a retry must not time out again
    assert any("already_committed" in i.value for i in at.info) and len(ledger()) == 1


def test_changed_action_cannot_be_approved_from_an_old_view():
    prepare()
    runner = ui.open_workspace()
    with pytest.raises(ValueError):
        ui.approve(runner.store, ui.actor_of(runner, "nisha"), "demo-reminder", "stale-digest")
    assert runner.store.approvals() == []
    runner.store.close()


def test_updates_and_reset():
    at = app("farah")
    for _ in range(3):
        button(at, "Deliver next update").click().run()
        assert not at.exception and not at.error
    assert button(at, "Deliver next update").disabled
    assert "matter-a-court-notice" not in page(at)
    sign_in(at, "nisha")
    assert "matter-a-court-notice:v2" in page(at)
    at.sidebar.checkbox(key="confirm_reset").check().run()
    button(at, "Reset workspace").click().run()
    assert not at.exception and "matter-a-court-notice" not in page(at)


def test_saved_investigation_is_scoped(tmp_path):
    folder = config.RESULTS_DIR / "raw" / "investigation" / "iterative-plain"
    folder.mkdir(parents=True)
    out = {"question": "Q", "strategy": "iterative", "profile": "plain", "answer": "SAVED-MARK", "stop_reason": "done",
           "findings": [{"id": "F1", "statement": "s", "stance": "supports", "status": "rejected", "reason": "r",
                         "evidence": [{"document_id": "sc-012e230ed552c956", "source_version": "clean_v1",
                                       "start": 5252, "end": 5408, "text": "QUOTE-MARK"}]}],
           "competing_interpretations": [], "missing_evidence": [], "revisions": []}
    (folder / "R01.json").write_text(json.dumps({"actor_id": "kavya", "investigation": out, "usage": {}}))
    for actor, visible in (("kavya", True), ("meera", False), ("farah", False)):
        at = app(actor)
        if visible:
            at.selectbox(key=f"saved_{actor}").set_value("iterative-plain/R01.json").run()
            assert "SAVED-MARK" in page(at) and "QUOTE-MARK" in page(at) and not at.exception
        else:
            assert "R01.json" not in page(at)


def test_research_runs_with_suggestion():
    at = app("kavya")
    button(at, "use_kavya_R01").click().run()
    button(at, "investigate_kavya").click().run()
    assert not at.exception and "Stop reason" in page(at)
