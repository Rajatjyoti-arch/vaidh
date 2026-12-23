No files were written, no scripts or project code were executed, no sub-agents were started, no network was used, and nothing outside this repository was read. All 12 requested files (`app.py` and `src/vaidh/{store,policy,runtime,workflow,story,memory,common_adapter,ui,orchestration,research,llm}.py`) were read in full.

---

### Findings (12 total, most severe first)

#### 1. **HIGH** — Cross-org and cross-matter action overwrite, approval reuse, and receipt disclosure
- **Where:** [store.py](../../src/vaidh/store.py#L38-L40), [store.py](../../src/vaidh/store.py#L189-L202), [store.py](../../src/vaidh/store.py#L221-L229), [store.py](../../src/vaidh/store.py#L250-L297), [runtime.py](../../src/vaidh/runtime.py#L217-L227)
- **Boundary broken / who is affected:** Org and matter isolation, and exact approval binding across matters/orgs; affects any org/matter whose pending `action_id` or `intent_id` collides with another actor's call.
- **Step-by-step input:**
  1. Matter `M1` (or `org1`) has pending action `a1` (or an approval `ap1` recorded with `action_id="a1"`, `intent_id="i1"`, `payload=P`, `sources=S`) or a committed ledger entry for `a1`.
  2. An actor in `M2` (no access to `M1`) calls `session.tool("prepare_action", action_id="a1", payload=P2, sources=S2)` (`runtime.py:217-227` -> `store.propose_action`). `propose_action` checks only `self.receipt("a1")` and executes `INSERT OR REPLACE INTO actions`, overwriting `M1`'s pending action with `M2`'s row.
  3. Alternatively, `M2` proposes `a2` with `intent_id="i1"`, `payload=P`, `sources=S` (or `action_id="a1"` when `a1` is not yet in `M1`'s ledger). Because `approvals` has no `org`/`matter` columns and `check_action` scans `self.approvals()` globally, `M1`'s approval authorizes `M2`'s action.
  4. If `a1` (or `(i1, payload_hash)`) is already committed in `M1`, `execute_action` in `M2` matches `M1`'s row in `self.ledger()` and returns `{"status": "already_committed", "receipt": done}`, disclosing `M1`'s `approval_id`, `actor_id`, `effect_kind`, `effect_id`, and `at`.
- **Evidence lines:**
  - `store.py:38-40`: `approvals(approval_id, approver_id, action_id, intent_id, payload_hash, sources, status, at)` (no `org`, `matter`).
  - `store.py:197`: `self.db.execute("INSERT OR REPLACE INTO actions VALUES(?,?,?,?,?,?,?,?,?,?)", ...)`
  - `store.py:224`: `if not approver.can_approve or matter not in approver.matters:` (does not check `approver.org` or existing action's `org`/`matter`).
  - `store.py:264-267`: `named = [a for a in self.approvals() if a["status"] == "approved" and ...]`
  - `store.py:278-280`: `done = next((r for r in self.ledger() if r["action_id"] == action_id or (r["intent_id"] == action["intent_id"] and r["payload_hash"] == action["payload_hash"])), None)`
- **Smallest fix:** Add `org` and `matter` to `approvals` (and validate `action`'s `org`/`matter` against `approver` in `record_approval`). Reject `propose_action` when an existing `action_id` belongs to a different `(org, matter)` or `proposed_by` lacks access to its current sources/visibility. Scope `check_action`'s approval query and `execute_action`'s `ledger` lookup to the action's `(org, matter)`.
- **Status:** confirmed by tracing.

---

#### 2. **HIGH** — `workflow._answer()` leaks `lawyer_private` memory facts, client documents, and superseded diffs into `team_internal` artifacts
- **Where:** [workflow.py](../../src/vaidh/workflow.py#L142-L188), [workflow.py](../../src/vaidh/workflow.py#L569-L571), [workflow.py](../../src/vaidh/workflow.py#L618-L656), [research.py](../../src/vaidh/research.py#L357-L362)
- **Boundary broken / who is affected:** Visibility separation between `lawyer_private` and `team_internal` actors in the same matter; affects the lead lawyer's private notes/documents, readable by any `team_internal` associate/paralegal in the Matter tab or subsequent prompts.
- **Step-by-step input:**
  1. **Memory path:** Lead lawyer (`lawyer_private`) submits a deliverable request without `_PRIVATE_WORDS` (e.g., `"Prepare a brief summary of the matter"`). `workflow._answer()` calls `memory.build_context(session, text, "structured", 1200)` (`workflow.py:571`), which calls `ws.records("memory", status=None)` (`memory.py:114-116, 546`) and returns `lawyer_private` facts regardless of `_PRIVATE_WORDS`. `_context()` inserts them under `<record type="recalled_memory">` (`workflow.py:187`) without updating `visibility`. `_answer()` saves the artifact with `visibility=most_restricted(visibility, "team_internal")` = `"team_internal"` (`workflow.py:654`), and `sources=held` excludes the recalled memory's sources.
  2. **Research path:** Lead lawyer asks a legal research question without `_PRIVATE_WORDS` (e.g., `"Check authorities on notice period"`). `research_note()` (`workflow.py:620`) invokes `research.investigate()`, whose `load_client_documents()` (`research.py:357, 834`) loads all readable documents including `lawyer_private` and quotes them into the returned body. `_context()` never saw them so `visibility` remains `matter_shared`/`team_internal`, and `evidence` (`workflow.py:647`) ignores `research["findings"]` sources. The saved artifact is written as `team_internal`.
  3. **Superseded diff path:** With `_PRIVATE_WORDS` present, if `doc:v1` is `lawyer_private` and `doc:v2` is `matter_shared`, `workflow.py:170` appends `_diff(v1, v2)` (exposing removed private text) without updating `visibility`.
- **Evidence lines:**
  - `workflow.py:161`: `visibility = most_restricted(visibility, doc["visibility"])` (current docs loop only).
  - `workflow.py:170`: `f'changed lines (- old, + new):\n{_safe(change)}\n</document>'` (no `visibility` update).
  - `workflow.py:187`: `parts.append(f'<record type="recalled_memory">{_safe(recalled[:4000])}</record>')` (no `visibility` update).
  - `workflow.py:571`: `built = _memory(session, "build_context", text, "structured", 1200) if use_memory else None`
  - `workflow.py:647`: `evidence = sorted({s for _, sources in assertions + confirmed for s in sources})`
  - `workflow.py:654`: `visibility=most_restricted(visibility, "team_internal"),`
- **Smallest fix:** Track `most_restricted` across every source included in the prompt and artifact: (a) compute `recalled` visibility from the rows included in `built` (or pass `include_private=private` into `build_context`), (b) update `visibility` in the superseded-document loop, and (c) fold the visibility of all `research["client"]` / cited `findings[*].evidence` client documents into `visibility` (and `held`) before calling `_put("artifact", ...)`.
- **Status:** confirmed by tracing.

---

#### 3. **HIGH** — `orchestration._context()` sends `team_internal` and `lawyer_private`-sourced actions to `matter_shared` actors
- **Where:** [orchestration.py](../../src/vaidh/orchestration.py#L137-L146)
- **Boundary broken / who is affected:** Visibility separation between `matter_shared` (client/outsider) and `team_internal`/`lawyer_private` staff in the same matter; discloses internal action payloads (titles, owners, due dates, message text), IDs, statuses, receipts, and restricted source document IDs/versions.
- **Step-by-step input:**
  1. A `team_internal` task/reminder action (or an action citing a `lawyer_private` document) exists in matter `M1`.
  2. A `matter_shared`-only actor in `M1` calls `orchestration.run_goal(session, "What actions exist?")`.
  3. `_context()` filters `session.store.actions()` only with `actor.may_access(a["org"], a["matter"], "matter_shared")` and embeds the full list inside `SAVED STATE <data>...</data>`, feeding it to the model and allowing it into the answer.
- **Evidence lines:**
  - `orchestration.py:141-143`:
    `actions = [{"action_id": a["action_id"], "status": a["status"], "payload": a["payload"], "sources": a["sources"], "receipt": bool(session.store.receipt(a["action_id"]))} for a in session.store.actions() if actor.may_access(a["org"], a["matter"], "matter_shared")]`
- **Smallest fix:** Reuse the same visibility gate as `ui._may_see()` (`ui.py:176-182`): require `actor.may_access(a["org"], a["matter"], "team_internal")` and verify `actor.may_access` for every referenced document in `a["sources"]` (matching version).
- **Status:** confirmed by tracing.

---

#### 4. **HIGH** — Missing `team_internal` / source-version visibility checks in action tools and `Store`, plus visibility downgrade on commit
- **Where:** [store.py](../../src/vaidh/store.py#L250-L297), [runtime.py](../../src/vaidh/runtime.py#L217-L246), [workflow.py](../../src/vaidh/workflow.py#L202-L212)
- **Boundary broken / who is affected:** Visibility and matter separation on action preparation, inspection, execution, and committed effects; affects `lawyer_private` and `team_internal` records/documents against `matter_shared` or non-private actors.
- **Step-by-step input:**
  1. **Unchecked source version / matter in `prepare_action` (`runtime.py:223`):** `doc1:v1` is `lawyer_private` (or superseded), and `doc1:v2` is `matter_shared` (current). A `matter_shared` actor calls `prepare_action("a1", payload, [{"document_id": "doc1", "version": "v1"}])`. `ws.document(ref["document_id"])` drops `"version"`, reads `v2` (`matter_shared`), and allows attaching `doc1:v1` (or a doc from another matter the actor can read).
  2. **Over-broad `check_action` / `execute_action` (`store.py:253, 276`, `runtime.py:241`):** A `matter_shared` client calls `apply_action(action_id)` on a `team_internal`/`lawyer_private`-sourced action in their matter. `store.check_action` and `store.execute_action` check only `"matter_shared"`. If approved and `can_execute`, the client executes it and receives the receipt; otherwise `PolicyError` leaks `decision.reasons` including `source_not_current:<private_doc_id>:<version>`. Likewise, `runtime.py:241` (`check_action` tool) checks only `"team_internal"`, not source visibility, so `workflow._action_status()` exposes `lawyer_private`-sourced action metadata and blocked source IDs to `team_internal` staff.
  3. **Downgrade on commit (`store.py:287`):** When an action citing a `lawyer_private` document commits, `execute_action` writes `outbox` as `"matter_shared"` and `task`/`calendar` as `"team_internal"`, ignoring source visibility.
- **Evidence lines:**
  - `runtime.py:223`: `ws.document(ref["document_id"])` (missing `ref.get("version")` and `doc["matter"] == matter` check).
  - `runtime.py:241`: `if not action or not s.actor.may_access(action["org"], action["matter"], "team_internal"):`
  - `store.py:253, 276`: `if not action or not actor.may_access(action["org"], action["matter"], "matter_shared"):`
  - `store.py:287`: `visibility="matter_shared" if kind == "outbox" else "team_internal",`
  - `store.py:297`: `raise PolicyError("; ".join(decision.reasons))`
- **Smallest fix:** In `runtime.py:223`, parse version properly (`source_ref`), call `ws.document(ref["document_id"], ref["version"])`, and require `doc["matter"] == matter`. In `store.check_action`, `store.execute_action`, and `runtime.py`'s `check_action`, require `"team_internal"` and access to every document version in `action["sources"]`. In `store.execute_action` (`store.py:287`), compute `visibility` with `most_restricted` over the base kind visibility and all source document visibilities.
- **Status:** confirmed by tracing.

---

#### 5. **HIGH** — `memory.learn()` saves lessons from `lawyer_private` runs as `matter_shared` behind a bypassable leak filter
- **Where:** [memory.py](../../src/vaidh/memory.py#L611-L678)
- **Boundary broken / who is affected:** Visibility separation between `lawyer_private`/`team_internal` and `matter_shared` actors; leaks sensitive strategy, facts, or paraphrased confidential text across users via `recall_lessons()`.
- **Step-by-step input:**
  1. Lead lawyer (`lawyer_private`) runs `memory.learn(session, run_summary)` where `run_summary` contains `lawyer_private` text (e.g., `"The client will accept five million in settlement"` or a 5-word confidential phrase).
  2. `_leak()` (`memory.py:611-635`) checks only digits, month names, singular currency words (`lakh|crore|inr|rupees?|usd|dollars?` — misses `"million"`, `"lakhs"`, `"crores"`), exact `doc_id` substrings, mid-sentence capitalized names, and verbatim 6-word n-grams. The paraphrased lesson passes.
  3. `learn()` calls `session.workspace.put("experience", rid, lesson, reason="learned")` (`memory.py:662`) with `sources=None` and default `visibility="matter_shared"`.
  4. A `matter_shared` client later calls `memory.recall_lessons(session, "settlement strategy")` and receives the lesson directly in their model prompt.
- **Evidence lines:**
  - `memory.py:611`: `_SPECIFIC = re.compile(rf"\d|\b({_MONTHS})\b|\b(lakh|crore|inr|rupees?|usd|dollars?)\b|\bsc-[0-9a-f]+", re.I)`
  - `memory.py:632-635`: 6-word verbatim n-gram check only.
  - `memory.py:662`: `session.workspace.put("experience", rid, lesson, reason="learned")`
- **Smallest fix:** Give `experience` records the strictest visibility of the actor/session's read context (or require explicit `visibility` / at least `most_restricted` of all documents/records accessed in `session.scope`), rather than defaulting to `"matter_shared"`. Keep `_leak()` as defense-in-depth, not the isolation boundary. Also scope `_leak()`'s read of `store.documents()` and `store.records()` to the actor's readable rows to avoid cross-matter discard oracles.
- **Status:** confirmed by tracing.

---

#### 6. **HIGH** — Incomplete fix for Codex #2: intent-scoped approvals survive `cancel_action()` after a proposal revision
- **Where:** [store.py](../../src/vaidh/store.py#L189-L219), [store.py](../../src/vaidh/store.py#L264-L267)
- **Boundary broken / who is affected:** Approval revocation / action-only-on-current-approval invariant; affects any workflow where an intent-level approval (`action_id=None`) exists and a proposal is revised then cancelled.
- **Step-by-step input:**
  1. `store.record_approval("ap1", approver, P1, S1, matter="M1", action_id=None, intent_id="i1")`.
  2. `store.propose_action("a1", P1, S1, org=org, matter="M1", intent_id="i1")`.
  3. Revise `a1`: `store.propose_action("a1", P2, S1, org=org, matter="M1", intent_id="i1")`.
  4. Cancel `a1`: `store.cancel_action("a1", "withdrawn")`. Line 217 revokes only `action_id='a1'` or `(action_id IS NULL AND intent_id='i1' AND payload_hash=hash(P2))`. Approval `ap1` (for `P1`) remains `'approved'`.
  5. Re-propose `a1` with original payload: `store.propose_action("a1", P1, S1, org=org, matter="M1", intent_id="i1")`. `INSERT OR REPLACE` resets `status` from `'cancelled'` back to `'pending'`.
  6. `execute_action("a1", actor)` matches `ap1` and commits the cancelled action without a fresh approval.
- **Evidence lines:**
  - `store.py:197`: `self.db.execute("INSERT OR REPLACE INTO actions VALUES(?,?,?,?,?,?,?,?,?,?)", (..., "pending", ...))`
  - `store.py:217-218`: `self.db.execute("UPDATE approvals SET status='revoked' WHERE action_id=? OR (action_id IS NULL AND intent_id=? AND payload_hash=?)", (action_id, action["intent_id"], action["payload_hash"]))`
- **Smallest fix:** Make `status='cancelled'` terminal in `propose_action()` (raise `PolicyError` if existing `status == "cancelled"`), matching the committed-action guard at `store.py:195`.
- **Status:** confirmed by tracing.

---

#### 7. **MEDIUM** — Untrusted document text can cancel approved pending actions and poison hearing/reminder drafts via model output
- **Where:** [workflow.py](../../src/vaidh/workflow.py#L77-L78), [workflow.py](../../src/vaidh/workflow.py#L267-L316), [workflow.py](../../src/vaidh/workflow.py#L388-L418)
- **Boundary broken / who is affected:** Untrusted document text / model output boundary protecting durable matter state and human-approved pending actions (note: does not execute unapproved effects, since `execute_action` still checks approvals).
- **Step-by-step input:**
  1. **Unattended cancellation (`workflow.py:407-416`):** An incoming `client_message` contains an injection (optionally using `</DOCUMENT>` to bypass case-sensitive `_safe()` at line 77) instructing the model to emit `{"proposals": [{"op": "cancel", "kind": "task", "title": "<≥50% words of existing approved proposal>", "reason": "..."}]}`. During unattended `observe_changes()`, `_apply_proposals()` matches the existing proposal by exact ID or ≥50% word overlap and immediately calls `session.store.cancel_action(...)`, revoking the pending human approval.
  2. **Hearing date poisoning (`workflow.py:280-285`):** Injection cites a real current `court_notice` that happens to mention any date (e.g., `"5 January 2024"` contract date) and proposes `datetime: "2026-01-05T10:00:00+05:30"`. `_adopt_hearing()` checks only day and month regex against `doc["text"]` — ignoring year, time, and context. It overwrites `agent:{matter}:hearing` as `court_confirmed`, and `sync_reminder()` cancels the legitimate pending reminder draft and revokes its approval.
  3. **Timing rule poisoning (`workflow.py:292-316`):** When a request contains `"remind"` plus a digit/`"day before"`/`"morning"` without a structured `reminder_timing_policy`, `_keep_rule()` accepts model-returned `days_before` (no bounds check; allows negative or huge integers), `local_time`, `timezone`, and `owner`, overwriting `reminder_rule` and cancelling the existing pending reminder draft.
- **Evidence lines:**
  - `workflow.py:77-78`: `return re.sub(r"</(document|record|request)", r"< /\1", text)` (case-sensitive).
  - `workflow.py:280-281`: day/month regex without checking `when.year` (for the first two branches) or time/hearing context.
  - `workflow.py:306`: `clean = {"days_before": int(rule["days_before"]), ...}` (no non-negative/upper bound).
  - `workflow.py:407-415`: fuzzy word-overlap match followed by `session.store.cancel_action(old["body"]["action_id"], ...)`.
- **Smallest fix:** Do not allow `op="cancel"` from model output to call `store.cancel_action()` directly (mark the proposal as `needs_review` for human confirmation, or restrict automatic cancellation to trusted code paths like `stale_sources`). In `_adopt_hearing()`, require the full year to match in the cited court document (and restrict `_safe()` to `re.I`). In `_keep_rule()`, enforce `0 <= days_before <= 365` and validate `owner` against known matter actors, or require explicit `reminder_timing_policy` before replacing an existing rule.
- **Status:** confirmed by tracing.

---

#### 8. **MEDIUM** — `app.py` reveals lead-scoped `observe_changes()` decisions for `lawyer_private` documents to `team_internal` actors
- **Where:** [app.py](../../app.py#L67-L80), [ui.py](../../src/vaidh/ui.py#L149-L167)
- **Boundary broken / who is affected:** Visibility separation in the Streamlit app between the approving lead lawyer (`lawyer_private`) and `team_internal`-only team members.
- **Step-by-step input:**
  1. An update batch containing a `lawyer_private` document is delivered via "Deliver next update" (`ui.deliver_next()`).
  2. `ui.deliver_next()` runs `workflow.observe_changes()` as the approving lead lawyer (who holds `lawyer_private`) and stores the full `decisions` and `errors` lists in `st.session_state["update"]`.
  3. Switch the selector to a `team_internal` actor without `lawyer_private`. `show_update()` hides the document from the `st.success` line, but `if ui.internal(actor, matter):` (`app.py:77`) renders every `entry['change']`, `entry['decision']`, `entry['reason']`, and `out['errors']` — disclosing the `lawyer_private` document ID, version, and model-generated screening/review reason.
- **Evidence lines:**
  - `ui.py:160`: `lead = next(i for i, p in runner.people.items() if p["may_approve_story_sandbox_actions"])`
  - `app.py:77-80`:
    `if ui.internal(actor, matter):` ... `st.text(f"{entry['change']}: {entry['decision']} ({entry['reason']})")`
- **Smallest fix:** Filter `out["decisions"]` to only entries whose `entry["change"]` is in `readable` (and filter `out["errors"]` similarly or restrict them to actors matching the observer's visibility).
- **Status:** confirmed by tracing.

---

#### 9. **MEDIUM** — `Store.add_document()` supersedes documents based on untrusted text wording, ignores `org`/`matter` on `UPDATE`, runs after `INSERT OR IGNORE`, and leaks private doc IDs
- **Where:** [store.py](../../src/vaidh/store.py#L128-L141)
- **Boundary broken / who is affected:** Integrity of document currency/approval gating (`stale_sources()`), org/matter isolation, and `lawyer_private` document-ID confidentiality.
- **Step-by-step input:**
  1. A `client_message` (authority 1) contains `"this email does not supersede email-1"` (or an adversarial `"supersedes email-1"`). `re.findall(r"supersed(?:es|ing)\s+([\w-]+)", text, re.I)` matches `"email-1"`, marks `email-1` `'superseded'`, and blocks any approved action citing `email-1`.
  2. A `lawyer_private` document `priv-1:v1` (`kind="document"`) contains `"supersedes shared-1"`. `shared-1` is updated with `superseded_by="priv-1:v1"`, exposing the private document's ID and version to `matter_shared` actors in `app.py:107`, `runtime.py`, and `workflow.py`.
  3. The `UPDATE documents SET status='superseded', superseded_by=? WHERE doc_id=? AND version=?` lacks `AND org=? AND matter=?` (cross-org/cross-matter collision if `doc_id`+`version` match via `supersedes`), and still executes even when `INSERT OR IGNORE` skipped inserting a duplicate `(doc_id, version)`.
- **Evidence lines:**
  - `store.py:129`: `INSERT OR IGNORE INTO documents(...)` (return/`rowcount` ignored).
  - `store.py:134-137`: `for named in re.findall(r"supersed(?:es|ing)\s+([\w-]+)", text, re.I):` (no visibility check, matches negated mentions).
  - `store.py:139`: `UPDATE documents SET status='superseded', superseded_by=? WHERE doc_id=? AND version=?` (missing `AND org=? AND matter=?`).
- **Smallest fix:** Check `cursor.rowcount == 1` before running supersession. Add `AND org=? AND matter=?` to the `UPDATE`. Require `VISIBILITY.index(visibility) <= VISIBILITY.index(old["visibility"])` (or avoid storing a more-restricted `superseded_by` ID on a less-restricted row), and rely on trusted `supersedes` metadata (or reject negated `"not supersede"` matches) rather than raw regex scanning of untrusted text.
- **Status:** confirmed by tracing.

---

#### 10. **MEDIUM** — `memory._tombstones()` omits visibility checks, and `app.py` renders unfiltered `record_history`
- **Where:** [memory.py](../../src/vaidh/memory.py#L128-L156), [memory.py](../../src/vaidh/memory.py#L505), [store.py](../../src/vaidh/store.py#L32-L34), [app.py](../../app.py#L129-L130)
- **Boundary broken / who is affected:** Visibility separation between `lawyer_private` deletions and `matter_shared`/`team_internal` actors, plus lifecycle separation for historical/deleted record bodies in the UI.
- **Step-by-step input:**
  1. Lead lawyer deletes a `lawyer_private` fact via `memory.forget()`, creating a `lawyer_private` tombstone holding its quotes.
  2. A `matter_shared` actor calls `build_context(..., "summary")` or `remember()`. `_tombstones()` (`memory.py:128-130`) filters only on `org` and `matter` (not `visibility`), so the private tombstone ID enters the client's `summary["tombstones"]` (and invalidates their cached summary), `_redact()` replaces any matching words in the client's readable docs with `[deleted on request]`, and `_deleted()` emits `memory_rejected: deleted_on_request` — acting as a cross-visibility deletion/phrase oracle.
  3. In `app.py:130`, `matter_tab` calls `store.history(kind, row["id"])` without visibility checks (`record_history` has no `visibility` column). If a record's visibility was ever lowered by a trusted write (or a deleted fact is re-created under the same ID), all prior version bodies (including deleted/private ones) are displayed to any viewer of the current row.
- **Evidence lines:**
  - `memory.py:128-130`: `return [t for t in session.store.records("tombstone") if t["org"] == session.actor.org and t["matter"] in session.actor.matters]`
  - `store.py:32-34`: `record_history(seq, kind, id, version, status, body, sources, reason, at)` (no `visibility`).
  - `app.py:130`: `"body": h["body"]} for h in store.history(kind, row["id"])], expanded=False)`
- **Smallest fix:** In `memory._tombstones()`, filter with `session.actor.may_access(t["org"], t["matter"], t["visibility"])` (using `session.workspace.records("tombstone")`). Add a `visibility` column to `record_history` (or filter history entries in `Workspace.history()` by `visibility` and exclude `status == "deleted"` bodies from `app.py`).
- **Status:** confirmed by tracing.

---

#### 11. **MEDIUM** — Incomplete fix for Helium #7: `memory.repair()` inflates authority and preserves `court_confirmed` when repairing against lower-authority or mixed sources
- **Where:** [memory.py](../../src/vaidh/memory.py#L417-L425)
- **Boundary broken / who is affected:** Source-authority trust boundary inside memory (party assertion vs court-confirmed fact); affects downstream `workflow`/`memory` answers and conflict handling relying on `authority` and `kind`.
- **Step-by-step input:**
  1. A fact has two quotes: one from `client_message:v1` (authority 1) and one from `court_notice:v1` (authority 3). `court_notice:v1` is superseded by `court_notice:v2` (authority 3). `memory.repair()` runs. Line 418 sets `authority = authority(verdict["kind_of_source"])` = `3`, ignoring the low-authority quote retained in `kept`.
  2. Conversely, if a `court_confirmed` fact (authority 3) is repaired against a lower-authority replacement (`authority < 3`), line 418 sets `authority` to `1` while leaving `kind` as `"court_confirmed"`.
  3. If `verdict["change"] == "revised"` and `verdict["statement"]` is empty/whitespace, line 419 skips updating `statement` while line 423 still saves the old invalidated statement with `reason="source replaced: revised"`.
- **Evidence lines:**
  - `memory.py:417-419`:
    `kept = [q for q in body["quotes"] if _ref(q) not in old_refs]`
    `update = {**body, "quotes": kept + verdict["quotes"], "authority": authority(verdict["kind_of_source"])}`
    `if verdict["change"] == "revised" and str(verdict.get("statement") or "").strip():`
- **Smallest fix:** Compute `level = min(authority(source_kind) for all quotes in kept + verdict["quotes"])`, downgrade `kind = "assertion"` when `kind == "court_confirmed" and level < 3`, and mark the fact `stale` (instead of saving as `"revised"`) when `verdict["change"] == "revised"` and `statement` is blank.
- **Status:** confirmed by tracing.

---

#### 12. **LOW** — `llm.complete()` truncates HTTP error bodies before scrubbing the API key
- **Where:** [llm.py](../../src/vaidh/llm.py#L121), [llm.py](../../src/vaidh/llm.py#L149-L157), [runtime.py](../../src/vaidh/runtime.py#L92), [app.py](../../app.py#L24)
- **Boundary broken / who is affected:** API key confidentiality boundary; leaks a partial API key into `state/api_usage.jsonl`, the SQLite `trace` table, and `st.error()` if an upstream HTTP error echoes the key straddling byte 1500.
- **Step-by-step input:**
  1. Provider returns HTTP 400/401/429/500 with a body containing the bearer API key starting around character 1485–1499.
  2. `error.read().decode(errors='replace')[:1500]` cuts the key before `self._scrub(...)` runs.
  3. `text.replace(key, "<key>")` fails to match the truncated prefix, and the partial key is persisted by `self._log(None, last)`, stored in `trace` by `runtime.py:92`, and shown in `app.py:24`.
- **Evidence lines:**
  - `llm.py:121`: `last = f"HTTP {error.code}: {self._scrub(error.read().decode(errors='replace')[:1500])}"`
  - `llm.py:149-151`: `key = os.environ.get(self.profile.key_env or "", ""); return text.replace(key, "<key>") if len(key) > 6 else text`
- **Smallest fix:** Read and call `self._scrub(...)` before slicing `[:1500]`: `self._scrub(error.read().decode(errors='replace'))[:1500]`.
- **Status:** confirmed by tracing.

---

### Prior-review fix check (not repeated as findings)
- **Codex #1 (visibility downgrade on overwrite):** Fixed in `store.py:381-383` (`most_restricted(visibility, existing["visibility"])`). Minor note: `Workspace.put` does not check `existing["matter"] == matter`, so a multi-matter actor overwriting a record with `matter=None` moves it to `actor.matters[0]`.
- **Codex #2 (cancelled action recommitted):** **Incomplete** — see Finding 6.
- **Codex #3 (lost tool call on crash):** Fixed via `store.reserve_call` before tool invocation (`runtime.py:115`, `store.py:308`).
- **Codex #4 (parallel model budget overrun):** Fixed via atomic `reserve_call` / `extend_call` inside `BEGIN IMMEDIATE` (`runtime.py:81, 89`, `store.py:308-323`).
- **Helium #2 (`judge_claims` cross-claim tags):** Mostly fixed (`research.py:905`), though regex-scraping `^(S\d+) ` from rendered text can still match a spoofed line starting with `S1 ` inside an unescaped `<client_document>` block; returning the emitted tag set directly from `_claim_block` closes it.
- **Helium #3 (`_verify` truncation & `_outcome_only`):** Fixed (`research.py:617` truncates to `[:3]` before verification; `appeal|petition|suit` removed from `reports_result`).
- **Helium #6 (`judge_claims` dropping passages):** Fixed (`research.py:926, 933`).
- **Helium #7 (`_fact` authority inflation & blank `repair`):** Fixed in `_fact()` (`memory.py:249`), **incomplete** in `repair()` — see Finding 11.
- **Helium #10 (`optimiser.guard` / `_answers`):** Comma/`instead`/`but` negation split is fixed (`optimiser.py:100`), though `_answers()` (`optimiser.py:68-80`) still omits `contains`/`excludes` check values, single-word IDs without `[\d_-]`, and sentence-initial names with other verbs, and the split regex misses em-dash `—`.

Additional note (`needs validation`): `ui.saved_investigations()` (`ui.py:259-269`) gates saved runs from `results/raw/investigation/*/*.json` only on `internal(actor, matter)` without comparing `actor.visibility` against the saved run's `actor_id` visibility; whether any saved run contains `lawyer_private` excerpts depends on the external `research/questions.jsonl` data pack.

---

### Boundaries checked and found sound
- **Scoring-answer isolation (`data.py`, `evaluation/runs.py`, `optimiser.py`):** `vaidh.data.path()` refuses `expected.json` and `reference_evidence.json`; only `evaluation/scoring.py` and `evaluation/research_score.py` read them. `cached_run()` strips `checks` before passing `agent_case` to `run_case()`, and `optimiser._evaluate()` strips expected check values via `_hide_value()` before calling the proposer. No scoring-file read exists in agent, UI, or optimiser code.
- **Atomic single-commit action execution (within one org/matter):** `store.execute_action()` re-evaluates `check_action()` (approval, source currency, `can_execute`) inside `BEGIN IMMEDIATE` and writes the effect row, `ledger` row (`action_id UNIQUE`), and `actions.status='committed'` atomically; retries return `already_committed`.
- **Streamlit output rendering (`app.py`):** All untrusted document text, model answers, sources, and trace fields are rendered with `st.text`, `st.json`, `st.caption`, or `st.dataframe`, never `unsafe_allow_html=True` or `st.markdown` (the only `st.markdown` call at `app.py:248` displays the local generated `results/SUMMARY.md`).
- **Local-only binding & no hardcoded keys (`.streamlit/config.toml`, `config.py`, `.env.example`, `.gitignore`):** Streamlit binds to `localhost` with `gatherUsageStats = false`; `.env` and `state/` are gitignored; no hardcoded API keys exist in source; `LLM.settings()` and `LLM._log()` exclude keys and prompts.
- **Safe deserialization & command execution (`data.py`, `retrieval.py`, `story.py`, `common_adapter.py`):** All `np.load` calls pass `allow_pickle=False`; no `pickle`, `eval()`, `exec()`, or `shell=True` subprocess calls exist in the reviewed code.
- **Per-actor UI history/research/trace scoping (`ui.py`):** `ui.history()`, `ui.last_research()`, and `ui.timeline()` are keyed per `actor_id` and bounded to that actor's recorded scopes (`ui:scopes:{actor_id}`).
- **Summary cache visibility key (`memory.py:506, 512`):** `_summary_context()` keys cached summaries by `f"{matter}|{'+'.join(sorted(session.actor.visibility))}"`, preventing a restricted summary from serving a lower-visibility actor (note: omitting `org` can only cause a `PolicyError` collision across orgs with identical matter IDs, not a read leak).
- **Exact-span quote binding (`research.py`):** Model output cites only `S<n>` sentence tags, which `evidence()` maps deterministically back to exact `clean_v1` or client-document character slices.
