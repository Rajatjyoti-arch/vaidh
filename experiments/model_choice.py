"""Would it pay to let the agent choose its model for each request? An upper bound from saved runs, without a model.

The same 12 cases were run on two models each. A perfect chooser would know beforehand which model solves a case, and take
the cheaper one if both do. No real chooser can be better, so its gain is the most that this feature could bring.

    python experiments/model_choice.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from vaidh import config  # noqa: E402

PAIRS = {"common": ("post_fix", "main", "post_fix-alt", "alt"), "blind": ("post_fix", "main", "post_fix-flash31", "flash31")}


def runs(folder: str, agent: str, exam: str) -> dict[str, dict]:
    name = f"{agent}-blind.json" if exam == "blind" else f"{agent}.json"
    return {r["case_id"]: r for r in json.loads((config.RESULTS_DIR / "common" / folder / name).read_text())}


def main() -> None:
    print("exam    agent     who chooses                  solved  US cents for the exam")
    for exam, (one, first, two, second) in PAIRS.items():
        for agent in ("baseline", "agent"):
            table = {}
            for folder, profile in ((one, first), (two, second)):
                model = config.PROFILES[profile].model
                rows = runs(folder, agent, exam)
                table[model] = {
                    c: (
                        r["passed"],
                        100 * config.estimated_cost(model, *(r["result"]["usage"][k] for k in ("input_tokens", "output_tokens"))),
                    )
                    for c, r in rows.items()
                }
            # Solved before not solved, then the cheaper one.
            table["perfect choice, with hindsight"] = {
                c: min((rows[c] for rows in list(table.values())), key=lambda r: (not r[0], r[1])) for c in table[model]
            }
            for name, rows in table.items():
                solved, cents = sum(p for p, _ in rows.values()), sum(c for _, c in rows.values())
                print(f"{exam:7s} {agent:9s} {name:32s} {solved}/{len(rows)}  {cents:.2f}")


if __name__ == "__main__":
    main()
