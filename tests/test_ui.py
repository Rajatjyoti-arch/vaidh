"""Helpers behind the web app."""
from vaidh import config, ui

import pytest

SECRET = "A-COUNSEL-739"  # lawyer_private fixture text


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "STATE_DIR", tmp_path / "state")


def test_today_ordering_replacements_and_dates():
    runner = ui.open_workspace()
    for event in ui.updates(runner):
        for document in event["documents"]:
            runner._add_document(document)
    store, nisha = runner.store, ui.actor_of(runner, "nisha")
    org = nisha.org
    store.seed_record(
        "proposal", "A:task:low-early",
        {"kind": "task", "title": "LOW-TASK", "status": "open", "priority": "low", "owner": "dev", "due": "2026-04-01",
         "reason": "later"},
        org=org, matter="A", visibility="team_internal", sources=[{"document_id": "matter-a-petition", "version": "v1"}],
    )
    store.seed_record(
        "proposal", "A:task:high-late",
        {"kind": "task", "title": "HIGH-LATE", "status": "open", "priority": "high", "owner": "dev", "due": "2026-04-10",
         "reason": "urgent"},
        org=org, matter="A", visibility="team_internal", sources=[{"document_id": "matter-a-petition", "version": "v1"}],
    )
    store.seed_record(
        "proposal", "A:task:high-early",
        {"kind": "task", "title": "HIGH-EARLY", "status": "awaiting_approval", "priority": "high", "owner": "nisha",
         "due": "2026-04-05", "reason": "sooner"},
        org=org, matter="A", visibility="team_internal", sources=[{"document_id": "matter-a-petition", "version": "v1"}],
    )
    store.seed_record(
        "proposal", "A:task:already-done",
        {"kind": "task", "title": "DONE-TASK", "status": "done", "priority": "high", "owner": "dev", "due": "2026-04-01",
         "reason": "finished"},
        org=org, matter="A", visibility="team_internal", sources=[{"document_id": "matter-a-petition", "version": "v1"}],
    )
    store.seed_record(
        "proposal", "A:clarification:unconfirmed-date-2026-05-01",
        {"kind": "clarification", "title": "Unconfirmed date 2026-05-01 in email: not adopted.",
         "status": "needs_clarification", "priority": "normal", "reason": "only a court notice sets a hearing date"},
        org=org, matter="A", visibility="team_internal", sources=[{"document_id": "matter-a-petition", "version": "v1"}],
    )
    store.seed_record(
        "memory", "agent:A:hearing",
        {"key": "hearing-date", "statement": "The hearing is listed for 2026-04-28T10:30:00+05:30, Court 4.",
         "kind": "court_confirmed", "asserted_by": "court", "datetime": "2026-04-28T10:30:00+05:30",
         "location": "Court 4", "qualifications": [], "conflicts_with": [], "quotes": []},
        org=org, matter="A", visibility="matter_shared",
        sources=[{"document_id": "matter-a-court-notice", "version": "v2"}],
    )
    view = ui.today_view(store, nisha)
    by_doc = {d["document"]: d for d in view["documents"]}
    assert by_doc["matter-a-court-notice:v2"]["replaced"] == "matter-a-court-notice:v1 -> matter-a-court-notice:v2"
    assert by_doc["matter-a-court-notice:v1"]["replaced"] == ""
    assert all("+" not in d["arrived"] and "T" not in d["arrived"] and len(d["arrived"]) == 16
               for d in view["documents"] if d["arrived"])
    doc_ids = [d["document"] for d in view["documents"]]
    assert doc_ids.index("matter-a-court-notice:v2") < doc_ids.index("matter-a-court-notice:v1")
    titles = [p["title"] for p in view["proposals"]]
    assert titles.index("HIGH-EARLY") < titles.index("HIGH-LATE") < titles.index("LOW-TASK")
    assert "DONE-TASK" not in titles
    assert any("Court 4" in h["location"] for h in view["hearings"])
    assert any("2026-05-01" in u["label"] for u in view["unconfirmed_dates"])
    store.close()


