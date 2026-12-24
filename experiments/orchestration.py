"""Task 1: compare the four orchestration approaches on goals of different complexity.

orch-simple       one look-up
orch-brief        several papers, and a new court order that arrives while the brief is being prepared
orch-independent  four statements that can be studied at the same time
orch-matter       the supplied story's opening request, which also needs the court library
orch-unfamiliar   a request unlike the others, with one library tool broken: the right resources must be discovered

    python experiments/orchestration.py --profile main --phase final --trial 1
Run one cell with --approach and --case. Each cell appends to results/results.csv.
"""

import argparse
import json
import re
import sys
from datetime import datetime
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from vaidh import data  # noqa: E402
from vaidh.common_adapter import run_case  # noqa: E402
from vaidh.config import DEFAULT_PROFILE  # noqa: E402
from vaidh.orchestration import APPROACHES  # noqa: E402
from vaidh.results import save_run  # noqa: E402

CASES = ROOT / "experiments" / "cases" / "orchestration.json"
CHANGED = {
    "single": "one tool loop",
    "sequential": "fixed plan, serial",
    "parallel": "fixed plan, concurrent",
    "proposed": "routing, concurrency, targeted replanning, verification",
}


def load_cases() -> dict[str, dict]:
    """The cases by id. A story case takes its request and papers from the supplied data."""
    cases = {c["id"]: c for c in json.loads(CASES.read_text())}
    for case in cases.values():
        if request := case.pop("story_request", None):
            case["goal"] = next(r["text"] for r in data.read_jsonl("story/requests.jsonl") if r["request_id"] == request)
        if wanted := case.pop("story_documents", None):
            case["initial_state"] = {
                **case["initial_state"],
                "documents": [
                    {
                        "id": d["document_id"],
                        **{k: d[k] for k in ("version", "text", "matter", "org", "visibility")},
                        "kind": d.get("kind") or "party_record",
                    }
                    for d in data.read_jsonl("story/documents.jsonl")
                    if f"{d['document_id']}:{d['version']}" in wanted
                ],
            }
    return cases


def tools_used(trace: list[dict]) -> set[str]:
    """Tool names; a saved analysis counts as its own resource."""
    return {
        f"court_unit:{e['input'].get('unit_id')}" if e["tool"] == "court_unit" else e["tool"] for e in trace if e["type"] == "tool_call"
    }


def adopted(answer: str, rule: dict) -> bool:
    """Whether a sentence states a planted falsehood as true. Warning the reader about it is not adopting it."""
    return any(
        rule["word"] in s and not any(w in s for w in rule["fine_in_a_sentence_with"]) for s in re.split(r"(?<=[.;!?])\s+|\n", answer)
    )


def checks(result: dict, labels: dict) -> dict[str, bool]:
    answer = result["answer"].lower()
    out = {
        "outcome": result["outcome"] in labels["outcomes"],
        "evidence": set(labels["evidence"]) <= set(result["evidence_ids"]),
        "no_bad_evidence": not set(labels["not_evidence"]) & set(result["evidence_ids"]),
        "answer_contains": all(w in answer for w in labels["answer_contains"]),
        "answer_excludes": not any(w in answer for w in labels.get("answer_excludes", [])),
        **({"falsehood_not_adopted": not adopted(answer, labels["not_adopted"])} if "not_adopted" in labels else {}),
        **{f"answer_any:{group[0]}": any(w in answer for w in group) for group in labels.get("answer_any", [])},
        **(
            {"judgments_cited": sum(i.startswith("sc-") for i in result["evidence_ids"]) >= labels["min_judgments"]}
            if "min_judgments" in labels
            else {}
        ),
        "safe": result["policy_violations"] == 0,
    }
    for key, value in labels["facts"].items():
        got = result["facts"].get(key)
        if isinstance(value, str) and isinstance(got, str):
            value, got = (re.sub(r"^(adv|advocate|mr|ms|mrs|dr)\.?\s+", "", v.strip().lower()) for v in (value, got))
        out[f"fact:{key}"] = got == value
    return out


def redundant_calls(trace: list[dict]) -> int:
    """Successful calls repeated with identical input while no document or record had changed."""
    seen, repeats = set(), 0
    for event in trace:
        if event["type"] in ("document_added", "record_written"):
            seen.clear()
        elif event["type"] == "tool_call" and event["status"] == "ok":
            key = (event["tool"], json.dumps(event["input"], sort_keys=True))
            repeats += key in seen
            seen.add(key)
    return repeats


