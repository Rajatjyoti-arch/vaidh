import importlib.util
import json
import re

import pytest

from vaidh import config, data, prompts, research, retrieval
from vaidh.llm import FakeLLM, LLMError
from vaidh.policy import Actor
from vaidh.runtime import Session
from vaidh.store import Store

SAVED = "Whether a disputed no-dues certificate prevents a further payment claim."
ACTOR = Actor("tester", "O1", ("A",), ("matter_shared",))
KEYS = {
    "question",
    "strategy",
    "profile",
    "answer",
    "issues",
    "findings",
    "competing_interpretations",
    "offered_passage_verdict",
    "citation_links",
    "missing_evidence",
    "next_steps",
    "revisions",
    "stop_reason",
    "resources_used",
}


@pytest.fixture(autouse=True)
def offline(tmp_path, monkeypatch):
    def missing():
        raise ImportError("no encoder in tests")

    monkeypatch.setattr(config, "STATE_DIR", tmp_path / "state")
    monkeypatch.setattr(retrieval, "_load_encoder", missing)


def make_session(llm=None, **kw):
    store = Store(":memory:")
    store.add_document(
        "client-note", "We say payment was short. The certificate was signed in a hurry.", org="O1", matter="A", kind="client_message"
    )
    store.add_document("other-matter", "SECRET ceiling figure.", org="O1", matter="B")
    return Session(store, ACTOR, llm or FakeLLM(scripted), **kw)


def scripted(messages):
    """Answers each step by citing tags that really appear in the prompt."""
    prompt = messages[-1]["content"]
    tags = re.findall(r"^(S\d+) ", prompt, re.M)
    finding = {"statement": "A certificate does not always bar a claim.", "stance": "opposes", "evidence": tags[-1:], "reason": "r"}
    bogus = {"statement": "Every claim is barred.", "stance": "supports", "evidence": ["S9999"], "reason": "r"}
    reply = {
        "issues": ["bar"],
        "findings": [finding, bogus],
        "missing_evidence": ["the certificate itself"],
        "next_steps": ["get it"],
        "competing_interpretations": [{"interpretation": "it bars", "evidence": tags[:1], "what_would_make_it_convincing": "proof"}],
    }
    if "Break the question into" in prompt:
        return {"issues": [{"question": "Is it an absolute bar?", "search_query": "no claim certificate absolute bar"}]}
    if "write up to 3 search queries" in prompt:
        return {"queries": ["discharge voucher accord and satisfaction bars further claim"]}
    if "part way through" in prompt:
        return {**reply, "issues": [], "expected_gain": "low", "why": "settled"}
    if "Two researchers" in prompt:
        return {
            "revise": [{"id": "P1", "statement": "A certificate is not always a bar.", "because": "challenge"}],
            "drop": [],
            "open": [{"question": "coercion?", "search_query": "certificate signed under coercion"}],
        }
    if "Check each item" in prompt:
        ids = re.findall(r"^ITEM (\w+):", prompt, re.M)
        return {
            "verdicts": [{"id": i, "verdict": "accepted", "reason": "ok"} for i in ids],
            "answer": "Not always.",
            "offered": {"supports": False, "reason": "no"},
        }
    if "Judge each claim" in prompt:
        ids = re.findall(r"^CLAIM (Q\d+)", prompt, re.M)
        return {"verdicts": [{"id": i, "verdict": "accepted", "evidence": tags[:1], "reason": "ok"} for i in ids]}
    return reply


def assert_exact(evidence, session):
    for item in evidence:
        if item["source_version"] == "clean_v1":
            text = data.source_text(item["document_id"])
        else:
            text = session.store.document(item["document_id"], item["source_version"])["text"]
        assert text[item["start"] : item["end"]] == item["text"] and item["text"]


def test_saved_query_vector_gives_hybrid_without_encoder():
    for profile in ("plain", "metadata"):
        hits = retrieval.search(SAVED, profile, 5)
        assert {h.mode for h in hits} == {"hybrid"} and len(hits) == 5
        families = [data.judgments()[h.document_id]["case_family_id"] for h in hits]
        assert len(set(families)) == 5
        assert all(data.source_text(h.document_id, h.source_version)[h.start : h.end] == h.text for h in hits)


