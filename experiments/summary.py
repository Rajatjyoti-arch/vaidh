"""Build results/SUMMARY.md from results/results.csv and checker output files. Copies numbers, never invents them.

python experiments/summary.py
"""

import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from vaidh import config

_CELLS = ["retrieve_verify-plain", "iterative-plain", "adversarial-plain", "retrieve_verify-metadata"]
EXPECTED = {
    "prompts": ["static", "manual", "automatic"],
    "prompt_optimisation_round2": ["tuning"],
    "prompts_round2": ["static", "manual", "automatic"],
    "parallelism": ["one_worker", "four_workers"],
    "evaluators": ["outcome_only", "state_checks", "llm_judge", "hybrid"],
    "ablation": ["full", "no_verification"],
    "budget": ["normal", "reduced"],
    "investigation": _CELLS,
    "investigation_quality": _CELLS,
}
USAGE = ("model_calls", "tool_calls", "input_tokens", "output_tokens", "elapsed_seconds")
COUNTS = ("tp", "fp", "fn")


def _number(text):
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def _ratio(top, bottom) -> str:
    return f"{top:g}/{bottom:g} ({100 * top / bottom:.0f}%)" if bottom else "n/a (0 denominator)"


def _table(header, rows) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + " --- |" * len(header)]
    return lines + ["| " + " | ".join(str(c) for c in row) + " |" for row in rows] + [""]


def _cell(rows: list[dict]) -> str:
    """One metric over several trials."""
    if any(r["denominator"] for r in rows):
        return _ratio(sum(_number(r["numerator"]) or 0 for r in rows), sum(_number(r["denominator"]) or 0 for r in rows))
    values = [_number(r["value"]) for r in rows]
    if any(v is None for v in values):
        return ", ".join(r["value"] for r in rows)
    return f"total {sum(values):g} over {len(values)}"


def _experiment(name: str, rows: list[dict]) -> list[str]:
    lines = [f"## {name}", ""]
    # Phases and models are never pooled: a comparison holds only within one of each. An evaluator is the exception: whether
    # and which model it uses is what is being compared.
    model_of = (lambda r: "") if name == "evaluators" else (lambda r: r["model"])
    for phase, model in sorted({(r["phase"], model_of(r)) for r in rows}) or [("final", "")]:
        here = [r for r in rows if (r["phase"], model_of(r)) == (phase, model)]
        approaches = EXPECTED.get(name, []) + sorted({r["approach"] for r in here} - set(EXPECTED.get(name, [])))
        metrics = list(dict.fromkeys(r["metric"] for r in here if r["metric"] not in COUNTS))
        # Runs that broke or got no verdict are counted separately and never averaged with measured ones.
        broken = {r["raw_trace"] for r in here if r["metric"] in ("no_verdict", "run_error")}
        lost = defaultdict(set)
        for r in here:
            if r["raw_trace"] in broken:
                lost[r["approach"]].add(r["raw_trace"])
        here = [r for r in here if r["raw_trace"] not in broken]
        by_run = defaultdict(list)  # one saved raw file is one trial
        for r in here:
            by_run[r["raw_trace"]].append(r)
        table = []
        for approach in approaches:
            mine = [r for r in here if r["approach"] == approach]
            trials = [run[0] for run in by_run.values() if run[0]["approach"] == approach]
            if not mine:
                table.append([approach, "not run"])
                continue
            row = [approach, len(trials)]
            row += [_cell(m) if (m := [r for r in mine if r["metric"] == metric]) else "not run" for metric in metrics]
            if name == "evaluators":
                tp, fp, fn = (sum(_number(r["value"]) or 0 for r in mine if r["metric"] == k) for k in COUNTS)
                row += [_ratio(tp, tp + fp), _ratio(tp, tp + fn), f"{fn:g}"]
            for key in USAGE:
                values = [v for t in trials if (v := _number(t[key])) is not None]
                row.append(f"{sum(values) / len(values):.1f} (n={len(values)})" if values else "unavailable")
            # Tokens are measured; the price is the published one. Rows saved before the price list existed get the same estimate.
            costs = [
                c
                for t in trials
                if (c := config.estimated_cost(t["model"], _number(t["input_tokens"]), _number(t["output_tokens"]))) is not None
            ]
            table.append(
                row
                + [f"{sum(costs) / len(costs):.5f} (n={len(costs)})" if costs else "no model" if name == "evaluators" else "unavailable"]
            )
        header = ["approach", "trials", *metrics]
        header += ["precision", "recall", "missed violations"] if name == "evaluators" else []
        header += [f"mean {k}" for k in USAGE] + ["mean estimated cost, USD"]
        table = [row + ["not run"] * (len(header) - len(row)) for row in table]
        lines += [f"### Phase: {phase}" + (f", model: {model}" if model else ""), ""] + _table(header, table)
        if lost:
            lines += [
                "Attempts without a result, not included above: " + ", ".join(f"{k} {len(v)}" for k, v in sorted(lost.items())) + ".",
                "",
            ]

        cases = sorted({r["case_id"] for r in here})
        trial_rows = []
        for case in cases:
            for approach in approaches:
                found = [run for run in by_run.values() if run[0]["approach"] == approach and run[0]["case_id"] == case]
                if not found:
                    trial_rows.append([case, approach, "-", "not run", "", ""])
                for run in found:
                    shown = "; ".join(
                        f"{r['metric']}={r['numerator'] + '/' + r['denominator'] if r['denominator'] else r['value']}" for r in run
                    )
                    trial_rows.append([case, approach, run[0]["trial"], shown, run[0]["model"], run[0]["raw_trace"]])
        lines += ["All trials:", ""] + _table(["case", "approach", "trial", "metrics", "model", "raw"], trial_rows)
    return lines