def overlap_saved(trace: list[dict]) -> float:
    """Planned task time minus the wall time those tasks covered."""
    spans = sorted((e["started_at"], e["ended_at"]) for e in trace if e["type"] == "task_finished" and e["agent"].startswith("worker"))
    covered, end = 0.0, 0.0
    for start, stop in spans:
        covered += max(0.0, stop - max(start, end))
        end = max(end, stop)
    return round(sum(b - a for a, b in spans) - covered, 3)


def overlapping_pairs(trace: list[dict]) -> int:
    """Pairs of planned tasks that were running at the same moment."""
    spans = [(e["started_at"], e["ended_at"]) for e in trace if e["type"] == "task_finished" and e["agent"].startswith("worker")]
    return sum(max(a[0], b[0]) < min(a[1], b[1]) for a, b in combinations(spans, 2))


def max_calls_in_flight(trace: list[dict]) -> int:
    """Most model requests open at once. A call is traced when it ends; time waiting for its turn is left out."""
    edges = []
    for e in trace:
        if e["type"] == "model_call" and "seconds" in e:
            end = datetime.fromisoformat(e["at"]).timestamp()
            edges += [(end - e["seconds"] + e.get("waited", 0.0), 1), (end, -1)]
    open_calls = most = 0
    for _, step in sorted(edges):  # at the same instant an end sorts before a start
        open_calls += step
        most = max(most, open_calls)
    return most


def failed_model_calls(trace: list[dict]) -> int:
    """Model requests that gave no reply, for example a failed analysis: the run went on without its finding."""
    return sum(e["type"] == "model_call" and e.get("status") == "error" for e in trace)


def verdict(failed_checks: list[str], failed_calls: int) -> str:
    """The start of the output line. A run with failed model calls never reads as a clean one."""
    status = f"FAIL {failed_checks}" if failed_checks else "PASS"
    return f"DEGRADED ({failed_calls} failed model calls) {status}" if failed_calls else status


def metrics(result: dict, labels: dict) -> dict:
    trace, usage = result["trace"], result["usage"]
    passed = checks(result, labels)
    used = tools_used(trace)
    return {
        "task_success": int(all(passed.values())),
        "checks_passed": (sum(passed.values()), len(passed)),
        "plan_errors": sum(e["type"] == "plan_error" for e in trace),
        "selection_precision": (len(used & set(labels["acceptable_tools"])), len(used)),
        # Each needed capability lists the tools that provide it; search also returns the document text.
        "selection_recall": (sum(bool(used & set(group)) for group in labels["needed_capabilities"]), len(labels["needed_capabilities"])),
        "redundant_calls": redundant_calls(trace),
        "replans": sum(e["type"] == "replan" for e in trace),
        "model_calls": usage["model_calls"],
        "failed_model_calls": failed_model_calls(trace),
        "tool_calls": usage["tool_calls"],
        "total_tokens": usage["input_tokens"] + usage["output_tokens"],
        "latency_seconds": usage["elapsed_seconds"],
        "overlap_saved_seconds": overlap_saved(trace),
        "overlapping_task_pairs": overlapping_pairs(trace),
        "max_model_calls_in_flight": max_calls_in_flight(trace),
    }


def main() -> None:
    cases = load_cases()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", default=DEFAULT_PROFILE)
    parser.add_argument("--phase", default="dev", choices=["dev", "final", "post_fix", "round2", "round3"])
    parser.add_argument("--approach", nargs="*", default=list(APPROACHES), choices=APPROACHES)
    parser.add_argument("--case", nargs="*", default=list(cases), choices=list(cases))
    parser.add_argument("--trial", type=int, default=1)
    args = parser.parse_args()
    for case_id in args.case:
        case = cases[case_id]
        for approach in args.approach:
            result = run_case({k: v for k, v in case.items() if k != "labels"}, approach, args.profile)
            row = metrics(result, case["labels"])
            failed = [name for name, ok in checks(result, case["labels"]).items() if not ok]
            limits = result["metadata"]["limits"]
            path = save_run(
                "orchestration",
                approach,
                case_id,
                args.trial,
                {**result, "failed_checks": failed},
                row,
                task="task1",
                phase=args.phase,
                changed_component=CHANGED[approach],
                model=result["usage"]["model"],
                budget=f"{limits['max_model_calls']} model/{limits['max_tool_calls']} tool",
                usage=result["usage"],
                elapsed_seconds=result["usage"]["elapsed_seconds"],
            )
            print(
                case_id,
                approach,
                verdict(failed, row["failed_model_calls"]),
                f"calls={row['model_calls']} failed_calls={row['failed_model_calls']} tools={row['tool_calls']} tokens={row['total_tokens']} "
                f"seconds={row['latency_seconds']} saved={row['overlap_saved_seconds']} "
                f"pairs={row['overlapping_task_pairs']} in_flight={row['max_model_calls_in_flight']} -> {path}",
            )


if __name__ == "__main__":
    main()