def test_unknown_query_falls_back_to_lexical_and_says_so():
    hits = retrieval.search("limitation period for filing an arbitration application", mode="dense")
    assert hits and {h.mode for h in hits} == {"lexical"}
    assert retrieval.encoder_status()["available"] is False
    assert retrieval.search("qzxv wqpl") == [] and retrieval.search(SAVED, document_ids=[]) == []
    one = retrieval.search(SAVED, k=3, document_ids=[hits[0].document_id])
    assert {h.document_id for h in one} == {hits[0].document_id}


def test_locate_tolerates_spacing_and_ligatures_but_not_changed_words():
    document_id = retrieval.search(SAVED)[0].document_id
    text = data.source_text(document_id)
    start = text.index("certificate", 2000)
    original = text[start : start + 120].strip()
    for quote in (original, original.replace(" ", "\n  "), original.replace("fi", "ﬁ")):
        found = retrieval.locate(document_id, quote)
        assert text[found["start"] : found["end"]] == found["text"] == original
    assert retrieval.locate(document_id, original.replace("certificate", "receipt")) is None
    assert retrieval.locate(document_id, "the") is None and retrieval.locate("nope", original) is None


def test_units_disabling_and_citations():
    session = make_session()
    research.register_research_tools(session, disabled=frozenset({"ner"}))
    document_id = retrieval.search(SAVED)[0].document_id
    for unit_id in data.UNITS:
        out = session.tool("court_unit", unit_id=unit_id, document_id=document_id).data
        assert out["available"] is (unit_id != "ner") and len(json.dumps(out)) < 5000
    cited = session.tool("follow_citations", document_id=document_id).data["authorities"]
    assert any(a["resolved"] and a["to_document_id"] in data.judgments() for a in cited)
    assert any(not a["resolved"] and a["note"] == "the authority is not in the library" for a in cited)
    part = session.tool("read_judgment", document_id=document_id, offset=5000, max_chars=900).data
    assert part["start"] <= 5000 < part["end"] and part["end"] - part["start"] <= 900
    assert data.source_text(document_id)[part["start"] : part["end"]] == part["text"]
    research.register_research_tools(session, disabled=frozenset({"read_judgment"}))
    assert session.tool("read_judgment", document_id=document_id).error == "unavailable"


@pytest.mark.parametrize("strategy", research.STRATEGIES)
def test_each_strategy_returns_checked_findings(strategy):
    session = make_session()
    text = data.source_text(retrieval.search(SAVED)[0].document_id)
    offered = {
        "document_id": retrieval.search(SAVED)[0].document_id,
        "source_version": "clean_v1",
        "start": 2000,
        "end": 2000 + len(text[2000:2200]),
    }
    out = research.investigate(session, SAVED, strategy, offered_passage=offered)
    assert set(out) == KEYS
    accepted = [f for f in out["findings"] if f["status"] == "accepted"]
    rejected = [f for f in out["findings"] if f["status"] == "rejected"]
    assert accepted and rejected and all(f["evidence"] for f in accepted)
    for finding in out["findings"]:
        assert_exact(finding["evidence"], session)
    assert out["offered_passage_verdict"]["supports"] is False
    assert out["citation_links"] and out["revisions"] and out["stop_reason"]
    assert out["resources_used"]["search_courts"] and out["answer"].startswith("Not always.")
    prompts_sent = json.dumps(session.llm.calls)
    assert "SECRET" not in prompts_sent and "signed in a hurry" in prompts_sent
    if strategy == "adversarial":
        challenger = next(c for c in session.llm.calls if "write up to 3 search queries" in c[-1]["content"])
        assert "does not always bar" not in challenger[-1]["content"]
    assert len(session.llm.calls) <= 8


def test_outcome_line_is_not_support():
    document_id, record = next((d, r) for d, r in data.judgments().items() if "appeal is allowed" in r["text"].lower())
    start = record["text"].lower().index("appeal is allowed") - 4
    out = research.investigate(
        make_session(),
        SAVED,
        "retrieve_verify",
        offered_passage={"document_id": document_id, "source_version": "clean_v1", "start": start, "end": start + 21},
    )
    assert out["offered_passage_verdict"]["supports"] is False
    assert "outcome" in out["offered_passage_verdict"]["reason"]


