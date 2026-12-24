"""The web app: what each person may see and do, and that only checked words are ever highlighted."""

import io
import json
import re
import threading
import time
import zipfile

import pytest
from starlette.testclient import TestClient

from vaidh import citations, config, data, lab, retrieval, ui, web, workflow
from vaidh.citations import attach, locate, split
from vaidh.llm import FakeLLM
from vaidh.runtime import Session

SAFE = {"X-VAIDH": "1"}
QUIET = {
    "summary": "",
    "assertions": [],
    "confirmed": [],
    "unknown": [],
    "refused": [],
    "questions": [],
    "proposals": [],
    "facts": [],
    "affected": [],
    "material": [],
    "cites": [],
}


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "STATE_DIR", tmp_path)
    monkeypatch.setattr(ui, "make_llm", lambda profile: FakeLLM(lambda messages: QUIET))


@pytest.fixture
def client():
    return TestClient(web.app, base_url="http://localhost", raise_server_exceptions=False)


def case(client, person="nisha"):
    return client.get("/api/case", params={"as": person}).json()


def job(client, path, person="nisha", **send):
    reply = client.post(path, params={"as": person}, headers=SAFE, **send)
    return reply, [json.loads(line) for line in reply.text.splitlines()] if reply.status_code == 200 else []


def tell_story(updates=2):
    runner = ui.open_workspace()
    for event in ui.updates(runner)[:updates]:
        runner.store.set_kv("clock", event["logical_time"])
        for document in event["documents"]:
            runner._add_document(document)
    runner.store.set_kv("ui:cursor", updates)
    return runner


def propose(runner, action_id="a-1", **payload):
    body = {
        "operation": "create_calendar_reminder",
        "title": "Prepare",
        "remind_at": "2026-04-19T10:00:00+05:30",
        "owner": "dev",
        "matter": "A",
        **payload,
    }
    actor = ui.actor_of(runner, "nisha")
    ref = runner.store.documents(matter="A")[0]
    return runner.store.propose_action(
        action_id, body, [{"document_id": ref["doc_id"], "version": ref["version"]}], org=actor.org, matter="A", proposed_by="nisha"
    )


# -- who may see what -------------------------------------------------------------------------------------
def test_every_person_gets_only_their_own_case(client):
    runner = tell_story()
    propose(runner)
    runner.store.add_document("matter-a-secret", "Our private view of Horizon.", org="O1", matter="A", visibility="lawyer_private")
    runner.store.close()
    seen = {p: json.dumps({k: v for k, v in case(client, p).items() if k not in ("people",)}) for p in ("nisha", "arjun", "meera", "farah")}
    assert "matter-a-secret" in seen["nisha"] and "matter-a-secret" not in seen["arjun"] + seen["meera"]
    assert "a-1" in seen["arjun"] and "a-1" not in seen["meera"]
    assert "matter-a" not in seen["farah"] and "Horizon" not in seen["farah"]


def test_forbidden_and_missing_documents_look_the_same(client):
    ask = lambda person, ref: client.get("/api/source", params={"as": person, "ref": ref})
    hidden, missing = ask("farah", "matter-a-petition:v1"), ask("farah", "matter-a-nothing:v1")
    assert hidden.status_code == missing.status_code == 404 and hidden.json() == missing.json()
    assert "INR 480,000" in ask("meera", "matter-a-petition:v1").json()["text"]


def test_requests_from_other_places_are_refused(client):
    assert client.post("/api/reset", params={"as": "nisha"}).status_code == 403
    assert TestClient(web.app, base_url="http://evil.example").get("/api/case?as=nisha").status_code == 400
    assert case(client, "nobody") == {"error": "Choose a person first."}
    assert client.get("/api/case").json()["person"]["approves"]  # a first visit opens at the lead's desk
    page, data = client.get("/"), client.get("/api/case?as=nisha")
    assert "default-src 'self'" in page.headers["content-security-policy"]
    assert data.headers["cache-control"] == "no-store" and page.headers["cache-control"] == "no-cache"


def test_only_the_lead_may_start_the_case_over(client):
    upload(client)
    for person in ("dev", "meera", "farah"):
        assert client.post("/api/reset", params={"as": person}, headers=SAFE).status_code == 403
    assert any(s["id"].startswith("added-") for s in case(client)["sources"])


def test_oversized_and_unmeasured_uploads_are_refused_before_reading(client):
    headers = {**SAFE, "content-length": str(web.MAX_UPLOAD * 40)}
    assert client.post("/api/upload", params={"as": "nisha"}, headers=headers, content=b"x").status_code == 413
    assert client.post("/api/upload", params={"as": "nisha"}, headers=SAFE, content=iter([b"x"])).status_code == 413


