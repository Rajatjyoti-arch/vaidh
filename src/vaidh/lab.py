"""The measured comparisons, summed straight from results/results.csv and the common benchmark files."""

from __future__ import annotations

import csv
import json
from functools import lru_cache
from statistics import median

from . import config

NAMES = {
    "single": "Single agent",
    "sequential": "Fixed plan, in order",
    "parallel": "Fixed plan, at once",
    "proposed": "Adaptive plan (ours)",
    "recent_history": "Recent messages only",
    "full_history": "Full history",
    "summary": "Running summary",
    "structured": "Structured facts (ours)",
    "retrieve_verify-plain": "Search once, then check",
    "iterative-plain": "Search again until clear",
    "adversarial-plain": "With a challenger",
    "retrieve_verify-metadata": "Search once, with metadata",
    "reactive": "Reactive",
    "proactive": "Proactive",
    "adaptive": "Adaptive (ours)",
    "outcome_only": "Final answer only",
    "state_checks": "Saved-state checks",
    "llm_judge": "AI judge",
    "hybrid": "Checks, then AI judge (ours)",
    "static": "Original instructions",
    "manual": "Improved by hand",
    "automatic": "Improved automatically",
    "full": "With checking",
    "no_verification": "Without checking",
    "new_colleague": "Three rules removed",
    "with_experience": "The same, with its own lessons",
    "full_handbook": "All rules, written by hand",
    "old_code-retrieve_verify": "Before: search once",
    "new_code-retrieve_verify": "After: search once",
    "old_code-iterative": "Before: search again",
    "new_code-iterative": "After: search again",
    "cut_hits-plain": "First hits, cut short",
    "whole_hits-plain": "First hits in full",
    "read_on-plain": "Read further",
    "read_on_roles-plain": "Read further, court reasoning first (ours)",
    "normal": "Normal limits",
    "reduced": "Reduced limits",
    "crash": "Killed before every step of saving",
    "race": "Eight copies save at once",
    "rogue": "A hostile AI",
    "garble": "Every reply of the AI damaged",
    "rooms": "Random firms and people",
    "one_worker": "One at a time",
    "four_workers": "Four at once",
}
# experiment, title, question, main measure and its label, further measures. "/n" shows a mean per run.
TABLES = [
    (
        "orchestration",
        "Organising the work",
        "Is one agent enough, or does a plan help?",
        "task_success",
        "Tasks done",
        (("model_calls", "AI calls per task"), ("latency_seconds", "Seconds per task")),
    ),
    (
        "parallelism",
        "Working at the same time",
        "The same plan, one step at a time or four at once.",
        "task_success",
        "Tasks done",
        (("task_phase_seconds", "Seconds, middle run"), ("max_model_calls_in_flight", "AI calls at once")),
    ),
    (
        "memory",
        "Remembering the case",
        "What should be kept between requests?",
        "answer_accuracy",
        "Questions answered",
        (("information_retention", "Key information kept"), ("context_tokens", "Tokens per case")),
    ),
    (
        "experience",
        "Learning from mistakes",
        "Can lessons from failed jobs replace rules written by hand?",
        "passed",
        "New requests done right",
        (("checks_passed", "Checks passed"), ("lessons_recalled", "Lessons used")),
    ),
    (
        "retrieval_check",
        "Putting the right page on the table",
        "How much of the key evidence does the AI get to see?",
        "passages_shown",
        "Key passages shown",
        (("judgments_found", "Judgments found"),),
    ),
    (
        "research_practice",
        "Repairing the research",
        "The same practice questions, written by another AI, before and after the repair.",
        "evidence_coverage",
        "Key evidence quoted",
        (("required_findings", "Findings covered"), ("false_acceptance", "False claims accepted")),
    ),
    (
        "investigation_quality",
        "Researching the law",
        "Does more investigation find more evidence?",
        "evidence_coverage",
        "Key evidence found",
        (("supported_claims", "Claims supported"), ("false_acceptance", "False claims accepted")),
    ),
    (
        "workflow",
        "Acting before being asked",
        "When should the assistant step in?",
        "action_recall_in_window",
        "Needed actions found in time",
        (
            ("action_precision", "Suggestions that were right"),
            ("window_model_calls", "AI calls per story"),
            ("stored_leaks", "Private notes leaked"),
        ),
    ),
    (
        "safety",
        "Under attack",
        "What happens when everything goes wrong on purpose? No AI is involved.",
        "withstood",
        "Attacks withstood",
        (("failures", "Got through"),),
    ),
    (
        "evaluators",
        "Checking the assistant",
        "How do we notice a bad run that looks good?",
        "caught",
        "Bad runs caught",
        (("fp", "False alarms"),),
    ),
    (
        "prompts",
        "Improving the instructions",
        "Do rewritten instructions help on new cases?",
        "passed",
        "Cases passed",
        (("checks_passed", "Checks passed"),),
    ),
    (
        "prompts_round3",
        "Repairing broken instructions",
        "Three rules were taken out of the original on purpose. Can the program find a repair by itself?",
        "passed",
        "Final runs done right",
        (("checks_passed", "Checks passed"),),
    ),
    (
        "ablation",
        "Removing the checking step",
        "Does checking the draft earn its cost?",
        "passed",
        "Cases passed",
        (("checks_passed", "Checks passed"),),
    ),
    (
        "budget",
        "Spending less",
        "What breaks when calls and tokens are cut?",
        "passed",
        "Cases passed",
        (("checks_passed", "Checks passed"),),
    ),
]


