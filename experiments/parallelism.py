"""Controlled test of parallel execution: one plan, run with one worker and with four.

    python experiments/parallelism.py --profile main --phase final --trial 1

cases/plan_independent.json is the plan the model itself made for orch-independent in a sequential run
(profile alt, phase dev), copied unchanged from that run's trace. It is supplied to both runs, so no planning
call is made and only the order of execution differs. Exits non-zero when the two runs cannot be compared.
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from orchestration import CASES, checks, metrics, verdict  # noqa: E402  (also puts src on the path)

from vaidh.common_adapter import run_case  # noqa: E402
from vaidh.config import DEFAULT_PROFILE  # noqa: E402
from vaidh.results import save_run  # noqa: E402

PLAN = CASES.parent / "plan_independent.json"
CASE_ID = "orch-independent"
APPROACHES = {"one_worker": "sequential", "four_workers": "parallel"}


def problems(runs: dict, plan: list) -> list[str]:
    """Why the runs cannot be compared. `runs` maps a label to (metrics, ids of the tasks it executed)."""
    wanted, analyses = sorted(t["id"] for t in plan), sum(bool(t["analyse"]) for t in plan)
    found = []
    for label, (row, executed) in runs.items():
        if row["failed_model_calls"]:
            found.append(f"{label}: {row['failed_model_calls']} failed model calls")
        if sorted(executed) != wanted:
            found.append(f"{label}: executed tasks {sorted(executed)} instead of {wanted}")
        if row["analyse_calls"] != analyses:
            found.append(f"{label}: {row['analyse_calls']} analyse calls instead of {analyses}")
    return found


def run(profile: str, phase: str, trial: int, make_llm=None) -> list[str]:
    case = next(c for c in json.loads(CASES.read_text()) if c["id"] == CASE_ID)
    plan = json.loads(PLAN.read_text())
    runs, lines = {}, []
    # Alternate which goes first, so that neither always benefits from a provider that has just warmed up.
    for label in list(APPROACHES)[:: 1 if trial % 2 else -1]:
        result = run_case(
            {k: v for k, v in case.items() if k != "labels"}, APPROACHES[label], profile, plan=plan, llm=make_llm() if make_llm else None
        )
        trace = result["trace"]
        workers = [e for e in trace if e["type"] == "task_finished" and e["agent"].startswith("worker")]
        row = metrics(result, case["labels"])
        row["analyse_calls"] = sum(e["type"] == "model_call" and e["purpose"] == "analyse" for e in trace)
        # The planned tasks alone: the synthesis that follows is the same work in both and only adds noise.
        row["task_phase_seconds"] = round(
            max((e["ended_at"] for e in workers), default=0) - min((e["started_at"] for e in workers), default=0), 3
        )
        failed = [name for name, ok in checks(result, case["labels"]).items() if not ok]
        limits = result["metadata"]["limits"]
        path = save_run(
            "parallelism",
            label,
            CASE_ID,
            trial,
            {**result, "failed_checks": failed},
            row,
            task="task1",
            phase=phase,
            changed_component=f"execution order only: {label}",
            model=result["usage"]["model"],
            budget=f"{limits['max_model_calls']} model/{limits['max_tool_calls']} tool",
            usage=result["usage"],
            elapsed_seconds=result["usage"]["elapsed_seconds"],
        )
        runs[label] = (row, [e["task_id"] for e in workers])
        lines.append(
            f"{label} {verdict(failed, row['failed_model_calls'])} calls={row['model_calls']} "
            f"analyse={row['analyse_calls']} task_seconds={row['task_phase_seconds']} "
            f"seconds={row['latency_seconds']} in_flight={row['max_model_calls_in_flight']} -> {path}"
        )
    found = problems(runs, plan)
    for line in lines:
        print(f"INVALID {line}" if found else line)
    print(f"trial {trial}: " + ("INVALID comparison: " + "; ".join(found) if found else "comparison is valid"))
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--profile", default=DEFAULT_PROFILE)
    parser.add_argument("--phase", default="dev", choices=["dev", "final", "post_fix", "round2", "round3"])
    parser.add_argument("--trial", type=int, default=1)
    args = parser.parse_args()
    if run(args.profile, args.phase, args.trial):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