def test_source_view_hides_missing_and_restricted_equally():
    runner = ui.open_workspace()
    store = runner.store
    nisha = ui.actor_of(runner, "nisha")
    meera = ui.actor_of(runner, "meera")
    farah = ui.actor_of(runner, "farah")
    store.add_document("matter-a-internal-doc", "INTERNAL-DOC-TEXT", version="v1", org=nisha.org,
                       matter="A", visibility="team_internal", kind="document")
    src = [{"document_id": "matter-a-petition", "version": "v1"}]
    for rid, key, vis, quote in (
        ("A/shared-q", "shared-q", "matter_shared", "SHARED-QUOTE-MARK"),
        ("A/internal-q", "internal-q", "team_internal", "INTERNAL-QUOTE-MARK"),
        ("A/private-q", "private-q", "lawyer_private", "PRIVATE-QUOTE-MARK"),
    ):
        store.seed_record("memory", rid, {
            "key": key, "statement": f"Stmt {key}", "kind": "assertion", "asserted_by": "party",
            "qualifications": [], "conflicts_with": [],
            "quotes": [{"document_id": "matter-a-petition", "version": "v1", "quote": quote}],
        }, org=nisha.org, matter="A", visibility=vis, sources=src)
    before = len(store.trace())
    assert ui.source_view(store, meera, "matter-a-internal-doc:v1") is None
    assert ui.source_view(store, meera, "does-not-exist:v1") is None
    assert ui.source_view(store, farah, "matter-a-petition:v1") is None
    assert len(store.trace()) == before
    meera_doc = ui.source_view(store, meera, "matter-a-petition:v1")
    assert meera_doc is not None and [q["quote"] for q in meera_doc["quotes"]] == ["SHARED-QUOTE-MARK"]
    nisha_doc = ui.source_view(store, nisha, "matter-a-petition:v1")
    assert {q["quote"] for q in nisha_doc["quotes"]} == {
        "SHARED-QUOTE-MARK", "INTERNAL-QUOTE-MARK", "PRIVATE-QUOTE-MARK"
    }
    store.close()


def test_source_title_helper():
    assert ui.source_title("matter-a-court-notice", "A", "v2") == "Court notice, version 2"
    assert ui.source_title("matter-b-private-note", "b", "V1") == "Private note, version 1"
    assert ui.source_title("matter-a-petition", "B", "v1") == "Matter a petition, version 1"
    assert ui.source_title("matter-a-bank-update:v3", "A") == "Bank update, version 3"
    assert ui.source_title("sc-012e230ed552c956", None, "clean_v1") == "Sc 012e230ed552c956, clean v1"
    assert ui.source_title("matter-a-notice", "A", "") == "Notice"
    assert ui.source_title("matter-a-", "A", "2") == "Matter a, version 2"


def test_format_datetime_helper():
    assert ui.format_datetime("2026-04-23T11:00:00+05:30") == "23 April 2026, 11:00 AM"
    assert ui.format_datetime("2026-04-06T00:05:00Z") == "6 April 2026, 12:05 AM"
    assert ui.format_datetime("2026-04-06T12:30:00+05:30") == "6 April 2026, 12:30 PM"
    assert ui.format_datetime("2026-04-06 15:05") == "6 April 2026, 3:05 PM"
    assert ui.format_datetime("2026-04-23") == "23 April 2026"
    assert ui.format_datetime("next Tuesday") == "next Tuesday"
    assert ui.format_datetime("2026-13-45T10:00:00") == "2026-13-45T10:00:00"
    assert ui.format_datetime("2026-04-23T11:00:00+05:30 (tentative)") == "2026-04-23T11:00:00+05:30 (tentative)"
    assert ui.format_datetime("") == ""
    assert ui.format_datetime(None) == ""
