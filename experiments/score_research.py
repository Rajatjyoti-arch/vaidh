"""Task 3 scoring: saved investigations, and each strategy's verification of unlabelled claims.

python experiments/score_research.py --score [--investigations results/raw]     # no model calls
python experiments/score_research.py --profile main --phase final [--approach iterative] [--case R01]
--judge scores wording with the judge profile instead of keywords and is labelled as such.
"""
import argparse
import json
import time
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from vaidh import config, data
from vaidh.evaluation.research_score import claims_for, score_claims, score_investigation
from vaidh.evaluation.runs import digest, find_raw
from vaidh.llm import LLM
from vaidh.policy import Actor
from vaidh.results import save_run
from vaidh.runtime import Session
from vaidh.store import Store

STRATEGIES = ("retrieve_verify", "iterative", "adversarial")
KINDS = {"matters": "party_record", "meetings": "transcript", "messages": "client_message"}


def questions() -> dict:
    return {q["question_id"]: q for q in data.read_jsonl("research/questions.jsonl")}


def session_for(question: dict, llm) -> Session:
    """A fresh workspace holding only the listed client source versions."""
    scope = f"claims-{question['question_id']}-{time.time_ns()}"
    store = Store(config.STATE_DIR / "research_claims" / f"{scope}.db")
    person = next(c for c in _characters() if c["actor_id"] == question["actor_id"])
    wanted = set(question["context_versions"])
    for doc in data.read_jsonl("story/documents.jsonl"):
        if f"{doc['document_id']}:{doc['version']}" in wanted:
            store.add_document(doc["document_id"], doc["text"], version=doc["version"], org=doc["org"],
                               matter=doc["matter"], visibility=doc.get("visibility", "matter_shared"),
                               kind=KINDS.get(doc["path"].split("/")[1], "document"), supersedes=doc.get("supersedes"))
    return Session(store, Actor.from_story(person), llm, scope=scope, max_model_calls=20)


def _characters() -> list[dict]:
    rows = data.read_json("story/characters.json")
    return rows if isinstance(rows, list) else rows["characters"]


def judge(strategies, question_ids, profile, phase, trial=1, llm=None) -> None:
    from vaidh.research import judge_claims

    for strategy in strategies:
        for qid in question_ids:
            question, claims = questions()[qid], claims_for(qid, trial)
            fingerprint = digest([strategy, qid, claims, profile, phase, trial])
            if find_raw(fingerprint):
                continue
            session = session_for(question, llm or LLM(profile))
            started, error = time.time(), None
            try:
                verdicts = judge_claims(session, claims, strategy)
            except Exception as problem:  # a crashed trial is recorded, then retried on the next run
                verdicts, error = [], f"{type(problem).__name__}: {problem}"
            score, usage = score_claims(qid, verdicts), session.usage()
            raw = {"fingerprint": None if error else fingerprint, "question_id": qid, "verdicts": verdicts,
                   "score": score, "error": error, "trace": session.store.trace()}
            save_run("research_claims", strategy, qid, trial, raw,
                     {k: v for k, v in score.items() if k != "question_id"}, task="task3-verification",
                     question=qid, phase=phase, model=session.llm.model, usage=usage,
                     elapsed_seconds=round(time.time() - started, 3))
            print(strategy, qid, error or score)
            session.store.close()


def score_saved(folder: Path, phase: str, llm=None) -> None:
    by_text = {q["question"]: qid for qid, q in questions().items()}
    for path in sorted(folder.rglob("*.json")):
        if "research_scores" in path.parts:
            continue
        try:
            raw = json.loads(path.read_text())
            found = next(c for c in (raw, raw.get("investigation"), raw.get("result"))
                         if isinstance(c, dict) and "findings" in c and "strategy" in c)
        except (ValueError, AttributeError, StopIteration):
            continue
        qid = raw.get("question_id") or by_text.get(found.get("question"))
        if qid not in by_text.values():
            continue
        fingerprint = digest([found, qid, bool(llm)])
        if find_raw(fingerprint):
            continue
        score = score_investigation(qid, found, llm=llm)
        metrics = {k: v for k, v in score.items() if isinstance(v, (tuple, int))}
        run_phase = path.stem.split("-run")[0].rsplit("-", 1)[-1]
        label = "-".join(filter(None, [found["strategy"], found.get("profile")]))
        save_run("research_scores", label, qid, 1,
                 {"fingerprint": fingerprint, "score": score, "investigation_file": str(path)}, metrics,
                 task="task3-investigation", question=qid, changed_component=found.get("profile", ""),
                 phase=run_phase if run_phase in ("dev", "final", "post_fix") else phase,
                 model=f"matcher:{score['matcher']}")
        print(path.name, score["required_findings"], score["evidence_coverage"])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--profile", default=config.DEFAULT_PROFILE)
    parser.add_argument("--phase", default="dev", choices=["dev", "final", "post_fix"])
    parser.add_argument("--approach", nargs="*", default=list(STRATEGIES), choices=STRATEGIES)
    parser.add_argument("--case", nargs="*", default=["R01", "R02"], help="question ids")
    parser.add_argument("--trial", type=int, default=1)
    parser.add_argument("--score", action="store_true", help="score saved investigations instead")
    parser.add_argument("--investigations", type=Path)
    parser.add_argument("--judge", action="store_true")
    args = parser.parse_args(argv)
    if args.score:
        score_saved(args.investigations or config.RESULTS_DIR / "raw", args.phase,
                    LLM("judge") if args.judge else None)
    else:
        judge(args.approach, args.case, args.profile, args.phase, args.trial)


if __name__ == "__main__":
    main()