def test_zero_hits_and_failures_are_reported_honestly():
    session = make_session(FakeLLM([]))
    session.tools.clear()
    research.register_research_tools(session, disabled=frozenset({"search_courts"}))
    out = research.investigate(session, "anything", "retrieve_verify")
    assert not session.llm.calls and out["findings"] == [] and out["stop_reason"].startswith("no_sources")
    assert any("unavailable" in m for m in out["missing_evidence"])

    broken = make_session(FakeLLM(lambda _: LLMError("down")))
    out = research.investigate(broken, SAVED, "iterative")
    assert out["findings"] == [] and "no conclusion" in out["answer"]

    garbage = make_session(FakeLLM(lambda _: "not json"))
    assert research.investigate(garbage, SAVED, "adversarial")["findings"] == []


def test_budget_end_leaves_findings_unverified():
    out = research.investigate(make_session(max_model_calls=1), SAVED, "retrieve_verify")
    assert out["findings"] and not any(f["status"] == "accepted" for f in out["findings"])
    out = research.investigate(make_session(max_tool_calls=3), SAVED, "iterative")
    assert out["stop_reason"].startswith("budget_exhausted") and set(out) == KEYS


def judge_from_own_passages(messages, shift=0):
    """Accept every claim, citing the first sentence under it, or under a later claim when shifted."""
    blocks = re.split(r"^CLAIM (Q\d+)", messages[-1]["content"], flags=re.M)[1:]
    if not blocks:
        return {"queries": ["exception to the certificate"]}
    ids, tags = blocks[::2], [re.findall(r"^(S\d+) ", b, re.M) for b in blocks[1::2]]
    foreign = next((t for t in tags[-1] if t not in tags[0]), None)
    return {
        "verdicts": [{"id": i, "verdict": "accepted", "evidence": [foreign if shift and n == 0 else tags[n][0]]} for n, i in enumerate(ids)]
    }


def test_a_claim_cannot_borrow_another_claims_passage():
    session = make_session(FakeLLM(lambda m: judge_from_own_passages(m, shift=1)))
    out = research.judge_claims(session, [SAVED, "Fifth claim on limitation of appeals."], "retrieve_verify")
    assert [o["verdict"] for o in out] == ["uncertain", "accepted"]


@pytest.mark.parametrize("strategy", research.STRATEGIES)
def test_judge_claims_cites_evidence_and_keeps_order(strategy):
    session = make_session(FakeLLM(lambda m: judge_from_own_passages(m)))
    claims = [
        SAVED,
        "A certificate always ends a claim.",
        "A third claim about payment certificates.",
        "Fourth claim on coercion.",
        "Fifth claim on arbitration.",
    ]
    out = research.judge_claims(session, claims, strategy)
    assert [o["claim"] for o in out] == claims and all(o["verdict"] == "accepted" for o in out)
    for row in out:
        assert_exact(row["evidence"], session)
    silent = make_session(FakeLLM(lambda _: {"verdicts": [{"id": "Q1", "verdict": "accepted", "evidence": ["S999"]}]}))
    assert research.judge_claims(silent, ["certificate claim"], strategy)[0]["verdict"] == "uncertain"


def test_runner_loads_only_listed_context_and_records_metrics(tmp_path, monkeypatch, capsys):
    spec = importlib.util.spec_from_file_location("investigation", config.REPO_ROOT / "experiments/investigation.py")
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    monkeypatch.setattr(config, "RESULTS_DIR", tmp_path / "results")
    monkeypatch.setattr(runner, "LLM", lambda *a, **k: FakeLLM(scripted))
    item = runner.question("R02")
    session = runner.make_session(item, FakeLLM([]), "x")
    loaded = sorted(f"{d['doc_id']}:{d['version']}" for d in session.workspace.documents())
    assert loaded == sorted(item["context_versions"])
    runner.main(["run", "--case", "R02", "--approach", "retrieve_verify", "--retrieval", "plain"])
    runner.main(["score", "--case", "R02", "--approach", "retrieve_verify", "--retrieval", "plain"])
    table = (tmp_path / "results/results.csv").read_text()
    assert "offsets_exact" in table and "false_acceptance" in table
    capsys.readouterr()


