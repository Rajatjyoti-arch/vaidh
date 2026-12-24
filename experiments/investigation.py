"""Task 3: compare investigation strategies on the shared research questions.

    python experiments/investigation.py run   --profile main --phase final
    python experiments/investigation.py score --profile main --phase final

Each cell (question, strategy, retrieval profile) can be run alone with --case, --approach and --retrieval.
D01 to D03 are practice questions on other legal topics (cases/research_dev.json, written by another AI model): changes
to the research component are tried on them, and R01 and R02 are run afterwards.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from vaidh import config, data, research, retrieval  # noqa: E402
from vaidh.llm import LLM  # noqa: E402
from vaidh.policy import Actor  # noqa: E402
from vaidh.results import OUTAGE, save_run  # noqa: E402
from vaidh.runtime import Session  # noqa: E402
from vaidh.store import Store  # noqa: E402

CASES = ("R01", "R02")
PRACTICE = Path(__file__).with_name("cases") / "research_dev.json"
MODEL_CALLS, TOOL_CALLS = 12, 80
BUDGET = f"{MODEL_CALLS} model calls, {TOOL_CALLS} tool calls"
# All strategies share the plain profile; retrieve_verify is repeated on metadata so only the profile changes.
_NO_VERDICT = re.compile(r"^not (checked|verified)\b|so the passage was not checked$")
MATRIX = [(s, "plain") for s in research.STRATEGIES] + [("retrieve_verify", "metadata")]


def question(question_id: str) -> dict:
    if question_id.startswith("D"):
        return next(q for q in json.loads(PRACTICE.read_text())["questions"] if q["question_id"] == question_id)
    return next(q for q in data.read_jsonl("research/questions.jsonl") if q["question_id"] == question_id)


def make_session(item: dict, llm, scope: str) -> Session:
    """The trusted actor of the question, with only its listed client versions loaded."""
    store = Store(":memory:")
    if "documents" in item:
        for d in item["documents"]:
            store.add_document(d["document_id"], d["text"], version=d["version"], org="P", matter="P", kind=d["kind"])
        return Session(
            store,
            Actor(item["actor_id"], "P", ("P",), ("matter_shared", "team_internal")),
            llm,
            scope=scope,
            max_model_calls=MODEL_CALLS,
            max_tool_calls=TOOL_CALLS,
        )
    supplied = {f"{d['document_id']}:{d['version']}": d for d in data.read_jsonl("story/documents.jsonl")}
    for key in item["context_versions"]:
        d = supplied[key]
        earlier = f"{d['document_id']}:{d['supersedes']}" in item["context_versions"]
        store.add_document(
            d["document_id"],
            d["text"],
            version=d["version"],
            org=d["org"],
            matter=d["matter"],
            visibility=d["visibility"],
            supersedes=d["supersedes"] if earlier else None,
            kind=d.get("kind") or ("transcript" if "meeting" in d["document_id"] else "party_record"),
        )
    person = next(c for c in data.read_json("story/characters.json")["characters"] if c["actor_id"] == item["actor_id"])
    return Session(store, Actor.from_story(person), llm, scope=scope, max_model_calls=MODEL_CALLS, max_tool_calls=TOOL_CALLS)


def operational_metrics(out: dict, session: Session, elapsed: float) -> dict:
    """Counts only. Quality is scored by the separate `score` command."""
    findings = out["findings"]
    accepted = [f for f in findings if f["status"] == "accepted"]
    spans = [e for f in findings for e in f["evidence"]]
    spans += [e for i in out["competing_interpretations"] for e in i["strongest_evidence"]]
    documents = {(d["doc_id"], d["version"]): d["text"] for d in session.store.documents()}
    exact = sum(
        (data.source_text(e["document_id"]) if e["source_version"] == "clean_v1" else documents[(e["document_id"], e["source_version"])])[
            e["start"] : e["end"]
        ]
        == e["text"]
        for e in spans
    )
    modes = {m: out["resources_used"].get(f"retrieval_mode:{m}", 0) for m in ("hybrid", "dense", "lexical")}
    usage = session.usage()
    return {
        "model_calls": usage["model_calls"],
        "input_tokens": usage["input_tokens"],
        "output_tokens": usage["output_tokens"],
        "latency_seconds": round(elapsed, 2),
        "findings_accepted": (len(accepted), len(findings)),
        # Left uncertain only because verification never reached them: not a judgement on the finding.
        "findings_unchecked": sum(f["status"] == "uncertain" and bool(_NO_VERDICT.search(f["reason"])) for f in findings),
        "evidence_items_verified": sum(len(f["evidence"]) for f in accepted),
        "offsets_exact": (exact, len(spans)),
        "citation_links_resolved": (sum(c["resolved"] for c in out["citation_links"]), len(out["citation_links"])),
        "resource_uses": sum(v for k, v in out["resources_used"].items() if not k.startswith("retrieval_mode")),
        "semantic_hits": (modes["hybrid"] + modes["dense"], sum(modes.values())),
    }


def run_cell(question_id: str, strategy: str, profile: str, args, llm) -> Path:
    item = question(question_id)
    session = make_session(item, llm, f"{question_id}-{strategy}-{profile}")
    started = time.time()
    out = research.investigate(
        session,
        item["question"],
        strategy,
        offered_passage=item.get("offered_passage"),
        seed_document_ids=item.get("seed_document_ids") or (),
        profile=profile,
    )
    elapsed = time.time() - started
    metrics = operational_metrics(out, session, elapsed)
    raw = {
        "question_id": question_id,
        "model": llm.model,
        "strategy": strategy,
        "retrieval_profile": profile,
        "actor_id": item["actor_id"],
        "context_versions": item.get("context_versions", []),
        "encoder": retrieval.encoder_status(),
        "investigation": out,
        "usage": session.usage(),
        "trace": session.store.trace(),
    }
    path = save_run(
        "investigation",
        f"{strategy}-{profile}",
        question_id,
        args.trial,
        raw,
        metrics,
        task="task3",
        question=question_id,
        changed_component="strategy" if profile == "plain" else "retrieval_profile",
        phase=args.phase,
        model=llm.model,
        budget=BUDGET,
        usage=session.usage(),
        elapsed_seconds=elapsed,
    )
    print(f"{question_id} {strategy}/{profile}: {json.dumps(metrics)}\n  stop: {out['stop_reason']}\n  saved {path}")
    if metrics["findings_unchecked"]:
        print(f"  WARNING: {metrics['findings_unchecked']} findings got no verdict; they were not rejected")
    if not metrics["semantic_hits"][0]:
        print(f"  WARNING: lexical retrieval only, so profiles cannot differ ({retrieval.encoder_status()['reason']})")
    return path


def score_cell(question_id: str, strategy: str, profile: str, args, llm, scorer) -> None:
    folder = config.RESULTS_DIR / "raw" / "investigation" / f"{strategy}-{profile}"

    def usable(path: Path) -> bool:  # made by this model (runs before the model was recorded used the main one), and no outage
        text = path.read_text()
        return json.loads(text).get("model", config.PROFILES["main"].model) == llm.model and not OUTAGE.search(text)

    runs = sorted(filter(usable, folder.glob(f"{question_id}-t{args.trial}-{args.phase}*.json")), key=lambda p: p.stat().st_mtime)
    if not runs:
        print(f"{question_id} {strategy}/{profile}: no saved run to score")
        return
    out = json.loads(runs[-1].read_text())["investigation"]
    session = make_session(question(question_id), llm, f"claims-{question_id}-{strategy}-{profile}")
    started = time.time()
    verdicts = research.judge_claims(session, scorer.claims_for(question_id), strategy, profile=profile)
    scores = scorer.score_investigation(question_id, out)
    unchecked = sum(v["reason"].startswith("not checked") for v in verdicts)
    if unchecked:  # an outage or exhausted budget says nothing about the strategy's judgement
        claims, metrics = {}, {"run_error": 1, "claims_unchecked": (unchecked, len(verdicts))}
    else:
        claims = scorer.score_claims(question_id, verdicts)
        metrics = {k: v for k, v in {**scores, **claims}.items() if isinstance(v, (tuple, int, float))}
    path = save_run(
        "investigation_quality",
        f"{strategy}-{profile}",
        question_id,
        args.trial,
        {"scored_run": str(runs[-1]), "scores": scores, "claim_scores": claims, "verdicts": verdicts, "trace": session.store.trace()},
        metrics,
        task="task3",
        question=question_id,
        phase=args.phase,
        model=llm.model,
        changed_component="strategy" if profile == "plain" else "retrieval_profile",
        budget=BUDGET,
        usage=session.usage(),
        elapsed_seconds=time.time() - started,
    )
    print(f"{question_id} {strategy}/{profile}: {json.dumps(metrics)}\n  saved {path}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", nargs="?", default="run", choices=("run", "score"))
    parser.add_argument("--profile", default=config.DEFAULT_PROFILE, choices=sorted(config.PROFILES), help="model")
    parser.add_argument("--phase", default="dev", choices=("dev", "final", "post_fix", "round2", "round3"))
    parser.add_argument("--approach", choices=research.STRATEGIES)
    parser.add_argument("--case", nargs="*", help="R01 R02 (default), R03, or the practice questions D01 D02 D03")
    parser.add_argument("--retrieval", choices=("plain", "metadata"))
    parser.add_argument("--trial", type=int, default=1)
    args = parser.parse_args(argv)
    llm = LLM(args.profile, max_tokens=4000, timeout=120)
    if args.approach and args.retrieval:
        pairs = [(args.approach, args.retrieval)]
    else:
        pairs = [(s, p) for s, p in MATRIX if args.approach in (None, s) and args.retrieval in (None, p)] or [
            (s, args.retrieval) for s in research.STRATEGIES if args.approach in (None, s)
        ]
    cells = [(c, s, p) for c in (args.case or CASES) for s, p in pairs]
    if args.command == "score":
        try:
            from vaidh.evaluation import research_score as scorer
        except ImportError as error:
            print(f"Scoring skipped: vaidh.evaluation.research_score is not available ({error}).")
            return
        if any(c[0].startswith("D") for c in cells):
            scorer.use_development_set(json.loads(PRACTICE.read_text()))
        for cell in cells:
            try:
                score_cell(*cell, args, llm, scorer)
            except Exception as error:  # one broken cell must not lose the others; rerun it by name
                print(f"{cell}: NOT SCORED, {type(error).__name__}: {error}")
        return
    for cell in cells:
        run_cell(*cell, args, llm)


if __name__ == "__main__":
    main()
