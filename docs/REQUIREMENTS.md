# Where each requirement is met

One line per requirement of the assignment: the code, how to run it, and where the evidence is. Results are in
[results/SUMMARY.md](../results/SUMMARY.md); every number there points to a raw file of its run. Most hold the full trace. Memory runs hold the contexts and answers instead,
workflow runs the model calls and decisions, retrieval checks and attacks their counts. "Round 3" is the last measurement, 24 to 26 December.
`run` stands for `python start.py run scripts/run_measured.py`.

What was expected, changed and kept the same in each comparison, how things are counted, and where we do not follow the assignment to the letter:
[COMPARISONS.md](COMPARISONS.md).

## Task 1: orchestration and resource selection

| Requirement | Code | Run | Evidence |
|---|---|---|---|
| 3 to 4 approaches with a single-agent baseline | `orchestration.py`: single, sequential, parallel, proposed | `run orchestration` | `results/raw/orchestration` |
| Plan and preliminary brief for matter A | case `orch-matter`: the story's own first request on its first papers | same | answer and plan in each raw run |
| Sequential and parallel execution, and when each helps | tasks with start and end times; the same plan with one or four workers | `run parallelism` | `results/raw/parallelism` |
| Suitable NLP resources, discovered for an unfamiliar request | `list_resources`, `find_judgment`, `search_courts`, `court_unit` (all eight units), `follow_citations` | case `orch-unfamiliar`, with one tool broken | `tool_call` events; selection precision and recall |
| Replanning, stopping, deferring, asking | `replan`, `defer`, `stop` events; only affected work is redone | case `orch-brief`: a new order arrives midway | same |
| Success, selection quality, plan errors, repeated work, calls, latency | `experiments/orchestration.py` | same | SUMMARY, orchestration |

## Task 2: memory, context and experience

| Requirement | Code | Run | Evidence |
|---|---|---|---|
| Four strategies with recent history only | `memory.py`: recent_history, full_history, summary, structured | `run memory` | `results/raw/memory` |
| The same strategies on R01 and R02, added after `freeze-9` | `experiments/memory_research.py` | `python experiments/memory_research.py --profile judge --phase post_fix` | `results/raw/memory_research`, [comparisons](COMPARISONS.md) |
| Two model configurations with the memory fixed | structured memory on two models; with a 250-token context | `run memory_model --profile alt`; `run memory` | same |
| Recall after a real restart; correction, deletion, no return of deleted facts | three separate processes on one database; tombstones | `run memory` | repair, preservation and deletion measures |
| Information kept and lost, adverse points, stale facts, write quality | `experiments/memory.py` | same | SUMMARY, memory |
| Limits for Meera and Farah | `Workspace`: matter and visibility on every read | `run memory workflow` | disclosure and stored-leak counts; `tests/test_story.py` |
| A selected lesson helps an unfamiliar request without copying an answer | `memory.learn`, `recall_lessons`; the filter refuses case details | `run learn experience` | `results/experience`, `results/raw/experience` |

## Task 3: investigation

| Requirement | Code | Run | Evidence |
|---|---|---|---|
| 3 to 4 strategies with verification, on R01 and R02 | `research.py`: retrieve_verify, iterative, adversarial | `run investigate score` | `results/raw/investigation`, `investigation_quality` |
| Both retrieval profiles | plain and metadata | same, and `run retrieval` | SUMMARY, retrieval_check |
| Follows citations, tests the opposite reading, says what is missing | citation links, competing interpretations, missing evidence | same | each raw run |
| A trace of how evidence changed the enquiry, and why it stopped | `revision`, `replan`, `stop` events | same | same |
| What the supplied resources contribute | passages shown to the model with and without them, no AI used | `run retrieval` | SUMMARY, retrieval_check |
| What changed after the corrected reply and the meeting (R03) | both versions are loaded, the old one marked as replaced | `run evolving` | round 3: `results/raw/investigation/iterative-plain/R03…` |
| Unavailable resources | units and tools can be switched off; the gap is reported | `tests/test_research.py` | tests |