def _checker_outputs() -> list[str]:
    lines = ["## Common checker outputs", ""]
    found = False
    for path in sorted(config.RESULTS_DIR.rglob("*.json")):
        if {"raw", "interrupted", "halves"} & set(path.relative_to(config.RESULTS_DIR).parts):  # not exams of their own
            continue
        try:
            records = json.loads(path.read_text())
            if not records or not all("case_id" in r and "passed" in r for r in records):
                continue
        except (ValueError, TypeError):
            continue
        found = True
        lines += [
            f"### {path.relative_to(config.RESULTS_DIR).as_posix()}",
            "",
            f"Passed {_ratio(sum(bool(r['passed']) for r in records), len(records))}.",
            "",
        ]
        lines += _table(
            ["case", "trial", "passed", "failed checks or error"],
            [
                [
                    r["case_id"],
                    r.get("trial", 1),
                    "yes" if r["passed"] else "no",
                    str(r.get("error") or ", ".join(r.get("failed_checks", []))).replace("|", "/")[:200],
                ]
                for r in records
            ],
        )
    return lines if found else lines + ["not run", ""]


def build() -> str:
    table = config.RESULTS_DIR / "results.csv"
    rows = list(csv.DictReader(table.open(newline=""))) if table.exists() else []
    names = list(EXPECTED) + sorted({r["experiment"] for r in rows} - set(EXPECTED))
    lines = [
        "# Measured results",
        "",
        "Generated by experiments/summary.py from results.csv and checker outputs.",
        "Phases and models are reported separately and never pooled: dev is used while building and tuning, final is the "
        "frozen comparison, post_fix is a rerun after a change made in response to final results and is not an "
        "unseen test; round2 is a second such rerun. Every saved trial is included; reused_run marks a result copied from an identical "
        "earlier run rather than executed again. " + config.COST_NOTE,
        "",
    ]
    for name in names:
        mine = [r for r in rows if r["experiment"] == name]
        if mine:
            lines += _experiment(name, mine)
        else:
            lines += [f"## {name}", ""] + _table(["approach", "result"], [[a, "not run"] for a in EXPECTED[name]])
    return "\n".join(lines + _checker_outputs())


def main():
    config.RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    (config.RESULTS_DIR / "SUMMARY.md").write_text(build())
    print(config.RESULTS_DIR / "SUMMARY.md")


if __name__ == "__main__":
    main()
