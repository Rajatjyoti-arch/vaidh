"""Component ablation: the proposed agent with and without verification.

python experiments/ablation.py --profile main --phase final [--approach no_verification] [--case C06]
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from vaidh import config
from vaidh.evaluation.runs import cached_run, find_cases

VARIANTS = {"full": frozenset(), "no_verification": frozenset({"verification"})}
CASES = ["C04", "C06", "C07"]


def run(variants, case_ids, profile, phase, trial=1, run_case=None) -> None:
    for name in variants:
        for case in find_cases(case_ids or CASES):
            out = cached_run(
                "ablation",
                name,
                case,
                profile,
                disable=VARIANTS[name],
                phase=phase,
                trial=trial,
                changed="none" if name == "full" else "verification removed",
                run_case=run_case,
            )
            failed = [n for n, ok in out["score"]["checks"].items() if not ok]
            print(name, case["id"], "reused" if out["reused"] else "ran", "failed:", failed)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", default=config.DEFAULT_PROFILE)
    parser.add_argument("--phase", default="dev", choices=["dev", "final", "post_fix", "round2", "round3"])
    parser.add_argument("--approach", nargs="*", default=list(VARIANTS), choices=list(VARIANTS))
    parser.add_argument("--case", nargs="*")
    parser.add_argument("--trial", type=int, default=1)
    args = parser.parse_args(argv)
    run(args.approach, args.case, args.profile, args.phase, args.trial)


if __name__ == "__main__":
    main()