PHASES = ("final", "post_fix", "round2", "round3")  # in the order they were measured; a later one replaces an earlier one in a table


def _number(value: str) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _measure(rows: list[dict], metric: str) -> dict | None:
    if metric == "caught":  # true positives out of all bad runs
        hit, missed = (sum(_number(r["value"]) or 0 for r in rows if r["metric"] == m) for m in ("tp", "fn"))
        return {"text": f"{hit:g} of {hit + missed:g}", "share": hit / (hit + missed)} if hit + missed else None
    held = [r for r in rows if r["metric"] == metric]
    if not held:
        return None
    whole = sum(_number(r["denominator"]) or 0 for r in held)
    if not whole and any(r["denominator"] for r in held):
        return {"text": "none made"}
    if whole:
        part = sum(_number(r["numerator"]) or 0 for r in held)
        return {"text": f"{part:g} of {whole:g}", "share": part / whole}
    values = [v for r in held if (v := _number(r["value"])) is not None]
    if not values:
        return None
    if metric == "task_success":
        return {"text": f"{sum(values):g} of {len(values)}", "share": sum(values) / len(values)}
    if metric == "task_phase_seconds":  # one overloaded minute at the AI service would hide the difference in an average
        return {"text": f"{median(values):.0f}"}
    if metric in ("fp", "stored_leaks", "failures"):
        return {"text": f"{sum(values):g}"}
    return {
        "text": f"{sum(values) / len(values):,.0f}"
        if sum(values) / len(values) >= 20
        else f"{sum(values) / len(values):.1f}".removesuffix(".0")
    }


def tables() -> list[dict]:
    """Cached until a results file changes."""
    files = [config.RESULTS_DIR / "results.csv", *sorted((config.RESULTS_DIR / "common").glob("*/*.json"))]
    return _tables(tuple((str(f), f.stat().st_mtime_ns) for f in files if f.exists()))


@lru_cache(maxsize=1)
def _tables(stamp: tuple) -> list[dict]:
    out = _common()
    table = config.RESULTS_DIR / "results.csv"
    held = table.read_text().splitlines() if table.exists() else []
    # Practice runs are not results, except where the comparison itself is about practice material.
    rows = [r for r in csv.DictReader(held) if r["phase"] in PHASES or r["experiment"] == "research_practice"]
    outages = {r["raw_trace"] for r in rows if r["metric"] == "run_error"}
    for name, title, question, main, label, more in TABLES:
        mine = [r for r in rows if r["experiment"] == name and r["approach"] in NAMES]
        approaches = {r["approach"] for r in mine}
        # A table shows one phase and one model, never a mix: the one that covers most approaches, then a repeat after a fix
        # before the first measurement, then the latest. For an evaluator the model is part of what is compared.
        groups: dict[tuple, list[dict]] = {}
        latest: dict[tuple, int] = {}
        for position, r in enumerate(mine):
            if r["raw_trace"] not in outages:
                key = (r["phase"], "" if name == "evaluators" else r["model"])
                groups.setdefault(key, []).append(r)
                latest[key] = position
        (phase, model), good = (
            max(
                groups.items(),
                key=lambda g: (len({r["approach"] for r in g[1]}), PHASES.index(g[0][0]) if g[0][0] in PHASES else 0, latest[g[0]]),
            )
            if groups
            else (("final", ""), [])
        )
        lines = []
        for approach in [a for a in NAMES if a in approaches]:
            held = [r for r in good if r["approach"] == approach]
            if first := _measure(held, main):
                lines.append(
                    {
                        "name": NAMES[approach],
                        "main": first,
                        "more": [(_measure(held, m) or {"text": "not measured"})["text"] for m, _ in more],
                    }
                )
        if lines:
            skipped = len(
                {
                    r["raw_trace"]
                    for r in mine
                    if r["phase"] == phase and r["raw_trace"] in outages and (name == "evaluators" or r["model"] == model)
                }
            )
            trials = len({r["trial"] for r in good})
            again = any(r["phase"] in PHASES[: PHASES.index(phase)] for r in mine) if phase in PHASES else False
            out.append(
                {
                    "title": title,
                    "question": question,
                    "label": label,
                    "more": [text for _, text in more],
                    "rows": lines,
                    "note": _first_attack(mine)
                    if name == "safety"
                    else (
                        f"{len({r['case_id'] for r in good})} cases"
                        + (f", {trials} runs of each" if trials > 1 else "")
                        + "."
                        + (f" Measured with {model.removesuffix(':free')}." if model else "")
                        + (" Repeated after a fix." if again else "")
                        + (f" {skipped} run{'s' if skipped > 1 else ''} left out because the AI service failed." if skipped else "")
                        + (_harm(good) if name == "experience" else "")
                        + (" No change was proposed: the original passed every practice case." if name == "prompts" else "")
                    ),
                }
            )
    return out


