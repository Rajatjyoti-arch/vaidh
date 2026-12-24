"""The controlled parallelism test, offline: the same supplied plan run with one worker and with four."""

import csv
import importlib.util
import json
import threading
import time
from pathlib import Path

import pytest

from vaidh import config
from vaidh.llm import FakeLLM, LLMError
from vaidh.orchestration import run_goal
from vaidh.policy import Actor
from vaidh.runtime import Session
from vaidh.store import Store

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    spec = importlib.util.spec_from_file_location(f"exp_{name}", ROOT / "experiments" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class SlowFake(FakeLLM):
    """Analyses take a while; each reply reports how long it was open, as the real client does."""

    def __init__(self, broken: str = ""):
        super().__init__(self.reply)
        self.broken, self.lock, self.open, self.most = broken, threading.Lock(), 0, 0

    def reply(self, messages):
        if "one task of a larger plan" not in messages[0]["content"]:
            return {"final": {"outcome": "success", "facts": {}, "answer": "done", "evidence_ids": []}}
        if self.broken and self.broken in messages[-1]["content"]:
            return LLMError("HTTP 400")
        return {"finding": "x"}

    def complete(self, messages, **kwargs):
        slow = "one task of a larger plan" in messages[0]["content"]
        with self.lock:
            self.open += 1
            self.most = max(self.most, self.open)
        started = time.time()
        try:
            time.sleep(0.2 if slow else 0)
            reply = super().complete(messages, **kwargs)
        finally:
            with self.lock:
                self.open -= 1
        reply.latency = time.time() - started
        return reply


@pytest.fixture
def results(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RESULTS_DIR", tmp_path / "results")
    monkeypatch.setattr(config, "STATE_DIR", tmp_path / "state")
    return tmp_path / "results"


def raw_runs(results):
    return {p.parent.name: json.loads(p.read_text()) for p in (results / "raw" / "parallelism").rglob("*.json")}


def test_only_the_order_of_execution_differs(results, capsys):
    experiment, models = load("parallelism"), []

    def make():
        models.append(SlowFake())
        return models[-1]

    assert experiment.run("dev", "dev", 1, make_llm=make) == []
    assert models[0].most == 1 and models[1].most >= 2  # trial 1 runs the single worker first
    runs = raw_runs(results)
    for raw in runs.values():
        trace = raw["trace"]
        assert [e["source"] for e in trace if e["type"] == "plan"] == ["supplied"]
        assert not any(e["type"] == "model_call" and e["purpose"] == "plan" for e in trace)
        spans = {e["task_id"]: e for e in trace if e["type"] == "task_finished"}
        assert spans["compare"]["started_at"] >= max(spans[f"read_{i}"]["ended_at"] for i in "abcd")
    rows = {
        (r["approach"], r["metric"]): float(r["value"])
        for r in csv.DictReader((results / "results.csv").open())
        if r["experiment"] == "parallelism"
    }
    assert rows["one_worker", "analyse_calls"] == rows["four_workers", "analyse_calls"] == 5
    assert rows["one_worker", "max_model_calls_in_flight"] == 1
    assert rows["four_workers", "max_model_calls_in_flight"] >= 2
    assert rows["four_workers", "task_phase_seconds"] < rows["one_worker", "task_phase_seconds"]
    assert "comparison is valid" in capsys.readouterr().out


def test_a_failed_analysis_makes_the_comparison_invalid(results, capsys):
    problems = load("parallelism").run("dev", "dev", 1, make_llm=lambda: SlowFake(broken="statement-b"))
    assert any("failed model calls" in p for p in problems)
    out = capsys.readouterr().out
    assert "INVALID" in out and "comparison is valid" not in out


def test_different_executed_tasks_make_the_comparison_invalid():
    experiment = load("parallelism")
    row = {"failed_model_calls": 0, "analyse_calls": 1}
    plan = [{"id": "a", "analyse": "study"}, {"id": "b", "analyse": None}]
    assert experiment.problems({"one_worker": (row, ["a", "b"]), "four_workers": (row, ["a", "b"])}, plan) == []
    assert experiment.problems({"one_worker": (row, ["a", "b"]), "four_workers": (row, ["a"])}, plan)


@pytest.mark.parametrize(
    "plan",
    [
        [],
        [{"id": "a", "tool": "teleport"}],
        [{"id": "a", "tool": "write_memory"}],
        [{"id": "a", "tool": "list_documents", "depends_on": ["ghost"]}],
        [{"id": "a", "tool": "list_documents", "depends_on": ["b"]}, {"id": "b", "tool": "list_documents", "depends_on": ["a"]}],
    ],
)
def test_an_invalid_supplied_plan_is_refused(tmp_path, plan):
    llm = FakeLLM([])
    session = Session(Store(tmp_path / "s.db"), Actor("u", "Org", ("M",)), llm)
    with pytest.raises(ValueError, match="supplied plan"):
        run_goal(session, "g", "parallel", plan=plan)
    assert not llm.calls


def test_a_plan_cannot_be_supplied_to_an_approach_that_does_not_plan(tmp_path):
    session = Session(Store(tmp_path / "s.db"), Actor("u", "Org", ("M",)), FakeLLM([]))
    with pytest.raises(ValueError, match="sequential and parallel"):
        run_goal(session, "g", "proposed", plan=[{"id": "a", "tool": "list_documents"}])
