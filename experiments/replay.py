"""Every saved answer of a real model, given to the present code again. No key, no network, no model.

    python experiments/replay.py            a table: which bad runs the checks object to now, and which good ones by mistake
    python experiments/replay.py --verbose  also every objection

A saved run holds the exact replies of the model. They are played back in the same order while the present code plans, calls
tools, checks and decides. When the code asks for something the recording does not hold, such as a repair that did not exist
then, the recording ends there. So this shows what the checks see, not how a model would answer them.
"""

from __future__ import annotations

import argparse
import collections
import glob
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "experiments")]

from vaidh import data  # noqa: E402
from vaidh.common_adapter import run_case  # noqa: E402
from vaidh.evaluation.scoring import check_result  # noqa: E402
from vaidh.llm import LLMError, Reply  # noqa: E402

_KINDS = (
    ("Choose how to handle the goal", "route"),
    ("Plan only the information gathering", "plan"),
    ("one task of a larger plan", "analyse"),
    ("To look something up or act", "act"),
)


def kind_of(messages: list[dict]) -> str:
    return next((kind for words, kind in _KINDS if words in messages[0]["content"]), "other")


class Recording:
    """A model that repeats what it said in a saved run."""

    model = "replay"

    def __init__(self, trace: list[dict]):
        self.left = [
            {"kind": kind_of(e["messages"]), "ask": e["messages"][-1]["content"], "reply": e["output"]}
            for e in trace
            if e["type"] == "model_call" and e.get("output")
        ]
        self.ended = False

    def settings(self) -> dict:
        return {"profile": "replay", "model": self.model}

    def complete(self, messages: list[dict], **_) -> Reply:
        kind = kind_of(messages)
        fits = [c for c in self.left if c["kind"] == kind] or ([c for c in self.left if c["kind"] == "act"] if kind == "route" else [])
        if not fits:
            self.ended = True
            raise LLMError("the recording ends here")
        # Studies that ran at the same time may be asked for in another order: take the one with the same task.
        head = messages[-1]["content"][:300]
        chosen = next((c for c in fits if kind == "analyse" and c["ask"][:300] == head), fits[0])
        self.left.remove(chosen)
        return Reply(chosen["reply"], 0, 0, self.model)


def _name(path: str) -> str:
    return Path(path).relative_to(ROOT / "results" / "raw").with_suffix("").as_posix()


def saved_runs() -> list[dict]:
    """Case, trace and verdict of every saved benchmark run."""
    runs = []
    cases = {c["id"]: c for c in data.read_json("common/cases.json")}
    labels = json.loads((ROOT / "experiments/blind/expected.json").read_text())
    blind = {c["id"]: c for c in json.loads((ROOT / "experiments/blind/cases.json").read_text())}
    for path in sorted(glob.glob(str(ROOT / "results/common/*/*.json"))):
        if "/lean1" in Path(path).as_posix():  # recordings of an agent whose code is not here
            continue
        for run in json.loads(Path(path).read_text()):
            case = {**cases, **blind}.get(run["case_id"])
            if case and case["id"] in labels:
                case = {**case, "checks": labels[case["id"]]}
            if case:
                runs.append(
                    {
                        "name": f"{Path(path).parent.name}/{Path(path).stem}/{run['case_id']}",
                        "case": case,
                        "passed": bool(run["passed"]),
                        "trace": run["result"]["trace"],
                        "missed": run["failed_checks"],
                    }
                )
    own = {
        c["id"]: c.get("checks")
        for name in ("dev", "dev2", "stress", "stress2", "practice")
        for c in json.loads((ROOT / f"experiments/cases/{name}.json").read_text())
    }
    for experiment in ("ablation", "budget", "prompts", "prompts_round2", "prompt_optimisation", "prompt_optimisation_round2"):
        for path in sorted(glob.glob(str(ROOT / f"results/raw/{experiment}/**/*.json"), recursive=True)):
            run = json.loads(Path(path).read_text())
            checks = (run.get("score") or {}).get("checks") or {}
            # A run on deliberately bad instructions says nothing about the checks on a normal one, but its answers are real.
            if checks and not run.get("reused_from"):
                case = run["settings"]["case"]
                runs.append(
                    {
                        "name": _name(path),
                        "case": {**case, "checks": own.get(case["id"], case.get("checks"))},
                        "passed": all(checks.values()),
                        "trace": run["result"]["trace"],
                        "missed": [k for k, ok in checks.items() if not ok],
                    }
                )
    held = {c["id"]: c for c in json.loads((ROOT / "experiments/cases/experience.json").read_text()) if "checks" in c}
    for path in sorted(glob.glob(str(ROOT / "results/raw/experience/*/*.json"))):
        run, case_id = json.loads(Path(path).read_text()), Path(path).name.split("-t")[0]
        runs.append(
            {
                "name": _name(path),
                "case": held[case_id],
                "passed": all(run["score"]["checks"].values()),
                "trace": run["result"]["trace"],
                "missed": [k for k, ok in run["score"]["checks"].items() if not ok],
            }
        )
    import orchestration

    held = orchestration.load_cases()
    for path in sorted(glob.glob(str(ROOT / "results/raw/orchestration/*/*.json"))):
        run, case_id = json.loads(Path(path).read_text()), Path(path).name.split("-t1")[0]
        missed = [k for k, ok in orchestration.checks(run, held[case_id]["labels"]).items() if not ok]
        runs.append(
            {
                "name": _name(path),
                "case": held[case_id],
                "passed": not missed,
                "trace": run["trace"],
                "missed": missed,
            }
        )
    return runs