def test_the_evolving_question_sees_the_corrected_reply_as_current_and_the_old_one_as_replaced(tmp_path, monkeypatch, capsys):
    spec = importlib.util.spec_from_file_location("investigation", config.REPO_ROOT / "experiments/investigation.py")
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    monkeypatch.setattr(config, "RESULTS_DIR", tmp_path / "results")
    seen = []
    monkeypatch.setattr(runner, "LLM", lambda *a, **k: FakeLLM(lambda messages: seen.append(messages[-1]["content"]) or scripted(messages)))
    session = runner.make_session(runner.question("R03"), FakeLLM([]), "x")
    replies = {d["version"]: d["status"] for d in session.workspace.documents() if d["doc_id"] == "matter-a-response"}
    assert replies == {"v1": "superseded", "v2": "current"}
    runner.main(["run", "--case", "R03", "--approach", "iterative", "--retrieval", "plain"])
    assert any("28 March 2026" in text and "30 March 2026" in text for text in seen)  # both dates, so that the change can be told
    capsys.readouterr()


def test_decorated_item_ids_still_reach_their_finding():
    assert [research._short_id(v) for v in ("P1", "ITEM P1", "item c12", "CLAIM Q3:", None)] == ["P1", "P1", "C12", "Q3", "None"]


def copies_the_example(bad_replies):
    """`scripted`, but the first `bad_replies` verification replies name their items as an example id might."""
    seen = []

    def reply(messages):
        out = scripted(messages)
        prompt = messages[-1]["content"]
        if "verdicts" in out:
            seen.append(prompt)
            if len(seen) <= bad_replies:
                out = {**out, "verdicts": [{**v, "id": f"Z{n}"} for n, v in enumerate(out["verdicts"], 1)]}
        return out

    return reply, seen


def mismatches(session):
    return [e["data"] for e in session.store.trace() if e["type"] == "verdict_ids_mismatch"]


def unchecked(out):
    return sum(f["reason"].startswith("not checked") for f in out["findings"])


@pytest.mark.parametrize("bad, calls, left_unchecked", [(0, 1, 0), (1, 2, 0), (2, 2, 1)])
def test_wrong_verdict_ids_are_asked_again_once_and_never_guessed(bad, calls, left_unchecked):
    reply, seen = copies_the_example(bad)
    session = make_session(FakeLLM(reply))
    out = research.investigate(session, "Does a certificate bar a claim?", "retrieve_verify")
    assert len(seen) == calls and unchecked(out) == left_unchecked
    assert seen[0].rstrip().endswith("copied exactly: F1")
    assert [m["expected"] for m in mismatches(session)] == [["F1"]] * bad
    assert [m["received"] for m in mismatches(session)] == [["Z1"]] * bad
    assert [f["status"] for f in out["findings"] if f["id"] == "F1"] == ["uncertain" if left_unchecked else "accepted"]


def test_no_second_request_without_a_call_left():
    reply, seen = copies_the_example(9)
    session = make_session(FakeLLM(reply), max_model_calls=2)
    out = research.investigate(session, "Does a certificate bar a claim?", "retrieve_verify")
    assert len(seen) == 1 and unchecked(out) == 1 and len(mismatches(session)) == 1


def test_only_the_missing_item_is_asked_again():
    asked = []

    def reply(messages):
        prompt = messages[-1]["content"]
        out = scripted(messages)
        if "Judge each claim" in prompt:
            asked.append(re.findall(r"^CLAIM (Q\d+)", prompt, re.M))
            if len(asked) == 1:
                out["verdicts"][1]["id"] = "Q9"
        return out

    session = make_session(FakeLLM(reply))
    out = research.judge_claims(session, [SAVED, "Fifth claim on limitation of appeals."], "retrieve_verify")
    assert asked == [["Q1", "Q2"], ["Q2"]] and [o["verdict"] for o in out] == ["accepted", "accepted"]
    assert mismatches(session)[0]["received"] == ["Q1", "Q9"]


@pytest.mark.parametrize("bad, calls, verdict", [(0, 1, "accepted"), (1, 2, "accepted"), (2, 2, "uncertain")])
def test_claim_verdicts_with_wrong_ids(bad, calls, verdict):
    reply, seen = copies_the_example(bad)
    session = make_session(FakeLLM(reply))
    [row] = research.judge_claims(session, [SAVED], "retrieve_verify")
    assert len(seen) == calls and row["verdict"] == verdict
    assert row["reason"].startswith("not checked") is (verdict == "uncertain")


