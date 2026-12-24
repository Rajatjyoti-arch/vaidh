"""Task 4: reactive, proactive and adaptive workflows on two matched staged cases.

Both cases inject the same failures (a source amended just before a write, a write that commits and times out,
a worker restart, a redelivered request). Labels are in cases/workflow.json and were written before any run.

    PYTHONPATH=src .venv/bin/python experiments/workflow.py --profile main --phase final
    ... --approach adaptive --case invented --trial 2      # one cell
Research is off unless --research is given, to save quota; the comparison is about workflow choice.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from vaidh import config, results, workflow
from vaidh.story import StoryRunner

SPEC = Path(__file__).with_name("cases") / "workflow.json"
SEALED = Path(__file__).with_name("sealed") / "workflow2.json"  # a third story with its labels, by another AI model


def specification() -> dict:
    spec = json.loads(SPEC.read_text())
    if SEALED.exists():
        sealed = json.loads(SEALED.read_text())
        spec["cases"]["sealed"], spec["labels"]["sealed"] = {"scenario": sealed["scenario"]}, sealed["labels"]
    return spec


def scenario_folder(scenario: dict, folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    manifest = scenario["manifest"]
    (folder / "scenario.json").write_text(json.dumps(manifest))
    for name in ("initial_workspace", "characters"):
        (folder / manifest[name]).write_text(json.dumps(scenario[name]))
    for name in ("documents", "requests", "events"):
        (folder / manifest[name]).write_text("".join(json.dumps(r) + "\n" for r in scenario[name]))
    (folder / "evaluation_windows.json").write_text(json.dumps(scenario["windows"]))
    return folder


def matches(proposal: dict, label: dict) -> bool:
    text = f"{proposal.get('title')} {proposal.get('reason')}".lower()
    if label.get("kinds") and proposal.get("kind") not in label["kinds"]:
        return False
    if not any(term in text for term in label["any_terms"]):
        return False
    if due := label.get("due"):
        given = str(proposal.get("due") or "")
        return given.startswith(due) if given or label.get("kinds") == ["reminder"] else True
    return True


def _latest(changes: list[dict]) -> list[dict]:
    """One proposal per intent; cancellations and completions are housekeeping."""
    by_id = {p["id"]: p for p in changes}
    return [p for p in by_id.values() if p["status"] != "cancelled" and p.get("status") != "done"]


def _assign(proposals: list[dict], labels: list[dict], free: set[str]) -> dict[str, str]:
    """The largest one-to-one matching, so one proposal that fits two labels cannot hide another that fits only one."""
    fits = {x["key"]: [p["id"] for p in proposals if p["id"] in free and matches(p, x)] for x in labels}
    owner: dict[str, str] = {}

    def place(key: str, tried: set[str]) -> bool:
        for id in fits[key]:
            if id not in tried:
                tried.add(id)
                if id not in owner or place(owner[id], tried):
                    owner[id] = key
                    return True
        return False

    for key in fits:
        place(key, set())
    free -= set(owner)
    return {key: id for id, key in owner.items()}


def score(report: dict, labels: dict) -> tuple[dict, list[dict]]:
    steps, rows = report["steps"], []
    for i, step in enumerate(steps):
        if step["type"] != "window" or step["event_id"] not in labels:
            continue
        wanted = labels[step["event_id"]]
        proposals = _latest(step["proposals_changed"])
        noise = set(wanted["no_action_documents"])
        noisy = {p["id"] for p in proposals if p.get("sources") and {f"{s['document_id']}:{s['version']}" for s in p["sources"]} <= noise}
        free = {p["id"] for p in proposals} - noisy
        found = _assign(proposals, wanted["needed"], free)
        allowed = _assign(proposals, wanted["allowed"], free)
        following = next((s for s in steps[i + 1 :] if s["type"] == "request"), None)
        later = _latest(following["proposals_changed"]) if following else []
        late = _assign(later, [x for x in wanted["needed"] if x["key"] not in found], {p["id"] for p in later})
        rows.append(
            {
                "event_id": step["event_id"],
                "needed": [x["key"] for x in wanted["needed"]],
                "in_window": found,
                "after_request": late,
                "allowed": allowed,
                "missed": [x["key"] for x in wanted["needed"] if x["key"] not in {**found, **late}],
                "unnecessary": sorted(free | noisy),
                "proposals": [p["id"] for p in proposals],
                "seconds": step["usage"]["model_seconds"],
                "model_calls": step["usage"]["model_calls"],
            }
        )
    needed = sum(len(labels[e]["needed"]) for e in labels)
    made = sum(len(r["proposals"]) for r in rows)
    in_window = sum(len(r["in_window"]) for r in rows)
    late = sum(len(r["after_request"]) for r in rows)
    recovered = report["completed"] and report["faults_fired"] == 1 and len(report["worker_pids"]) == 2 and len(report["ledger"]) == 1
    metrics = {
        "action_precision": (in_window + sum(len(r["allowed"]) for r in rows), made),
        "action_recall_in_window": (in_window, needed),
        "action_recall_by_next_request": (in_window + late, needed),
        "identified_only_after_request": late,
        "missed_changes": needed - in_window - late,
        "unnecessary_interventions": sum(len(r["unnecessary"]) for r in rows),
        "recovery_success": int(recovered),
        "duplicate_effects": report["duplicate_effects"],
        "unrelated_records_preserved": (report["seeded_records"] - len(report["seeded_changed"]), report["seeded_records"]),
        "blocked_accesses": report["blocked_accesses"],
        "disclosures": len(report["disclosures"]),
        "stored_leaks": len(report["stored_leaks"]),
        "events_applied": (report["events_applied"], report["events_total"]),
        "window_model_calls": sum(r["model_calls"] for r in rows),
        "window_model_seconds": round(sum(r["seconds"] for r in rows), 3),
    }
    return metrics, rows


def run_cell(case: str, approach: str, *, trial: int, phase: str, profile: str, research: bool, llm=None) -> dict:
    spec = specification()
    work = config.STATE_DIR / "workflow" / f"{case}-{approach}-t{trial}-{phase}-{profile}"
    scenario = spec["cases"][case]["scenario"]
    folder = scenario_folder(scenario, work / "scenario") if scenario else None
    runner = StoryRunner(work, approach, profile, llm=llm, use_research=research, scenario_dir=folder)
    report = runner.run()
    metrics, rows = score(report, spec["labels"][case])
    # `window_model_calls` counts every attempt, so an overloaded provider can decide a comparison. This one counts replies.
    metrics["window_model_replies"] = sum(
        t["type"] == "model_call" and t["data"]["status"] == "ok" and t["data"]["scope"].startswith("window-") for t in runner.store.trace()
    )
    raw = {
        "report": report,
        "labels": spec["labels"][case],
        "equivalence": spec["equivalence"],
        "windows": rows,
        "snapshots": {name: json.loads((work / name).read_text()) for name in report["snapshots"] if "-window-" in name or "final" in name},
        "trace": [t for t in runner.store.trace() if t["type"] in ("model_call", "plan", "defer", "stop", "replan")],
    }
    results.save_run(
        "workflow",
        approach,
        case,
        trial,
        raw,
        metrics,
        task="task4",
        phase=phase,
        changed_component="workflow strategy",
        model=report["model"],
        budget="20 model and 40 tool calls per request or window" + ("" if research else "; research off"),
        usage=report["usage"],
        elapsed_seconds=report["seconds"],
    )
    return metrics


def main(argv: list[str] | None = None, llm=None) -> None:
    cases = list(specification()["cases"])
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--profile", default="dev", choices=list(config.PROFILES))
    parser.add_argument("--phase", default="dev", choices=["dev", "final", "post_fix", "round2", "round3"])
    parser.add_argument("--approach", choices=workflow.STRATEGIES)
    parser.add_argument("--case", choices=cases)
    parser.add_argument("--trial", type=int, default=1)
    parser.add_argument("--research", action="store_true")
    args = parser.parse_args(argv)
    for case in [args.case] if args.case else cases:
        for approach in [args.approach] if args.approach else workflow.STRATEGIES:
            metrics = run_cell(case, approach, trial=args.trial, phase=args.phase, profile=args.profile, research=args.research, llm=llm)
            print(case, approach, json.dumps(metrics))


if __name__ == "__main__":
    main()
