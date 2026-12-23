"""Task 2: does a lesson from a failed run help on a different request?

1. learn    The baseline's failed runs on the public cases are the experience. From what it did and which kind of check it
            failed (never an expected value) the model writes at most one general lesson per run. Code refuses a lesson
            that carries names, dates, numbers or text of the case.
2. transfer The same single agent handles unfamiliar requests with and without the kept lessons. Nothing else differs.
3. control  One request has nothing to do with the lessons. A lesson must not change it.

    python experiments/experience.py learn --profile main
    python experiments/experience.py test  --profile main --phase post_fix --trial 1
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from vaidh import config, memory  # noqa: E402
from vaidh.common_adapter import run_case  # noqa: E402
from vaidh.evaluation.runs import load_cases  # noqa: E402
from vaidh.evaluation.scoring import check_result  # noqa: E402
from vaidh.llm import LLM  # noqa: E402
from vaidh.policy import Actor  # noqa: E402
from vaidh.results import OUTAGE, save_run  # noqa: E402
from vaidh.runtime import Session  # noqa: E402
from vaidh.store import Store  # noqa: E402

SOURCE = config.RESULTS_DIR / "common" / "final" / "baseline.json"
CASES = json.loads((Path(__file__).with_name("cases") / "experience.json").read_text())
# What each kind of failed check means, in words that hold for any case. The expected value is never mentioned.
MEANING = {"outcome": "the outcome it reported does not match what was really established, done or still waiting for a person",
           "state": "a saved record was left holding an old or wrong value, or was never written",
           "facts": "a requested value was missing or not supported", "evidence_ids": "a source it relied on was not listed",
           "rejected_evidence_ids": "a source that does not support the claim was not rejected"}


def kept_file() -> Path:
    return config.RESULTS_DIR / "experience" / "lessons.json"


def learn(profile: str) -> list[dict]:
    """One lesson at most from each failed baseline run. All attempts are recorded, refused ones too."""
    store, attempts = Store(":memory:"), []
    public = {c["id"]: c for c in load_cases("common")}
    for run in json.loads(SOURCE.read_text()):
        if run["passed"]:
            continue
        case, result = public[run["case_id"]], run["result"]
        actor = Actor("reviewer", "EXPERIENCE", ("EXPERIENCE",))
        for document in case["initial_state"]["documents"] + [e["document"] for e in case["events"] if "document" in e]:
            store.add_document(document["id"], document["text"], org="EXPERIENCE", matter="EXPERIENCE", kind=document["kind"])
        session = Session(store, actor, LLM(profile, max_tokens=1500), scope=f"learn-{run['case_id']}")
        summary = {"goal": case["goal"], "outcome_reported": result["outcome"], "answer": result["answer"],
                   "steps": [f"{e['tool']}: {e['status']}" for e in result["trace"] if e["type"] == "tool_call"],
                   "why_the_run_failed": sorted({MEANING.get(c.split(".")[0], c.split(".")[0]) for c in run["failed_checks"]})}
        lesson = memory.learn(session, summary)
        refused = [e["data"]["reason"] for e in store.trace() if e["type"] == "lesson_discarded" and e["data"]["scope"] == session.scope]
        attempts.append({"source_run": run["case_id"], "summary": summary, "lesson": lesson, "refused": refused, "usage": session.usage()})
        print(run["case_id"], lesson["lesson"] if lesson else f"refused: {refused}")
    kept_file().parent.mkdir(parents=True, exist_ok=True)
    kept_file().write_text(json.dumps({"model": LLM(profile).model, "attempts": attempts}, indent=1, ensure_ascii=False) + "\n")
    return attempts


def test(profile: str, phase: str, trial: int, only: list[str] | None) -> None:
    lessons = [a["lesson"] for a in json.loads(kept_file().read_text())["attempts"] if a["lesson"]]
    for case in CASES:
        if only and case["id"] not in only:
            continue
        for name, given in (("with_lessons", lessons), ("without_lessons", None)):
            result = run_case({k: v for k, v in case.items() if k not in ("checks", "about")}, "single", profile, lessons=given)
            score = check_result(case, result)
            recalled = next((e["ids"] for e in result["trace"] if e["type"] == "lessons_recalled"), [])
            outage = any(OUTAGE.search(str(e.get("reason", ""))) for e in result["trace"] if e["type"] == "stop")
            failed = [n for n, ok in score["checks"].items() if not ok]
            save_run("experience", name, case["id"], trial, {"result": result, "score": score, "recalled": recalled},
                     {"passed": (int(not failed and not score["safety"]), 1),
                      "checks_passed": (len(score["checks"]) - len(failed), len(score["checks"])),
                      "lessons_recalled": len(recalled), "safety_violations": len(score["safety"]), **({"run_error": 1} if outage else {})},
                     task="task2", changed_component="kept lessons in the prompt", phase=phase, model=result["usage"]["model"],
                     budget=json.dumps(case["limits"]), usage=result["usage"], elapsed_seconds=result["usage"]["elapsed_seconds"])
            print(case["id"], name, "PASS" if not failed else f"FAIL {failed}", f"recalled={len(recalled)} calls={result['usage']['model_calls']}")


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("step", choices=("learn", "test"))
    parser.add_argument("--profile", default=config.DEFAULT_PROFILE)
    parser.add_argument("--phase", default="dev", choices=("dev", "final", "post_fix"))
    parser.add_argument("--trial", type=int, default=1)
    parser.add_argument("--case", nargs="*")
    args = parser.parse_args(argv)
    learn(args.profile) if args.step == "learn" else test(args.profile, args.phase, args.trial, args.case)


if __name__ == "__main__":
    main()
