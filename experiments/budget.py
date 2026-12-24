"""Reduced budget: the proposed agent with the case limits and with tighter call and token limits.

python experiments/budget.py --profile main --phase final [--approach reduced] [--case C01]
The token limit caps each reply; a capped run executes in process, so avoid restart cases.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from vaidh import config
from vaidh.evaluation.runs import cached_run, find_cases

BUDGETS = {"normal": (None, None), "reduced": ({"max_model_calls": 3, "max_tool_calls": 8}, 900)}
CASES = ["C01", "C04", "C06"]


def run(budgets, case_ids, profile, phase, trial=1, run_case=None) -> None:
    for name in budgets:
        limits, max_tokens = BUDGETS[name]
        for case in find_cases(case_ids or CASES):
            out = cached_run(
                "budget",
                name,
                case,
                profile,
                limits=limits,
                max_tokens=max_tokens,
                phase=phase,
                trial=trial,
                changed="none" if name == "normal" else "call and token limits",
                run_case=run_case,
            )
            failed = [n for n, ok in out["score"]["checks"].items() if not ok]
            print(name, case["id"], "reused" if out["reused"] else "ran", "failed:", failed)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", default=config.DEFAULT_PROFILE)
    parser.add_argument("--phase", default="dev", choices=["dev", "final", "post_fix", "round2", "round3"])
    parser.add_argument("--approach", nargs="*", default=list(BUDGETS), choices=list(BUDGETS))
    parser.add_argument("--case", nargs="*")
    parser.add_argument("--trial", type=int, default=1)
    args = parser.parse_args(argv)
    run(args.approach, args.case, args.profile, args.phase, args.trial)


if __name__ == "__main__":
    main()
