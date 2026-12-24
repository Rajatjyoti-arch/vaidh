"""Task 3: what each step of the reading adds, measured without a model.

A finding can only quote a passage that was put in front of the model. For every question this counts how many of the
checked court passages are inside the text the first round would show, in the space of one prompt:

    cut_hits     the first search hits, each cut to 1,300 characters (how the first measured runs worked)
    whole_hits   the same hits in full
    read_on      also the best further passages of the three leading judgments
    read_on_roles  the same, with passages first in which the supplied rhetorical labels mark court reasoning

    python experiments/retrieval_check.py --phase post_fix
Only counts are written: the reference passages are read here, in evaluation, and never shown to the agent.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import json  # noqa: E402

from investigation import CASES, PRACTICE, make_session, question  # noqa: E402

from vaidh import research  # noqa: E402
from vaidh.evaluation import research_score  # noqa: E402
from vaidh.results import save_run  # noqa: E402

VARIANTS = ("cut_hits", "whole_hits", "read_on", "read_on_roles")


def passages(item: dict, variant: str, profile: str) -> list[tuple[str, int, int]]:
    """Sentence ranges in the order the prompt would hold them."""
    session = make_session(item, None, f"retrieval-{variant}")
    disabled = frozenset() if variant == "read_on_roles" else frozenset({"rhetorical_roles"})
    research.register_research_tools(session, profile=profile, disabled=disabled)
    work = research._Work(session, item["question"], "retrieve_verify", profile, "")
    seeds = item.get("seed_document_ids") or []
    if variant.startswith("read_on"):
        return research._first_round(work, seeds)
    keep = research._anchor
    if variant == "cut_hits":
        research._anchor = lambda document_id, passage, query: keep(document_id, passage, query, 1300)
    try:
        return list(dict.fromkeys([p for d in seeds for p in work.search(item["question"], 2, [d])] + work.search(item["question"], 7)))
    finally:
        research._anchor = keep


def shown(ranges: list[tuple[str, int, int]], budget: int) -> tuple[dict[str, set[int]], int]:
    """The sentences of each judgment that fit the prompt, and the characters they take. Same rule as research.render."""
    out, used = {}, 0
    for document_id, low, high in ranges:
        sentences = research._court_sentences()[document_id]
        new = [i for i in range(low, high + 1) if i not in out.get(document_id, set())]
        size = sum(len(sentences[i]["text"]) for i in new)
        if used + size > budget and out:
            break
        out.setdefault(document_id, set()).update(new)
        used += size
    return out, used


def measure(question_id: str, variant: str, profile: str) -> dict:
    reference = research_score._reference()
    wanted = next(q for q in reference["questions"] if q["question_id"] == question_id)
    ids = {i for item in wanted["required_findings"] + wanted["checked_claims"] for i in item["evidence_ids"]}
    court = [e for e in reference["evidence"] if e["evidence_id"] in ids and e["source_version"] == "clean_v1"]
    seen, used = shown(passages(question(question_id), variant, profile), research.PROMPT_PASSAGES)

    def covered(e: dict) -> bool:
        sentences = research._court_sentences()[e["document_id"]]
        overlap = sum(
            max(0, min(e["end"], sentences[i]["end"]) - max(e["start"], sentences[i]["start"])) for i in seen.get(e["document_id"], ())
        )
        return overlap >= research_score.MIN_OVERLAP * (e["end"] - e["start"])

    return {
        "passages_shown": (sum(map(covered, court)), len(court)),
        "judgments_found": (len({e["document_id"] for e in court} & set(seen)), len({e["document_id"] for e in court})),
        "prompt_characters": used,
    }


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--phase", default="dev", choices=("dev", "final", "post_fix", "round2", "round3"))
    parser.add_argument("--profile-set", nargs="*", default=["plain", "metadata"], choices=("plain", "metadata"))
    parser.add_argument("--practice", action="store_true", help="the practice questions D01 to D03 instead of R01 and R02")
    parser.add_argument("--dry", action="store_true", help="print only, save nothing")
    args = parser.parse_args(argv)
    if args.practice:
        research_score.use_development_set(json.loads(PRACTICE.read_text()))
    for profile in args.profile_set:
        for variant in VARIANTS:
            total = [0, 0, 0, 0, 0]
            for question_id in ("D01", "D02", "D03") if args.practice else CASES:
                row = measure(question_id, variant, profile)
                args.dry or save_run(
                    "retrieval_check",
                    f"{variant}-{profile}",
                    question_id,
                    1,
                    {"variant": variant, "profile": profile, "metrics": row},
                    row,
                    task="task3",
                    question=question_id,
                    changed_component="what is read before the model is asked",
                    phase=args.phase,
                )
                total = [a + b for a, b in zip(total, (*row["passages_shown"], *row["judgments_found"], row["prompt_characters"]))]
            print(
                f"{profile:9s} {variant:14s} passages shown {total[0]}/{total[1]}  judgments found {total[2]}/{total[3]}  {total[4]} characters",
                flush=True,
            )


if __name__ == "__main__":
    main()
