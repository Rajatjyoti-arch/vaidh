"""The memory comparison on the research questions: a scripted model runs the whole experiment."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments"))

import memory_research as mr  # noqa: E402

from vaidh import config, memory, results  # noqa: E402
from vaidh.llm import LLM, FakeLLM  # noqa: E402


def test_verdicts_are_read_by_tag_and_a_missing_one_is_not_accepted():
    answer = "[Q1] Not always.\n[C2] NOT SUPPORTED, the court said otherwise\n[C1] SUPPORTED\n[C3] perhaps"
    assert [v["verdict"] for v in mr.verdicts(answer, ["a", "b", "c", "d"])] == ["accepted", "rejected", None, None]


def test_every_strategy_answers_from_the_same_papers_and_the_model_never_sees_the_labels(tmp_path, monkeypatch):
    def model(messages):
        text = messages[-1]["content"]
        if "[Q1]" in text:
            return {"answer": "[Q1] It depends. [C1] SUPPORTED [C2] UNKNOWN [C3] NOT SUPPORTED", "citations": []}
        return {"summary": "A settlement may be questioned."} if text.startswith("Summary so far") else {"facts": []}

    fake = FakeLLM(model)
    monkeypatch.setattr(mr, "FittedLLM", lambda *a, **k: fake)
    monkeypatch.setattr(config, "STATE_DIR", tmp_path / "state")
    monkeypatch.setattr(results.config, "RESULTS_DIR", tmp_path / "results")
    monkeypatch.setattr(mr.scorer, "_development", None)
    mr.main(["--practice", "--case", "D03", "--profile", "judge"])
    saved = [json.loads((tmp_path / f"results/raw/memory_research/{s}/D03-t1-dev.json").read_text()) for s in memory.STRATEGIES]
    assert all([v["verdict"] for v in run["verdicts"]][:3] == ["accepted", "uncertain", "rejected"] for run in saved)
    assert all(run["outcome"]["facts"]["context_tokens"] <= mr.BUDGET for run in saved)
    prompts = json.dumps(fake.calls)
    assert not any(f["finding"] in prompts for f in mr.findings("D03"))
    calls = len(fake.calls)
    mr.main(["--practice", "--case", "D03", "--profile", "judge"])  # finished cells are not run again
    assert len(fake.calls) == calls


def test_the_reply_is_shortened_to_fit_a_limit_per_minute(monkeypatch):
    asked = []
    monkeypatch.setattr(LLM, "complete", lambda self, messages, *, max_tokens=None, **rest: asked.append(max_tokens))
    for profile in ("judge", "main"):
        mr.FittedLLM(profile).complete([{"content": "x" * 10_500}], max_tokens=6000)
    assert asked == [4600, 6000]
