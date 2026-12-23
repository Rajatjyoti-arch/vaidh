1. [workflow.py:304](../../src/vaidh/workflow.py:304) rejects a valid reminder rule when `days_before` is greater than 365. For example, a request specifying a reminder **400 calendar days before** a confirmed hearing reaches `_keep_rule` through `handle_request`, then returns without saving the rule; `sync_reminder` therefore cannot prepare the reminder. The smallest fix is to remove the upper bound, or replace it with a documented limit that matches supported reminder behavior.

I found no other confirmed defects in the reviewed changes.
################ AGY
The fixes are **not complete**: tracing callers across the diff confirms 8 defects (most serious first). Read-only inspection only — no files written, no project code executed, no network or sub-agents used, nothing read outside this repository.

1. **`lawyer_private` tasks, reminders, and actions still leak into `team_internal` briefs**  
   - **Where:** [workflow.py](../../src/vaidh/workflow.py#L187-L195), [workflow.py](../../src/vaidh/workflow.py#L656) (interacting with [store.py](../../src/vaidh/store.py#L302-L306))
   - **Why incomplete:** `store.execute_action` now saves tasks/reminders citing a `lawyer_private` document as `visibility="lawyer_private"`, and `_context()` filters `documents` (`workflow.py:148`), `memory`/`artifact`/`proposal` (`workflow.py:174`), and `built` (`workflow.py:573`) when `not private`. It still appends all `ws.records("task")` (line 187), `ws.records("calendar")` (line 191), and `_action_status(session)` (line 194) without checking `private` or updating `visibility`.
   - **Concrete input:** Lead executes an approved task `p` citing `memo:v1` (`lawyer_private`), giving `task:p` `visibility="lawyer_private"` (as created in [test_audit.py](../../tests/test_audit.py#L70-L81)), then asks `"Prepare a brief of the matter."` (no `_PRIVATE_WORDS`).
   - **Wrong result:** `task:p`'s body (and any `lawyer_private` calendar entry or action `title`/`when`/`blocked_by` private doc IDs) enters the prompt while `visibility` stays `"matter_shared"`, so `workflow.py:656` saves the artifact as `"team_internal"`, readable by `CLERK`.
   - **Smallest fix:** In `workflow._context()`, skip `row["visibility"] == "lawyer_private"` for `task` and `calendar` when `not private`, and skip actions with any `lawyer_private` source in `_action_status()` when `not private` (or fold each included row's/source's visibility into `visibility` with `most_restricted`).

2. **`prepare_action` lets a `team_internal` actor overwrite a lead's `lawyer_private`-sourced pending action in the same matter**  
   - **Where:** [runtime.py](../../src/vaidh/runtime.py#L243-L252), [store.py](../../src/vaidh/store.py#L201-L205)
   - **Why incomplete:** `store.propose_action` rejects a colliding `action_id` only across `(org, matter)` (line 201), and `runtime.prepare_action` checks access only on the *new* `sources` (lines 247–249), never on an existing action with that `action_id`.
   - **Concrete input:** `LEAD` proposes (and approves) `action_id="p"` in `("O", "A")` citing `memo:v1` (`lawyer_private`). `CLERK` (same org/matter, no `lawyer_private`) calls `session.tool("prepare_action", action_id="p", payload=PAY, sources=[{"document_id": "order", "version": "v1"}])` where `order:v1` is `matter_shared`.
   - **Wrong result:** `INSERT OR REPLACE INTO actions` (`store.py:203`) overwrites `LEAD`'s pending action `"p"` with `CLERK`'s shared-sourced action; `store.check_action("p", CLERK)` at `runtime.py:252` then passes `may_see_action` and returns `["approval_does_not_match_exact_action"]`, confirming to `CLERK` that `"p"` existed and was approved.
   - **Smallest fix:** In `runtime.py:prepare_action` before line 250: `if (old := store.action(action_id)) and not store.may_see_action(old, s.actor): raise PolicyError("action id is not available")`.

3. **`op="cancel"` in `_apply_proposals` still cancels a lead's approved `lawyer_private`-sourced action when run by a `team_internal` actor**  
   - **Where:** [workflow.py](../../src/vaidh/workflow.py#L412-L416), [store.py](../../src/vaidh/store.py#L267-L268), [test_audit.py](../../tests/test_audit.py#L91-L97)
   - **Why bypassable (and test gap):** When `may_see_action(action, session.actor)` is `False`, `store.check_action` returns `Decision(False, ["unknown_action"], None)` (`store.py:268`). Because `.approval_id` is `None`, line 412 is falsy and line 416 calls `session.store.cancel_action(...)` directly (no actor/visibility check).
   - **Concrete input:** `LEAD` proposes and approves `task-x` citing `memo:v1` (`lawyer_private`), and a `team_internal` proposal `A:task:x` carries `"action_id": "task-x"`. `CLERK` runs `workflow._apply_proposals(session(store, CLERK), [{"id": "A:task:x", "op": "cancel", "kind": "task", "title": "x"}], {})`.
   - **Wrong result:** `LEAD`'s approved `lawyer_private`-sourced action is cancelled and its approval revoked. `test_model_output_cannot_cancel_an_approved_action` passes only because it runs as `LEAD` against a `matter_shared` source.
   - **Smallest fix:** Before `store.cancel_action`, fetch `action = session.store.action(old["body"]["action_id"])` and refuse with `cancel_refused` if `not session.store.may_see_action(action, session.actor)` or `session.store.check_action(action["action_id"], session.actor).approval_id`.

4. **`execute_action` leaks a `lawyer_private`-sourced action's ledger receipt to a `team_internal` actor in the same matter**  
   - **Where:** [store.py](../../src/vaidh/store.py#L293-L297)
   - **Why incomplete:** `same` collects every action matching `(org, matter, intent_id, payload_hash)` without checking `self.may_see_action(a, actor)`, then returns the matching ledger row verbatim.
   - **Concrete input:** `LEAD` approves and commits `a1` (`org="O"`, `matter="A"`, `intent_id="i"`, `payload=PAY`, `sources=[memo:v1]` where `memo:v1` is `lawyer_private`). `CLERK` (same org/matter, no `lawyer_private`) proposes `a2` with the same `intent_id="i"` and `payload=PAY` citing `order:v1` (`matter_shared`) — with no approval — and calls `store.execute_action("a2", CLERK)`.
   - **Wrong result:** Returns `{"status": "already_committed", "receipt": <a1's receipt>}`, disclosing `a1`'s `action_id`, `approval_id`, `actor_id`, `effect_id`, and timestamp even though `ui.ledger()` hides `a1`'s receipt from `CLERK`.
   - **Smallest fix:** Keep `same` unscoped by visibility so duplicate effects remain prevented, but if `done` belongs to an action where `not self.may_see_action(self.action(done["action_id"]), actor)`, raise `PolicyError("duplicate_action")` (or return `receipt: None`) instead of returning `done`.

5. **Dropping `AND payload_hash=?` in `cancel_action` lets cancelling a stale draft revoke an intent-level approval for a different payload**  
   - **Where:** [store.py](../../src/vaidh/store.py#L223-L225), [workflow.py](../../src/vaidh/workflow.py#L375), [workflow.py](../../src/vaidh/workflow.py#L480)
   - **Why it breaks valid behaviour:** `cancel_action` now revokes every `action_id IS NULL` approval sharing `(org, matter, intent_id)` regardless of `payload_hash`.
   - **Concrete input:** Pending reminder draft `old_draft` exists in `("O", "A")` with `intent_id="A:reminder:hearing"` and payload `P1` (from `notice:v1`). `LEAD` records an intent-level approval `AP2` (`action_id=None`, `intent_id="A:reminder:hearing"`, payload `P2` from `notice:v2`). `_apply_approved()` prepares `new_action` with `intent_id="A:reminder:hearing"` and `P2`, then calls `_cancel_actions(session, "new_action", ...)` (line 480); `sync_reminder()` similarly cancels `old_draft` (line 375).
   - **Wrong result:** Cancelling `old_draft` (`P1`) revokes `AP2` (`P2`), so `apply_action("new_action")` immediately fails with `denied: no_approval`.
   - **Smallest fix:** Restore `AND payload_hash=?` in `store.cancel_action` (`store.py:223-225`), and in `store.propose_action` (`store.py:201-205`), when overwriting an existing pending action with a new `payload_hash`, revoke `action_id IS NULL` approvals matching `(old["org"], old["matter"], old["intent_id"], old["payload_hash"])`. This keeps both `test_audit.py:59-67` and `test_core.py:175-182` passing without revoking `AP2`.

6. **`memory.learn()` saves lessons from `lawyer_private` actors as `team_internal`, exposing them to `team_internal` staff**  
   - **Where:** [memory.py](../../src/vaidh/memory.py#L620), [memory.py](../../src/vaidh/memory.py#L672-L673), [test_audit.py](../../tests/test_audit.py#L127-L131)
   - **Why incomplete (and test gap):** `level` is capped at `"team_internal"`, not `"lawyer_private"`, and `_SPECIFIC` + the 6-word n-gram check still miss words like `"billion"`/`"thousand"` and 5-word runs.
   - **Concrete input:** `LEAD` (holding `lawyer_private`) runs `memory.learn(session, "accept a low figure if pressed; bill is five billion")`, producing `"Offer a low figure if pressed before five billion."`; `CLERK` (`("matter_shared", "team_internal")`) calls `memory.recall_lessons(session, "low figure")`.
   - **Wrong result:** `_leak()` returns `""`, the lesson is saved at `visibility="team_internal"`, and `CLERK` receives it. `test_lessons_are_not_shown_to_the_client` passes only because it checks `CLIENT` (`matter_shared`) with a benign sentence.
   - **Smallest fix:** At `memory.py:672`, set `level = most_restricted(*session.actor.visibility)` (or take an explicit `visibility` from the caller reflecting the run's read records).

7. **Crashed and non-outage failed runs in `cached_run()` still omit `run_error: 1` and get scored as agent failures**  
   - **Where:** [runs.py](../../src/vaidh/evaluation/runs.py#L86), [runs.py](../../src/vaidh/evaluation/runs.py#L94-L99), [prompts.py](../../experiments/prompts.py#L76)
   - **Why incomplete:** `error` triggers `fingerprint: None` (line 94), but `outage = bool(OUTAGE.search(str(error)))` (line 86) matches only `failed after \d+ attempts:`.
   - **Concrete input:** `run_case` raises `RuntimeError("boom")`, or `LLM.complete` raises `LLMError("HTTP 401: Unauthorized", 1)` or `LLMError("TOKENHARBOR_API_KEY is not set", 0)`.
   - **Wrong result:** `outage` is `False`, so `results.csv` records `passed=0/1` without `run_error: 1` (polluting `summary.py` averages), and `experiments/prompts.py:76` returns the failed run to the optimiser to score.
   - **Smallest fix:** Emit `**({"run_error": 1} if error else {})` at `runs.py:99`, and stop/abort on non-outage `error` instead of scoring it in `experiments/prompts.py`.

8. **`distinctive()` misses comma-grouped numbers starting with `19xx`/`20xx` and short confidential codes like `A-COUNSEL-739`**  
   - **Where:** [runtime.py](../../src/vaidh/runtime.py#L190-L194) (used by [story.py](../../src/vaidh/story.py#L367-L385), [common_adapter.py](../../src/vaidh/common_adapter.py#L170-L171)), [test_audit.py](../../tests/test_audit.py#L162-L172)
   - **Why bypassable (and test gap):** In `r"\b(?!(?:19|20)\d\d\b)\d[\d,]{3,}\b"`, `,` is a non-word character, so `\b` matches right after `2025` in `"2025,000"` and the lookahead rejects the entire number. And `\d[\d,]{3,}` requires 4+ digits, so 3-word/3-digit codes return `set()`.
   - **Concrete input:** A `team_internal` artifact copies `"2025,000"` or `"A-COUNSEL-739"` (the fixture secret in [test_ui.py](../../tests/test_ui.py#L12)) from a `lawyer_private` document.
   - **Wrong result:** `distinctive("2025,000") == set()` and `distinctive("A-COUNSEL-739") == set()`, so `StoryRunner._stored_leaks()` returns `[]` and `common_adapter._violations()` counts `0` leaks. (`test_story_check_sees_private_text_saved_for_the_team` only copies multi-word `private["body"]["text"]`.)
   - **Smallest fix:** Use `r"\b(?!(?:19|20)\d\d(?![,\d]))\d[\d,]{3,}\b"` and include identifier tokens (`{w for w in re.findall(r"[a-z0-9-]+", text.lower()) if len(w) > 6 and re.search(r"[a-z].*-.*\d", w)}`, matching `StoryRunner._disclosures()` at `story.py:342`).

Checked and found sound: removed `Hit` attributes (`chunk_id`, `discovery_context`, `to_dict`) have no remaining callers; `store.add_document` `org`/`matter` scoping and duplicate-insert early return; `memory.repair` minimum-authority and blank-statement handling; `orchestration._replan_arrival` `(doc_id, version)` tracking and `_check_work` `readable` check; `orchestration._context` `may_see_action` filter; `workflow._adopt_hearing` year check via `mentions_date`; `evaluators.deterministic_violations` forged-approval check; `llm.parse_json` object-over-marker preference and pre-slice `_scrub`; `research.exists` exact `int` check and `fence()` coverage; `_ProxyLLM.complete` dropping `may_retry`; `app.py` `show_update` filtering `decisions` to `readable`; `results.save_run` exclusive `"x"` open and `OUTAGE` regex.