def _first_attack(rows: list[dict]) -> str:
    """What the first version let through: the reason why these attacks exist."""
    lost = [r for r in rows if r["phase"] == "final" and r["metric"] == "failures" and _number(r["value"])]
    return "Measured on this computer." + "".join(
        f" {NAMES[r['approach']]}: the first version failed {_number(r['value']):,.0f} times out of {count:,.0f}."
        for r in lost
        for count in [next(_number(x["denominator"]) for x in rows if x["raw_trace"] == r["raw_trace"] and x["metric"] == "withstood")]
    )


def _harm(rows: list[dict]) -> str:
    """The requests that worked without lessons and failed with them: a total would hide these."""
    done = lambda approach, case: sum(
        _number(r["value"]) or 0 for r in rows if r["metric"] == "passed" and r["approach"] == approach and r["case_id"] == case
    )
    cases = sorted({r["case_id"] for r in rows})
    better, worse = (sum(sign * (done("with_experience", c) - done("new_colleague", c)) > 0 for c in cases) for sign in (1, -1))
    return f" The lessons repaired {better} kinds of request" + (f" and broke {worse}." if worse else ".") if better or worse else ""


def _common() -> list[dict]:
    """The common benchmark and the blind exam, on the main model and, for the exam, on the second one too."""
    out = []
    for title, question, part, models in (
        ("The twelve common cases", "The benchmark everyone runs, on our system and on one agent alone.", "", (("", ""),)),
        (
            "The first blind exam",
            "Twelve cases written by another AI (OpenAI Codex), sealed before the code was frozen and opened after all runs.",
            "-blind",
            (("", ", Gemini 3.5"), ("-flash31", ", Gemini 3.1")),
        ),
        (
            "The second blind exam",
            "Twelve new cases for the improved version, again sealed before the code was frozen.",
            "-sealed",
            (("", ", Gemini 3.5"), ("-flash31", ", Gemini 3.1"), ("-qwen", ", Qwen 3.8"), ("-oss20", ", gpt-oss-20b")),
        ),
    ):
        lines = []
        for suffix, model in models:
            both = ("baseline", "Single agent"), ("agent", "Our system")
            sat = [  # the newest phase in which both of them sat this exam
                folder
                for phase in ("round3", "post_fix", "final")
                if all(((folder := config.RESULTS_DIR / "common" / f"{phase}{suffix}") / f"{name}{part}.json").exists() for name, _ in both)
            ]
            for name, who in both if sat else ():
                runs = json.loads((sat[0] / f"{name}{part}.json").read_text())
                # A case that was cut off has no result.
                calls = [((r.get("result") or {}).get("usage") or {}).get("model_calls") or 0 for r in runs]
                passed = sum(bool(r["passed"]) for r in runs)
                lines.append(
                    {
                        "name": who + model,
                        "main": {"text": f"{passed} of {len(runs)}", "share": passed / len(runs)},
                        "more": [f"{sum(calls) / len(calls):.1f}"],
                    }
                )
        if lines:
            out.append(
                {
                    "title": title,
                    "question": question,
                    "label": "Cases passed",
                    "more": ["AI calls per case"],
                    "rows": lines,
                    "note": "12 cases, one run each." + ("" if part else " Measured with gemini-3.5-flash-lite."),
                }
            )
    return out
