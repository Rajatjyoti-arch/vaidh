"""Shared experiment log: one row per metric per run in results/results.csv plus raw JSON per run."""

from __future__ import annotations

import csv
import fcntl
import json
import re
from pathlib import Path
from typing import Any

from . import config

# LLMError texts for calls the provider refused: they say nothing about the agent.
OUTAGE = re.compile(r"failed after \d+ attempts:|HTTP 4\d\d: |_KEY is not set")

FIELDS = [
    "experiment",
    "task",
    "question",
    "approach",
    "changed_component",
    "case_id",
    "trial",
    "phase",
    "model",
    "budget",
    "metric",
    "value",
    "numerator",
    "denominator",
    "input_tokens",
    "output_tokens",
    "model_calls",
    "tool_calls",
    "elapsed_seconds",
    "waited_seconds",
    "cost",
    "raw_trace",
]


def save_run(
    experiment: str,
    approach: str,
    case_id: str,
    trial: int,
    raw: dict,
    metrics: dict[str, Any],
    *,
    task: str,
    question: str = "",
    changed_component: str = "",
    phase: str = "final",
    model: str = "",
    budget: str = "",
    usage: dict | None = None,
    elapsed_seconds: float | None = None,
    cost: float | None = None,
) -> Path:
    """Metrics are numbers or (numerator, denominator) pairs. phase: dev | final | post_fix. Never overwrites a run."""
    folder = config.RESULTS_DIR / "raw" / experiment / approach
    folder.mkdir(parents=True, exist_ok=True)
    n, target = 1, folder / f"{case_id}-t{trial}-{phase}.json"
    while True:
        try:
            with target.open("x") as handle:  # exclusive, so two runners can never share one raw file
                handle.write(json.dumps(raw, indent=1, ensure_ascii=False, default=str))
            break
        except FileExistsError:
            n += 1
            target = folder / f"{case_id}-t{trial}-{phase}-run{n}.json"
    usage = usage or {}
    cost = config.estimated_cost(model, usage.get("input_tokens"), usage.get("output_tokens")) if cost is None else cost
    base = {
        "experiment": experiment,
        "task": task,
        "question": question,
        "approach": approach,
        "changed_component": changed_component,
        "case_id": case_id,
        "trial": trial,
        "phase": phase,
        "model": model,
        "budget": budget,
        "elapsed_seconds": elapsed_seconds,
        "cost": "unavailable" if cost is None else cost,
        "raw_trace": str(target.relative_to(config.RESULTS_DIR.parent)),
        **{k: usage.get(k) for k in ("input_tokens", "output_tokens", "model_calls", "tool_calls", "waited_seconds")},
    }
    table = config.RESULTS_DIR / "results.csv"
    with open(table, "a", newline="") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        writer = csv.DictWriter(handle, FIELDS)
        if handle.tell() == 0:
            writer.writeheader()
        for metric, value in metrics.items():
            row = {**base, "metric": metric, "value": value}
            if isinstance(value, tuple):
                top, bottom = value
                row.update(value=round(top / bottom, 4) if bottom else "n/a", numerator=top, denominator=bottom)
            writer.writerow(row)
    return target


def mark_outages(paths: list[Path]) -> list[Path]:
    """Flag runs in which the provider refused a call through every retry, whatever the approach.

    They stay on disk and in the table with metric `run_error`, which keeps them out of every average.
    """
    table, hit = config.RESULTS_DIR / "results.csv", []
    if not table.exists():
        return hit
    with open(table, "r+", newline="") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        rows = list(csv.DictReader(handle))
        flagged = {r["raw_trace"] for r in rows if r["metric"] == "run_error"}
        writer = csv.DictWriter(handle, FIELDS)
        for path in paths:
            name = str(path.relative_to(config.RESULTS_DIR.parent))
            mine = [r for r in rows if r["raw_trace"] == name]
            if mine and name not in flagged and OUTAGE.search(path.read_text()):
                writer.writerow({**mine[0], "metric": "run_error", "value": 1, "numerator": "", "denominator": ""})
                hit.append(path)
    return hit
