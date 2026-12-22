## Findings

1. **Restricted records can be downgraded when overwritten** — [store.py](src/vaidh/store.py:351)

   **Sequence:** An actor who can read a `lawyer_private` record writes a replacement with the same kind and ID, using `visibility="matter_shared"` and no restricted source refs. `Workspace.put` checks that the actor may read the old record, then only derives visibility from the new source refs.

   **Wrong outcome:** The replacement is stored as matter shared. Any restricted content included in its body becomes visible to actors who could not read the old record.

   **Smallest fix:** Include the existing record’s visibility when computing the new visibility, so updates cannot lower it.

2. **A cancelled action can be recommitted with its old approval** — [store.py](src/vaidh/store.py:190)

   **Sequence:** An action is approved, then `cancel_action` marks it cancelled. A later `propose_action` with the same action ID, payload, and sources uses `INSERT OR REPLACE` to reset it to pending. `check_action` then finds the original exact approval.

   **Wrong outcome:** The cancelled effect can commit without a new approval.

   **Smallest fix:** Make cancellation terminal for an action ID, or revoke approvals when cancelling and require a fresh approval before re-proposal.

3. **A killed worker can lose a committed tool call from usage totals** — [runtime.py](src/vaidh/runtime.py:108)

   **Sequence:** `apply_action` commits the effect, then `_fire(..., "commit_then_timeout_once")` persists the fired fault and exits the worker with `os._exit(75)`. `Session.tool` records usage only after the tool returns or raises.

   **Wrong outcome:** The effect and fault survive in SQLite, but the tool call is absent from durable usage totals. Restarted benchmark results undercount tool usage.

   **Smallest fix:** Persist the tool-call count before invoking the tool, keyed by a call ID so retries/restarts cannot count it twice.

4. **Parallel model calls can exceed the session budget** — [runtime.py](src/vaidh/runtime.py:71)

   **Sequence:** Two parallel tasks call `Session.ask` when one model call remains. Both read the same remaining count before either persists usage, then both invoke the model.

   **Wrong outcome:** The configured model-call limit is exceeded, making capped experiment runs incomparable.

   **Smallest fix:** Atomically reserve call capacity before invoking the model, then reconcile the reservation with actual attempts.

## Areas traced

The action commit path rechecks approval and source currency inside the transaction, and ledger uniqueness plus intent/payload matching prevent repeated equivalent effects from committing twice. `Workspace` filters document and record reads by actor access; I found no concrete cross-matter read leak in those paths.

I found no verified benchmark-answer hardcoding in the reviewed modules. `common_adapter.py`’s fixed fact names are output-schema keys, not case answers.