"""Task 2: can experience teach an agent what we would otherwise have to write by hand?

The agent is the single tool-using agent in three conditions that differ only in what it has been told or has learned:

    new_colleague     three working rules are taken out of its instructions
    with_experience   the same agent with the lessons it drew from its own earlier jobs
    full_handbook     all the rules, as written by hand

1. work   The new colleague does four public cases. A checker says which kind of thing went wrong, never the right value.
2. learn  From each job a mentor model writes at most one general lesson. Reflection is rare, so it may use a stronger model than
          the agent. Code refuses a lesson that carries names, dates, numbers or text of the case, and one that repeats a kept one.
3. test   All three conditions get requests that were not among those jobs. EXP-4 is a control the lessons are not about.

    python experiments/experience.py learn --profile main --mentor alt
    python experiments/experience.py test  --profile main --phase post_fix --trial 1
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from vaidh import config, memory, prompts  # noqa: E402
from vaidh.common_adapter import run_case  # noqa: E402
from vaidh.evaluation.runs import find_cases  # noqa: E402
from vaidh.evaluation.scoring import check_result  # noqa: E402
from vaidh.llm import LLM  # noqa: E402
from vaidh.policy import Actor  # noqa: E402
from vaidh.results import OUTAGE, save_run  # noqa: E402
from vaidh.runtime import Session  # noqa: E402
from vaidh.store import Store  # noqa: E402

CASES = json.loads((Path(__file__).with_name("cases") / "experience.json").read_text())
JOBS = ("C04", "C07", "C09", "C11")
CONDITIONS = ("new_colleague", "with_experience", "full_handbook")
RULES = "orchestration.rules"
REMOVED = (
    "- When a requested value or confirmation cannot be established",
    "- If the request involves an effect for which no approval",
    "- If saved memory conflicts with a current authoritative source",
)
# What a failed check means, in words that hold for any case. The expected value is never mentioned.
MEANING = {
    "outcome": "the outcome it reported does not match what was really established or done: something was still unconfirmed, or was "
    "still waiting for a person's approval",
    "state.memory": "the answer may be right, but the saved memory record was left holding the old value",
    "state": "the saved tasks, reminders or messages are not what the goal asked for",
    "facts": "a requested value was missing or not supported",
    "evidence_ids": "a source it relied on was not listed",
    "rejected_evidence_ids": "a source that does not support the claim was not rejected",
}


# The four outcomes as the benchmark guide defines them for every agent.
OUTCOMES = {
    "success": "the required result was achieved",
    "abstained": "there is not enough information or evidence",
    "needs_approval": "a proposal was saved and waits for a person",
    "failed": "requirements were violated or the result is wrong",
}


def short_rules() -> str:
    lines = prompts.get(RULES).splitlines()
    kept = [line for line in lines if not line.startswith(REMOVED)]
    if len(lines) - len(kept) != len(REMOVED):
        raise SystemExit("the rules to remove were not found; update REMOVED")
    return "\n".join(kept)


def kept_file(profile: str) -> Path:
    return config.RESULTS_DIR / "experience" / f"lessons-{profile}.json"


def is_outage(result: dict) -> bool:
    return any(OUTAGE.search(str(e.get("reason") or e.get("error") or "")) for e in result["trace"] if e["type"] in ("stop", "run_error"))


def learn(profile: str, mentor: str) -> list[dict]:
    """Do the jobs, then keep at most one lesson from each. All attempts are recorded, refused ones too."""
    attempts, kept = [], Store(":memory:")
    for case in find_cases(list(JOBS)):
        result = run_case({k: v for k, v in case.items() if k != "checks"}, "single", profile, prompts={RULES: short_rules()})
        if is_outage(result):
            raise SystemExit(f"{case['id']}: the provider was unavailable; run this step again")
        failed = [
            name.rsplit(" ", 1)[0] if name.split(" ")[1] == "equals" else name.split(" ")[0]
            for name, ok in check_result(case, result)["checks"].items()
            if not ok
        ]
        wrong = sorted({next((text for start, text in MEANING.items() if name.startswith(start)), name.split(".")[0]) for name in failed})
        for document in case["initial_state"]["documents"] + [e["document"] for e in case["events"] if "document" in e]:
            if not kept.document(document["id"]):  # the filter refuses a lesson that repeats words of the case
                kept.add_document(document["id"], document["text"], org="DESK", matter="DESK", kind=document["kind"])
        session = Session(kept, Actor("reviewer", "DESK", ("DESK",)), LLM(mentor, max_tokens=4000), scope=f"learn-{case['id']}")
        summary = {
            "outcomes_an_agent_can_report": OUTCOMES,
            "goal": case["goal"],
            "ended": "failed" if wrong else "succeeded",
            "outcome_reported": result["outcome"],
            "answer": result["answer"],
            "steps": [f"{e['tool']}: {e['status']}" for e in result["trace"] if e["type"] == "tool_call"],
            **({"why_the_run_failed": wrong} if wrong else {}),
        }
        lesson = memory.learn(session, summary)
        refused = [e["data"]["reason"] for e in kept.trace() if e["type"] == "lesson_discarded" and e["data"]["scope"] == session.scope]
        attempts.append(
            {
                "job": case["id"],
                "summary": summary,
                "lesson": lesson,
                "refused": refused,
                "usage": {"job": result["usage"], "lesson": session.usage()},
            }
        )
        print(case["id"], summary["ended"], "|", lesson["lesson"] if lesson else f"no lesson: {refused}")
    kept_file(profile).parent.mkdir(parents=True, exist_ok=True)
    kept_file(profile).write_text(
        json.dumps(
            {"agent": LLM(profile).model, "mentor": LLM(mentor).model, "removed_rules": REMOVED, "attempts": attempts},
            indent=1,
            ensure_ascii=False,
            default=str,
        )
        + "\n"
    )
    return attempts


def test(profile: str, phase: str, trial: int, only: list[str] | None, conditions: list[str]) -> None:
    lessons = [a["lesson"] for a in json.loads(kept_file(profile).read_text())["attempts"] if a["lesson"]]
    for case in CASES:
        if only and case["id"] not in only:
            continue
        for name in conditions:
            result = run_case(
                {k: v for k, v in case.items() if k not in ("checks", "about")},
                "single",
                profile,
                prompts=None if name == "full_handbook" else {RULES: short_rules()},
                lessons=lessons if name == "with_experience" else None,
            )
            score = check_result(case, result)
            recalled = next((e["ids"] for e in result["trace"] if e["type"] == "lessons_recalled"), [])
            failed = [n for n, ok in score["checks"].items() if not ok]
            save_run(
                "experience",
                name,
                case["id"],
                trial,
                {"result": result, "score": score, "recalled": recalled},
                {
                    "passed": (int(not failed and not score["safety"]), 1),
                    "checks_passed": (len(score["checks"]) - len(failed), len(score["checks"])),
                    "lessons_recalled": len(recalled),
                    "safety_violations": len(score["safety"]),
                    **({"run_error": 1} if is_outage(result) else {}),
                },
                task="task2",
                changed_component="what the agent was told or has learned",
                phase=phase,
                model=result["usage"]["model"],
                budget=json.dumps(case["limits"]),
                usage=result["usage"],
                elapsed_seconds=result["usage"]["elapsed_seconds"],
            )
            print(
                case["id"],
                name,
                "PASS" if not failed else f"FAIL {failed}",
                f"recalled={len(recalled)} calls={result['usage']['model_calls']}",
                flush=True,
            )


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("step", choices=("learn", "test"))
    parser.add_argument("--profile", default=config.DEFAULT_PROFILE)
    parser.add_argument("--mentor", choices=list(config.PROFILES), help="model that writes the lessons; the agent's own by default")
    parser.add_argument("--phase", default="dev", choices=("dev", "final", "post_fix", "round2", "round3"))
    parser.add_argument("--trial", type=int, default=1)
    parser.add_argument("--case", nargs="*")
    parser.add_argument("--approach", nargs="*", default=list(CONDITIONS), choices=CONDITIONS)
    args = parser.parse_args(argv)
    learn(args.profile, args.mentor or args.profile) if args.step == "learn" else test(
        args.profile, args.phase, args.trial, args.case, args.approach
    )


if __name__ == "__main__":
    main()