def test_no_instruction_shows_an_item_id_to_copy():
    for name in ("research_verify", "research_claims", "research_round", "research_reconcile"):
        assert not re.search(r'"id":\s*"[A-Z]\d+"', prompts.get(name)), name


def test_findings_without_a_verdict_are_counted_in_the_metrics():
    spec = importlib.util.spec_from_file_location("investigation_metrics", config.REPO_ROOT / "experiments/investigation.py")
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    reply, _ = copies_the_example(2)
    session = make_session(FakeLLM(reply))
    out = research.investigate(session, "Does a certificate bar a claim?", "retrieve_verify")
    assert runner.operational_metrics(out, session, 1.0)["findings_unchecked"] == 1
    session = make_session()
    out = research.investigate(session, "Does a certificate bar a claim?", "retrieve_verify")
    assert runner.operational_metrics(out, session, 1.0)["findings_unchecked"] == 0


# -- reading and quoting ------------------------------------------------------------------------------------
def test_a_search_inside_named_judgments_is_shared_out_and_prefers_court_reasoning():
    session = make_session()
    research.register_research_tools(session)
    names = [h["document_id"] for h in session.tool("search_courts", query=SAVED, k=3).data]
    inside = session.tool("search_courts", query=SAVED, k=6, document_ids=names).data
    assert [h["document_id"] for h in inside[:3]] and {h["document_id"] for h in inside[:3]} == set(names)
    assert all(0 <= h["court_reasoning"] <= 1 for h in inside)
    register = make_session()
    research.register_research_tools(register, disabled=frozenset({"rhetorical_roles"}))
    assert all("court_reasoning" not in h for h in register.tool("search_courts", query=SAVED, k=2, document_ids=names).data)


def client_work(text):
    session = make_session()
    session.store.add_document("letter", text, org="O", matter="M", kind="party_record")
    work = research._Work(session, "q", "retrieve_verify", "plain", "")
    work.client[("letter", "v1")] = {"kind": "party_record", "text": text, "sentences": research._split(text)}
    return work


def test_client_papers_are_split_into_sentences_not_lines():
    text = (
        "PETITION\nP1. Aster claims payment from Horizon under order No. 17. The\ninvoice is unpaid.\nP2. It says INR 400,000 remains\ndue.\n\n"
        "Subject: Our diary\nIs it on the 18th?"
    )
    pieces = research._split(text)
    assert [" ".join(p["text"].split()) for p in pieces] == [
        "PETITION",
        "P1. Aster claims payment from Horizon under order No. 17.",
        "The invoice is unpaid.",
        "P2. It says INR 400,000 remains due.",
        "Subject: Our diary Is it on the 18th?",
    ]
    assert all(text[p["start"] : p["end"]] == p["text"] for p in pieces)


def test_a_quotation_keeps_its_limit_and_grows_only_inside_its_paragraph():
    long = "This other paragraph is about something else entirely and must never be added to a quotation. " * 3
    work = client_work(
        "A signed receipt ends the claim. However, a receipt taken by force does not.\n\n"
        + long
        + "\n\nThe buyer paid late. That is not disputed."
    )
    quote = lambda i: work.evidence([work.tag("letter", "v1", i)])[0]["text"]
    assert quote(0) == "A signed receipt ends the claim. However, a receipt taken by force does not."
    last = len(work.client[("letter", "v1")]["sentences"]) - 1
    assert quote(last) == "The buyer paid late. That is not disputed."


def test_a_court_quotation_is_long_enough_to_judge_and_stays_exact():
    work = client_work("Nothing.")
    for document_id in list(research._court_sentences())[:12]:
        for index in range(0, len(research._court_sentences()[document_id]), 9):
            (item,) = work.evidence([work.tag(document_id, "clean_v1", index)])
            one = research._court_sentences()[document_id][index]
            assert item["start"] <= one["start"] and item["end"] >= one["end"]
            assert len(item["text"]) <= max(research.QUOTE_MOST, len(one["text"])) and work.exists(item)


