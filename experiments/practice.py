"""Try the present code on open cases with a real model. For building only: nothing is written to results/.

python experiments/practice.py blind --profile main                 the first blind exam, open since 24 December
python experiments/practice.py orch --only orch-unfamiliar --approach single
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "experiments")]

from vaidh.common_adapter import run_case  # noqa: E402
from vaidh.evaluation.scoring import check_result  # noqa: E402


def cases(name: str) -> list[dict]:
    if name == "orch":
        import orchestration

        return list(orchestration.load_cases().values())
    if name.startswith("blind"):
        folder = ROOT / "experiments" / name
        labels = json.loads((folder / "expected.json").read_text())
        return [{**c, "checks": labels[c["id"]]} for c in json.loads((folder / "cases.json").read_text())]
    if name == "common":
        from vaidh import data

        return data.read_json("common/cases.json")  # their labels are read by the scorer only
    return json.loads((ROOT / f"experiments/cases/{name}.json").read_text())


def verdict(case: dict, result: dict) -> list[str]:
    if "labels" in case:
        import orchestration

        return [k for k, ok in orchestration.checks(result, case["labels"]).items() if not ok]
    # Names of failed checks only for the common cases: their expected values stay unseen.
    return [k.rsplit(" ", 1)[0] if "checks" not in case else k for k, ok in check_result(case, result)["checks"].items() if not ok]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("name")
    parser.add_argument("--profile", default="flash31")
    parser.add_argument("--approach", default="proposed")
    parser.add_argument("--only", nargs="*")
    parser.add_argument("--workers", type=int, default=3)
    args = parser.parse_args()
    chosen = [c for c in cases(args.name) if not args.only or c["id"] in args.only]
    folder = ROOT / "state" / "practice" / f"{time.strftime('%d-%H%M%S')}-{args.name}-{args.profile}-{args.approach}"
    folder.mkdir(parents=True)

    def one(case: dict) -> tuple[bool, int, int]:
        result = run_case({k: v for k, v in case.items() if k not in ("checks", "labels", "about")}, args.approach, args.profile)
        missed, usage = verdict(case, result), result["usage"]
        (folder / f"{case['id']}.json").write_text(
            json.dumps({"case": case, "result": result, "missed": missed}, indent=1, ensure_ascii=False, default=str)
        )
        repairs = [e["problems"] for e in result["trace"] if e["type"] == "verification" and e.get("problems")]
        print(
            f"{'ok  ' if not missed else 'MISS'} {case['id']:16s} {result['outcome']:14s} calls {usage['model_calls']} tokens {usage['input_tokens'] + usage['output_tokens']}"
            f" {missed or ''}{' | sent back: ' + ' / '.join(p[:150] for p in repairs[0]) if repairs else ''}\n       {result['answer'][:260]!r}",
            flush=True,
        )
        return not missed, usage["model_calls"], usage["input_tokens"] + usage["output_tokens"]

    with ThreadPoolExecutor(args.workers) as pool:
        done = list(pool.map(one, chosen))
    print(
        f"== {args.name} {args.profile} {args.approach}: {sum(d[0] for d in done)} of {len(done)}, {sum(d[1] for d in done)} calls, {sum(d[2] for d in done)} tokens -> {folder}"
    )


if __name__ == "__main__":
    main()
