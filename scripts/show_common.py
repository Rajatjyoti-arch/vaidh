"""Explain checker output: python scripts/show_common.py results/common/PHASE/NAME.json [CASE ...]

Without cases: one line per run. With cases: also the model replies and tool calls.
"""

import json
import sys

wanted = sys.argv[2:]
for run in json.load(open(sys.argv[1])):
    result = run.get("result") or {}
    usage, trace = result.get("usage", {}), result.get("trace", [])
    if wanted and run["case_id"] not in wanted:
        continue
    errors = sum(e["type"] == "model_call" and e.get("attempts", 1) > 1 for e in trace)
    print(
        run["case_id"],
        run["trial"],
        "PASS" if run["passed"] else "FAIL",
        run.get("failed_checks") or run.get("error", ""),
        "|",
        result.get("outcome"),
        {k: v for k, v in (result.get("facts") or {}).items() if v is not None},
        "|",
        usage.get("model_calls"),
        "calls",
        usage.get("input_tokens"),
        "in",
        f"{run['wall_seconds']}s",
        f"retried:{errors}" if errors else "",
    )
    for e in trace if wanted else []:
        if e["type"] == "model_call":
            print("  MODEL", e["purpose"], (e.get("output") or e.get("error") or "")[:900].replace("\n", " "))
        elif e["type"] == "tool_call":
            print("  tool", e["tool"], json.dumps(e["input"])[:200], "->", (e.get("error") or json.dumps(e["output"]))[:200])
        elif e["type"] in ("restart", "fault_fired", "verification", "replan", "defer", "case_event", "stop"):
            print("  **", {k: v for k, v in e.items() if k not in ("at", "scope", "actor")})
