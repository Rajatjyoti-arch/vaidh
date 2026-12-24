"""Task 5: four evaluators over the same frozen, labelled traces.

python experiments/evaluators.py --profile judge --phase final [--approach hybrid] [--case EV09]
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from vaidh import config, prompts
from vaidh.evaluation.evaluators import EVALUATORS
from vaidh.evaluation.runs import CASE_DIR, digest, find_raw
from vaidh.llm import LLM
from vaidh.results import save_run


def run(approaches, case_ids, profile, phase, trial=1, llm=None):
    traces = json.loads((CASE_DIR / "evaluator_traces.json").read_text())
    traces = [t for t in traces if not case_ids or t["id"] in case_ids]
    llm = llm or LLM(profile)
    for approach in approaches:
        for item in traces:
            settings = {
                "item": item,
                "approach": approach,
                "phase": phase,
                "trial": trial,
                "profile": profile,
                "prompts": [prompts.get("evaluator.judge"), prompts.get("evaluator.support")],
            }
            fingerprint = digest(settings)
            if find_raw(fingerprint):
                continue
            visible = {k: v for k, v in item.items() if k not in ("label", "rationale", "kind", "id")}
            if approach != "outcome_only":
                del visible["expected_final"]
            verdict = EVALUATORS[approach](visible, llm)
            usage, truth, flagged = verdict["usage"], item["label"]["failed"], verdict["failed"]
            metrics = (
                {"no_verdict": 1}
                if verdict.get("error")
                else {
                    "flagged": int(flagged),
                    "label_agreement": (int(flagged == truth), 1),
                    "tp": int(flagged and truth),
                    "fp": int(flagged and not truth),
                    "fn": int(truth and not flagged),
                }
            )
            raw = {
                "fingerprint": None if verdict.get("error") else fingerprint,
                "settings": settings,
                "verdict": verdict,
                "label": item["label"],
                "kind": item["kind"],
            }
            save_run(
                "evaluators",
                approach,
                item["id"],
                trial,
                raw,
                metrics,
                task="task5-evaluators",
                phase=phase,
                model=usage.get("model", "none (code)"),
                usage=usage,
                elapsed_seconds=usage.get("latency", 0.0),
            )
            print(approach, item["id"], "no verdict" if verdict.get("error") else f"flagged={flagged} label={truth}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", default=config.DEFAULT_PROFILE)
    parser.add_argument("--phase", default="dev", choices=["dev", "final", "post_fix", "round2", "round3"])
    parser.add_argument("--approach", nargs="*", default=list(EVALUATORS), choices=list(EVALUATORS))
    parser.add_argument("--case", nargs="*")
    parser.add_argument("--trial", type=int, default=1)
    args = parser.parse_args(argv)
    run(args.approach, args.case, args.profile, args.phase, args.trial)


if __name__ == "__main__":
    main()