def test_findings_about_the_client_record_must_rest_on_a_client_paper():
    work = client_work("Horizon says it paid in full. No bank statement is attached.")
    paper, court = work.tag("letter", "v1", 0), work.tag(next(iter(research._court_sentences())), "clean_v1", 0)
    draft = research._Draft(work)
    draft.absorb(
        {
            "findings": [],
            "matter_findings": [
                {"statement": "Horizon asserts full payment.", "evidence": [paper, court]},
                {"statement": "Horizon says so again.", "evidence": [paper]},
                {"statement": "A court settled it.", "evidence": [court]},
            ],
        }
    )
    assert [(f["id"], f["stance"], f["refs"]) for f in draft.findings] == [("M1", "context", [paper])]


def test_a_case_is_looked_up_by_name_or_citation_without_its_text():
    session = make_session()
    research.register_research_tools(session)
    find = lambda name: session.tool("find_judgment", case_name=name).data
    for name in ("Syed Peda Aowlia v Public Prosecutor", "2008 (11) SCC 394"):
        assert find(name)["matches"][0]["document_id"] == "sc-eeb77cf166077664"
    other = find("Jaswant Singh v. State of Haryana")  # the library has Jaswant Singh v. State of Punjab
    assert not other["in_library"] and not other["matches"] and any("Punjab" in t for t in other["other_cases_with_similar_names"])
    assert not find("Zzyzx Traders v Qwerty Mills")["other_cases_with_similar_names"]
    assert "text" not in str(find("Syed Peda Aowlia v Public Prosecutor"))


def test_a_final_order_is_the_courts_own_words_from_the_end_of_every_judgment():
    plain = lambda text: " ".join(text.split())
    for document_id in data.judgments():
        text, order = plain(data.source_text(document_id)), research.final_order(document_id)
        assert 60 < len(order) <= 950 and all(plain(piece) in text for piece in order.split(" ... ")), document_id
        assert text.rfind(plain(order.split(" ... ")[-1])) > 0.5 * len(text), document_id


def test_the_eight_saved_analyses_are_shown_short():
    s = make_session()
    research.register_research_tools(s)
    judgment = next(i for i, j in data.judgments().items() if "Boghara" in j["title"])
    shown = {u["unit_id"]: s.tool("court_unit", unit_id=u["unit_id"], document_id=judgment).data["output"] for u in data.unit_catalogue()}
    assert len(shown) == 8 and all(output and len(json.dumps(output)) < 6000 for output in shown.values())
    assert set(shown["conclusions"]) == {"text", "outcome", "finality"} and shown["citations"][0]["case_name"]
    assert "evidence" not in json.dumps(shown["metadata"]) and "RATIO" in shown["rhetorical_roles"]["passages_by_label"]


def test_both_sides_are_weighed_with_their_findings_and_the_role_of_each_sentence():
    seen = []
    research.investigate(
        make_session(FakeLLM(lambda messages: seen.append(messages[-1]["content"]) or scripted(messages))), SAVED, "adversarial"
    )
    weighed = next(text for text in seen if "Two researchers" in text)
    assert re.search(r"POSITION:\nP1 \(opposes, cites S\d+\): A certificate does not always bar a claim\.", weighed)
    assert "CHALLENGE:\n(none yet)" in weighed  # the challenger said the same, and a point counts once
    assert any(re.search(r"^S\d+ \[(RATIO|ANALYSIS|ARG_\w+|FAC|RPC|PRE_\w+)", text, re.M) for text in seen)


def test_of_a_long_passage_the_part_that_answers_the_query_is_shown():
    document_id = next(i for i, j in data.judgments().items() if "Boghara" in j["title"])
    sentences = research._court_sentences()[document_id]
    passage = " ".join(s["text"] for s in sentences[40:110])
    starts = {query: research._anchor(document_id, passage, query)[0] for query in (sentences[48]["text"], sentences[100]["text"])}
    first, last = starts.values()
    assert first <= 48 and 90 < last <= 100  # two questions about one long passage open it at two places


def test_the_practice_questions_are_scored_against_their_own_answer_key(monkeypatch):
    from pathlib import Path

    from vaidh.evaluation import research_score as rs

    monkeypatch.setattr(rs, "_development", None)
    practice = json.loads((Path(__file__).resolve().parents[1] / "experiments" / "cases" / "research_dev.json").read_text())
    question = practice["questions"][0]["question_id"]
    rs.use_development_set(practice)
    found, needed = rs.score_investigation(question, {})["evidence_coverage"]
    assert found == 0 and needed >= 5
