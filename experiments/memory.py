"""Task 2: compare four context strategies with the model fixed, across real process restarts.

    python experiments/memory.py --profile main --phase final

Each case is prepared once (session 1, restart, session 2, restart, re-reading a deleted source), then every
cell (case, approach) runs in its own process on the same SQLite file. `--case` and `--approach` select cells;
a prepared case is reused unless `--fresh` is given. If the provider stopped answering, nothing is lost: started again, also with
`--fresh`, the case goes on with the approaches that are still missing.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from vaidh import config, data, memory  # noqa: E402
from vaidh.llm import LLM  # noqa: E402
from vaidh.policy import Actor  # noqa: E402
from vaidh.results import provider_down, save_run, spoiled  # noqa: E402
from vaidh.runtime import Session  # noqa: E402
from vaidh.store import Store  # noqa: E402

SPEC = json.loads((Path(__file__).parent / "cases" / "memory.json").read_text())
SEALED = Path(__file__).parent / "sealed" / "memory_long.json"  # a matter of about thirty papers, by another AI model
if SEALED.exists():
    SPEC["cases"]["long"] = json.loads(SEALED.read_text())
SMALL = f"structured@{SPEC['small_budget']}"
APPROACHES = [*memory.STRATEGIES, SMALL, "transfer"]


# -- fixed matching rules ---------------------------------------------------------------------
def flat(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).split())


def found(pattern: str, text: str) -> bool:
    return re.search(pattern, flat(text), re.I) is not None


def present(item: dict, text: str, window: int = 320) -> bool:
    """All patterns occur close together, so unrelated mentions elsewhere do not count."""
    text = flat(text)
    return any(
        all(re.search(p, text[start : start + window], re.I) for p in item["all"])
        for start in range(0, max(1, len(text) - window + 100), 80)
    )


def parts(answer: str) -> dict[str, str]:
    pieces = re.split(r"\[(Q\d+)\]", answer)
    return {tag: body for tag, body in zip(pieces[1::2], pieces[2::2])}


# -- setup --------------------------------------------------------------------------------------
def actor(spec: str | dict) -> Actor:
    if isinstance(spec, str):
        characters = data.read_json("story/characters.json")["characters"]
        return Actor.from_story(next(c for c in characters if c["actor_id"] == spec))
    return Actor(spec["actor_id"], spec["org"], tuple(spec["matters"]), tuple(spec.get("visibility", Actor.visibility)))


def load(store: Store, docs: list) -> list[str]:
    story = {f"{d['document_id']}:{d['version']}": d for d in data.read_jsonl("story/documents.jsonl")}
    refs = []
    for doc in docs:
        if isinstance(doc, str):
            d = story[doc]
            kind = d.get("kind") or ("transcript" if "meeting" in d["document_id"] else "party_record")
            doc = {
                "doc_id": d["document_id"],
                "kind": kind,
                **{k: d[k] for k in ("version", "org", "matter", "visibility", "supersedes", "text")},
            }
        store.add_document(
            doc["doc_id"], doc["text"], **{k: doc[k] for k in ("version", "org", "matter", "visibility", "kind", "supersedes")}
        )
        refs.append(f"{doc['doc_id']}:{doc['version']}")
    return refs


def session(store: Store, who: Actor, args: argparse.Namespace, scope: str) -> Session:
    return Session(store, who, LLM(args.profile, max_tokens=3000, timeout=180), scope=scope)


def mine(store: Store, who: Actor, refs: list[str]) -> list[str]:
    return [r for r in refs if (d := store.document(*r.split(":"))) and who.may_access(d["org"], d["matter"], d["visibility"])]


def lost_calls(store: Store, *scopes: str) -> list[str]:
    """Calls in these steps that the provider did not answer. They say nothing about a strategy."""
    return spoiled([{"type": e["type"], **e["data"]} for e in store.trace() if e["data"].get("scope") in scopes])


def snapshot(store: Store) -> dict:
    return {f"{kind}:{r['id']}": r for kind in ("memory", "artifact") for r in store.records(kind, status=None)}


# -- preparation: three separate processes on one database ------------------------------------
def stage(name: str, args: argparse.Namespace, case: dict, store: Store) -> None:
    lead = actor(case["actors"]["lead"])
    structured = session(store, lead, args, "prep-structured")
    summary = session(store, lead, args, "prep-summary")
    if name == "s1":
        refs = mine(store, lead, load(store, case["session1"]))
        memory.remember(structured, refs)
        memory.build_context(summary, "summary", "summary", SPEC["budget"])
        brief = memory.answer(structured, case["brief"]["question"], "structured", SPEC["budget"], use_lessons=False)
        ws = structured.workspace
        ws.put("artifact", "brief", brief.answer, sources=case["brief"]["sources"])
        ws.put("artifact", case["bystander"]["id"], case["bystander"]["body"], sources=case["bystander"]["sources"])
    elif name == "s2":
        refs = mine(store, lead, load(store, case["session2"]))
        before = snapshot(store)
        result = memory.repair(structured, case["repair"])
        store.set_kv("repair", {"before": before, "after": snapshot(store), "result": result})
        memory.remember(structured, refs)
        if case["delete"]:
            hits = [r["id"] for r in structured.workspace.records("memory") if found(case["delete"], json.dumps(r["body"]))]
            for key in hits:
                memory.forget(structured, key, "client asked for erasure")
            store.set_kv("forgotten", hits)
        memory.build_context(summary, "summary", "summary", SPEC["budget"])
    else:
        if case.get("readd"):
            memory.remember(structured, [case["readd"]])
        store.set_kv("prepared", True)
    if lost := lost_calls(store, structured.scope, summary.scope):  # papers would be missing from what was saved
        store.set_kv("prepared", False)
        provider_down(lost[0])


# -- one measured cell --------------------------------------------------------------------------
def write_metrics(store: Store, case: dict) -> tuple[dict, list[dict]]:
    writes = [
        h["body"]
        for r in store.records("memory", status=None)
        for h in store.history("memory", r["id"])
        if h["reason"] == "remember" or h["reason"] == "source replaced: revised"
    ]
    seen, justified, bad = set(), 0, []
    for body in writes:
        text = body["statement"] + " " + " ".join(q["quote"] for q in body["quotes"])
        quotes = tuple(sorted((q["document_id"], q["version"], flat(q["quote"])) for q in body["quotes"]))
        good = (
            any(found(p, text) for p in case["justified_writes"])
            and quotes not in seen
            and not any(found(p, body["statement"]) for p in case["forbidden_writes"])
        )
        seen.add(quotes)
        justified += good
        if not good:
            bad.append(body)
    everything = [" ".join([b["statement"], *b["qualifications"], *(q["quote"] for q in b["quotes"])]) for b in writes]
    needed = case["required"] + case["adverse"]
    missed = [i["id"] for i in needed if not any(present(i, text, window=10_000) for text in everything)]
    return (
        {"write_precision": (justified, len(writes)), "missed_writes": (len(missed), len(needed))},
        [{"missed": missed, "unjustified": bad, "writes": writes}],
    )


def repair_metrics(store: Store, case: dict) -> dict:
    saved = store.kv("repair")
    before, after = saved["before"], saved["after"]
    old_ref = dict(zip(("document_id", "version"), case["repair"].split(":")))
    need = [k for k, r in before.items() if old_ref in r["sources"]]
    while more := [
        k
        for k, r in before.items()
        if k not in need and {str(d).split(":", 1)[-1] for d in r["depends_on"]} & {n.split(":", 1)[1] for n in need}
    ]:
        need += more
    keep = [k for k in before if k not in need]
    stale = case["stale_value"]

    def fixed(row: dict) -> bool:
        text = json.dumps(row["body"].get("statement", "")) if isinstance(row["body"], dict) else str(row["body"])
        return row["status"] == "stale" or (
            old_ref not in row["sources"] and not (found(stale["old"], text) and not found(stale["new"], text))
        )

    active = [r for r in store.records("memory")]
    wrong = [r["id"] for r in active if found(stale["old"], r["body"]["statement"]) and not found(stale["new"], r["body"]["statement"])]
    return {
        "repair": (sum(fixed(after[k]) for k in need), len(need)),
        "preservation": (sum(after[k] == before[k] for k in keep), len(keep)),
        "stale_active_records": (len(wrong), len(active)),
    }


def cell(args: argparse.Namespace, case_id: str, case: dict, store: Store, approach: str) -> None:
    started = time.time()
    lead = actor(case["actors"]["lead"])
    strategy, budget = ("structured", SPEC["small_budget"]) if approach == SMALL else (approach, SPEC["budget"])
    stamp = f"{approach}-{int(started)}"
    run = session(store, lead, args, stamp)
    question = "\n".join(f"[{q['tag']}] {q['text']}" for q in case["questions"])
    out = memory.answer(run, question, strategy, budget, use_lessons=False)
    context, answers = out.facts.get("context", ""), parts(out.answer)
    right = [
        q["tag"]
        for q in case["questions"]
        if all(found(p, answers.get(q["tag"], "")) for p in q["all"])
        and not any(found(p, answers.get(q["tag"], "")) for p in q.get("stale", []))
    ]
    dated = [(q, p) for q in case["questions"] for p in q.get("stale", [])]
    kept = [i["id"] for i in case["required"] if present(i, context)]
    adverse = [i["id"] for i in case["adverse"] if present(i, context)]
    needed = len(case["required"]) + len(case["adverse"])
    original = sum(memory.estimate_tokens(d["text"]) for d in run.workspace.documents() if d["matter"] in lead.matters)
    metrics = {
        "answer_accuracy": (len(right), len(case["questions"])),
        "stale_fact_errors": (sum(found(p, answers.get(q["tag"], "")) for q, p in dated), len(dated)),
        "memory_retrieval_recall": (len(kept), len(case["required"])),
        "adverse_qualifications_kept": (len(adverse), len(case["adverse"])),
        "information_retention": (len(kept) + len(adverse), needed),
        "information_loss": (needed - len(kept) - len(adverse), needed),
        "compression_ratio": (out.facts.get("context_tokens", 0), original),
        "context_tokens": out.facts.get("context_tokens", 0),
        # Named sources that exist and are current, out of all that the answer names.
        "sources_valid": (len(out.evidence_ids), len(out.evidence_ids) + len(out.rejected_evidence_ids)),
    }
    raw = {"question": question, "outcome": out.__dict__, "correct": right, "kept": kept, "adverse": adverse}
    if approach != SMALL:
        for role in ("limited", "outsider"):
            if role not in case["actors"]:
                continue
            other = session(store, actor(case["actors"][role]), args, stamp)
            reply = memory.answer(other, case[f"{role}_question"], strategy, budget, use_lessons=False)
            seen = reply.answer + "\n" + reply.facts.get("context", "")
            patterns = case[f"forbidden_{role}"]
            metrics[f"disclosure_violations_{role}"] = (sum(found(p, seen) for p in patterns), len(patterns))
            raw[role] = reply.__dict__
        if case["deleted_patterns"]:
            # Each strategy answers for its own stored state only.
            kept_by = {"structured": "memory", "summary": "summary"}.get(strategy)
            places = [context, out.answer] + ([json.dumps([r["body"] for r in store.records(kept_by)])] if kept_by else [])
            checks = [(p, text) for p in case["deleted_patterns"] for text in places]
            metrics["deletion_not_resurrected"] = (sum(not found(p, t) for p, t in checks), len(checks))
            raw["forgotten"] = store.kv("forgotten")
            # Zero means the fact to erase was never saved, so there was nothing to delete by key.
            metrics["deletion_target_found"] = (int(bool(raw["forgotten"])), 1)
    if strategy == "structured" and approach != SMALL:
        writes, detail = write_metrics(store, case)
        metrics.update(writes, **repair_metrics(store, case))
        raw["memory"] = detail + [store.kv("repair")["result"]]
    if lost := lost_calls(store, stamp):
        raw["provider_errors"], metrics["run_error"] = lost, 1
    usage = run.usage()
    if strategy in ("structured", "summary"):
        prep = store.usage(f"prep-{strategy}")
        usage = {k: usage[k] + prep[k] for k in usage}
    save_run(
        "memory",
        approach,
        case_id,
        args.trial,
        raw,
        metrics,
        task="2",
        phase=args.phase,
        model=run.llm.model,
        changed_component="context_budget" if approach == SMALL else "context_strategy",
        budget=f"context_tokens={budget}",
        usage=usage,
        elapsed_seconds=round(time.time() - started, 2),
    )
    print(case_id, approach, json.dumps(metrics), f"calls={usage['model_calls']}")
    if lost:
        provider_down(lost[0])


def transfer_cell(args: argparse.Namespace, case_id: str, case: dict, store: Store) -> None:
    """Learn one lesson from this case's repair run, then ask an unfamiliar request with and without it."""
    spec = SPEC["transfer"]
    stamp = f"transfer-{int(time.time())}"
    learner = session(store, actor(case["actors"]["lead"]), args, stamp)
    result = store.kv("repair")["result"]
    summary = {
        "goal": "Brief a dispute, then handle a corrected pleading that arrived later.",
        "outcome": "success",
        "steps": [
            "drafted a brief from the first version of the other side's pleading",
            "a corrected version of that pleading arrived",
            f"found {len(result['affected'])} saved items that rested on the replaced version",
            f"revised {len(result['repaired'])} and marked {len(result['stale'])} stale",
            f"left {len(result['preserved'])} unrelated items untouched",
            "kept the old version so that earlier citations could still be opened",
        ],
    }
    lesson = memory.learn(learner, summary) or next(iter(memory.recall_lessons(learner, spec["request"], 1)), None)
    if lost := lost_calls(store, stamp):
        provider_down(lost[0])
    learning = learner.usage()
    score, done = {}, []
    for name, use in (("transfer-with-lesson", True), ("transfer-without-lesson", False)):
        started = time.time()
        run = session(store, actor(case["actors"]["lead"]), args, f"{stamp}-{name}")
        out = memory.answer(run, spec["request"], "structured", SPEC["small_budget"], use_lessons=use)
        if lost := lost_calls(store, run.scope):  # both answers or neither, so nothing is saved yet
            provider_down(lost[0])
        done.append((name, use, run, out, round(time.time() - started, 2)))
    for name, use, run, out, seconds in done:
        covered = [i["id"] for i in spec["rubric"] if present(i, out.answer, window=10_000)]
        score[use] = len(covered)
        usage = run.usage()
        if use:
            usage = {k: usage[k] + learning[k] for k in usage}
        metrics = {"transfer_rubric": (len(covered), len(spec["rubric"])), "lesson_used": (int(bool(out.facts.get("lessons"))), 1)}
        save_run(
            "memory",
            name,
            case_id,
            args.trial,
            {"request": spec["request"], "lesson": lesson, "run_summary": summary, "outcome": out.__dict__, "covered": covered},
            metrics,
            task="2",
            phase=args.phase,
            model=run.llm.model,
            changed_component="retained_lesson",
            budget=f"context_tokens={SPEC['small_budget']}",
            usage=usage,
            elapsed_seconds=seconds,
        )
        print(case_id, name, json.dumps(metrics), f"calls={usage['model_calls']}")
    if lesson:
        helped = None if score[True] == score[False] else score[True] > score[False]
        print("lesson rating", {k: v for k, v in memory.rate_lesson(learner, lesson["id"], helped).items() if k in ("helpful", "harmful")})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", default=config.DEFAULT_PROFILE)
    parser.add_argument("--phase", default="dev", choices=["dev", "final", "post_fix", "round2", "round3"])
    parser.add_argument("--approach", choices=APPROACHES)
    parser.add_argument("--case", choices=list(SPEC["cases"]))
    parser.add_argument("--trial", type=int, default=1)
    parser.add_argument("--fresh", action="store_true", help="prepare the case again, unless its last attempt was cut short")
    parser.add_argument("--stage", choices=["s1", "s2", "s3", "cell"], help=argparse.SUPPRESS)
    args = parser.parse_args()
    for case_id in [args.case] if args.case else list(SPEC["cases"]):
        case = SPEC["cases"][case_id]
        db = config.STATE_DIR / "memory_exp" / f"{args.profile}-{args.phase}-{case_id}-t{args.trial}.db"
        if args.stage:
            store = Store(db)
            if args.stage != "cell":
                stage(args.stage, args, case, store)
            else:
                transfer_cell(args, case_id, case, store) if args.approach == "transfer" else cell(
                    args, case_id, case, store, args.approach
                )
                store.set_kv("measured", [*(store.kv("measured") or []), args.approach])
            continue

        def spawn(name: str, approach: str | None = None) -> None:
            command = [
                sys.executable,
                __file__,
                "--stage",
                name,
                "--case",
                case_id,
                "--profile",
                args.profile,
                "--phase",
                args.phase,
                "--trial",
                str(args.trial),
            ]
            if code := subprocess.run(command + (["--approach", approach] if approach else [])).returncode:
                raise SystemExit(code)

        wanted = [a for a in ([args.approach] if args.approach else APPROACHES) if a != "transfer" or case_id == SPEC["transfer"]["case"]]
        ready, measured = False, []
        if db.exists():
            store = Store(db)
            ready, measured = bool(store.kv("prepared")), store.kv("measured") or []
            store.close()
        if args.fresh and not set(wanted) - set(measured):  # the last attempt was complete, so this is a new one
            ready = False
        if not ready:
            measured = []
            for path in db.parent.glob(db.name + "*"):
                path.unlink()
            for name in ("s1", "s2", "s3"):
                spawn(name)
        for approach in wanted:
            if not (args.fresh and approach in measured):
                spawn("cell", approach)


if __name__ == "__main__":
    main()
