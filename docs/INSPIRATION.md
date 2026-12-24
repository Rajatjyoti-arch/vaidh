# Ideas studied and where they are used

No source code was copied from these projects. Ideas marked *adopted* were built after reading the project;
*confirms* means our design already worked this way and the project supports the choice.

| Project | Idea | Status here |
|---|---|---|
| [ACE](https://github.com/ace-agent/ace) (Apache-2.0) | Small local edits, because repeated rewriting erodes detail ("context collapse") | Adopted: `optimiser.py` adds or replaces one line |
| ACE | Helpful/harmful counters on saved strategies | Adopted: `memory.rate_lesson`, harmful lessons retire |
| [Harness^2](https://github.com/google-research/harness2) (Apache-2.0, [paper](https://arxiv.org/abs/2610.14224)) | Propose, probe, compose: independent edits are tested side by side and combined from their behavioural contrast | Adopted: `optimiser.py`. Differences: one instruction rather than a whole harness, labelled development cases, and any regression or safety failure is rejected |
| Harness^2 | Keeping the base unchanged is a valid outcome | Adopted: `keep_base` |
| [GEPA](https://github.com/gepa-ai/gepa) (MIT) | Reflect on full traces; accept only a strict improvement | Confirms; ours also rejects any regression or safety failure |
| [Graphiti](https://github.com/getzep/graphiti) (Apache-2.0) | Old facts are invalidated, not erased, and trace to raw source | Confirms; ours also ranks source authority, so newer is not always stronger |
| [PaperQA](https://github.com/Future-House/paper-qa) (Apache-2.0) | Per-passage relevance scoring by a model; explicit "cannot answer" | Abstention confirmed; per-passage scoring rejected as too many calls for a free quota |
| [tau-bench](https://github.com/sierra-research/tau2-bench) (MIT) | Judge an agent by final database state; repeat trials | Confirms `state_checks` and all-three success |
| [DBOS](https://github.com/dbos-inc/dbos-transact-py) (MIT), [Amplio](https://github.com/google-deepmind/amplio) | Persist to a database first so a crash can resume | Confirms SQLite store and action ledger |
| [DeepSeek Harness](https://github.com/deepseek-ai/deepseek-harness) (MIT) | Everything is a plugin | Not adopted: one application, few tools |
| [Anthropic, long-running harnesses](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents) | Structured handoff between sessions; separate evaluator | Confirms saved-state context after restart and an independent judge model |

## Review methods used

- [Cloudflare security-audit skill](https://github.com/cloudflare/security-audit-skill): attack classes and evidence rules for a
  focused, source-only audit.
- [ponytail](https://github.com/DietrichGebert/ponytail) (MIT): quality audit, smallest complete fix, delete before adding.

- [gstack](https://github.com/garrytan/gstack) (MIT): `test-audit` takes functions away to find tests that prove nothing; adopted as `scripts/knockout.py`, written from
  scratch. `eval-plan` asks for predictions, decisions and stop rules before a measurement; adopted as `experiments/sealed/PLAN.md`.
- [pstack](https://github.com/cursor/plugins/tree/main/pstack) (MIT): a finding counts only when a run proves it; subtract before you add; a log of every attempt with its evidence
  (`docs/DECISIONS.md`).
- [Elephant-Goldfish Model](https://github.com/google/elephant-goldfish-model) (Apache-2.0): whoever wrote something cannot see its gaps, so readers without any of the
  history check the documents against the code and the plan of a measurement against the programs that carry it out. Done before `freeze-9`.
- [Matt Pocock's skills](https://github.com/mattpocock/skills) (MIT): review along two separate axes, the standards of the code and what was asked for; a module should hide much behind
  little, which led to `checks.py` and `dates.py`.

## Research that shapes our hypotheses

- [Towards a Science of Scaling Agent Systems](https://arxiv.org/abs/2512.08296): extra agents tend to have negative
  returns once a single agent exceeds about 45% accuracy, and hurt on strictly sequential work. Hypothesis: on the
  common cases the single agent is hard to beat, and gains must come from verification rather than more agents.
- [Freehand](https://github.com/microsoft/FreeHand): its authors report minimal harnesses win with frontier models while
  structured harnesses still help weaker ones. Our main model is small, so this points the other way. Our data decides.
- [Do Proactive Agents Need an LLM to Decide When to Act?](https://arxiv.org/abs/2605.30152): a small non-LLM trigger cut false
  alarms. This supports the code-first materiality gate in the adaptive workflow.

## The author's own earlier projects

- **verity**: exact-quote checking, conflict handling, blind scoring protocol.
- **agentic-harness** (Rust): effects only through a policy decision, stop reasons, typed events.
- **Aquanex** (team project): approvals bound to an exact payload hash, permission filter before retrieval.
