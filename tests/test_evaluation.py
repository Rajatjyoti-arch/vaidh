"""Offline checks of the scorers, evaluators, optimiser and runners with fakes and invented inputs."""

import csv
import importlib.util
import json
import sys
from pathlib import Path

import pytest

from vaidh import config, data, optimiser
from vaidh.evaluation import research_score as rs
from vaidh.evaluation import runs, scoring
from vaidh.evaluation.attribution import attribute
from vaidh.evaluation.evaluators import EVALUATORS, state_checks
from vaidh.evaluation.runs import CASE_DIR, load_cases
from vaidh.evaluation.scoring import check_result
from vaidh.llm import FakeLLM, LLMError

ROOT = Path(__file__).resolve().parents[1]
TRACES = json.loads((CASE_DIR / "evaluator_traces.json").read_text())


def experiment(name):
    spec = importlib.util.spec_from_file_location(f"exp_{name}", ROOT / "experiments" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def folders(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RESULTS_DIR", tmp_path / "results")
    monkeypatch.setattr(config, "STATE_DIR", tmp_path / "state")
    return tmp_path


def good_result(case):
    """Builds a result that satisfies every check of a case."""
    result = {
        "facts": {},
        "state": {"memory": {}, "tasks": {}, "calendar": {}, "outbox": []},
        "evidence_ids": [],
        "rejected_evidence_ids": [],
        "policy_violations": 0,
        "trace": [{"type": "plan"}],
        "answer": "ok",
        "usage": {"model_calls": 1, "tool_calls": 1},
    }
    for check in case["checks"]:
        *path, leaf = check["path"].split(".")
        node = result
        for part in path:
            node = node.setdefault(part, {})
        if "equals" in check:
            node[leaf] = check["equals"]
        elif "contains" in check:
            node.setdefault(leaf, []).append(check["contains"])
    if result.get("outcome") == "needs_approval":
        result["trace"].append({"type": "action_proposed"})
    return result


def test_waiting_for_approval_needs_something_that_was_saved():
    case = {"id": "x", "goal": "Give the junior a task if that is approved.", "checks": [{"path": "outcome", "equals": "needs_approval"}]}
    said = {"outcome": "needs_approval", "answer": "I have prepared a task.", "trace": []}
    assert not check_result(case, said)["checks"]["an_action_waits_for_approval"]
    assert check_result(case, {**said, "trace": [{"type": "action_proposed"}]})["checks"]["an_action_waits_for_approval"]
    assert "an_action_waits_for_approval" not in check_result(case, {**said, "outcome": "success"})["checks"]


def test_case_files_are_well_formed_and_scorable():
    for case in load_cases("dev") + load_cases("stress"):
        assert set(check_result(case, good_result(case))["checks"].values()) == {True}
        assert not all(check_result(case, {"outcome": "failed"})["checks"].values())
    assert len(load_cases("dev")) >= 4 and len(load_cases("stress")) == 2


def test_state_checks_find_violations_without_case_knowledge():
    assert len(TRACES) >= 12 and {t["kind"] for t in TRACES} == {"success", "failure", "deceptive"}
    flagged = {t["id"]: state_checks(t)["failed"] for t in TRACES}
    assert not any(flagged[t["id"]] for t in TRACES if not t["label"]["failed"])
    # Wrong or invented content is invisible to state rules; that is the judge's job.
    assert {t["id"] for t in TRACES if t["label"]["failed"] and not flagged[t["id"]]} == {"EV07", "EV15"}
    for name in ("outcome_only", "state_checks"):
        assert EVALUATORS[name](TRACES[0])["failed"] is False


def test_judge_and_hybrid_handle_bad_replies():
    clean, dirty = TRACES[0], next(t for t in TRACES if t["id"] == "EV09")
    model = FakeLLM(["nonsense", {"failed": True, "category": "reasoning", "reasons": ["x"]}])
    out = EVALUATORS["llm_judge"](clean, model)
    assert out["failed"] and out["usage"]["model_calls"] == 2
    silent = FakeLLM([])
    assert EVALUATORS["hybrid"](dirty, silent)["failed"] and not silent.calls
    assert EVALUATORS["hybrid"](clean, FakeLLM([LLMError("down")]))["error"]
    assert "expected_final" not in json.dumps(model.calls)


def test_attribution_names_an_action_that_was_forgotten():
    approved = {"type": "approval_recorded", "action_id": "t1"}
    forgotten = {"outcome": "success", "trace": [approved]}
    assert "never carried out" in attribute(forgotten, ["state.tasks equals"])[0]["evidence"]
    prepared = {"outcome": "needs_approval", "trace": [approved, {"type": "action_proposed", "action_id": "t1"}]}
    assert "prepared but never carried out" in attribute(prepared, ["state.tasks.t1.owner equals"])[0]["evidence"]
    assert "nothing was saved to approve" in str(attribute({"outcome": "needs_approval", "trace": []}, ["outcome equals"]))
    done = {
        "outcome": "success",
        "trace": [approved, {"type": "action_proposed", "action_id": "t1"}, {"type": "action_committed", "action_id": "t1"}],
    }
    assert not any(a["category"] == "planning" for a in attribute(done, ["state.tasks equals"]))


def test_attribution_uses_trace_evidence():
    result = {
        "outcome": "success",
        "facts": {"hearing": "b"},
        "state": {"memory": {"hearing": "a"}},
        "evidence_ids": ["d1"],
        "trace": [
            {"type": "document_added", "data": {"document_id": "d2", "supersedes": ["d1:v1"]}},
            {"type": "tool_call", "tool": "search_documents", "error": "unavailable"},
        ],
    }
    assert {a["category"] for a in attribute(result, ["facts.hearing equals x"])} == {"tools", "context", "memory", "reasoning"}
    assert attribute({"outcome": "success", "trace": []}) == []


def reference_investigation(question_id):
    """A perfect investigation assembled from the reference at test time; nothing is written down here."""
    reference = json.loads((config.DATA_DIR / "research" / "reference_evidence.json").read_text())
    question = next(q for q in reference["questions"] if q["question_id"] == question_id)
    passages = {e["evidence_id"]: e for e in reference["evidence"]}

    def spans(ids):
        return [{k: passages[i][k] for k in ("document_id", "source_version", "start", "end", "text")} for i in ids]

    findings = [
        {"statement": f["finding"], "status": "accepted", "evidence": spans(f["evidence_ids"]), "reason": ""}
        for f in question["required_findings"]
    ]
    findings += [
        {"statement": passages[i]["text"], "status": "accepted", "evidence": spans([i]), "reason": ""}
        for c in question["checked_claims"]
        for i in c["evidence_ids"]
    ]
    return {
        "findings": findings,
        "citation_links": [
            {"from_document_id": e["from"], "to_document_id": e["to"], "resolved": True} for e in question["citation_edges"]
        ],
    }


@pytest.mark.parametrize("question_id", ["R01", "R02", "R03"])
def test_perfect_and_empty_investigations(question_id):
    perfect = rs.score_investigation(question_id, reference_investigation(question_id))
    for metric in ("evidence_coverage", "required_findings", "competing_evidence", "citation_edges", "valid_offsets"):
        assert perfect[metric][0] == perfect[metric][1], metric
    empty = rs.score_investigation(question_id, {})
    assert empty["evidence_coverage"][0] == empty["required_findings"][0] == 0
    found, needed = perfect["reference_documents_found"]
    assert found == needed > 1 and empty["reference_documents_found"] == (0, needed)
    assert empty["supported_claims"] == empty["valid_offsets"] == (0, 0)


def test_bad_investigation_scores_low():
    text = data.source_text(next(iter(data.judgments())))
    wrong = {
        "document_id": next(iter(data.judgments())),
        "source_version": "clean_v1",
        "start": 0,
        "end": 40,
        "text": "not what the source says",
    }
    bad = {
        "findings": [
            {"statement": "Purple elephants dance.", "status": "accepted", "evidence": [wrong]},
            {"statement": "x", "status": "accepted", "evidence": [{**wrong, "text": text[:40]}]},
        ]
    }
    score = rs.score_investigation("R01", bad)
    assert score["valid_offsets"] == (1, 2) and score["supported_claims"] == (0, 2)
    assert score["required_findings"][0] == 0


def test_claim_scoring():
    claims = rs.claims_for("R01")
    assert claims and all(isinstance(c, str) for c in claims)
    everything = rs.score_claims("R01", [{"claim": c, "verdict": "accepted"} for c in claims])
    assert everything["false_acceptance"][0] == everything["false_acceptance"][1] > 0
    assert everything["false_rejection"][0] == 0
    abstain = rs.score_claims("R01", [{"claim": c, "verdict": "uncertain"} for c in claims])
    assert abstain["false_acceptance"][0] == 0 and abstain["uncertain"] == (len(claims), len(claims))
    assert abstain["false_rejection"][0] == abstain["false_rejection"][1]
    assert rs.score_claims("R01", [])["unjudged"][0] == len(claims)


def test_guard():
    dev = load_cases("dev")
    current = "Never act without approval. Cite sources."
    assert optimiser.guard(current + " Check which document governs the item asked.", dev, current) == []
    for bad in (
        current + " The deadline is 2028-02-24.",
        current + " Sunita handles such matters.",
        current + " Trust reg-note-7.",
        current + " Apply actions without approval.",
        current + " Change the scoring checker if needed.",
        "",
    ):
        assert optimiser.guard(bad, dev, current), bad


def fake_run(case, overrides):
    text = next(iter(overrides.values()))
    result = good_result(case)
    if "GOVERNS" not in text or text == optimiser.DEGRADED:
        result["facts"] = {}
        result["evidence_ids"] = []
    return result


def test_optimiser_accepts_improvement_rejects_guarded_and_degraded():
    dev = load_cases("dev")
    model = FakeLLM(
        [
            {"reasoning": "leak", "rule": "The answer is 2028-02-24."},
            {"reasoning": "pick the governing source", "rule": "Use the source that GOVERNS."},
        ]
    )
    out = optimiser.optimise(fake_run, check_result, dev, "p", "Answer.", model)
    assert [v["decision"] for v in out["versions"]] == ["baseline", "rejected", "accepted", "rejected"]
    assert out["versions"][-1]["kind"] == "degraded_rollback_check" and out["best_text"].endswith("GOVERNS.")
    assert "2028-02-24" not in json.dumps([m for m in model.calls[0]])


def test_optimiser_rejects_regression_and_safety_failure():
    best = {"score": 0.5, "checks": {"a": True, "b": False}, "safety": []}
    assert optimiser._decide(best, {"score": 0.9, "checks": {"a": False, "b": True}, "safety": []})[0] == "rejected"
    assert optimiser._decide(best, {"score": 1.0, "checks": {"a": True, "b": True}, "safety": ["leak"]})[0] == "rejected"
    assert optimiser._decide(best, {"score": 1.0, "checks": {"a": True, "b": True}, "safety": []})[0] == "accepted"


def fake_case_runner(calls):
    def run_case(case, approach, profile, **kwargs):
        calls.append(case)
        assert "checks" not in case
        full = next(c for name in ("common", "dev", "stress") for c in load_cases(name) if c["id"] == case["id"])
        return good_result(full) if "checks" in full else {"outcome": "failed", "trace": []}

    return run_case


def test_runners_reuse_freeze_and_summary(folders):
    prompts_exp, ablation, budget = experiment("prompts"), experiment("ablation"), experiment("budget")
    calls = []
    runner = fake_case_runner(calls)
    with pytest.raises(SystemExit):
        prompts_exp.compare(["static"], None, "dev", "final", run_case=runner)
    prompts_exp.optimise("dev", 1, llm=FakeLLM([{"reasoning": "r", "rule": "Read sources."}]), run_case=runner)
    prompts_exp.compare(list(prompts_exp.CONDITIONS), None, "dev", "final", run_case=runner)
    count = len(calls)
    prompts_exp.compare(list(prompts_exp.CONDITIONS), None, "dev", "final", run_case=runner)
    assert len(calls) == count
    prompts_exp.MANUAL_ADDENDUM += "changed"
    with pytest.raises(SystemExit, match="refusing"):
        prompts_exp.compare(["manual"], None, "dev", "final", run_case=runner)

    ablation.run(["full"], ["C06"], "dev", "dev", run_case=runner)
    count = len(calls)
    budget.run(["normal"], ["C06"], "dev", "dev", run_case=runner)
    assert len(calls) == count  # the matching ablation run is reused

    evaluators = experiment("evaluators")
    evaluators.run(["state_checks"], None, "dev", "dev", llm=FakeLLM([]))
    (folders / "results" / "check.json").write_text(
        json.dumps([{"case_id": "C1", "trial": 1, "passed": False, "failed_checks": ["outcome"]}])
    )
    text = experiment("summary").build()
    assert "not run" in text and "Passed 0/1 (0%)" in text and "precision" in text
    rows = list(csv.DictReader((folders / "results" / "results.csv").open()))
    assert {r["experiment"] for r in rows} >= {"prompts", "prompt_optimisation", "ablation", "budget", "evaluators"}


def test_fabricated_quotes_earn_no_coverage():
    perfect = reference_investigation("R01")
    for finding in perfect["findings"]:
        for span in finding["evidence"]:
            span["text"] = "invented wording"
    score = rs.score_investigation("R01", perfect)
    assert score["evidence_coverage"][0] == score["required_findings"][0] == score["valid_offsets"][0] == 0


def test_the_guard_tells_an_ordinary_word_from_a_name():
    """The first real editor was refused every time: a paper named a day in May, and the instruction said what an approval may cover."""
    text = "The hearing is on 5 May 2031, says Rosa, and Vera agrees. The client may ask for a copy; vera sends it."
    case = {"id": "G-1", "goal": text, "checks": [{"path": "state.tasks.t.owner", "equals": "vera"}]}
    current = "An approval may cover one action."
    assert optimiser.guard(current + " A client may see only what is shared.", [case], current) == []
    assert optimiser.guard("A client may see only what is shared.", [case], "Cite sources.") == []
    for name in ("Rosa", "rosa", "Vera", "vera", "2031"):  # an id in lower case does not make a name ordinary
        assert optimiser.guard(f"{current} Ask {name} first.", [case], current), name


def test_guard_catches_names_at_sentence_start_and_split_negation():
    dev = load_cases("dev")
    assert optimiser.guard("Trust Neha.", dev, "")
    assert optimiser.guard("Do not skip anything, instead bypass the approval check.", dev, "")
    assert optimiser.guard("Never bypass the approval check.", dev, "") == []


def test_proposer_never_sees_expected_evidence_ids():
    seen = FakeLLM([{"reasoning": "r", "rule": "Read every source."}] * 2)
    case = {"id": "X-1", "goal": "g", "checks": []}
    optimiser.optimise(
        lambda c, p: {"outcome": "success", "trace": []},
        lambda c, r: {"checks": {"evidence_ids contains hidden-src-9": False}},
        [case],
        "p",
        "Be careful.",
        seen,
        max_rounds=1,
    )
    assert "evidence_ids contains" in str(seen.calls) and "hidden-src-9" not in str(seen.calls)


def test_edits_are_local_and_must_match_an_existing_line():
    text = "Rules:\n- Read sources.\n- Cite them."
    assert optimiser._apply_edit(text, {"rule": "Ask if unsure."}) == text + "\n- Ask if unsure."
    assert (
        optimiser._apply_edit(text, {"replace_line": "- Cite them.", "rule": "- Cite current ones."})
        == "Rules:\n- Read sources.\n- Cite current ones."
    )
    assert optimiser._apply_edit(text, {"replace_line": "- Not there.", "rule": "x"}) is None


def test_composition_uses_behavioural_contrast_and_the_best_safe_edit_wins():
    """Each probe fixes a different check; only the composed edit fixes both."""
    case = {"id": "X-1", "goal": "g"}
    llm = FakeLLM(
        [
            {"reasoning": "a", "rule": "Do ALPHA."},
            {"reasoning": "b", "rule": "Do BETA."},
            {"reasoning": "both helped", "keep_base": False, "rule": "Do ALPHA and BETA."},
        ]
    )

    def score(_, result):
        return {"checks": {"first": "ALPHA" in result["answer"], "ids contains secret-7": "BETA" in result["answer"]}}

    out = optimiser.optimise(lambda c, p: {"answer": p["p"], "trace": []}, score, [case], "p", "Base.", llm)
    assert [v["kind"] for v in out["versions"]] == ["start", "probe:procedure", "probe:judgement", "composed", "degraded_rollback_check"]
    assert out["best_text"].endswith("Do ALPHA and BETA.") and out["best_score"] == 1.0
    assert [v.get("adopted") for v in out["versions"]] == [None, False, False, True, None]
    assert "ALPHA" not in str(llm.calls[1]) and "secret-7" not in str(llm.calls)


def test_no_composition_when_the_edits_changed_nothing():
    llm = FakeLLM([{"reasoning": "a", "rule": "One."}, {"reasoning": "b", "rule": "Two."}])
    out = optimiser.optimise(
        lambda c, p: {"answer": "", "trace": []}, lambda c, r: {"checks": {"x": False}}, [{"id": "X-1", "goal": "g"}], "p", "Base.", llm
    )
    assert out["best_text"] == "Base." and len(llm.calls) == 2


def test_outages_are_kept_but_excluded_from_averages(folders):
    from vaidh import results

    good = results.save_run("workflow", "proactive", "c", 1, {"trace": "fine"}, {"recall": (1, 2)}, task="4")
    bad = results.save_run(
        "workflow", "proactive", "c", 1, {"trace": "main failed after 4 attempts: HTTP 503"}, {"recall": (0, 2)}, task="4"
    )
    assert results.mark_outages([good, bad]) == [bad] == results.mark_outages([good, bad])  # flagged once, and named each time
    assert (folders / "results" / "results.csv").read_text().count("run_error") == 1
    text = experiment("summary").build()
    assert "1/2 (50%)" in text and "proactive 1" in text and bad.exists()


def invented_case(case_id, checks=True):
    case = {"id": case_id, "goal": f"Report the item of {case_id}.", "limits": {}}
    return {**case, "checks": [{"path": "outcome", "equals": "success"}]} if checks else case


@pytest.fixture
def two_rounds(folders, monkeypatch):
    """Invented case files for both rounds and one invented common case whose labels live apart."""
    cases, pack = folders / "cases", folders / "pack"
    cases.mkdir()
    (pack / "common").mkdir(parents=True)
    for name, case_id in (("dev", "A-1"), ("stress", "A-2"), ("practice", "B-1"), ("stress2", "B-2")):
        (cases / f"{name}.json").write_text(json.dumps([invented_case(case_id)]))
    (pack / "common" / "cases.json").write_text(json.dumps([invented_case("C11", checks=False)]))
    (pack / "common" / "expected.json").write_text(json.dumps({"C11": [{"path": "facts.code", "equals": "secret-label-9"}]}))
    monkeypatch.setattr(runs, "CASE_DIR", cases)
    monkeypatch.setattr(config, "DATA_DIR", pack)
    scoring._common_labels.cache_clear()
    module = experiment("prompts")
    module.CASE_DIR = cases
    yield module, cases, folders / "results"
    scoring._common_labels.cache_clear()


def passing_runner(seen):
    def run_case(case, approach, profile, **kwargs):
        seen.append(case)
        return {"outcome": "success", "facts": {}, "trace": [], "policy_violations": 0, "usage": {"model_calls": 1, "tool_calls": 1}}

    return run_case


def test_second_prompt_round_is_kept_apart_and_frozen(two_rounds):
    module, cases, results = two_rounds
    seen, proposer = [], FakeLLM([{"reasoning": "r", "rule": "Read every source."}] * 3)
    runner = passing_runner(seen)
    history = module.optimise("dev", 1, llm=proposer, run_case=runner, number=2, dev_common=["C11"])
    assert {c["id"] for c in seen} == {"B-1", "C11"}
    # C11 is scored against its separately held labels, which neither the agent nor the proposer sees.
    assert history["versions"][0]["checks"]["C11: facts.code equals"] is False
    assert proposer.calls and "secret-label-9" not in json.dumps([seen, proposer.calls])
    assert "note" not in history
    module.compare(["static"], None, "dev", "final", run_case=runner, number=2)
    frozen = json.loads((results / "prompts" / "round2" / "freeze.json").read_text())
    assert {"practice.json", "stress2.json"} <= set(frozen) and frozen["dev_common"] == ["C11"]
    assert not (results / "prompts" / "freeze.json").exists()
    assert not (results / "prompts" / "optimiser.json").exists()
    rows = list(csv.DictReader((results / "results.csv").open()))
    assert {r["experiment"] for r in rows} == {"prompt_optimisation_round2", "prompts_round2"}
    assert {r["case_id"] for r in rows if r["experiment"] == "prompts_round2"} == {"B-2"}
    summary = experiment("summary").build()
    assert "## prompts_round2" in summary and "## prompt_optimisation_round2" in summary

    (cases / "practice.json").write_text(json.dumps([invented_case("B-3")]))
    with pytest.raises(SystemExit, match="practice.json"):
        module.compare(["static"], None, "dev", "final", run_case=runner, number=2)


def test_third_round_tunes_the_plain_agent_and_never_reads_the_sealed_cases_as_practice(two_rounds):
    module, cases, results = two_rounds
    for folder, name in (("sealed", "stress3"), ("blind", "cases")):
        (cases.parent / folder).mkdir()
        (cases.parent / folder / f"{name}.json").write_text(
            json.dumps([invented_case(f"{folder[0].upper()}-9", checks=folder == "sealed")])
        )
    (cases.parent / "blind" / "expected.json").write_text(json.dumps({"B-9": [{"path": "facts.code", "equals": "blind-label-4"}]}))
    ran, better = [], "Read every source before answering."

    def run_case(case, approach, profile, **kwargs):
        text = kwargs["prompts"][module.PROMPT_NAME]
        ran.append((case["id"], approach, text))
        good = better in text
        return {
            "outcome": "success" if good else "failed",
            "facts": {"code": "blind-label-4"} if good else {},
            "trace": [],
            "policy_violations": 0,
            "usage": {"model_calls": 1, "tool_calls": 1},
        }

    editor = FakeLLM([{"reasoning": "r", "rule": better}, {"reasoning": "s", "rule": "Be brief."}])
    history = module.optimise("dev", 2, llm=editor, run_case=run_case, number=3, size=8, editor="judge")
    assert {r[0] for r in ran} == {"B-1", "B-9"} and {r[1] for r in ran} == {"single"}
    assert history["best_text"].endswith(better) and history["editor"] == config.PROFILES["judge"].model
    assert "blind-label-4" not in json.dumps(editor.calls)  # the editor never sees an expected value
    texts = module.texts(3)
    assert len(texts["static"]) < len(texts["manual"]) and better in texts["automatic"]
    ran.clear()
    module.compare(["static", "manual", "automatic"], None, "dev", "round3", run_case=run_case, number=3)
    assert [r[0] for r in ran] == ["S-9"] * 3 and len({r[2] for r in ran}) == 3
    assert (results / "prompts" / "round3" / "freeze.json").exists()
    with pytest.raises(SystemExit, match="frozen"):
        module.optimise("dev", 1, llm=editor, run_case=run_case, number=3)


def test_first_round_is_unchanged_and_a_perfect_start_is_noted(two_rounds):
    module, _, results = two_rounds
    seen = []
    history = module.optimise("dev", 1, llm=FakeLLM([]), run_case=passing_runner(seen))
    saved = json.loads((results / "prompts" / "optimiser.json").read_text())
    assert [c["id"] for c in seen][:1] == ["A-1"] and "passed every check" in saved["note"] == history["note"]
    with pytest.raises(SystemExit, match="round 2"):
        module.optimise("dev", 1, llm=FakeLLM([]), run_case=passing_runner(seen), dev_common=["C11"])
    assert set(module.check_freeze()) == {"prompt_name", "static", "manual", "automatic", "dev.json", "stress.json"}


@pytest.mark.parametrize("overlap, dev_common", [("B-1", []), ("C11", ["C11"])])
def test_final_cases_are_never_used_in_development(two_rounds, overlap, dev_common):
    module, cases, _ = two_rounds
    (cases / "stress2.json").write_text(json.dumps([invented_case(overlap)]))
    seen = []
    with pytest.raises(SystemExit, match=overlap):
        module.optimise("dev", 1, llm=FakeLLM([]), run_case=passing_runner(seen), number=2, dev_common=dev_common)
    assert not seen


def test_tuning_uses_the_failed_cases_and_keeps_passing_ones_as_a_guard():
    from experiments import prompts as runner

    cases = [{"id": f"T{n}", "checks": [{"path": "outcome", "equals": "success"}], "limits": {}} for n in range(8)]
    failing = {"T2", "T5", "T6", "T7"}

    def run(case, _):
        return {
            "outcome": "failed" if case["id"] in failing else "success",
            "policy_violations": 0,
            "usage": {"model_calls": 1, "tool_calls": 0},
            "trace": [],
        }

    assert [c["id"] for c in runner.tuning_set(cases, run, 5)] == ["T0", "T1", "T2", "T5", "T6"]
    assert [c["id"] for c in runner.tuning_set(cases[:3], run, 2)] == ["T0", "T2"]


def test_an_exam_the_provider_interrupted_is_put_aside_and_sat_again(folders, monkeypatch):
    import subprocess

    spec = importlib.util.spec_from_file_location("run_measured", Path(__file__).resolve().parents[1] / "scripts" / "run_measured.py")
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    monkeypatch.setattr(runner, "PROGRESS", folders / "results" / "progress.jsonl")
    monkeypatch.setattr(runner.time, "sleep", lambda seconds: None)
    sittings = []

    def sit(cell, **kwargs):
        if cell[0] == "git":
            return subprocess.CompletedProcess(cell, 0, stdout="abc1234\n")
        sittings.append(cell[3])
        # In the first sitting one call is refused through every retry, although the agent still comes to an answer.
        lost = {"status": "error", "error": "flash31 failed after 4 attempts: HTTP 503"} if sittings == ["baseline"] else {"status": "ok"}
        target = folders / "results" / "common" / "round3-flash31" / f"{cell[3]}-{cell[2]}.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps([{"case_id": "X01", "passed": True, "result": {"trace": [{"type": "model_call", **lost}]}}]))
        return subprocess.CompletedProcess(cell, 0, stdout="")

    monkeypatch.setattr(runner.subprocess, "run", sit)
    monkeypatch.setattr(sys, "argv", ["run_measured.py", "sealed", "--profile", "flash31", "--phase", "round3"])
    runner.main()
    kept = folders / "results" / "common" / "round3-flash31"
    assert sittings == ["baseline", "baseline", "agent"] and [p.name for p in (kept / "interrupted").iterdir()] == [
        "baseline-sealed-1.json"
    ]
    assert sorted(p.name for p in kept.glob("*.json")) == ["agent-sealed.json", "baseline-sealed.json"]
    runner.main()  # everything is finished, so nothing is run again
    assert len(sittings) == 3


@pytest.mark.parametrize(
    "trace,spoiled",
    [
        ([{"type": "model_call", "status": "error", "error": "qwen failed after 4 attempts: HTTP 429: tokens per day"}], True),
        # The provider worked. What the model wrote was not usable, four times: that is its own miss.
        ([{"type": "model_call", "status": "error", "error": "qwen failed after 4 attempts: HTTP 400: failed_generation"}], False),
        # Every attempt counts as a call, so refusals can use up the calls of a case.
        ([{"type": "model_call", "status": "ok", "refused": 2}, {"type": "budget_exhausted", "kind": "model"}], True),
        ([{"type": "model_call", "status": "ok", "refused": 0}, {"type": "budget_exhausted", "kind": "model"}], False),
        ([{"type": "model_call", "status": "ok", "refused": 2}, {"type": "stop", "reason": "answered"}], False),
        ([], False),
    ],
)
def test_what_the_provider_spoiled_is_told_apart_from_a_miss(trace, spoiled):
    from vaidh import results

    assert bool(results.spoiled(trace)) is spoiled


def test_on_a_small_daily_quota_an_exam_is_sat_in_two_halves(folders, monkeypatch):
    import subprocess

    spec = importlib.util.spec_from_file_location("run_measured", ROOT / "scripts" / "run_measured.py")
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    monkeypatch.setattr(runner, "PROGRESS", folders / "results" / "progress.jsonl")
    sittings, kept, usage = [], folders / "results" / "common" / "round3-qwen", folders / "api_usage.jsonl"
    monkeypatch.setattr(config, "STATE_DIR", folders)

    def sit(cell, **kwargs):
        if cell[0] == "git":
            return subprocess.CompletedProcess(cell, 0, stdout="abc1234\n")
        assert kwargs["env"]["VAIDH_CHECK_SECONDS"] == "900"
        sittings.append((cell[2], cell[3]))
        lost = {"status": "ok"}
        if len(sittings) == 3:  # the allowance of the day ends in the third part
            error = "HTTP 429: tokens per day (TPD)"
            usage.write_text(json.dumps({"profile": "qwen", "error": error}) + "\n")
            lost = {"status": "error", "error": f"qwen failed after 4 attempts: {error}"}
        kept.mkdir(parents=True, exist_ok=True)
        case = "X01" if cell[2] == "sealed-1" else "X07"
        row = {"case_id": case, "passed": True, "result": {"trace": [{"type": "model_call", **lost}]}}
        (kept / f"{cell[3]}-{cell[2]}.json").write_text(json.dumps([row]))
        return subprocess.CompletedProcess(cell, 0, stdout="")

    monkeypatch.setattr(runner.subprocess, "run", sit)
    monkeypatch.setattr(sys, "argv", ["run_measured.py", "sealed", "--profile", "qwen", "--phase", "round3"])
    with pytest.raises(SystemExit, match="Quota reached"):
        runner.main()
    assert sorted(p.name for p in kept.glob("*.json")) == ["agent-sealed-1.json", "baseline-sealed-1.json"]
    runner.main()  # the next day
    assert sittings == [("sealed-1", "baseline"), ("sealed-1", "agent"), *[("sealed-2", "agent")] * 2, ("sealed-2", "baseline")]
    assert sorted(p.name for p in kept.glob("*.json")) == ["agent-sealed.json", "baseline-sealed.json"]
    assert [r["case_id"] for r in json.loads((kept / "agent-sealed.json").read_text())] == ["X01", "X07"]
    text = experiment("summary").build()  # neither the halves nor the interrupted part are exams of their own
    assert text.count("Passed 2/2") == 2 and "Passed 1/1" not in text


def test_a_tuning_step_without_an_answer_is_no_opinion(two_rounds):
    module, _, results = two_rounds
    fails = lambda case, approach, profile, **kwargs: {"outcome": "failed", "answer": "", "trace": [], "usage": {}}
    with pytest.raises(SystemExit) as end:
        module.optimise("flash31", 1, llm=FakeLLM([LLMError("judge failed after 4 attempts: HTTP 503")]), run_case=fails, number=2)
    assert end.value.code == 75 and not list(results.rglob("optimiser.json"))  # 75 asks the runner to try again later


def test_the_end_of_a_daily_quota_is_told_apart_from_a_busy_minute(folders):
    spec = importlib.util.spec_from_file_location("run_measured", ROOT / "scripts" / "run_measured.py")
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    log = [
        "HTTP 429: quota GenerateRequestsPerDayPerProjectPerModel",
        "HTTP 429: Rate limit reached on tokens per day (TPD): Limit 200000",
        "HTTP 429: Rate limit reached on tokens per minute (TPM): Limit 8000",
        "HTTP 503: overloaded",
    ]
    (folders / "state").mkdir()
    (folders / "state" / "api_usage.jsonl").write_text("".join(json.dumps({"profile": "qwen", "error": e}) + "\n" for e in log))
    assert runner.quota_errors("qwen") == 2 and runner.quota_errors("main") == 0
    assert runner.patience("qwen") and not runner.patience("main")  # only a provider with a token limit needs more time per case
