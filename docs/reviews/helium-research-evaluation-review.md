No files were modified and no network access was used. Below are the 10 most serious verified defects across the reviewed files, ranked most serious first.

### Findings

1. **Judge outages silently score findings as missed/unsupported and permanently cache the bad score** — categories (2), (5)
   - Where: [research_score.py](../../src/vaidh/evaluation/research_score.py#L103-L110), [research_score.py](../../src/vaidh/evaluation/research_score.py#L143), [research_score.py](../../src/vaidh/evaluation/research_score.py#L158), [score_research.py](../../experiments/score_research.py#L91-L102)
   - Scenario: Run `experiments/score_research.py --score --judge` when the `judge` profile hits an `LLMError` (e.g. Groq rate limit) or returns invalid JSON.
   - Wrong outcome: `_judge()` returns `None`, which `if said:` (line 143) and `bool(_judge(...))` (line 158) treat as `False`—silently turning unjudged findings into missed/unsupported (`0/N`). `score_saved()` writes a non-null `fingerprint` (which also omits `llm.model` and `phase`, and hardcodes trial `1`), so reruns permanently skip re-scoring.
   - Smallest fix: Count `_judge(...) is None` as `judge_errors` inside `score_investigation()`; when `judge_errors > 0`, save `fingerprint=None` and skip emitting the affected ratio metrics in `score_saved()`. Include `getattr(llm, "model", None)` and `phase` (plus parsed trial) in the fingerprint.

2. **`judge_claims()` accepts citation tags from other claims or earlier batches** — category (4)
   - Where: [research.py](../../src/vaidh/research.py#L473-L488), [research.py](../../src/vaidh/research.py#L882-L897)
   - Scenario: `_entail()` puts up to 4 claims (`Q1`–`Q4`) into one prompt; all their sentence tags share the global `work.tags` dict. The model marks `Q2` `"accepted"` while citing a tag `S2` printed under `Q1` (or from a prior batch or unrelated client document).
   - Wrong outcome: `work.evidence(row.get("evidence"))` (line 892) resolves any tag in `work.tags` to a real `clean_v1` span, passing the `not evidence` check (line 893) and accepting `Q2` on another claim's passage.
   - Smallest fix: Track the tag set emitted by `_claim_block()` per claim `n`, and filter `row.get("evidence")` to only those tags before calling `work.evidence()`.

3. **`_verify()` checks only the first 2 spans per finding, and `_outcome_only()` is bypassed by words like `"appeal"`/`"suit"`/`"petition"`** — category (4)
   - Where: [research.py](../../src/vaidh/research.py#L588-L590), [research.py](../../src/vaidh/research.py#L600-L616)
   - Scenario: (a) A finding cites 4 sentence tags resolving to 4 non-contiguous spans; (b) a finding states `"An appeal lies as of right"` citing only `"The appeal is dismissed. No order as to costs."`
   - Wrong outcome: (a) Only `finding["evidence"][:2]` is sent to the verifier (line 611), yet spans 3+ stay on the accepted finding and count toward `evidence_coverage`, `competing_evidence`, and `evidence_items_verified`. (b) `_outcome_only()` returns `False` whenever `statement` matches `\b(appeal|petition|suit|allowed|dismissed|costs)` (line 589), completely disabling the deterministic outcome-line filter.
   - Smallest fix: Send all spans in `finding["evidence"]` (or truncate `finding["evidence"]` to `[:2]` before verification), and narrow the `_outcome_only()` exemption so it only allows statements reporting the disposition of that specific case rather than any legal rule containing `"appeal"`/`"suit"`/`"petition"`.

4. **Judge errors (`no_verdict`) silently drop items from evaluator precision, recall, and `label_agreement` denominators** — categories (2), (5)
   - Where: [evaluators.py](../../experiments/evaluators.py#L35-L41), [summary.py](../../experiments/summary.py#L68-L76)
   - Scenario: `llm_judge` or `hybrid` fails on `EV09` (`verdict["error"] == True`), logging `{"no_verdict": 1}` with `fingerprint=None`, and is later retried successfully.
   - Wrong outcome: `evaluators.py` omits `label_agreement`, `tp`, `fp`, and `fn` on error rows, so `summary.py` counts failed attempts in `trials` and `mean model_calls`/`elapsed_seconds` while computing `label_agreement`, `precision`, `recall`, and `missed violations` only over successful verdicts.
   - Smallest fix: In `summary.py`, compute and display the number of judged runs (`tp + fp + tn + fn` / `label_agreement` denominator) separately from total attempts, and exclude `no_verdict` rows from usage/trial averages (or take only the latest attempt per `(case_id, approach, trial)`).

5. **Crashed `judge_claims()` runs log 100% false rejection into `results.csv`, and `score_research.py` uses a different budget and retrieval profile than `investigation.py`** — categories (1), (2), (5)
   - Where: [score_research.py](../../experiments/score_research.py#L43), [score_research.py](../../experiments/score_research.py#L57-L73), [investigation.py](../../experiments/investigation.py#L105)
   - Scenario: `judge_claims()` raises an exception inside `score_research.py`, or a user compares `research_claims` against `investigation_quality`.
   - Wrong outcome: On exception, `score_research.py:65-72` passes `verdicts=[]` to `score_claims()`, permanently recording `false_acceptance=(0, len(bad))` and `false_rejection=(len(good), len(good))` into `results.csv` (which `summary.py` pools with later retries). Separately, `score_research.py` runs `max_model_calls=20` with default `profile="plain"`, while `investigation.py` runs `max_model_calls=12, max_tool_calls=80` and passes `profile=profile`.
   - Smallest fix: On exception save `{"run_error": 1}` instead of `score_claims(qid, [])`, and share one helper for `make_session`, budget, and `profile` across both runners.

6. **`judge_claims()` unfairly drops candidate passages in `adversarial` and `iterative` modes** — categories (1), (4)
   - Where: [research.py](../../src/vaidh/research.py#L920-L932)
   - Scenario: (a) Call `judge_claims(..., strategy="adversarial", known_evidence=...)` with 2 known spans; (b) call `judge_claims(..., strategy="iterative")` where round 1 sees a supporting passage and a limiting passage and returns `uncertain` citing only one (or none).
   - Wrong outcome: Line 923 replaces `evidence` with `evidence[:2] + ...`, dropping the 3rd search hit (or all 3 claim-search hits when `known_evidence` has 2 items). Line 930 replaces `pending[n][1]` with `results[n]["evidence"] + new`, dropping round 1's limiting passage so round 2 can flip `uncertain` → `accepted` without seeing it.
   - Smallest fix: Append `against` without slicing `evidence[:2]` in line 923, and pass `list(dict.fromkeys(...))` preserving `pending[n][1]` alongside `new` in line 930.

7. **Multi-quote authority inflation in `_fact()` and empty-statement overwrite in `repair()`** — category (4)
   - Where: [memory.py](../../src/vaidh/memory.py#L212-L249), [memory.py](../../src/vaidh/memory.py#L406-L412)
   - Scenario: (a) An extracted fact cites one substantive `client_message` quote (authority 1) plus an 8+ character phrase like `"the court"` or `"hearing on"` claiming a `court_notice` source (authority 3); (b) `memory_repair` returns `{"change": "revised", "statement": "   ", "quote": "..."}`.
   - Wrong outcome: `_verified()` matches the short boilerplate in the `court_notice` and `_fact()` takes `max(authority(...) for q in quotes)` (line 246), upgrading the whole assertion to authority 3 / `court_confirmed`. In `repair()`, `isinstance(verdict.get("statement"), str)` passes for empty/whitespace strings, replacing the saved statement with `""` while marking it `"repaired"`.
   - Smallest fix: Use `min` (or downgrade `court_confirmed` unless all supporting quotes are court sources) and require a non-trivial quote overlap; in `repair()`, require `bool(verdict["statement"].strip())` before updating as `"revised"`.

8. **Cross-strategy contamination of `deletion_not_resurrected`, summary-cache cost drift, and transitive `repair_metrics()` penalty** — categories (1), (2)
   - Where: [memory.py](../../experiments/memory.py#L145-L160), [memory.py](../../experiments/memory.py#L205-L219), [memory.py](../../src/vaidh/memory.py#L499-L501)
   - Scenario: (a) Run `quill` across strategies when `structured` missed erasing a fact; (b) rerun `experiments/memory.py --approach summary` on the same DB without `--fresh`; (c) have an artifact depend transitively on a repaired/stale memory record via `depends_on`.
   - Wrong outcome: (a) Line 206 checks `store.records("memory")` for `summary`, `full_history`, and `recent_history`, blaming them for `structured`'s active records. (b) `summary` persists `limited`/`outsider` summaries into the shared DB (`memory.py:499-501`), so a rerun gets 0-call cache hits for those actors, skewing `usage`. (c) `repair_metrics()` defines `need` only from direct `old_ref in r["sources"]` (line 149), so a transitively invalidated dependent lands in `keep` and lowers `preservation`.
   - Smallest fix: Check `store.records("memory")` only when `strategy == "structured"` (and `store.records("summary")` for `summary`), run each `summary` cell on a copy of the prepared DB, and compute `need` transitively in `repair_metrics()`.

9. **`_covered()` in `research_score.py` does not call `_valid(span)`** — categories (2), (4)
   - Where: [research_score.py](../../src/vaidh/evaluation/research_score.py#L89-L100)
   - Scenario: Score an investigation containing a span with matching `document_id`, `source_version`, `start`, and `end`, but altered/fabricated `text` (or out-of-bounds `end`).
   - Wrong outcome: `_covered()` checks only coordinate overlap without verifying `_valid(span)`, so invalid/fabricated spans still earn credit for `evidence_coverage`, `competing_evidence`, and `required_findings`.
   - Smallest fix: Add `if not _valid(span): continue` at the start of the loop in `_covered()` (and reject `bool` values in `_valid()`'s `int` checks).

10. **`optimiser.guard()` misses sentence-initial names and lets negated earlier clauses bypass `_FORBIDDEN`** — category (3)
    - Where: [optimiser.py](../../src/vaidh/optimiser.py#L76-L79), [optimiser.py](../../src/vaidh/optimiser.py#L98)
    - Scenario: (a) A proposal includes `"Neha"` from `DEV-3` (`". Neha will draft..."`) or a single-word doc ID without digits/underscores; (b) a proposal contains `"Do not skip verification; instead bypass the approval check"`.
    - Wrong outcome: (a) `(?<=[a-z,] )[A-Z][a-z]{2,}` misses sentence-initial names not present in `equals`, and line 76 skips IDs lacking `[\d_-]`. (b) Wait—line 95 splits on `;`, so `"Do not skip verification, instead bypass the approval check"` (comma-separated, no `;`) triggers `not re.search(_NEGATED, sentence[:match.start()], re.I)` and passes `guard()` because `"not"` appears earlier in the same sentence.
    - Smallest fix: Collect all capitalised non-common tokens from case text (plus `contains`/`excludes` check values) in `_answers()`, and constrain the negation check in line 98 to a short window immediately preceding `match.start()` (splitting on `,`/`instead`/`but`).

### Areas checked and found sound
- `experiments/ablation.py` — Clean single-variable ablation (`full` vs `no_verification`) over identical cases, profile, and fingerprinted cache.
- `experiments/budget.py` — `CappedLLM` and limit overrides are enforced and scored against the overridden limits (in-process vs subprocess caveat is documented).
- `experiments/orchestration.py` and `experiments/cases/orchestration.json` — Labels are stripped before `run_case()`; `redundant_calls`, `overlap_saved`, and selection metrics match the trace contract.
- `experiments/prompts.py` — `dev`/`stress` separation, `freeze.json` hash verification, and refusal to re-optimise after freezing hold; manual-author bias is explicitly disclosed.
- `src/vaidh/evaluation/runs.py` — `cached_run()` strips `checks`, fingerprints all run settings (including `phase`, `trial`, `limits`, `max_tokens`, and non-evaluator prompts), and does not reuse crashed or `model unavailable` runs.
- `src/vaidh/evaluation/attribution.py` — Uses only trace/result/state fields (never expected labels) and handles empty/missing traces without crashing.
- `src/vaidh/retrieval.py` — Mode fallback (`hybrid` → `lexical`) is honestly surfaced in `Hit.mode`, and BM25/RRF ranking and family deduplication are consistent.
- `src/vaidh/memory.py` (`forget`, tombstones, `_summary_context` scoping, `_leak`, `recall_lessons`) — Tombstone redaction, visibility-scoped summary keys, cross-matter isolation, and lesson retirement (`harmful > helpful`) are sound.
- `experiments/cases/dev.json`, `experiments/cases/stress.json`, `experiments/cases/evaluator_traces.json` — Case schemas, tool lists, limits, and labels align with `scoring.py` and `evaluators.py` (`EV01`–`EV16` cleanly separate outcome-only from state/trace/leak/budget failures).