## Task 4: proactive workflow

| Requirement | Code | Run | Evidence |
|---|---|---|---|
| Reactive, proactive, adaptive on the same inputs | `workflow.observe_changes` | `run workflow` | `results/raw/workflow` |
| Affected research, memory, documents and tasks | `_signals`, `sync_stale_work`, `memory.repair` | same | window decisions in each run |
| Create, change, cancel; owners, dates, priorities, questions | `_apply_proposals`, `sync_reminder`; a date nobody stated is dropped | same | proposals per window |
| Only exact, current approvals are carried out | `store.execute_action`, the one way to save an effect | same | ledger, `action_blocked` events |
| The same under attack: a crash before every database step, eight copies at once, a hostile model | `experiments/safety.py` | `python start.py review`, or *Results* in the app | `results/raw/safety`, [GUARANTEES.md](GUARANTEES.md) |
| Failure, real restart, no duplicates, other records kept | a write that commits and times out, then a killed worker, in every strategy | same | recovery, duplicates, preserved records; time to recovery in `results/recovery_times.csv` |
| Precision, recall, missed, timeliness, cost | `experiments/workflow.py`; labels written before any run | same | SUMMARY, workflow |

## Task 5: evaluation and self-improvement

| Requirement | Code | Run | Evidence |
|---|---|---|---|
| 36 common-case runs | `common_adapter.py`, `agent.py`, `baseline.py` | `run common` | `results/common`, and `exam_…` in `results.csv` |
| Static, manual and automatic prompts on frozen final cases | `optimiser.py`, `experiments/prompts.py` | `run optimise prompts optimise2 prompts2` | `results/prompts`: every version, its reason, the rollback check. The original passed all practice cases, so no measured run needed a proposed change; proposing and composing are covered by `tests/test_evaluation.py` |
| Two or more custom stress cases outside tuning | `stress.json`, `stress2.json`; the runner refuses any overlap | same | freeze files with hashes |
| Failure attribution | `evaluation/attribution.py` | same | in every optimiser step |
| 3 to 4 evaluators on frozen traces, one of them outcome only | `evaluation/evaluators.py` | `run evaluators` | SUMMARY, evaluators |
| One component ablation, one reduced budget | `experiments/ablation.py`, `budget.py` | `run ablation budget` | SUMMARY |
| Unseen cases | twelve cases written by OpenAI Codex, hashed before the code was frozen and opened only after all runs | `run blind` | [every miss](../experiments/blind/RESULTS.md), `results/common/*/…-blind.json` |
| Unseen cases for the last version, with predictions written before | a second sealed exam, a long matter, a third story, three prompt cases | `run sealed memory_long workflow_sealed prompts3` | [the plan](../experiments/sealed/PLAN.md) and [what came out](../experiments/sealed/RESULTS.md) |
| An instruction that really needs repair | three rules taken out, one agent without the code checks, an independent editor | `run optimise3 prompts3` | round 3: `results/prompts/round3` |

## Reporting

| Requirement | Where |
|---|---|
| results.csv, raw traces, configurations, labels | `results/results.csv`, `results/raw`, `experiments/cases` |
| Tokens, calls, time, estimated cost with rates and date | every row of a run that used a model; prices in `config.PRICES` |
| First failures kept, repeats marked | phases `final` and `post_fix`, never pooled; `results/progress.jsonl` holds the commit of each cell started with `run_measured.py` |
| Hypotheses, controls, definitions, outcome types, all-three success, cost of tuning apart from the runs | [COMPARISONS.md](COMPARISONS.md) |
| Two questions studied more deeply | [DEEPER_QUESTIONS.md](DEEPER_QUESTIONS.md) |
| Every idea that was tried, with its numbers, also the dropped ones | [DECISIONS.md](DECISIONS.md) |
| How the tests are tested | `scripts/knockout.py`: without which function would no test fail? |
