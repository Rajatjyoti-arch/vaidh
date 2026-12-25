"""Run measured cells one at a time and stop cleanly when the daily API quota ends.

    .venv/bin/python scripts/run_measured.py STAGE... [--phase final] [--profile main] [--trials 1 2 3] [--dry-run]

Finished cells are listed in results/progress.jsonl and skipped, so the same command resumes. A cell that the provider spoiled is
marked "quota" if the day's allowance ended, which also ends the command, or "outage", which is tried again up to three times. Its saved
runs are kept, out of every average.
The same holds for an exam (common, blind, sealed), for both systems: if one of its cases was spoiled by the provider, the whole file is
put aside in the folder "interrupted" and the exam is sat again. "Spoiled" is defined once, in vaidh.results.spoiled.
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


def cells(stage: str, phase: str, profile: str = "main", trials: tuple | list = (1,)) -> list[list[str]]:
    """The commands of one stage. Trials are the outer loop, so that an interrupted stage has compared every approach equally often."""
    if len(trials) > 1 and stage not in ("common", "blind", "sealed", "parallelism", "optimise3", "evaluators", "optimise", "optimise2"):
        return [cell for t in trials for cell in cells(stage, phase, profile, (t,))]
    common = ["--profile", profile, "--phase", phase, *(["--trial", str(trials[0])] if tuple(trials) != (1,) else [])]
    if stage in ("investigate", "score"):
        command = "run" if stage == "investigate" else "score"
        return [
            [PY, "experiments/investigation.py", command, *common, "--case", q, "--approach", s, "--retrieval", p]
            for q in ("R01", "R02")
            for s, p in MATRIX
        ]
    if stage in ("memory", "memory_long"):
        return [
            [PY, "experiments/memory.py", *common, "--case", c, "--fresh"]
            for c in (("long",) if stage == "memory_long" else ("supplied-a", "quill"))
        ]
    if stage in ("workflow", "workflow_sealed"):
        return [
            [PY, "experiments/workflow.py", *common, "--case", c, "--approach", a]
            for c in (("sealed",) if stage == "workflow_sealed" else ("story", "invented"))
            for a in ("reactive", "proactive", "adaptive")
        ]
    if stage == "optimise":
        return [[PY, "experiments/prompts.py", "--optimise", "--profile", profile]]
    if stage == "prompts":
        return [[PY, "experiments/prompts.py", *common, "--approach", a] for a in ("static", "manual", "automatic")]
    if stage == "optimise2":
        return [[PY, "experiments/prompts.py", "--optimise", "--round", "2", "--dev-size", "6", "--profile", profile]]
    if stage == "prompts2":
        return [[PY, "experiments/prompts.py", "--round", "2", *common, "--approach", a] for a in ("static", "manual", "automatic")]
    if stage == "optimise3":  # the agent is the plain one, the editor a stronger model
        return [
            [
                PY,
                "experiments/prompts.py",
                "--optimise",
                "--round",
                "3",
                "--rounds",
                "2",
                "--dev-size",
                "8",
                "--profile",
                profile,
                "--editor",
                "judge",
            ]
        ]
    if stage == "prompts3":
        return [[PY, "experiments/prompts.py", "--round", "3", *common, "--approach", a] for a in ("static", "manual", "automatic")]
    if stage == "evolving":  # R03: what changed for the investigation after the corrected reply and the meeting
        return [[PY, "experiments/investigation.py", "run", *common, "--case", "R03", "--approach", "iterative", "--retrieval", "plain"]]
    if stage == "sealed" and config.PROFILES[profile].tpm:
        # The free quota of a day may end within an exam here, so it is sat in two halves, and each agent goes first once.
        order = ("sealed-1", "baseline"), ("sealed-1", "agent"), ("sealed-2", "agent"), ("sealed-2", "baseline")
        return [["scripts/run_common.sh", phase, part, who] for part, who in order]
    if stage == "sealed":
        return [["scripts/run_common.sh", phase, "sealed", who] for who in ("baseline", "agent")]
    if stage == "common":
        return [["scripts/run_common.sh", phase, part, who] for part in ("full", "repeat") for who in ("baseline", "agent")]
    if stage == "blind":
        return [["scripts/run_common.sh", phase, "blind", who] for who in ("baseline", "agent")]
    if stage == "orchestration":
        return [
            [PY, "experiments/orchestration.py", *common, "--case", c, "--approach", a]
            for c in ("orch-simple", "orch-brief", "orch-independent", "orch-matter", "orch-unfamiliar")
            for a in ("single", "sequential", "parallel", "proposed")
        ]
    if stage == "learn":
        return [[PY, "experiments/experience.py", "learn", "--profile", profile, "--mentor", "alt"]]
    if stage == "experience":
        return [[PY, "experiments/experience.py", "test", *common, "--case", c] for c in ("EXP-1", "EXP-2", "EXP-3", "EXP-4")]
    if stage == "retrieval":
        return [[PY, "experiments/retrieval_check.py", "--phase", phase], [PY, "experiments/retrieval_check.py", "--practice"]]
    if stage == "memory_model":  # the same memory strategy on another model
        return [[PY, "experiments/memory.py", *common, "--case", c, "--approach", "structured", "--fresh"] for c in ("supplied-a", "quill")]
    if stage == "parallelism":
        return [[PY, "experiments/parallelism.py", "--profile", profile, "--phase", phase, "--trial", str(t)] for t in (1, 2, 3)]
    if stage == "evaluators":
        return [[PY, "experiments/evaluators.py", "--profile", "judge", "--phase", phase]]
    if stage in ("ablation", "budget"):
        return [[PY, f"experiments/{stage}.py", *common]]
    raise SystemExit(f"unknown stage {stage}")


def quota_errors(*profiles: str) -> int:
    log = config.STATE_DIR / "api_usage.jsonl"
    # A per-minute limit clears by itself; only a daily one ends the session.
    return (
        sum(
            any(f'"profile": "{p}"' in line for p in profiles) and "HTTP 429" in line and ("PerDay" in line or "per day" in line)
            for line in log.open()
        )
        if log.exists()
        else 0
    )


def profiles(cell: list[str], profile: str) -> set[str]:
    """Every model that this cell asks: the agent's, and an editor or mentor of its own."""
    return {profile, *(value for name, value in zip(cell, cell[1:]) if name in ("--editor", "--mentor"))}


