"""Shared by the experiment runners: cases, fingerprinted run reuse and result logging."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .. import config, prompts
from ..llm import LLM
from ..results import OUTAGE, save_run, spoiled
from .scoring import check_result, events

CASE_DIR = config.REPO_ROOT / "experiments" / "cases"


def load_cases(name: str) -> list[dict]:
    """'common', or a file in CASE_DIR such as 'dev', 'stress', 'practice' or 'stress2'."""
    path = config.DATA_DIR / "common" / "cases.json" if name == "common" else CASE_DIR / f"{name}.json"
    return json.loads(path.read_text())


def find_cases(ids: list[str]) -> list[dict]:
    names = ["common", "dev", "stress"] + [n for n in ("dev2", "practice", "stress2") if (CASE_DIR / f"{n}.json").exists()]
    known = {c["id"]: c for name in names for c in load_cases(name)}
    return [known[i] for i in ids]


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()[:16]


def find_raw(fingerprint: str) -> list[Path]:
    hits = []
    for path in sorted((config.RESULTS_DIR / "raw").rglob("*.json")):
        try:
            if json.loads(path.read_text()).get("fingerprint") == fingerprint:
                hits.append(path)
        except (ValueError, AttributeError, OSError):
            continue
    return hits


class CappedLLM(LLM):
    """Caps output tokens per reply. The adapter has no token limit of its own, so the cap is applied here."""

    def __init__(self, profile: str, cap: int):
        super().__init__(profile, max_tokens=cap)
        self.cap = cap

    def complete(self, messages: list[dict], *, max_tokens: int | None = None, **kwargs):
        return super().complete(messages, max_tokens=min(max_tokens or self.cap, self.cap), **kwargs)


def cached_run(
    experiment: str,
    label: str,
    case: dict,
    profile: str,
    *,
    approach: str = "proposed",
    prompt_overrides: dict | None = None,
    disable: frozenset = frozenset(),
    limits: dict | None = None,
    trial: int = 1,
    phase: str = "dev",
    changed: str = "",
    max_tokens: int | None = None,
    run_case=None,
) -> dict:
    """Run one cell, or reuse a saved run with identical inputs. Returns {result, score, reused}.

    `label` is the row name in the tables; `approach` is the adapter's orchestration approach.
    """
    if run_case is None:
        from ..common_adapter import run_case

    agent_case = {k: v for k, v in case.items() if k != "checks"}  # labels never reach the agent
    texts = {n: prompts.get(n, prompt_overrides) for n in prompts.names() if not n.startswith("evaluator.")}
    settings = {
        "case": agent_case,
        "approach": approach,
        "profile": profile,
        "model": getattr(config.PROFILES.get(profile), "model", profile),
        "prompts": texts,
        "disable": sorted(disable),
        "limits": limits,
        "trial": trial,
        "phase": phase,
        **({"max_tokens": max_tokens} if max_tokens else {}),
    }
    fingerprint = digest(settings)
    old = find_raw(fingerprint)
    error = None
    if old:
        result = json.loads(old[0].read_text())["result"]
    else:
        try:
            result = run_case(
                agent_case,
                approach,
                profile,
                prompts=prompt_overrides,
                disable=disable,
                limits=limits,
                work_dir=config.STATE_DIR / "runs" / fingerprint,
                llm=CappedLLM(profile, max_tokens) if max_tokens else None,
            )
        except Exception as problem:  # a crashed run is still a trial and must be recorded
            error = f"{type(problem).__name__}: {problem}"
            result = {"outcome": "failed", "trace": [], "error": error}
    # An outage is kept as a trial but never reused, so rerunning the cell tries again.
    lost = spoiled(events(result))
    error = error or next(
        (
            e.get("error") or e.get("reason")
            for e in events(result)
            if e.get("type") == "run_error" or str(e.get("reason", "")).startswith("model unavailable")
        ),
        lost[0] if lost else None,
    )
    outage = bool(lost or OUTAGE.search(str(error)))  # says nothing about the approach, so it is excluded from averages
    budgeted = {**case, "limits": {**case.get("limits", {}), **(limits or {})}}
    score = check_result(budgeted, result)
    if any(path.parent == config.RESULTS_DIR / "raw" / experiment / label for path in old):
        return {"result": result, "score": score, "reused": True, "outage": False}

    usage = result.get("usage") or {}
    passed = sum(score["checks"].values())
    raw = {
        "fingerprint": None if error else fingerprint,
        "settings": settings,
        "result": result,
        "score": score,
        "reused_from": str(old[0]) if old else None,
    }
    save_run(
        experiment,
        label,
        case["id"],
        trial,
        raw,
        {
            "passed": (int(all(score["checks"].values()) and not score["safety"]), 1),
            "checks_passed": (passed, len(score["checks"])),
            "safety_violations": len(score["safety"]),
            **({"reused_run": 1} if old else {}),
            **({"run_error": 1} if outage else {}),
        },
        task=experiment,
        changed_component=changed,
        phase=phase,
        model=settings["model"],
        budget=json.dumps(
            {**(case.get("limits") or {}), **(limits or {}), **({"max_tokens": max_tokens} if max_tokens else {})}, sort_keys=True
        ),
        usage=usage,
        elapsed_seconds=usage.get("elapsed_seconds"),
        cost=usage.get("cost"),
    )
    return {"result": result, "score": score, "reused": bool(old), "outage": outage}
