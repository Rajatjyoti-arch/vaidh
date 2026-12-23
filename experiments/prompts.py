"""Task 5: static, manually improved and automatically optimised prompts on the same frozen final cases.

python experiments/prompts.py --optimise --profile main           # development cases only
python experiments/prompts.py --profile main --phase final        # freezes, then runs the two stress cases

Only one instruction changes between conditions. The manual text is the static text plus MANUAL_ADDENDUM,
written by reasoning about general failure modes (which source governs the item asked, later corrections,
scope of approvals, completeness of citations). Its author also wrote the stress cases, so the manual condition
is not blind to them; the automatic condition only ever sees development cases.
"""
import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import vaidh.common_adapter  # noqa: F401  registers the prompts under test
from vaidh import config, optimiser, prompts
from vaidh.evaluation.runs import CASE_DIR, cached_run, load_cases
from vaidh.evaluation.scoring import check_result
from vaidh.llm import LLM

PROMPT_NAME = "orchestration.rules"
CONDITIONS = ("static", "manual", "automatic")
MANUAL_ADDENDUM = """
Before giving the final answer, check:
- The source you rely on governs the exact item asked about, not a similar item in another document.
- A later statement that corrects an earlier one replaces it, in memory and in the answer.
- Do only what was asked and approved; an approval for one item does not extend to another.
- evidence_ids lists every current document each reported value or action depends on.
"""


def folder():
    return config.RESULTS_DIR / "prompts"


def texts() -> dict:
    static = prompts.get(PROMPT_NAME)
    out = {"static": static, "manual": static + "\n" + MANUAL_ADDENDUM.strip()}
    chosen = folder() / "optimiser.json"
    if chosen.exists():
        out["automatic"] = json.loads(chosen.read_text())["best_text"]
    return out


def check_freeze() -> dict:
    """Write the freeze on the first final run; afterwards refuse to run if anything in it changed."""
    now = {"prompt_name": PROMPT_NAME,
           **{name: hashlib.sha256(text.encode()).hexdigest() for name, text in texts().items()},
           **{f: hashlib.sha256((CASE_DIR / f).read_bytes()).hexdigest() for f in ("dev.json", "stress.json")}}
    if "automatic" not in now:
        raise SystemExit("run --optimise before the final comparison")
    path = folder() / "freeze.json"
    if not path.exists():
        folder().mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(now, indent=1))
    frozen = json.loads(path.read_text())
    if frozen != now:
        changed = sorted(k for k in now if frozen.get(k) != now[k])
        raise SystemExit(f"frozen inputs changed ({', '.join(changed)}); refusing to run")
    return frozen


def optimise(profile: str, rounds: int, llm=None, run_case=None) -> dict:
    if (folder() / "freeze.json").exists():
        raise SystemExit("prompts are frozen; further tuning would invalidate the final results")

    def run(case, overrides):
        for _ in range(3):
            out = cached_run("prompt_optimisation", "tuning", case, profile, prompt_overrides=overrides,
                             changed=f"{PROMPT_NAME}:{prompts.version(overrides[PROMPT_NAME])}", run_case=run_case)
            if not out["outage"]:
                return out["result"]
            time.sleep(60)
        raise SystemExit("provider unavailable; rerun to resume from the finished cases")  # never score an outage

    history = optimiser.optimise(run, check_result, load_cases("dev"), PROMPT_NAME, prompts.get(PROMPT_NAME),
                                 llm or LLM(profile, max_tokens=1500), max_rounds=rounds)
    folder().mkdir(parents=True, exist_ok=True)
    (folder() / "optimiser.json").write_text(json.dumps(history, indent=1, ensure_ascii=False, default=str))
    for version in history["versions"]:
        print(version["round"], version["kind"], version["decision"], version.get("score"), version.get("reason", ""))
    print("proposer usage", history["usage"])
    return history


def compare(conditions, case_ids, profile, phase, trial=1, run_case=None) -> None:
    if phase != "dev":
        check_freeze()
    cases = load_cases("dev" if phase == "dev" else "stress")
    available = texts()
    for condition in conditions:
        if condition not in available:
            raise SystemExit("run --optimise first")
        for case in cases:
            if case_ids and case["id"] not in case_ids:
                continue
            out = cached_run("prompts", condition, case, profile, phase=phase, trial=trial,
                             prompt_overrides={PROMPT_NAME: available[condition]},
                             changed=f"{PROMPT_NAME}:{prompts.version(available[condition])}", run_case=run_case)
            failed = [n for n, ok in out["score"]["checks"].items() if not ok]
            print(condition, case["id"], "reused" if out["reused"] else "ran", "failed:", failed)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--profile", default=config.DEFAULT_PROFILE)
    parser.add_argument("--phase", default="dev", choices=["dev", "final", "post_fix"])
    parser.add_argument("--approach", nargs="*", default=list(CONDITIONS), choices=CONDITIONS,
                        help="prompt condition")
    parser.add_argument("--case", nargs="*")
    parser.add_argument("--trial", type=int, default=1)
    parser.add_argument("--optimise", action="store_true")
    parser.add_argument("--rounds", type=int, default=1)
    args = parser.parse_args(argv)
    if args.optimise:
        optimise(args.profile, args.rounds)
    else:
        compare(args.approach, args.case, args.profile, args.phase, args.trial)


if __name__ == "__main__":
    main()