def saved_runs(cell: list[str]) -> set[Path]:
    """Raw files of this cell's experiment only: another runner may be saving at the same time."""
    own = Path(cell[1]).stem.rstrip("s") if cell[0] == PY else "none"  # "prompts" also saves under prompt_optimisation
    return {p for folder in (config.RESULTS_DIR / "raw").glob(f"{own}*") for p in folder.rglob("*.json")}


def patience(profile: str) -> dict:
    """More time per exam case where the token limit of a free tier makes each call wait. The checker takes it as its own option."""
    return {"VAIDH_CHECK_SECONDS": "900", "VAIDH_TIME_LIMIT": "880"} if config.PROFILES[profile].tpm else {}


def exam_file(cell: list[str], profile: str) -> Path | None:
    """Where scripts/run_common.sh writes the result of this cell; None for every other cell."""
    if cell[0] == PY:
        return None
    _, phase, part, who = cell
    return (
        config.RESULTS_DIR
        / "common"
        / (phase if profile == "main" else f"{phase}-{profile}")
        / f"{who}{'' if part == 'full' else f'-{part}'}.json"
    )


def interrupted(path: Path) -> list[str]:
    """The cases of an exam that the provider spoiled. That says nothing about the agent."""
    return [r["case_id"] for r in json.loads(path.read_text()) if results.spoiled((r.get("result") or {}).get("trace") or [])]


def put_aside(path: Path) -> Path:
    """Keep an interrupted exam, but out of every table and out of the way of the next sitting."""
    folder = path.parent / "interrupted"
    folder.mkdir(exist_ok=True)
    target = folder / f"{path.stem}-{len(list(folder.glob(f'{path.stem}-*.json'))) + 1}.json"
    return path.rename(target)


def join_halves(path: Path) -> None:
    """Two finished halves become one exam, where everything that shows results looks for it."""
    whole = path.stem.rpartition("-")[0]
    halves = [path.with_name(f"{whole}-{n}.json") for n in (1, 2)]
    if path in halves and all(half.exists() for half in halves):
        rows = [row for half in halves for row in json.loads(half.read_text())]
        path.with_name(f"{whole}.json").write_text(json.dumps(rows, indent=2, ensure_ascii=False))
        (path.parent / "halves").mkdir(exist_ok=True)
        for half in halves:
            half.rename(path.parent / "halves" / half.name)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("stage", nargs="+")
    parser.add_argument("--phase", default="final", choices=["dev", "final", "post_fix", "round2", "round3"])
    parser.add_argument("--profile", default="main", choices=list(config.PROFILES))
    parser.add_argument("--trials", type=int, nargs="*", default=[1])
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    done = {tuple(r["cell"]) for line in (PROGRESS.open() if PROGRESS.exists() else []) if (r := json.loads(line))["status"] == "done"}
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    for stage in args.stage:
        for cell in cells(stage, args.phase, args.profile, args.trials):
            name = [str(Path(p).name) if p == PY else p for p in cell]
            if cell[0] != PY and args.profile != "main":
                name.append(args.profile)  # these scripts take the model from the environment
            if tuple(name) in done:
                continue
            print("==", " ".join(name), flush=True)
            if args.dry_run:
                continue
            for attempt in range(3):
                asked = profiles(cell, args.profile)
                before, started, known = quota_errors(*asked), time.time(), saved_runs(cell)
                exam = exam_file(cell, args.profile)
                run = subprocess.run(
                    cell, cwd=ROOT, env={**os.environ, "PYTHONPATH": "src", "VAIDH_PROFILE": args.profile, **patience(args.profile)}
                )
                refused = quota_errors(*asked) - before
                outages = results.mark_outages(sorted(saved_runs(cell) - known))
                if exam and exam.exists() and interrupted(exam):
                    outages = [put_aside(exam)]
                if run.returncode == 0 and not outages:  # a refusal that a later attempt healed spoils nothing
                    status = "done"
                    if exam:
                        join_halves(exam)
                else:
                    status = "quota" if refused else "outage" if outages or run.returncode == results.TRY_LATER else "failed"
                if status != "outage":
                    break
                print(f"-- outage in {[p.name for p in outages]}", flush=True)
                time.sleep(60)
            PROGRESS.parent.mkdir(exist_ok=True)
            with PROGRESS.open("a") as handle:
                handle.write(
                    json.dumps(
                        {
                            "cell": name,
                            "status": status,
                            "exit": run.returncode,
                            "commit": commit,
                            "seconds": round(time.time() - started),
                            "quota_errors": refused,
                        }
                    )
                    + "\n"
                )
            print(f"-- {status} in {time.time() - started:.0f}s", flush=True)
            if status == "quota":
                raise SystemExit("Quota reached. Rerun the same command after the daily reset.")


if __name__ == "__main__":
    main()
