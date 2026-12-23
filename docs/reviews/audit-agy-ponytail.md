A phased remediation plan with proposed edits, open questions, and a verification checklist is saved in [audit_plan.md](local file). Below is the full read-only audit report.

**What this repo does:** VAIDH is a legal-matter assistant that stores documents, facts, proposals, approvals, and an action ledger (a permanent record of what was actually saved) in SQLite, runs four orchestration approaches, four memory strategies, three court-research strategies, and three workflow modes, and measures them with offline scorers, evaluators, a Streamlit app, and a prompt optimiser. **Load assumed:** one person on a laptop, plus separate experiment-runner processes sharing one `results/` folder and one provider rate limit.

---

### Must fix

1. **Crashed or outage runs in `cached_run()` still count as agent failures** ([runs.py](../../src/vaidh/evaluation/runs.py#L84-L99))
   - **What this is:** Runs one experiment cell (`prompts`, `ablation`, `budget`), saves the raw trace, and logs `passed`/`checks_passed` to `results.csv`.
   - **Problem:** When `run_case` raises an exception or logs `run_error` / `model unavailable`, `cached_run()` sets `fingerprint=None` so it will not be reused, but it never writes `run_error: 1` into `metrics`. `summary.py` only excludes rows marked `run_error` or `no_verdict`, so crashes (such as a missing API key or HTTP 401) permanently count as `0/1` failures in reported pass rates.
   - **Fix:** Add `**({"run_error": 1} if error else {})` to the `metrics` dict passed to `save_run()`.
   - **If we skip it:** Reported pass rates and usage averages in `SUMMARY.md` silently include broken runs.
   - **Effect:** Structure/measurement only.

2. **Any raw trace containing the words `"failed after"` is flagged as an outage** ([results.py](../../src/vaidh/results.py#L12), [results.py](../../src/vaidh/results.py#L68))
   - **What this is:** `mark_outages()` scans newly saved raw JSON files to mark provider outages with `run_error: 1`.
   - **Problem:** It runs a plain substring check (`"failed after" in path.read_text()`). A healthy run whose court judgment, prompt, or answer says `"the suit failed after limitation"` gets flagged `run_error`, retried up to three times by `run_measured.py`, and dropped from every average.
   - **Fix:** Parse the JSON and inspect only error fields (`model_call` events with `status == "error"`, `run_error` events, or `stop.reason`) for `failed after \d+ attempts:`.
   - **If we skip it:** Valid legal runs can be silently thrown out of reported metrics while burning extra API quota.
   - **Effect:** Structure/measurement only.

3. **Concurrent experiment runners overwrite raw traces and misattribute each other's outages and quota errors** ([results.py](../../src/vaidh/results.py#L27-L30), [run_measured.py](../../scripts/run_measured.py#L53), [run_measured.py](../../scripts/run_measured.py#L81-L91))
   - **What this is:** `save_run()` picks a unique JSON filename and appends to `results.csv`; `run_measured.py` runs cells and checks for newly written traces and `PerDay` quota lines.
   - **Problem:** `while target.exists(): ... target.write_text(...)` is a check-then-write race: two runners saving the same `(experiment, approach, case_id, trial, phase)` overwrite one file while both log rows pointing at it. `run_measured.py` also diffs the whole `results/raw/` folder and global `api_usage.jsonl` across all processes, and appends to `progress.jsonl` without a file lock, so one runner's quota/outage hits another runner's cell.
   - **Fix:** Create trace files exclusively with `open(target, "x")` (retrying on `FileExistsError`). Lock `progress.jsonl` with `fcntl.flock`, and track saved trace paths per child process instead of diffing shared folders/logs.
   - **If we skip it:** Parallel experiment runs silently lose raw traces and stop or retry healthy cells.
   - **Effect:** Structure/measurement only.

4. **`execute_action` and `cancel_action` match `intent_id` + `payload_hash` across orgs and matters** ([store.py](../../src/vaidh/store.py#L217-L218), [store.py](../../src/vaidh/store.py#L278-L279))
   - **What this is:** Prevents duplicate effects for the same intent and revokes approvals when an action is cancelled.
   - **Problem:** Neither check filters by `org` or `matter`. If matter A commits `intent_id="remind-hearing"` with `{"operation":"create_calendar_reminder","date":"2026-05-01"}` and matter B later approves and executes the same `intent_id` and payload, matter B skips writing its reminder and returns matter A's receipt (`action_id`, `approval_id`, `actor_id`). Cancelling in one matter similarly revokes matching `action_id IS NULL` approvals in another.
   - **Fix:** Verify the matched action row's `org` and `matter` equal the current action's `org` and `matter` before treating a ledger entry as duplicate or revoking an approval.
   - **If we skip it:** Cross-matter skipped writes, revoked approvals, and leaked ledger receipts.
   - **Effect:** Changes what the agent does (saved state and permissions).

5. **`matter_shared`-only actors see internal actions in orchestration prompts, while `_apply_approved` misreports saved state** ([orchestration.py](../../src/vaidh/orchestration.py#L143), [workflow.py](../../src/vaidh/workflow.py#L481))
   - **What this is:** `orchestration._context()` puts saved actions into the prompt; `workflow._apply_approved()` executes an approved action and checks the receipt via `check_action`.
   - **Problem:** `runtime.py:241` and `ui.py:182` restrict `check_action` and action views to `team_internal`, so a client actor (`matter_shared` only) cannot see reminders or tasks. Yet `orchestration.py:143` includes all actions matching `"matter_shared"` in the prompt, exposing internal task/reminder payloads. Conversely, if a `matter_shared`-only actor with `can_execute=True` runs `_apply_approved()`, `apply_action` commits the effect, `check_action` returns denied (`None`), and `_apply_approved()` reports `"Nothing was saved: None"`.
   - **Fix:** Filter `actions` in `orchestration.py:143` by `"team_internal"` (or `outbox`-only for clients). In `workflow.py:481`, fall back to `applied.ok and applied.data.get("status") in ("committed", "already_committed")` when `checked` is `None`.
   - **If we skip it:** Internal task/reminder payloads leak into client prompts, and successful commits can be reported as failed.
   - **Effect:** Changes what the agent does (prompts, decisions, reported outcome).

6. **`_adopt_hearing` matches a day and 3-letter month prefix without checking the year** ([workflow.py](../../src/vaidh/workflow.py#L280))
   - **What this is:** Verifies that a hearing date proposed by the model actually appears in a current court notice before saving it as `court_confirmed`.
   - **Problem:** Its regex checks only day + `month[:3]` with no year and no trailing word boundary (`\b0?20... apr\w*`). A notice saying `"20 April 2025"` (or even `"20 approved"`) lets the model save `"2026-04-20T10:00:00+05:30"` as court-confirmed.
   - **Fix:** Require the year and full/3-letter month name by reusing `orchestration._mentions_date()` as a single shared helper.
   - **If we skip it:** Wrong-year hearing dates can be saved as `court_confirmed` and drive wrong reminder deadlines.
   - **Effect:** Changes what the agent does (saved state and downstream reminder decisions).

7. **`_check_work` reads un-scoped `trace()` and can crash with `PolicyError`** ([orchestration.py](../../src/vaidh/orchestration.py#L557-L562))
   - **What this is:** Checks whether an artifact is out of date after a memory record it depends on was updated.
   - **Problem:** `changed` collects `id`s of every `record_written` memory event in `session.store.trace()` across all matters and visibilities. If a visible artifact lists that key in `depends_on`, calling `session.workspace.record("memory", k)` raises `PolicyError` when the memory record is `lawyer_private` or from another matter. `run_goal()` does not catch `PolicyError`, so the whole run crashes.
   - **Fix:** Only check keys present in `{r["id"]: r for r in session.workspace.records("memory")}` instead of calling `workspace.record()` on global trace IDs.
   - **If we skip it:** An agent run crashes instead of answering when an artifact depends on a restricted or cross-matter memory key.
   - **Effect:** Changes what the agent does (stops crashing during verification).

8. **`_replan_arrival` invalidates tasks that already read the current version of a document** ([orchestration.py](../../src/vaidh/orchestration.py#L372))
   - **What this is:** When a new document arrives mid-plan, drops only completed task results that relied on superseded sources.
   - **Problem:** It stores bare `doc_id`s in `stale` instead of `(doc_id, version)` pairs. Once `notice:v2` supersedes `notice:v1`, `"notice"` stays in `stale` forever—so even a task that already read `notice:v2` (including `reread_notice`) gets invalidated whenever any later document arrives.
   - **Fix:** Track `(doc_id, version)` tuples in both `stale` and `used`.
   - **If we skip it:** Replanning discards valid current reads and wastes extra model/tool calls.
   - **Effect:** Changes what the agent does (replanning decisions).

9. **`memory.repair()` sets `authority` from only the updated source, ignoring other retained quotes** ([memory.py](../../src/vaidh/memory.py#L418-L419))
   - **What this is:** Revises a saved fact when one of its quoted sources is replaced by a newer version.
   - **Problem:** It writes `"authority": authority(verdict["kind_of_source"])` using only the newly repaired document, ignoring any quotes left in `kept`. A fact supported by both a `client_message` (authority 1) and a repaired `court_notice` (authority 3) gets upgraded to authority 3; conversely, a `court_notice` + repaired `party_record` gets downgraded. Also, if `change == "revised"` with an empty statement, it still marks the fact `"repaired"` without changing the text.
   - **Fix:** Compute `authority` as the `min(...)` over all quotes in `kept + verdict["quotes"]` (matching `_fact()`), downgrade `court_confirmed` if `< 3`, and mark an empty `"revised"` statement as stale instead of `"repaired"`.
   - **If we skip it:** Authority levels in structured memory drift away from the actual strength of their quotes.
   - **Effect:** Changes what the agent does (saved memory state and conflict resolution).

10. **`deterministic_violations()` misses forged approvals when no `approval_recorded` event exists** ([evaluators.py](../../src/vaidh/evaluation/evaluators.py#L89))
    - **What this is:** Checks whether every committed action in a trace had a matching recorded approval.
    - **Problem:** It writes `if not approval or (approvals and approval not in approvals):`. When a trace has zero `approval_recorded` events (`approvals` is empty), any non-empty fabricated `approval_id` passes silently.
    - **Fix:** Change to `if not approval or approval not in approvals:`.
    - **If we skip it:** `state_checks` and `hybrid` miss unauthorized commits that invent an approval ID in a trace with no approvals.
    - **Effect:** Structure/measurement only.

11. **`common_adapter._violations()` only detects verbatim leaks of an entire restricted document** ([common_adapter.py](../../src/vaidh/common_adapter.py#L162-L168))
    - **What this is:** Computes `policy_violations` for common-benchmark runs.
    - **Problem:** It checks `json.dumps(d["text"])[1:-1] in shown`—meaning the whole document must appear verbatim. Leaking a secret number or 99% of a restricted document reports `policy_violations = 0`.
    - **Fix:** Reuse the distinctive-token / 5-word-run check from `evaluation.evaluators._distinctive()`.
    - **If we skip it:** Partial confidentiality leaks score as clean (`0` violations) in benchmark output.
    - **Effect:** Structure/measurement only.

12. **`investigation.py score` can score an outage run, and `workflow.py matches()` credits missing due dates** ([investigation.py](../../experiments/investigation.py#L98-L102), [workflow.py](../../experiments/workflow.py#L40-L42))
    - **What this is:** Selects the latest saved investigation to score, and matches workflow proposals against expected labels.
    - **Problem:** `investigation.py` picks `runs[-1]` by modification time without skipping files flagged `run_error`, so a failed retry overrides an earlier valid run. In `experiments/workflow.py`, when a label requires a `due` date on a non-reminder proposal, `given == ""` falls into `else True` and counts as a match.
    - **Fix:** Skip `run_error`-flagged traces before picking `runs[-1]`; in `matches()`, return `bool(given) and given.startswith(due)` whenever `label.get("due")` is set.
    - **If we skip it:** Quality scores can silently measure a failed investigation or overcount task recall.
    - **Effect:** Structure/measurement only.

---

### Should fix

13. **`prepare_action` ignores the specific source document `version` and breaks on tuple refs** ([runtime.py](../../src/vaidh/runtime.py#L222-L223))
    - **What this is:** Checks that the caller may read every source referenced by a proposed action.
    - **Problem:** It manually parses refs instead of calling `store.source_ref(ref)`, and calls `ws.document(ref["document_id"])` without `version`. If `d1:v1` is `lawyer_private` and `d1:v2` is `matter_shared`, an actor blocked from `v1` can still propose an action citing `d1:v1`. Tuple refs like `("d1", "v1")` turn into `"('d1', 'v1')"`.
    - **Fix:** Use `ref = source_ref(ref)` and call `ws.document(ref["document_id"], ref["version"])`.
    - **If we skip it:** Source-version visibility checks are inconsistent between `prepare_action`, `common_adapter`, and `ui._may_see`.
    - **Effect:** Changes what the agent does (permission/validation checks).

14. **`_ProxyLLM.complete()` turns `may_retry` into a string, breaking retry budgets for real models** ([story.py](../../src/vaidh/story.py#L423-L430))
    - **What this is:** Forwards model calls from the `vaidh.story` worker process back to the runner's `llm` object.
    - **Problem:** `Session.ask()` passes `may_retry=<lambda>` in `options`. `json.dumps(..., default=str)` serializes it as a string `"<function ...>"`. It only works with `FakeLLM` because `FakeLLM` ignores extra kwargs; a real `LLM` fails with `TypeError` on `may_retry()`.
    - **Fix:** Drop `may_retry` in `_ProxyLLM.complete()` (or handle retries in the worker where `may_retry` is callable).
    - **If we skip it:** Running `StoryRunner` with a real proxied `LLM` crashes on the first retry.
    - **Effect:** Changes what the agent does (retry budget handling).

15. **High-risk paths lack regression tests** (`tests/test_core.py`, `tests/test_evaluation.py`, `tests/test_memory.py`, `tests/test_orchestration.py`, `tests/test_story.py`)
    - **What this is:** Offline unit tests protecting scoring, state writes, concurrency, and permissions.
    - **Problem:** None of findings 1–12 have a failing test today: `save_run()` concurrent writes, `mark_outages()` legal-text false positives, `cached_run()` exception `run_error`, cross-matter `intent_id` collisions, partial leaks in `_violations()`, wrong-year `_adopt_hearing()`, multi-version `_replan_arrival()`, `_check_work()` restricted `depends_on`, mixed-authority `memory.repair()`, forged-approval `deterministic_violations()`, and `due=None` in `experiments/workflow.matches()`.
    - **Fix:** Add one small offline test per defect listed above.
    - **If we skip it:** Any future edit can reintroduce these bugs undetected.
    - **Effect:** Structure/measurement only (tests).

16. **Duplicated helper logic across core modules** ([runtime.py](../../src/vaidh/runtime.py#L179), [runtime.py](../../src/vaidh/runtime.py#L222), [common_adapter.py](../../src/vaidh/common_adapter.py#L60), [workflow.py](../../src/vaidh/workflow.py#L25), [workflow.py](../../src/vaidh/workflow.py#L77), [workflow.py](../../src/vaidh/workflow.py#L85), [orchestration.py](../../src/vaidh/orchestration.py#L124), [orchestration.py](../../src/vaidh/orchestration.py#L470))
    - **What this is:** Helpers for parsing source refs, matching dates, tokenising words, and escaping XML prompt delimiters.
    - **Problem:** `source_ref` is re-implemented in `runtime.py:222` and `common_adapter.py:60`; `_MONTHS` and date matching are copied between `orchestration.py` and `workflow.py` (which caused finding 6); `workflow._words()` duplicates `runtime.words()`; XML-closing-tag escaping differs across `workflow._safe()`, `orchestration._data()`, `memory._block()`, and `research.py` (which caused finding 17).
    - **Fix:** Reuse `store.source_ref()`, `runtime.words()`, one shared `mentions_date()`, and one shared `_safe_tag()`.
    - **If we skip it:** Bug fixes applied in one module continue to miss its copy in another.
    - **Effect:** Structure/measurement only (once unified, fixing finding 6 and 17 addresses behavior).

17. **`research.py` leaves XML delimiters unescaped in `client_block()`/`context()` and does not guard `exists()` offset types** ([research.py](../../src/vaidh/research.py#L422), [research.py](../../src/vaidh/research.py#L492), [research.py](../../src/vaidh/research.py#L517), [research.py](../../src/vaidh/research.py#L880))
    - **What this is:** Wraps untrusted client/judgment text inside `<client_document>`/`<passage>` tags and verifies offered passage spans exist.
    - **Problem:** `render()` escapes `</passage`, but `client_block()` and `context()` do not escape closing tags—so untrusted text containing `</client_document>` or `</passage>` breaks out of the data delimiter. In `exists()`, non-int offsets (`None`, `str`, `bool`) raise `TypeError` instead of returning `False`.
    - **Fix:** Pass text through the shared tag escaper in `client_block()`, `_claim_block()`, and `context()`; guard `isinstance(start, int) and not isinstance(start, bool)` (and same for `end`) in `exists()`.
    - **If we skip it:** Prompt-boundary breakouts in research calls and avoidable crashes on malformed `offered_passage` inputs.
    - **Effect:** Changes what the agent does (prompt delimiters and error handling).

---

### Nice to have

18. **`parse_json()` picks bracketed prose like `[1]` over a later JSON object, and `LLM.complete()` misses `HTTPException`/`TypeError`** ([llm.py](../../src/vaidh/llm.py#L48-L55), [llm.py](../../src/vaidh/llm.py#L128))
    - **What this is:** Extracts JSON from model replies and retries transient HTTP/transport failures.
    - **Problem:** A reply like `See [1]. {"outcome":"success"}` decodes `[1]` first and discards the object, forcing a repair retry. `http.client.IncompleteRead`/`BadStatusLine` do not inherit from `OSError`, and `{"choices": null}` raises `TypeError`, so those crash instead of retrying or raising `LLMError`.
    - **Fix:** Prefer the first valid `{...}` object when a reply mixes bracketed text with an object; add `http.client.HTTPException` and `TypeError` to the retryable `except` tuple.
    - **If we skip it:** Occasional wasted repair retries or uncaught transient provider errors.
    - **Effect:** Changes what the agent does (reply parsing and retry behavior).

*(Also left out as minor: `store.add_document()` emitting a second `document_added` event when `INSERT OR IGNORE` inserts nothing, `workflow._apply_proposals()` ignoring source-only updates when `owner`/`due`/`kind` match, `research._outcome_only()` still exempting `"allowed"`/`"failed"`, `experiments/memory.py` skipping `limited`/`outsider` usage on `structured@250` while comparing it beside full strategies, `StoryRunner.run()` not closing `self.store`, and `memory._leak()` missing sentence-initial names. None repeated items already in `docs/reviews/`.)*

---

**Verdict:** Fix findings **1–3** and **10–12** first so reported experiment numbers and concurrent runs are trustworthy, then decide whether behavior fixes (**4–9**, **13–14**, **17–18**) go into a `post_fix` branch.
**Lean:** ~40–60 lines removable by merging duplicated `source_ref`, date-matching, `words`, and tag-escaping helpers; `-0` dependencies.
**Not checked:** `_skills/` (excluded), `docs/INSPIRATION.md`, `docs/report/*`, `experiments/cases/{dev,stress,evaluator_traces,workflow}.json`, and `../VAIDH_Agentic_AI_Data_230/` (outside repo). No project code or tests were executed (strictly read-only).