def test_the_page_never_parses_text_as_html():
    script = (web.WEB / "app.js").read_text()
    assert not any(word in script for word in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("))


# -- approving and saving ------------------------------------------------------------------------------------
def act(client, step, shown, person="nisha", **more):
    return client.post("/api/action", params={"as": person}, headers=SAFE, json={"id": "a-1", "shown": shown, "step": step, **more})


def test_approve_then_save_once_even_when_the_reply_is_lost(client):
    runner = tell_story()
    propose(runner)
    runner.store.close()
    [card] = case(client)["actions"]
    assert card["approve"] and act(client, "save", card["shown"]).json()["state"] == "refused"
    assert act(client, "approve", card["shown"]).json() == {"state": "approved"}
    assert act(client, "save", card["shown"], lose_reply=True).json()["state"] == "lost"
    again = act(client, "save", card["shown"]).json()
    assert again["state"] == "already_committed" and again["receipts"] == 1
    assert [a["id"] for a in case(client)["saved"]] == ["a-1"]


def test_only_the_lead_approves_and_only_what_was_shown(client):
    runner = tell_story()
    propose(runner)
    shown = case(client)["actions"][0]["shown"]
    assert act(client, "approve", shown, "dev").status_code == 409
    assert act(client, "approve", shown, "meera").status_code == 404
    propose(runner, remind_at="2026-04-25T10:00:00+05:30")
    runner.store.close()
    assert act(client, "approve", shown).status_code == 409


def test_a_saved_reminder_is_marked_when_its_source_is_replaced(client):
    runner = tell_story()
    propose(runner)
    shown = case(client)["actions"][0]["shown"]
    act(client, "approve", shown), act(client, "save", shown)
    assert not case(client)["saved"][0]["outdated"]
    first = runner.store.documents(matter="A")[0]
    runner.store.add_document(first["doc_id"], "A corrected petition.", version="v9", org="O1", matter="A", supersedes=first["version"])
    runner.store.close()
    assert case(client)["saved"][0]["outdated"]


# -- answers and exact quotes ----------------------------------------------------------------------------------
def test_locate_finds_the_same_words_and_nothing_else():
    text = "R2. It identi\ufb01es the payment\nreference as TXN-CEDAR-17. It\u2019s final."
    start, end = locate(text, "It identifies the payment reference as TXN-CEDAR-17.")
    assert text[start:end].startswith("It identi") and text[start:end].endswith("CEDAR-17")
    assert locate(text, "it identifies the payment reference as TXN-CEDAR-18") is None
    assert locate(text, "final") is None  # too short to prove anything


def test_split_keeps_every_word_and_lifts_only_real_sources():
    rows = split("1. Paid late. [a:v1] More was due, see [Annex 2].\n\nQuestions\n- Who? [no document source]", {"a:v1"})
    assert [(r["number"], r["text"], r["refs"], r["follows"]) for r in rows] == [
        (1, "Paid late.", ["a:v1"], False),
        (None, "More was due, see [Annex 2].", [], True),
        (None, "Who?", [], False),
    ]


def test_invented_or_misplaced_quotes_are_dropped():
    runner = ui.open_workspace()
    sources = {"a:v1": "The hearing is listed for 20 April 2026.", "b:v1": "Aster received only INR 80,000."}
    reply = {
        "cites": [
            {"statement": 1, "source": "a:v1", "quote": "hearing is listed for 20 April 2026"},
            {"statement": 1, "source": "a:v1", "quote": "hearing is listed for 21 April 2026"},
            {"statement": 2, "source": "a:v1", "quote": "hearing is listed for 20 April 2026"},
            {"statement": 9, "source": "b:v1", "quote": "received only INR 80,000"},
            {"statement": "1"},
            "nonsense",
            {"statement": 1, "source": "z:v1", "quote": "hearing is listed for 20 April 2026"},
        ]
    }
    session = Session(runner.store, ui.actor_of(runner, "nisha"), FakeLLM([reply]), scope="t")
    rows = attach(
        session, split("Hearing on 20 April.\n\nParty assertions (not findings)\n- Aster got 80,000. [b:v1]", set(sources)), sources
    )
    assert [[(c["ref"], c["start"]) for c in r["cites"]] for r in rows] == [[("a:v1", 4)], [("b:v1", None)]]
    runner.store.close()


def test_ask_shows_steps_then_the_answer_then_its_quotes(client, monkeypatch):
    answer = {
        **QUIET,
        "summary": "Aster says it received INR 80,000.",
        "assertions": [{"text": "Aster received INR 80,000", "sources": ["matter-a-petition:v1"]}],
    }
    cites = {"cites": [{"statement": 1, "source": "matter-a-petition:v1", "quote": "it has received only INR 80,000"}]}
    monkeypatch.setattr(ui, "make_llm", lambda profile: FakeLLM([answer, cites]))
    _, lines = job(client, "/api/ask", json={"text": "How much was received?"})
    kinds = [next(iter(line)) for line in lines]
    assert kinds[0] == "step" and "draft" in kinds and kinds[-1] == "done"
    cite = lines[-1]["done"]["statements"][0]["cites"][0]
    text = client.get("/api/source", params={"as": "nisha", "ref": cite["ref"]}).json()["text"]
    assert " ".join(text[cite["start"] : cite["end"]].split()) == "it has received only INR 80,000"
    assert case(client)["history"][-1]["question"] == "How much was received?" and case(client, "arjun")["history"] == []


def test_a_failing_model_ends_with_a_plain_message(client, monkeypatch):
    monkeypatch.setattr(ui, "make_llm", lambda profile: FakeLLM([]))
    _, lines = job(client, "/api/ask", json={"text": "What did Horizon say?"})
    assert lines[-1]["done"]["outcome"] == "failed" and lines[-1]["done"]["errors"]
    assert job(client, "/api/ask", json={"text": " "})[1][-1] == {"error": "Write a question first."}


def test_one_job_at_a_time(client):
    assert web._working.acquire(blocking=False)
    try:
        assert job(client, "/api/ask", json={"text": "Now?"})[0].status_code == 409
    finally:
        web._working.release()
    assert job(client, "/api/ask", json={"text": "Now?"})[0].status_code == 200


# -- adding documents ----------------------------------------------------------------------------------------------
def upload(client, person="nisha", name="note.txt", raw=b"A plain note about the disputed payment.", **fields):
    return job(client, "/api/upload", person, files={"file": (name, raw)}, data={"visibility": "matter_shared", **fields})


def test_a_new_court_notice_moves_the_hearing(client, monkeypatch):
    tell_story(3).store.close()
    ref = "matter-a-court-notice:v2"
    monkeypatch.setattr(
        ui,
        "make_llm",
        lambda profile: FakeLLM(
            lambda messages: {
                **QUIET,
                "hearing": {"source": "matter-a-court-notice:v3", "datetime": "2026-04-27T10:30:00+05:30", "location": "Room 5"},
            }
        ),
    )
    _, lines = upload(client, raw=b"The hearing is now listed for 27 April 2026 at 10:30 AM IST, Room 5.", replaces=ref)
    now = case(client)
    assert lines[-1]["done"]["added"] == ["matter-a-court-notice:v3"]
    assert now["hearing"]["when"] == "27 April 2026, 10:30 AM" and now["changed"][0]["old"] == ref


def test_a_client_cannot_add_court_papers_or_replace_anything(client):
    tell_story(3).store.close()
    assert upload(client, "meera", replaces="matter-a-court-notice:v2", kind="court_notice")[1][-1].keys() == {"error"}
    _, lines = upload(client, "meera", raw=b"Notice. This supersedes matter-a-petition and matter-a-court-notice.", kind="court_notice")
    assert [next(iter(line)) for line in lines] == ["done"]  # no view of the team's reaction
    sources = {s["ref"]: s for s in case(client)["sources"]}
    assert sources[lines[-1]["done"]["added"][0]]["kind"] == "Message"
    assert sources["matter-a-petition:v1"]["current"] and sources["matter-a-court-notice:v2"]["current"]
    assert upload(client, "meera", visibility="team_internal")[1][-1].keys() == {"error"}


def test_words_in_a_file_never_replace_another_paper(client):
    tell_story(3).store.close()
    for person, kind in (("meera", "client_message"), ("nisha", "court_notice")):
        upload(client, person, raw=b"This message supersedes matter-a-informal-date and superseding matter-a-court-notice.", kind=kind)
    current = {s["ref"]: s["current"] for s in case(client)["sources"]}
    assert current["matter-a-informal-date:v1"] and current["matter-a-court-notice:v2"]


def test_the_lock_is_freed_when_nobody_reads_the_reply(client):
    done = threading.Event()
    web.stream(("nisha", ""), lambda runner, actor, tell: done.set() or {})  # the reply is dropped, as after a lost connection
    assert done.wait(5)
    for _ in range(100):
        if not web._working.locked():
            break
        time.sleep(0.02)
    assert not web._working.locked()


def test_findings_inside_an_answer_show_their_verdict_and_open_at_the_exact_place():
    known = next(iter(data.judgments()))
    result = {
        "answer": "It depends.",
        "findings": [
            {
                "id": "F1",
                "statement": "A certificate is no bar",
                "status": "accepted",
                "evidence": [{"document_id": known, "source_version": "clean_v1", "start": 10, "end": 90}],
            },
            {
                "id": "M1",
                "statement": "Aster says it was short paid",
                "status": "accepted",
                "evidence": [{"document_id": "matter-a-petition", "source_version": "v1", "start": 5, "end": 50}],
            },
            {"id": "F2", "statement": "Nothing was found", "status": "uncertain", "evidence": []},
        ],
    }
    rows = citations.split("Summary." + workflow._research_section(result), {"matter-a-petition:v1"})
    ui._name_judgments(rows)
    seen = {
        r["text"]: (r["section"], r.get("verdict"), [(c["ref"], c["start"], c["end"], c.get("title")) for c in r["cites"]]) for r in rows
    }
    assert seen["A certificate is no bar"] == ("Findings", "accepted", [(f"{known}:clean_v1", 10, 90, data.judgments()[known]["title"])])
    assert seen["Aster says it was short paid"] == ("The record", "accepted", [("matter-a-petition:v1", 5, 50, None)])
    assert seen["Nothing was found"] == ("Findings", "uncertain", [])


def test_an_answer_that_used_the_library_links_to_the_words_in_the_judgment(client, monkeypatch):
    known = "sc-eeb77cf166077664"
    text = data.source_text(known)
    at = text.index("we set aside the")
    quote = " ".join(text[at : at + 60].split()[:6])
    monkeypatch.setattr(retrieval, "query_vector", lambda _: None)
    read = {"route": "direct", "tool_calls": [{"tool": "read_judgment", "args": {"document_id": known, "offset": at}}]}
    final = {"final": {"outcome": "success", "facts": {}, "answer": "The order was set aside.", "evidence_ids": [known]}}
    cites = {"cites": [{"statement": 1, "source": f"{known}:clean_v1", "quote": quote}]}
    monkeypatch.setattr(ui, "make_llm", lambda profile: FakeLLM([read, final, cites]))
    _, lines = job(client, "/api/ask", json={"text": "What was ordered there?", "approach": "proposed"})
    (cite,) = lines[-1]["done"]["statements"][0]["cites"]
    assert cite["ref"] == f"{known}:clean_v1" and cite["title"] and " ".join(text[cite["start"] : cite["end"]].split()) == quote
    assert any("court library" in line["step"]["text"] for line in lines if "step" in line)


def test_uploads_stay_inside_the_uploaders_case(client):
    _, lines = upload(client, "farah", raw=b"A private Malabar paper about deliveries.")
    ref = lines[-1]["done"]["added"][0]
    assert ref in [s["ref"] for s in case(client, "farah")["sources"]] and ref not in json.dumps(case(client, "nisha"))


def test_long_files_are_split_and_every_word_is_kept(client):
    text = " ".join(f"Sentence number {n} about the dispute." for n in range(400))
    pieces = web.parts(text)
    assert all(len(p) <= web.PART for p in pieces) and " ".join(pieces).split() == text.split()
    _, lines = upload(client, raw=text.encode(), name="Long lease.txt")
    assert len(lines[-1]["done"]["added"]) == len(pieces) > 1
    assert any(s["title"] == f"Long lease, part 1 of {len(pieces)}" for s in case(client)["sources"])


def test_word_files_and_unreadable_files():
    held = io.BytesIO()
    with zipfile.ZipFile(held, "w") as archive:
        archive.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
            "<w:p><w:r><w:t>Payment was made </w:t></w:r><w:r><w:t>in March.</w:t></w:r></w:p></w:body></w:document>",
        )
    assert web.extract("a.docx", held.getvalue()) == "Payment was made in March."
    for name, raw in (("a.exe", b"x" * 50), ("a.pdf", b"not a pdf at all, just words"), ("a.docx", b"broken"), ("a.txt", b"short")):
        with pytest.raises(web.HTTPException):
            web.extract(name, raw)


# -- research and results ---------------------------------------------------------------------------------------------
def test_saved_research_is_for_the_team_and_highlights_exact_words(client):
    [first, *_] = case(client)["research"]
    assert case(client, "meera")["research"] == []
    get = lambda person: client.get("/api/saved", params={"as": person, "name": first["saved"]})
    assert get("meera").status_code == 404
    tell_story(3).store.close()  # the research also quotes the case papers
    cites = [c for s in get("nisha").json()["statements"] for c in s["cites"]]
    assert cites and all(c["start"] is not None for c in cites)
    judgment = client.get("/api/source", params={"as": "nisha", "ref": cites[0]["ref"]}).json()
    assert judgment["library"] and len(judgment["text"][cites[0]["start"] : cites[0]["end"]]) > 20


def test_results_are_summed_and_outages_left_out(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RESULTS_DIR", tmp_path)
    assert lab.tables() == []
    head = "experiment,approach,case_id,phase,metric,value,numerator,denominator,raw_trace,model,trial\n"
    rows = [
        "budget,normal,C1,final,passed,1,1,1,a,m,1",
        "budget,normal,C2,final,passed,0,0,1,b,m,1",
        "budget,reduced,C1,final,passed,0,0,1,c,m,1",
        "budget,reduced,C2,final,passed,0,0,1,d,m,1",
        "budget,reduced,C2,final,run_error,1,,,d,m,1",
        "budget,normal,C1,dev,passed,1,1,1,e,m,1",
    ]
    (tmp_path / "results.csv").write_text(head + "\n".join(rows) + "\n")
    [table] = lab.tables()
    assert [(r["name"], r["main"]["text"]) for r in table["rows"]] == [("Normal limits", "1 of 2"), ("Reduced limits", "0 of 1")]
    assert "1 run left out" in table["note"]


def test_results_show_the_blind_exam_the_middle_run_and_the_harm(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RESULTS_DIR", tmp_path)
    (tmp_path / "common" / "post_fix").mkdir(parents=True)
    for name, passed in (("baseline", 2), ("agent", 1)):
        (tmp_path / "common" / "post_fix" / f"{name}-blind.json").write_text(
            json.dumps([{"passed": i < passed, "result": {}} for i in range(2)])
        )
    for folder, names in (("round3-qwen", ("baseline", "agent")), ("round3-oss20", ("baseline",))):
        (tmp_path / "common" / folder).mkdir()
        for name in names:  # one case was cut off by the checker, so it has no result
            (tmp_path / "common" / folder / f"{name}-sealed.json").write_text(
                json.dumps([{"passed": True, "result": {}}, {"passed": False, "error": "timed out"}])
            )
    head = "experiment,approach,case_id,phase,metric,value,numerator,denominator,raw_trace,model,trial\n"
    rows = [
        f"parallelism,one_worker,C1,final,{m},{v},,,p{t},m,{t}"
        for t, sec in ((1, 90), (2, 20), (3, 24))
        for m, v in (("task_success", 1), ("task_phase_seconds", sec))
    ]
    rows += [
        f"experience,{who},{case},post_fix,passed,{ok},{ok},1,{who}{case},m,1"
        for who, case, ok in (
            ("new_colleague", "E1", 0),
            ("with_experience", "E1", 1),
            ("new_colleague", "E2", 1),
            ("with_experience", "E2", 0),
        )
    ]
    (tmp_path / "results.csv").write_text(head + "\n".join(rows) + "\n")
    held = {t["title"]: t for t in lab.tables()}
    assert [(r["name"], r["main"]["text"]) for r in held["The first blind exam"]["rows"]] == [
        ("Single agent, Gemini 3.5", "2 of 2"),
        ("Our system, Gemini 3.5", "1 of 2"),
    ]
    # A model is shown once both agents have sat the exam: only one of them has on gpt-oss-20b.
    assert [r["name"] for r in held["The second blind exam"]["rows"]] == ["Single agent, Qwen 3.8", "Our system, Qwen 3.8"]
    assert held["Working at the same time"]["rows"][0]["more"][0] == "24"
    assert (
        "repaired 1 kinds of request and broke 1" in held["Learning from mistakes"]["note"]
        and "after a fix" not in held["Learning from mistakes"]["note"]
    )


def test_an_approved_message_reaches_its_reader_and_nobody_else(client):
    document_id, _, version = next(c["ref"] for c in case(client, "meera")["sources"] if c["current"]).rpartition(":")
    source = [{"document_id": document_id, "version": version}]
    text = "The hearing is now on 23 April 2026."
    with web.opened(("nisha", "A")) as (runner, actor):
        runner.store.propose_action(
            "m1",
            {"operation": "send_message", "matter": "A", "title": "Tell Meera", "to": "meera", "text": text},
            source,
            org=actor.org,
            matter="A",
        )
    [waiting] = [a for a in case(client)["actions"] if a["id"] == "m1"]
    assert waiting["text"] == text and case(client, "meera")["inbox"] == []
    for step in ("approve", "save"):
        client.post("/api/action", params={"as": "nisha"}, json={"id": "m1", "shown": waiting["shown"], "step": step}, headers=SAFE)
    assert case(client, "meera")["inbox"] == [{"id": "m1", "from": "Nisha", "text": text}]
    assert case(client, "nisha")["inbox"] == [] and case(client, "farah")["inbox"] == []


def test_an_attack_can_be_started_from_the_app(client):
    done = client.post("/api/attack", json={"name": "rooms"}, headers=SAFE).json()
    assert done["failures"] == 0 and done["detail"]["people_checked"] >= 10_000
    assert client.post("/api/attack", json={"name": "delete"}, headers=SAFE).status_code == 400
    assert client.post("/api/attack", json={"name": "rooms"}).status_code in (400, 403)  # not from another website


def test_start_over_clears_added_papers(client):
    upload(client)
    assert client.post("/api/reset", params={"as": "nisha"}, headers=SAFE).json() == {"state": "reset"}
    assert not any(s["id"].startswith("added-") for s in case(client)["sources"])


# -- not paying twice --------------------------------------------------------------------------------------------------
def test_small_talk_and_repeated_questions_use_no_model(client, monkeypatch):
    calls = []
    monkeypatch.setattr(
        ui, "make_llm", lambda profile: FakeLLM(lambda messages: calls.append(1) or {**QUIET, "summary": "It is on 23 April."})
    )
    assert job(client, "/api/ask", json={"text": "who are u"})[1][-1]["done"]["usage"] is None and not calls
    ask = lambda: job(client, "/api/ask", json={"text": "When is the hearing?"})[1][-1]["done"]
    first = ask()
    spent = len(calls)
    again = ask()
    assert spent and len(calls) == spent and again["again"] and again["answer"] == first["answer"]
    upload(client)
    spent = len(calls)
    assert "again" not in ask() and len(calls) > spent  # a new paper means a new answer


def test_requests_start_alike_so_the_provider_can_reuse_them(client, monkeypatch):
    tell_story(3).store.close()
    seen = []
    monkeypatch.setattr(ui, "make_llm", lambda profile: FakeLLM(lambda messages: seen.append(messages) or QUIET))
    for text in ("What about the bank statement?", "Who signed the certificate and when?"):
        job(client, "/api/ask", json={"text": text})
    one, two = ("".join(m["content"] for m in messages) for messages in (seen[0], seen[-1]))
    alike = next(i for i, (a, b) in enumerate(zip(one, two)) if a != b)
    assert alike > 0.85 * len(one) and "What about the bank statement?" in one[alike - 40 :]


# -- points raised by the outside review -------------------------------------------------------------------------------------
def test_a_changed_action_can_be_approved_again(client):
    runner = tell_story()
    propose(runner)
    act(client, "approve", case(client)["actions"][0]["shown"])
    propose(runner, remind_at="2026-04-25T10:00:00+05:30")
    runner.store.close()
    [card] = case(client)["actions"]
    assert card["approve"] and card["changed"] and not card["blocked"] and not card["save"]
    act(client, "approve", card["shown"])
    assert case(client)["actions"][0]["save"]
    assert not case(client, "dev")["actions"][0]["approve"]


def test_quotes_are_whole_words_and_names_are_not_sentence_ends():
    assert locate("The unpaid amount remains", "paid amount") is None
    assert [r["text"] for r in split("In Aster v. Horizon the claim by Aster Pvt. Ltd. is open. It is due.", set())] == [
        "In Aster v. Horizon the claim by Aster Pvt. Ltd. is open.",
        "It is due.",
    ]


def test_an_approval_or_a_new_day_makes_an_answer_old():
    runner = tell_story()
    propose(runner)
    nisha, seen = ui.actor_of(runner, "nisha"), []
    seen.append(ui._case_state(runner.store, nisha, None))
    ui.approve(runner.store, nisha, "a-1", ui.digest(runner.store.action("a-1")))
    seen.append(ui._case_state(runner.store, nisha, None))
    runner.store.set_kv("clock", "2026-05-01T09:00:00+05:30")
    seen.append(ui._case_state(runner.store, nisha, None))
    runner.store.close()
    assert len(set(seen)) == 3


def test_reading_while_the_case_starts_over_never_fails(client):
    failed = []

    def read():
        for _ in range(12):
            failed.extend([1] if client.get("/api/case", params={"as": "nisha"}).status_code != 200 else [])

    readers = [threading.Thread(target=read) for _ in range(3)]
    for reader in readers:
        reader.start()
    for _ in range(5):
        assert client.post("/api/reset", params={"as": "nisha"}, headers=SAFE).status_code == 200
    for reader in readers:
        reader.join()
    assert not failed


def test_a_very_long_pdf_is_refused_not_cut(monkeypatch):
    import pypdf

    monkeypatch.setattr(pypdf, "PdfReader", lambda file: type("Pdf", (), {"pages": [None] * 61})())
    with pytest.raises(web.HTTPException, match="60 pages"):
        web.extract("long.pdf", b"x")


def test_an_unreviewed_upload_says_so_to_the_team_only(client, monkeypatch):
    monkeypatch.setattr(ui, "make_llm", lambda profile: FakeLLM([]))
    assert upload(client)[1][-1]["done"]["errors"] and not upload(client, "meera")[1][-1]["done"]["errors"]


# -- cases as separate notebooks ---------------------------------------------------------------------------------------------
def at(client, case_id, person="nisha"):
    return client.get("/api/case", params={"as": person, "case": case_id})


def test_each_person_sees_only_their_own_shelf(client):
    mine = case(client)["cases"]
    assert len(mine) == 3 and [c["sample"] for c in mine] == [False, True, True]
    for person in ("arjun", "meera", "farah"):
        assert len(case(client, person)["cases"]) == 1
        assert at(client, mine[1]["id"], person).status_code == 404 == at(client, "N99", person).status_code
        assert at(client, mine[1]["id"], person).json() == at(client, "N99", person).json()
    assert at(client, "B").status_code == 404  # the lead of one supplied case has no way into the other


def test_nothing_passes_between_two_cases_of_the_same_person(client, monkeypatch):
    tell_story(3).store.close()
    other = case(client)["cases"][1]["id"]
    seen = []
    monkeypatch.setattr(ui, "make_llm", lambda profile: FakeLLM(lambda messages: seen.append(json.dumps(messages)) or QUIET))
    there = at(client, other).json()
    assert (
        "matter-a" not in json.dumps({k: v for k, v in there.items() if k != "cases"})
        and not there["research"]
        and there["updates"] is None
    )
    assert client.get("/api/source", params={"as": "nisha", "case": other, "ref": "matter-a-petition:v1"}).status_code == 404
    for approach in ("", "parallel"):
        client.post(
            "/api/ask",
            params={"as": "nisha", "case": other},
            headers=SAFE,
            json={"text": f"What is owed? {approach}", "approach": approach},
        )
    assert seen and not any(word in "".join(seen) for word in ("Aster", "Horizon", "matter-a", "matter A", "A-COUNSEL"))
    assert len(at(client, other).json()["history"]) == 2 and case(client)["history"] == []


def test_opening_a_case(client):
    make = lambda person, title: client.post("/api/cases", params={"as": person}, headers=SAFE, json={"title": title})
    made = make("nisha", "  Sharma   v Lotus ").json()
    assert made["title"] == "Sharma v Lotus" and make("meera", "Mine now").status_code == 403 and make("nisha", " ").status_code == 400
    reply = client.post(
        "/api/upload",
        params={"as": "nisha", "case": made["id"]},
        headers=SAFE,
        files={"file": ("flat.txt", b"The flat was sold on 4 May 2026.")},
        data={"visibility": "matter_shared"},
    )
    assert "done" in reply.text
    assert [s["title"] for s in at(client, made["id"]).json()["sources"]] == ["flat"]
    assert not any(s["title"] == "flat" for s in case(client)["sources"])


def test_orchestration_runs_in_the_app_reads_only_and_shows_its_timing(client, monkeypatch):
    other = case(client)["cases"][1]["id"]
    plan = {
        "tasks": [
            {"id": n, "tool": "read_document", "args": {"document_id": d}, "depends_on": [], "reason": f"Read {n}.", "analyse": None}
            for n, d in (("lease", "sample-lease-extract"), ("letter", "sample-landlord-letter"))
        ]
    }
    final = {
        "final": {
            "outcome": "success",
            "answer": "The deposit was INR 240,000.",
            "facts": {},
            "evidence_ids": ["sample-lease-extract"],
            "rejected_evidence_ids": [],
            "questions": [],
        }
    }
    cites = {"cites": [{"statement": 1, "source": "sample-lease-extract:v1", "quote": "security deposit of INR 240,000"}]}
    monkeypatch.setattr(ui, "make_llm", lambda profile: FakeLLM([plan, final, cites]))
    lines = [
        json.loads(x)
        for x in client.post(
            "/api/ask",
            params={"as": "nisha", "case": other},
            headers=SAFE,
            json={"text": "How much was the deposit?", "approach": "parallel"},
        ).text.splitlines()
    ]
    done = lines[-1]["done"]
    assert {p.get("reads") for p in done["plan"][:2]} == {"sample-lease-extract", "sample-landlord-letter"} and done["plan"][2][
        "name"
    ] == "Write the answer"
    assert done["plan"][2]["start"] >= max(p["end"] for p in done["plan"][:2])
    assert done["statements"][0]["cites"][0]["start"] is not None
    assert any("Planned 2 tasks" in x.get("step", {}).get("text", "") for x in lines)
    assert not at(client, other).json()["actions"] and not at(client, other).json()["todo"]


def test_a_memo_has_titles_and_a_table_whose_rows_carry_quotes():
    rows = split(
        "It is **disputed**.\n\n## What was paid\n\n| Point | Aster | Horizon |\n|---|---|---|\n| Paid | INR 80,000 [a:v1] | INR 480,000. In full |\n\nNothing else.",
        {"a:v1"},
    )
    assert [(r["kind"], r["text"]) for r in rows] == [
        ("text", "It is **disputed**."),
        ("title", "What was paid"),
        ("columns", "| Point | Aster | Horizon |"),
        ("row", "| Paid | INR 80,000 | INR 480,000. In full |"),
        ("text", "Nothing else."),
    ]
    assert rows[3]["refs"] == ["a:v1"] and rows[1]["refs"] == []


def test_initials_do_not_end_a_sentence():
    assert [p["text"] for p in split("We rely on R.L. Kalathia v State. N.T.P.C. Ltd lost. It is settled.", set())] == [
        "We rely on R.L. Kalathia v State.",
        "N.T.P.C. Ltd lost.",
        "It is settled.",
    ]


def test_a_question_about_the_law_is_planned_by_itself_for_the_team_only(client, monkeypatch):
    monkeypatch.setattr(retrieval, "query_vector", lambda _: None)
    final = {"route": "direct", "final": {"outcome": "success", "facts": {}, "answer": "None was found.", "evidence_ids": []}}
    seen = []
    monkeypatch.setattr(ui, "make_llm", lambda profile: FakeLLM(lambda m: seen.append(m) or {**QUIET, **final}))
    ask = lambda text, person="nisha": job(client, "/api/ask", person, json={"text": text})[1][-1]["done"]
    asked = ask("Which judgments help us?")
    assert asked["approach"] == "proposed" and asked["chosen"] and "COURT LIBRARY" in seen[0][-1]["content"]
    assert ask("When is the hearing?")["approach"] == ""
    assert ask("Which judgments help us?", "meera")["approach"] == ""


# -- the story, the trace and the other pages ------------------------------------------------------------
def test_the_story_moves_on_and_the_page_says_in_words_what_changed(client):
    total = case(client)["updates"]["total"]
    for _ in range(total):
        assert job(client, "/api/update", json={})[1][-1]["done"]["errors"] == []
    page = case(client)
    assert page["updates"] == {"done": total, "total": total} and page["title"] == "Aster Components v Horizon Assemblies"
    notice = next(c for c in page["changed"] if c["title"] == "Court notice")
    assert "20 April 2026" in notice["before"] and "23 April 2026" in notice["after"] and notice["date"] == "9 April 2026"
    written = " ".join(t["title"] + t["why"] for t in page["todo"])
    assert "18 April 2026" in written and not re.search(r"\d{4}-\d\d-\d\d|matter-a-", written)  # dates and papers by their names
    assert "error" in job(client, "/api/update", json={})[1][-1]  # nothing is left to deliver
    assert "error" in job(client, "/api/update", person="arjun", json={})[1][-1]  # and only the lead moves the story on


def test_the_steps_of_an_answer_are_shown_only_to_the_person_who_asked(client):
    entry = job(client, "/api/ask", json={"text": "What does the petition ask for?"})[1][-1]["done"]
    steps = lambda person: client.get("/api/trace", params={"as": person, "scope": entry["scope"]}).json()
    assert any(line.startswith("model call (answer): ") and "tokens" in line for line in steps("nisha"))
    assert steps("arjun") == steps("farah") == []


def test_research_from_the_app_needs_a_question_of_the_own_case(client):
    question = case(client)["research"][0]["id"]
    entry = job(client, "/api/research", json={"question": question})[1][-1]["done"]
    assert entry["answer"].startswith("No finding could be verified")  # a model that finds nothing must not sound as if it had
    assert "not available" in job(client, "/api/research", person="farah", json={"question": question})[1][-1]["error"]


def test_the_results_page_has_every_table(client):
    titles = [t["title"] for t in client.get("/api/lab").json()]
    assert titles[0] == "The twelve common cases" and "Under attack" in titles and len(titles) == len(set(titles))
    attacks = next(t for t in client.get("/api/lab").json() if t["title"] == "Under attack")
    assert "A hostile AI: the first version failed 3,000 times out of 3,000." in attacks["note"]  # what went wrong stays on the page


def test_an_answer_is_not_kept_when_something_was_approved_while_it_was_written(client, monkeypatch):
    runner, calls = tell_story(), []
    propose(runner)

    def model(messages):
        calls.append(1)
        if len(calls) == 1:  # the lead approves in another window while the model is still writing
            action = runner.store.action("a-1")
            runner.store.record_approval(
                "now", ui.actor_of(runner, "nisha"), action["payload"], action["sources"], matter="A", action_id="a-1"
            )
        return QUIET

    monkeypatch.setattr(ui, "make_llm", lambda profile: FakeLLM(model))
    for expected in (1, 2, 2):  # the first answer may be outdated and is written again; the second one is kept
        job(client, "/api/ask", json={"text": "What waits for me?"})
        assert len(calls) == expected


def test_the_work_list_shows_urgent_work_first_and_no_paper_the_reader_may_not_open(client):
    runner = tell_story()
    lead = ui.actor_of(runner, "nisha")
    runner.store.add_document("matter-a-secret", "Our private view.", org="O1", matter="A", visibility="lawyer_private")
    for name, priority, due, source in (
        ("later", "normal", "2026-05-01", "matter-a-petition"),
        ("urgent", "high", "", "matter-a-petition"),
        ("soon", "normal", "2026-04-11", "matter-a-petition"),
        ("done", "high", "", "matter-a-petition"),
    ):
        runner.store.seed_record(
            "proposal",
            name,
            {"title": name, "kind": "task", "status": "done" if name == "done" else "open", "priority": priority, "due": due},
            org="O1",
            matter="A",
            visibility="team_internal",
            sources=[{"document_id": source, "version": "v1"}, {"document_id": "matter-a-secret", "version": "v1"}],
        )
    listed = lambda who: [(p["id"], p["sources"]) for p in ui.agenda(runner.store, who)["proposals"]]
    assert [p[0] for p in listed(lead)] == ["urgent", "soon", "later"]
    assert "matter-a-secret:v1" in listed(lead)[0][1] and all(
        sources == ["matter-a-petition:v1"] for _, sources in listed(ui.actor_of(runner, "arjun"))
    )


def test_whatever_a_model_sends_the_page_hears_how_it_ended(client, monkeypatch):
    """Damaged replies all the way to the page. A plan whose arguments were a word once ended an answer with "AttributeError"."""
    import random
    import sys

    sys.path.insert(0, str(config.REPO_ROOT / "experiments"))
    import safety

    monkeypatch.setattr(retrieval, "query_vector", lambda text: None)
    plan = {"route": "plan", "tasks": [{"id": "a", "tool": "read_document", "args": "matter-a-petition", "depends_on": []}]}
    for seed in range(6):
        rng = random.Random(seed)
        replies = lambda messages: plan if "Choose how to handle" in messages[0]["content"] else safety._damage(rng, safety._REPLY, 0.2)
        monkeypatch.setattr(ui, "make_llm", lambda profile: FakeLLM(replies))
        for approach in ("", "proposed"):
            last = job(client, "/api/ask", json={"text": f"What is disputed? ({seed})", "approach": approach})[1][-1]
            assert "done" in last, last
        assert case(client)["title"]
