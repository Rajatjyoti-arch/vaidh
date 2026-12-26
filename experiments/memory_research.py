"""Task 2 on the shared research questions: what of R01 and R02 survives in each of the four memory strategies?

    python experiments/memory_research.py --profile judge --phase post_fix
    python experiments/memory_research.py --practice --profile judge      the practice questions D01 to D03
    python experiments/memory_research.py --dry                           sizes only, no model

The client papers of a question arrive first, then the court passages that the research component reads in its first
round, one judgment after the other (chosen by the search, never by the reference). Every strategy then gets the same
1,200 tokens and one call: answer the question and judge the checked claims, from that context only.
The store is closed and opened again between saving and answering. The reference is read here, in evaluation, only.

Matching, fixed before the first run:
- claims: the model writes SUPPORTED, NOT SUPPORTED or UNKNOWN. Unknown counts as not accepted.
- finding kept: some WINDOW characters of the context hold research_score.MIN_KEYWORDS of the finding's content words.
- chance: the same test with the findings of the other questions, which have no business in this context.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from investigation import CASES, PRACTICE, make_session, question  # noqa: E402
from retrieval_check import passages, shown  # noqa: E402

from vaidh import config, data, memory, research  # noqa: E402
from vaidh.evaluation import research_score as scorer  # noqa: E402
from vaidh.llm import LLM, Reply  # noqa: E402
from vaidh.results import provider_down, save_run, spoiled  # noqa: E402
from vaidh.runtime import Session  # noqa: E402
from vaidh.store import Store  # noqa: E402

BUDGET, WINDOW = 1200, 600
VERDICT = {"SUPPORTED": "accepted", "NOT SUPPORTED": "rejected", "UNKNOWN": "uncertain"}


class FittedLLM(LLM):
    """Asks for no longer reply than the limit per minute leaves room for: that limit counts the longest possible reply as well."""

    def complete(self, messages: list[dict], *, max_tokens: int | None = None, **rest) -> Reply:
        wanted = max_tokens or self.max_tokens
        if self.profile.tpm:
            wanted = min(wanted, max(1500, self.profile.tpm - 400 - sum(len(m["content"]) for m in messages) * 2 // 7))
        return super().complete(messages, max_tokens=wanted, **rest)


def court_papers(item: dict) -> list[tuple[str, str]]:
    """The first round of reading, as one paper per judgment."""
    ranges, _ = shown(passages(item, "read_on_roles", "plain"), research.PROMPT_PASSAGES)
    papers = []
    for document_id, wanted in ranges.items():
        sentences, text, last = research._court_sentences()[document_id], "", None
        for i in sorted(wanted):
            text += ("" if last is None else " " if i == last + 1 else "\n[...]\n") + sentences[i]["text"].strip()
            last = i
        papers.append((document_id, f"{data.judgments()[document_id]['title']}\n{text}"))
    return papers


def ask_for(item: dict, claims: list[str]) -> str:
    listed = "\n".join(f"[C{n}] {claim}" for n, claim in enumerate(claims, 1))
    return (
        f"[Q1] {item['question']}\n\nThen judge each statement below. After its tag write exactly one of SUPPORTED, NOT SUPPORTED or "
        f"UNKNOWN: does the context bear the statement out? Use UNKNOWN when the context does not tell.\n{listed}"
    )


def verdicts(answer: str, claims: list[str]) -> list[dict]:
    pieces = re.split(r"\[C(\d+)\]", answer)
    said = {int(n): re.search(r"NOT SUPPORTED|SUPPORTED|UNKNOWN", body) for n, body in zip(pieces[1::2], pieces[2::2])}
    return [{"claim": c, "verdict": VERDICT[said[n].group()] if said.get(n) else None} for n, c in enumerate(claims, 1)]


def kept(finding: str, text: str) -> bool:
    starts = range(0, max(1, len(text) - WINDOW + 100), 100)
    return any(scorer._share(finding, text[s : s + WINDOW]) >= scorer.MIN_KEYWORDS for s in starts)


def findings(question_id: str) -> list[dict]:
    return scorer._question(question_id)["required_findings"]


def errors(store: Store, scope: str) -> list[str]:
    return spoiled([{"type": e["type"], **e["data"]} for e in store.trace() if e["data"].get("scope") == scope])


def prepare(item: dict, llm: LLM | None, db: Path) -> None:
    """Every paper is remembered and summarised when it arrives, as in the everyday program."""
    base = make_session(item, llm, "prep")
    store, matter = Store(db), base.actor.matters[0]
    papers = [(d["doc_id"], d["text"], d["version"], d["kind"], d["visibility"], d["supersedes"]) for d in base.store.documents()]
    papers += [(d, text, "clean_v1", "legal_source", "team_internal", None) for d, text in court_papers(item)]
    facts, summary = (Session(store, base.actor, llm, scope=f"prep-{s}", max_model_calls=60) for s in ("structured", "summary"))
    for doc_id, text, version, kind, visibility, supersedes in papers:
        if f"{doc_id}:{version}" in (store.kv("arrived") or []):  # the provider had stopped answering: go on from there
            continue
        store.add_document(
            doc_id, text, version=version, org=base.actor.org, matter=matter, visibility=visibility, kind=kind, supersedes=supersedes
        )
        if llm:
            memory.remember(facts, [f"{doc_id}:{version}"])
            memory.build_context(summary, "summary", "summary", BUDGET)
            if lost := errors(store, facts.scope) + errors(store, summary.scope):
                provider_down(lost[0])
            store.set_kv("arrived", [*(store.kv("arrived") or []), f"{doc_id}:{version}"])
    store.set_kv("prepared", True)
    store.close()


def cell(question_id: str, others: list[str], strategy: str, args: argparse.Namespace, llm: LLM, db: Path) -> None:
    item, store, started = question(question_id), Store(db), time.time()
    run = Session(store, make_session(item, llm, "actor").actor, llm, scope=f"{strategy}-{int(started)}")
    claims = scorer.claims_for(question_id)
    out = memory.answer(run, ask_for(item, claims), strategy, BUDGET, use_lessons=False)
    if lost := errors(store, run.scope):
        provider_down(lost[0])
    context, judged = out.facts.get("context", ""), verdicts(out.answer, claims)
    own, foreign = findings(question_id), [f for q in others for f in findings(q)]
    score = scorer.score_claims(question_id, judged)
    original = sum(memory.estimate_tokens(d["text"]) for d in store.documents())
    metrics = {
        **{k: score[k] for k in ("false_acceptance", "false_rejection", "uncertain", "unjudged")},
        "findings_in_context": (sum(kept(f["finding"], context) for f in own), len(own)),
        "findings_in_answer": (sum(kept(f["finding"], out.answer.split("[C1]")[0]) for f in own), len(own)),
        "findings_by_chance": (sum(kept(f["finding"], context) for f in foreign), len(foreign)),
        "context_tokens": out.facts.get("context_tokens", 0),
        "compression_ratio": (out.facts.get("context_tokens", 0), original),
        "sources_valid": (len(out.evidence_ids), len(out.evidence_ids) + len(out.rejected_evidence_ids)),
    }
    lost_steps = [e["type"] for e in store.trace() if e["type"] in ("memory_extraction_failed", "summary_failed")]  # unusable replies
    prep, usage = store.usage(f"prep-{strategy}"), run.usage()
    save_run(
        "memory_research",
        strategy,
        question_id,
        args.trial,
        {
            "question": question_id,
            "outcome": out.__dict__,
            "verdicts": judged,
            "answer_usage": usage,
            "preparation_usage": prep,
            "not_saved": lost_steps,
        },
        metrics,
        task="2",
        question=question_id,
        phase=args.phase,
        model=llm.model,
        changed_component="context_strategy",
        budget=f"context_tokens={BUDGET}",
        usage={k: usage[k] + (prep.get(k) or 0) for k in usage},
        elapsed_seconds=round(time.time() - started, 2),
    )
    store.set_kv("measured", [*(store.kv("measured") or []), strategy])
    store.close()
    print(question_id, strategy, json.dumps(metrics), f"calls={usage['model_calls']}", flush=True)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--profile", default=config.DEFAULT_PROFILE, choices=sorted(config.PROFILES))
    parser.add_argument("--phase", default="dev", choices=("dev", "post_fix"))
    parser.add_argument("--trial", type=int, default=1)
    parser.add_argument("--case", nargs="*", help="only these questions")
    parser.add_argument("--practice", action="store_true", help="D01 to D03 instead of R01 and R02")
    parser.add_argument("--dry", action="store_true", help="print the sizes, call no model")
    args = parser.parse_args(argv)
    if args.practice:
        scorer.use_development_set(json.loads(PRACTICE.read_text()))
    ids = ("D01", "D02", "D03") if args.practice else CASES
    llm = None if args.dry else FittedLLM(args.profile, max_tokens=3000, timeout=180)
    for question_id in args.case or ids:
        if args.dry:
            print(question_id, [(d, memory.estimate_tokens(t)) for d, t in court_papers(question(question_id))])
            continue
        db = config.STATE_DIR / "memory_research" / f"{args.profile}-{args.phase}-{question_id}-t{args.trial}.db"
        store = Store(db)
        ready, done = store.kv("prepared"), store.kv("measured") or []
        store.close()
        if not ready:
            prepare(question(question_id), llm, db)
        for strategy in memory.STRATEGIES:
            if strategy not in done:
                cell(question_id, [q for q in ids if q != question_id], strategy, args, llm, db)


if __name__ == "__main__":
    main()
