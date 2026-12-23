"""Run measured cells one at a time and stop cleanly when the daily API quota ends.

    .venv/bin/python scripts/run_measured.py STAGE [--phase final] [--dry-run]

Finished cells are listed in results/progress.jsonl and skipped, so the same command resumes. A cell during which the
provider refused calls for quota is marked "quota": its saved files are outages, not results, and must be rerun.
A cell with an overloaded provider is marked "outage", kept, excluded from averages and tried again, up to three times.
"""
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from vaidh import config, results  # noqa: E402

PY = sys.executable
PROGRESS = config.RESULTS_DIR / "progress.jsonl"
MATRIX = [("retrieve_verify", "plain"), ("iterative", "plain"), ("adversarial", "plain"), ("retrieve_verify", "metadata")]


def cells(stage: str, phase: str) -> list[list[str]]:
    common = ["--profile", "main", "--phase", phase]
    if stage in ("investigate", "score"):
        command = "run" if stage == "investigate" else "score"
        return [[PY, "experiments/investigation.py", command, *common, "--case", q, "--approach", s, "--retrieval", p]
                for q in ("R01", "R02") for s, p in MATRIX]
    if stage == "memory":
        return [[PY, "experiments/memory.py", *common, "--case", c, "--fresh"] for c in ("supplied-a", "quill")]
    if stage == "workflow":
        return [[PY, "experiments/workflow.py", *common, "--case", c, "--approach", a]
                for c in ("story", "invented") for a in ("reactive", "proactive", "adaptive")]
    if stage == "optimise":
        return [[PY, "experiments/prompts.py", "--optimise", "--profile", "main"]]
    if stage == "prompts":
        return [[PY, "experiments/prompts.py", *common, "--approach", a] for a in ("static", "manual", "automatic")]
    if stage == "optimise2":
        return [[PY, "experiments/prompts.py", "--optimise", "--round", "2", "--dev-common", "C11", "--profile", "main"]]
    if stage == "prompts2":
        return [[PY, "experiments/prompts.py", "--round", "2", *common, "--approach", a]
                for a in ("static", "manual", "automatic")]
    if stage == "common":
        return [["scripts/run_common.sh", phase, part, who] for part in ("full", "repeat") for who in ("baseline", "agent")]
    if stage == "orchestration":
        return [[PY, "experiments/orchestration.py", *common, "--approach", a]
                for a in ("single", "sequential", "parallel", "proposed")]
    if stage == "parallelism":
        return [[PY, "experiments/parallelism.py", *common, "--trial", str(t)] for t in (1, 2, 3)]
    if stage == "evaluators":
        return [[PY, "experiments/evaluators.py", "--profile", "judge", "--phase", phase]]
    if stage in ("ablation", "budget"):
        return [[PY, f"experiments/{stage}.py", *common]]
    raise SystemExit(f"unknown stage {stage}")


def quota_errors() -> int:
    log = config.STATE_DIR / "api_usage.jsonl"
    # A per-minute limit clears by itself; only a daily one ends the session.
    return sum("HTTP 429" in line and "PerDay" in line for line in log.open()) if log.exists() else 0


def saved_runs() -> set[Path]:
    return set((config.RESULTS_DIR / "raw").rglob("*.json"))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("stage", nargs="+")
    parser.add_argument("--phase", default="final", choices=["dev", "final", "post_fix"])
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    done = {tuple(r["cell"]) for line in (PROGRESS.open() if PROGRESS.exists() else [])
            if (r := json.loads(line))["status"] == "done"}
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    for stage in args.stage:
        for cell in cells(stage, args.phase):
            name = [str(Path(p).name) if p == PY else p for p in cell]
            if tuple(name) in done:
                continue
            print("==", " ".join(name), flush=True)
            if args.dry_run:
                continue
            for attempt in range(3):
                before, started, known = quota_errors(), time.time(), saved_runs()
                run = subprocess.run(cell, cwd=ROOT, env={**os.environ, "PYTHONPATH": "src", "VAIDH_PROFILE": "main"})
                refused = quota_errors() - before
                outages = results.mark_outages(sorted(saved_runs() - known))
                status = "quota" if refused else "outage" if outages else "done" if run.returncode == 0 else "failed"
                if status != "outage":
                    break
                print(f"-- outage in {[p.name for p in outages]}", flush=True)
                time.sleep(60)
            PROGRESS.parent.mkdir(exist_ok=True)
            with PROGRESS.open("a") as handle:
                handle.write(json.dumps({"cell": name, "status": status, "exit": run.returncode, "commit": commit,
                                         "seconds": round(time.time() - started), "quota_errors": refused}) + "\n")
            print(f"-- {status} in {time.time() - started:.0f}s", flush=True)
            if refused:
                raise SystemExit("Quota reached. Rerun the same command after the daily reset.")


if __name__ == "__main__":
    main()