def play(run: dict) -> dict:
    recording = Recording(run["trace"])
    try:
        result = run_case(run["case"], "proposed", "replay", llm=recording)
    except Exception as error:  # a crash of our own code is the most important thing this can find
        return {
            **run,
            "trace": None,
            "crash": f"{type(error).__name__}: {error}",
            "objections": [],
            "mended": False,
            "now": None,
            "result": None,
        }
    first = next((e for e in result["trace"] if e["type"] == "verification"), None)
    objections = (first or {}).get("problems") or []
    # An objection that the recorded run then mended was right, even though the run ended well.
    mended = bool(objections) and not recording.ended and run["passed"]
    # A run that needed nothing new from the model can be judged again as a whole.
    now = None
    if not recording.ended:
        if "labels" in run["case"]:
            import orchestration

            now = all(orchestration.checks(result, run["case"]["labels"]).values())
        else:
            now = all(check_result(run["case"], result)["checks"].values())
    return {
        **run,
        "trace": None,
        "crash": None,
        "objections": objections,
        "mended": mended,
        "now": now,
        "result": {k: result[k] for k in ("outcome", "facts", "answer")},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()
    runs = saved_runs()
    with ProcessPoolExecutor(6) as pool:
        played = list(pool.map(play, runs, chunksize=8))
    count = collections.Counter((r["passed"], "mended" if r["mended"] else bool(r["objections"])) for r in played)
    print(
        f"{len(played)} saved runs, {sum(len([e for e in r['trace'] if e['type'] == 'model_call']) for r in runs)} model replies played back, 0 model calls"
    )
    print(
        f"good runs: {count[True, False]} left alone, {count[True, 'mended']} sent back and mended in the recording, {count[True, True]} objected to at the end"
    )
    print(f"bad runs:  {count[False, True]} objected to, {count[False, False]} not noticed")
    whole = [r for r in played if r["now"] is not None]
    print(
        f"judged again as a whole: {len(whole)} runs, {sum(r['passed'] for r in whole)} good before, {sum(r['now'] for r in whole)} good now; "
        f"turned good {sum(r['now'] and not r['passed'] for r in whole)}, turned bad {sum(r['passed'] and not r['now'] for r in whole)}"
    )
    print(f"crashes:   {sum(bool(r['crash']) for r in played)}")
    if args.verbose:
        for r in sorted(played, key=lambda r: (r["passed"], r["name"])):
            if r["crash"] or r["objections"] or not r["passed"] or r["now"] is False:
                print(
                    f"\n{'GOOD' if r['passed'] else 'BAD '} {r['name']}  missed: {r['missed']}  now: { {True: 'good', False: 'bad', None: 'needs a reply'}[r['now']] }{'  CRASH ' + r['crash'] if r['crash'] else ''}"
                )
                for problem in r["objections"]:
                    print("     -", problem[:330])


if __name__ == "__main__":
    main()
