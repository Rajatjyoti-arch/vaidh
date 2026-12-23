## Findings

1. **Medium — Private memory can flow into a team-visible artifact**  
   **Location:** [workflow.py](../../src/vaidh/workflow.py:572) and [memory.py](../../src/vaidh/memory.py:549)

   **Boundary and affected people:** A lawyer-private memory record can reach an artifact visible to other team members, crossing the visibility boundary between the lawyer and the rest of the matter team.

   **Concrete path:** A lawyer whose actor visibility includes `lawyer_private` asks for a general matter summary. `memory.build_context(..., "structured", ...)` includes that lawyer’s readable private facts. Workflow inserts the returned text into the model context as `recalled_memory`, but does not raise the context’s tracked visibility. If the model includes a private fact in its summary, workflow saves that summary as an artifact at `team_internal` visibility. Another team member who can read team-internal artifacts can then read it.

   **Evidence:** `memory.py:549–550` builds structured context from readable facts without tracking their visibility; `workflow.py:572` takes only the context text; `workflow.py:186–187` appends recalled memory without updating visibility; `workflow.py:649–655` saves the resulting body at a visibility derived from the other context, with a `team_internal` minimum.

   **Smallest fix:** Carry the strictest visibility of every context item into workflow artifact creation, or exclude lawyer-private facts from general workflow context unless the resulting artifact remains lawyer-private.

   **Status:** needs validation — the source establishes the private input and weaker artifact label; a bounded model-output check would establish whether the private wording is copied into the saved artifact.

2. **Medium — Model output can directly cause unrequested persistent writes**  
   **Location:** [orchestration.py](../../src/vaidh/orchestration.py:180) and [runtime.py](../../src/vaidh/runtime.py:113)

   **Boundary and affected people:** Untrusted document text can induce the agent to write matter memory or artifacts under the current actor’s authority, affecting other people who rely on those records. The exact action is not bound to the person’s request.

   **Concrete path:** A matter document contains an instruction to overwrite a memory key. A person asks an unrelated question that causes orchestration to include the document in model context. If the model returns a `write_memory` tool call, orchestration passes its name and arguments to `Session.tool`; the dispatcher runs the registered tool. The handler checks workspace permissions and source visibility, but does not check whether the trusted request authorized that write. The model can therefore persist attacker-influenced state despite the prompt’s instruction to treat document text as data.

   **Evidence:** `orchestration.py:219–240` accepts model-produced tool calls and dispatches them; `runtime.py:113–138` runs available tools; `runtime.py:210–212` routes `write_memory` to `Workspace.put`. The policy prompt is guidance, while these are the write path’s deterministic controls.

   **Smallest fix:** Gate persistent writes against trusted user intent, or keep model-generated writes as proposals until the user approves the exact record and contents.

   **Status:** needs validation — the code path to the persistent sink is direct; a model-mediated check is needed to establish the injection behavior without executing the repository.

## Boundaries checked and found sound

- `Workspace` filters document and record reads by organization, matter, and visibility; actor-specific UI histories and trace scopes are also filtered.
- Record updates preserve the existing record’s visibility, so the earlier overwrite downgrade is fixed.
- Action execution rechecks the exact payload and sources and their currency inside a transaction; effects and receipts commit together, and the ledger prevents duplicate commits across retries. Cancellation revokes matching approvals.
- In the reviewed agent paths, benchmark fact keys are schema labels rather than scoring answers. I found no path sending expected answers to the agent or optimiser.
- The LLM client puts API keys in the authorization header and scrubs the exact key from provider error text before recording it. I found no source path that inserts the key into prompts or traces.