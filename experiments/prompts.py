"""Task 5: static, manually improved and automatically optimised prompts on the same frozen final cases.

python experiments/prompts.py --optimise --profile main           # development cases only
python experiments/prompts.py --profile main --phase final        # freezes, then runs the two stress cases

In round 1 the starting instruction already passed every development case, so the optimiser had nothing to work on.
`--round 2` repeats both steps on harder material: practice.json, twelve cases by a separate author, and stress2.json as
the final cases, with its own folder, freeze and experiment names. The starting instruction is run once on every
practice case; tuning then uses the ones it fails and some that it passes, which guard against a change for the worse.
`--dev-common C11` adds public common cases to its development set.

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


# Per round: development file, final file, results folder and the two experiment names.
ROUNDS = {1: ("dev", "stress", "prompts", "prompt_optimisation", "prompts"),
          2: ("practice", "stress2", "prompts/round2", "prompt_optimisation_round2", "prompts_round2")}


def folder(number: int = 1):
    return config.RESULTS_DIR / ROUNDS[number][2]


def development_cases(number: int, dev_common) -> list[dict]:
    """The round's development cases; refuses any that is also one of its final cases."""
    if dev_common and number == 1:
        raise SystemExit("common cases can be added in round 2 only")
    public = {c["id"]: c for c in load_cases("common")} if dev_common else {}
    if unknown := sorted(set(dev_common) - set(public)):
        raise SystemExit(f"unknown common cases: {', '.join(unknown)}")
    cases = load_cases(ROUNDS[number][0]) + [public[i] for i in dev_common]
    if both := sorted({c["id"] for c in cases} & {c["id"] for c in load_cases(ROUNDS[number][1])}):
        raise SystemExit(f"final cases may not be used in development: {', '.join(both)}")
    return cases


def added_common(number: int) -> list[str]:
    chosen = folder(number) / "optimiser.json"
    return json.loads(chosen.read_text()).get("dev_common", []) if chosen.exists() else []


def texts(number: int = 1) -> dict:
    static = prompts.get(PROMPT_NAME)
    out = {"static": static, "manual": static + "\n" + MANUAL_ADDENDUM.strip()}
    chosen = folder(number) / "optimiser.json"
    if chosen.exists():
        out["automatic"] = json.loads(chosen.read_text())["best_text"]
    return out


def check_freeze(number: int = 1) -> dict:
    """Write the freeze on the first final run; afterwards refuse to run if anything in it changed."""
    now = {"prompt_name": PROMPT_NAME,
           **{name: hashlib.sha256(text.encode()).hexdigest() for name, text in texts(number).items()},
           **{f"{n}.json": hashlib.sha256((CASE_DIR / f"{n}.json").read_bytes()).hexdigest() for n in ROUNDS[number][:2]},
           **({"dev_common": added_common(number)} if number > 1 else {})}
    if "automatic" not in now:
        raise SystemExit("run --optimise before the final comparison")
    path = folder(number) / "freeze.json"
    if not path.exists():
        folder(number).mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(now, indent=1))
    frozen = json.loads(path.read_text())
    if frozen != now:
        changed = sorted(k for k in now if frozen.get(k) != now[k])
        raise SystemExit(f"frozen inputs changed ({', '.join(changed)}); refusing to run")
    return frozen


def tuning_set(cases: list[dict], run, size: int) -> list[dict]:
    """The cases the starting instruction fails, topped up with passing ones; at least two passing ones stay as a guard."""
    start = {PROMPT_NAME: prompts.get(PROMPT_NAME)}
    passed = {c["id"]: all(check_result(c, run(c, start))["checks"].values()) for c in cases}
    failing, passing = [c for c in cases if not passed[c["id"]]], [c for c in cases if passed[c["id"]]]
    failing = failing[:max(1, size - 2)]
    chosen = {c["id"] for c in failing + passing[:size - len(failing)]}
    return [c for c in cases if c["id"] in chosen]


def optimise(profile: str, rounds: int, llm=None, run_case=None, number: int = 1, dev_common=(), size: int = 0) -> dict:
    if (folder(number) / "freeze.json").exists():
        raise SystemExit("prompts are frozen; further tuning would invalidate the final results")

    cases = development_cases(number, list(dev_common))

    def run(case, overrides):
        for _ in range(3):
            out = cached_run(ROUNDS[number][3], "tuning", case, profile, prompt_overrides=overrides,
                             changed=f"{PROMPT_NAME}:{prompts.version(overrides[PROMPT_NAME])}", run_case=run_case)
            if not out["outage"]:
                return out["result"]
            time.sleep(60)
        raise SystemExit("provider unavailable; rerun to resume from the finished cases")  # never score an outage

    if size and len(cases) > size:
        cases = tuning_set(cases, run, size)
        print("tuning on", ", ".join(c["id"] for c in cases))
    history = optimiser.optimise(run, check_result, cases, PROMPT_NAME, prompts.get(PROMPT_NAME),
                                 llm or LLM(profile, max_tokens=1500), max_rounds=rounds)
    history["dev_cases"] = [c["id"] for c in cases]
    if dev_common:
        history["dev_common"] = list(dev_common)
    folder(number).mkdir(parents=True, exist_ok=True)
    (folder(number) / "optimiser.json").write_text(json.dumps(history, indent=1, ensure_ascii=False, default=str))
    for version in history["versions"]:
        print(version["round"], version["kind"], version["decision"], version.get("score"), version.get("reason", ""))
    if "note" in history:
        print(history["note"])
    print("proposer usage", history["usage"])
    return history


def compare(conditions, case_ids, profile, phase, trial=1, run_case=None, number: int = 1) -> None:
    development_cases(number, added_common(number))  # refuses overlap between development and final cases
    if phase != "dev":
        check_freeze(number)
    cases = load_cases(ROUNDS[number][0 if phase == "dev" else 1])
    available = texts(number)
    for condition in conditions:
        if condition not in available:
            raise SystemExit("run --optimise first")
        for case in cases:
            if case_ids and case["id"] not in case_ids:
                continue
            out = cached_run(ROUNDS[number][4], condition, case, profile, phase=phase, trial=trial,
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
    parser.add_argument("--round", type=int, default=1, choices=list(ROUNDS))
    parser.add_argument("--dev-size", type=int, default=0, help="tune on this many cases, the failed ones first; 0 for all")
    parser.add_argument("--dev-common", nargs="*", default=[], help="common case ids added to round 2 development")
    args = parser.parse_args(argv)
    if args.optimise:
        optimise(args.profile, args.rounds, number=args.round, dev_common=args.dev_common, size=args.dev_size)
    else:
        compare(args.approach, args.case, args.profile, args.phase, args.trial, number=args.round)


if __name__ == "__main__":
    main()
