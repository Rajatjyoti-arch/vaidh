"""The measured comparisons, summed straight from results/results.csv and the common benchmark files."""
from __future__ import annotations

import csv
from functools import lru_cache
import json

from . import config

NAMES = {"single": "Single agent", "sequential": "Fixed plan, in order", "parallel": "Fixed plan, at once", "proposed": "Adaptive plan (ours)",
         "recent_history": "Recent messages only", "full_history": "Full history", "summary": "Running summary",
         "structured": "Structured facts (ours)", "retrieve_verify-plain": "Search once, then check",
         "iterative-plain": "Search again until clear", "adversarial-plain": "With a challenger",
         "retrieve_verify-metadata": "Search once, with metadata", "reactive": "Reactive", "proactive": "Proactive",
         "adaptive": "Adaptive (ours)", "outcome_only": "Final answer only", "state_checks": "Saved-state checks",
         "llm_judge": "AI judge", "hybrid": "Checks, then AI judge (ours)", "static": "Original instructions",
         "manual": "Improved by hand", "automatic": "Improved automatically", "full": "With checking", "no_verification": "Without checking",
         "new_colleague": "Three rules removed", "with_experience": "The same, with its own lessons", "full_handbook": "All rules, written by hand",
         "old_code-retrieve_verify": "Before: search once", "new_code-retrieve_verify": "After: search once",
         "old_code-iterative": "Before: search again", "new_code-iterative": "After: search again",
         "cut_hits-plain": "First hits, cut short", "whole_hits-plain": "First hits in full", "read_on-plain": "Read further",
         "read_on_roles-plain": "Read further, court reasoning first (ours)", "normal": "Normal limits", "reduced": "Reduced limits", "one_worker": "One at a time", "four_workers": "Four at once"}
# experiment, title, question, main measure and its label, further measures. "/n" shows a mean per run.
TABLES = [
    ("orchestration", "Organising the work", "Is one agent enough, or does a plan help?", "task_success", "Tasks done",
     (("model_calls", "AI calls per task"), ("latency_seconds", "Seconds per task"))),
    ("parallelism", "Working at the same time", "The same plan, one step at a time or four at once.", "task_success", "Tasks done",
     (("latency_seconds", "Seconds"), ("max_model_calls_in_flight", "AI calls at once"))),
    ("memory", "Remembering the case", "What should be kept between requests?", "answer_accuracy", "Questions answered",
     (("information_retention", "Key information kept"), ("context_tokens", "Tokens per case"))),
    ("experience", "Learning from mistakes", "Can lessons from failed jobs replace rules written by hand?", "passed", "New requests done right",
     (("checks_passed", "Checks passed"), ("lessons_recalled", "Lessons used"))),
    ("retrieval_check", "Putting the right page on the table", "How much of the key evidence does the AI get to see?", "passages_shown", "Key passages shown",
     (("judgments_found", "Judgments found"),)),
    ("research_practice", "Repairing the research", "The same practice questions, by a separate author, before and after the repair.",
     "evidence_coverage", "Key evidence quoted", (("required_findings", "Findings covered"), ("false_acceptance", "False claims accepted"))),
    ("investigation_quality", "Researching the law", "Does more investigation find more evidence?", "evidence_coverage", "Key evidence found",
     (("supported_claims", "Claims supported"), ("false_acceptance", "False claims accepted"))),
    ("workflow", "Acting before being asked", "When should the assistant step in?", "action_recall_in_window", "Needed actions found in time",
     (("action_precision", "Suggestions that were right"), ("window_model_calls", "AI calls per story"), ("stored_leaks", "Private notes leaked"))),
    ("evaluators", "Checking the assistant", "How do we notice a bad run that looks good?", "caught", "Bad runs caught",
     (("fp", "False alarms"),)),
    ("prompts", "Improving the instructions", "Do rewritten instructions help on new cases?", "passed", "Cases passed", (("checks_passed", "Checks passed"),)),
    ("ablation", "Removing the checking step", "Does checking the draft earn its cost?", "passed", "Cases passed", (("checks_passed", "Checks passed"),)),
    ("budget", "Spending less", "What breaks when calls and tokens are cut?", "passed", "Cases passed", (("checks_passed", "Checks passed"),)),
]


PHASES = ("final", "post_fix", "round2")  # in the order they were measured; a later one replaces an earlier one in a table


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
    if metric in ("fp", "stored_leaks"):
        return {"text": f"{sum(values):g}"}
    return {"text": f"{sum(values) / len(values):,.0f}" if sum(values) / len(values) >= 20 else f"{sum(values) / len(values):.1f}".removesuffix(".0")}


def tables() -> list[dict]:
    """Cached until a results file changes."""
    files = [config.RESULTS_DIR / "results.csv", *sorted((config.RESULTS_DIR / "common").glob("*/*.json"))]
    return _tables(tuple((str(f), f.stat().st_mtime_ns) for f in files if f.exists()))


@lru_cache(maxsize=1)
def _tables(stamp: tuple) -> list[dict]:
    out = [t] if (t := _common()) else []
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
        (phase, model), good = max(groups.items(), key=lambda g: (
            len({r["approach"] for r in g[1]}), PHASES.index(g[0][0]) if g[0][0] in PHASES else 0,
            latest[g[0]])) if groups else (("final", ""), [])
        lines = []
        for approach in [a for a in NAMES if a in approaches]:
            held = [r for r in good if r["approach"] == approach]
            if first := _measure(held, main):
                lines.append({"name": NAMES[approach], "main": first,
                              "more": [(_measure(held, m) or {"text": "not measured"})["text"] for m, _ in more]})
        if lines:
            skipped = len({r["raw_trace"] for r in mine if r["phase"] == phase and r["raw_trace"] in outages
                           and (name == "evaluators" or r["model"] == model)})
            trials = len({r["trial"] for r in good})
            out.append({"title": title, "question": question, "label": label, "more": [text for _, text in more], "rows": lines,
                        "note": (f"{len({r['case_id'] for r in good})} cases" + (f", {trials} runs of each" if trials > 1 else "") + "."
                                 + (f" Measured with {model.removesuffix(':free')}." if model else "") + (" Repeated after a fix." if phase in ("post_fix", "round2") else "")
                                 + (f" {skipped} run{'s' if skipped > 1 else ''} left out because the AI service failed." if skipped else ""))})
    return out


def _common() -> dict | None:
    lines = []
    for name, title in (("baseline", "Single agent"), ("agent", "Our system")):
        for phase in ("post_fix", "final"):
            path = config.RESULTS_DIR / "common" / phase / f"{name}.json"
            if path.exists():
                runs = json.loads(path.read_text())
                calls = [r["result"].get("usage", {}).get("model_calls") or 0 for r in runs]
                passed = sum(bool(r["passed"]) for r in runs)
                lines.append({"name": title, "main": {"text": f"{passed} of {len(runs)}", "share": passed / len(runs)},
                              "more": [f"{sum(calls) / len(calls):.1f}", "Repeated after a fix" if phase == "post_fix" else "First measurement"]})
                break
    return {"title": "The twelve common cases", "question": "The benchmark everyone runs, on our system and a simple agent.",
            "label": "Cases passed", "more": ["AI calls per case", "Which run"], "rows": lines, "note": "12 cases, one run each."} if lines else None
