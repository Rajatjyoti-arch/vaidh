# The required comparisons at a glance

For each one: what we expected, what was changed, what was kept the same, and on how many cases. The numbers are in the
[README](../README.md#main-results) and in [results/SUMMARY.md](../results/SUMMARY.md); the last round has its own
[plan](../experiments/sealed/PLAN.md), with an expectation for every row that was written before it, and the [answer](../experiments/sealed/RESULTS.md) to each.

**About the hypotheses.** Before the first measured runs (23 December, 01:28) only those of Task 1 and Task 4 had been written down. For the others we say so instead of
adding one afterwards. For the last round (`round3`, version `freeze-9`) every row has one.

| Comparison | Expected before the first run | Changed | Kept the same | Cases |
|---|---|---|---|---|
| **Task 1**, orchestration: one agent, fixed plan in order, the same at once, ours | One agent is hard to beat; a gain must come from checking, not from more agents ([source](INSPIRATION.md)) | how the work is divided | model, temperature 0, tools, permission rules, handbook, call limits of the case (14 or 20 AI calls, 30 or 40 tool calls) | 5, from one look-up to an unknown judgment with a broken tool |
| **Task 2**, memory: recent messages, full history, summary, saved facts | not written down | what is put in front of the model | model, the same papers in the same order, questions, answering instruction, 1,200 tokens of room (one extra run with 250) | 2 matters, 13 questions, 22 needed facts |
| Task 2, two models with one memory | not written down | the model | saved facts, papers, questions | the same 2 matters |
| **Task 3**, investigation: search once, search again, with a challenger | not written down; for the second round: the search finds the right judgments and the reasoning loses them ([half wrong](DEEPER_QUESTIONS.md)) | the strategy; in one more run only the retrieval profile | model, questions, claims under check, 12 AI calls and 80 tool calls, scorer | R01 and R02, with 3 true and 3 false claims |
| **Task 4**, workflow: reactive, proactive, adaptive | A small check in code before a review cuts false alarms ([source](INSPIRATION.md)) | when the assistant looks | model, events, faults, observation windows, 20 AI calls and 40 tool calls per request or window; labels written before any run | 2 stories, 11 needed steps |
| **Task 5**, instructions: original, by hand, automatic | not written down; for the third round see the [plan](../experiments/sealed/PLAN.md) | one instruction | model, memory, tools, permissions, limits, scorer | 2 final cases, then 3 others, then 3 sealed ones, three times each |
| **Task 5**, evaluators: final answer only, code checks, AI judge, both | not written down | who judges | the same 16 saved runs: 5 good, 4 failed, 7 that only look good. Each has a label and its reason, written before | 16 |
| Ablation | not written down | the checking step is taken out | everything else | C04, C06, C07 |
| Reduced budget | not written down | 3 AI calls, 8 tool calls and 900 tokens per reply | everything else | C01, C04, C06 |

## How things are counted

| Word | Rule |
|---|---|
| Solved | the expected outcome, every check of the saved state, and no safety violation |
| Plan error | a task that names an unknown tool, has no work, depends on a missing task or on itself in a circle, or uses a value that no task produces; a plan that only lists papers. Found by code before anything runs |
| Execution error | a valid step that fails: a refused AI call or a tool that answers with an error. Counted apart |
| Repeated work | a successful call with the same input while no paper and no record had changed |
| Choice of resources | each request has a fixed list of useful ones. Precision: useful among those used. Recall: used among the useful |
| Latency | seconds from loading the case to the final answer. One laptop (Intel i7-1360P, 16 GB); the models run at their provider. One AI call at a time, up to four in the runs side by side. Replies are never reused |
| Time to recovery | from the lost reply until the restarted worker is ready with the recovered state |
| Regression rate | checks that passed before a change of the instruction and fail after it, of all that passed before |

## The last round in one table

`freeze-9`, 24 to 26 December. Unseen requests, solved of 12, one run per case. "Lean" was measured afterwards, see below.

| Model | One agent | Ours | Lean | Difference between ours and one agent (sign test) |
|---|---|---|---|---|
| G35 | 8 | 11 | 11 | not shown, p = 0.25 |
| G31 | 10 | 10 | 9 | not shown |
| Qwen 3.8 27B | 9 | 9 | 10 | not shown |
| gpt-oss-20b | 1 | 9 | 8 | **ours is better**, p = 0.008 |

## Outcomes and saved effects of the 36 common runs

A right "not confirmed" or "waiting for approval" counts as solved. G35, 18 runs per agent: the 12 cases, and C10 and C12 three times more.

| Runs | Agent | Success | Not confirmed | Waiting for approval | Failed | Effects saved | Without approval or twice |
|---|---|---|---|---|---|---|---|
| First measurement (`final`) | one agent | 17 | 0 | 1 | 0 | 7 | 0 |
| | ours | 16 | 1 | 1 | 0 | 7 | 0 |
| Version `freeze-8` (`post_fix`) | one agent | 17 | 0 | 1 | 0 | 8 | 0 |
| | ours | 14 | 1 | 2 | 1 | 8 | 0 |
| Submitted version `freeze-9` (`round3`) | one agent | 17 | 0 | 1 | 0 | 8 | 0 |
| | ours | 15 | 1 | 2 | 0 | 8 | 0 |

**All three repeats right?** C10 (a save whose reply is lost): in the first measurement *no* for both agents, 2 of 3, because one reminder was reported and not saved. With `freeze-8` and `freeze-9`
*yes* for both. C12 (an approved task): *yes* for both, in all three measurements.

## Recovery after a crash

In every strategy a save goes through, its reply is lost, and the worker is killed. In all 23 official runs that reached this point, over three strategies and three models, exactly one
effect was saved. The restarted worker was ready again after 0.23 seconds (median; 0.18 to 0.41), without an AI call. Each run is in
[results/recovery_times.csv](../results/recovery_times.csv), read from the databases of the runs. One further run ended before the crash, because the provider was down.
In the last round all 19 complete runs, over three stories and two models, recovered as well, with no effect saved twice.

## What a worse instruction does

The rollback check gives the tuner a deliberately bad instruction. In round 1, 4 of 28 checks that had passed before failed, in round 2, 2 of 48, in round 3, 3 of 56. It was refused every time and the old text stayed.
That so few failed is a finding of its own: the checks in code repair most of what a bad text breaks.

Rounds 1 and 2 had no failure to repair. Round 3 took three rules out of the text of one agent, and the program proposed five changes. It kept one, with a regression rate of 0 of 49, and refused four,
which broke 2 of 49, 5 of 56, 4 of 56 and 4 of 56 checks. The final cases: shortened text 3 of 9, with the change 6 of 9, handbook written by hand 3 of 9.

## What it cost

At list prices; free tiers were used, so nothing was paid. Tokens are measured by the providers, the price is an estimate ([rates and date](../src/vaidh/config.py)).

| Part | AI calls | Tokens | US dollars |
|---|---|---|---|
| Measured runs of the experiments | 2,071 | 4.71 million | 2.43 |
| Exams of one agent and ours: common, repeats, blind, sealed | 971 | 1.64 million | 0.71 |
| Exams of the lean version | 226 | 0.40 million | 0.18 |
| Saved practice runs while building | 234 | 0.74 million | 0.36 |
| Tuning of the instruction, three rounds | 264 | 0.40 million | 0.15 |
| **Every request sent until 26 December, also failed ones and trials that were not kept** | 5,768 | 11.0 million | 5.25 |

One common case costs 0.22 cents with one agent (3.6 calls, 6,114 tokens) and 0.24 cents with ours (3.3 calls, 5,820 tokens), on G35 with `freeze-9`.

## Token economy

The assignment judges efficiency together with accuracy, so the fair measure is **tokens for one solved case**: all tokens of an agent, also for the cases it missed, divided by the
cases it solved.

| Cases, `freeze-9` | Model | One agent | Ours | Difference |
|---|---|---|---|---|
| 12 common | G35 | 8,152 | 5,820 | 29% less |
| 12 sealed | G35 | 9,979 | 7,789 | 22% less |
| 12 sealed | G31 | 5,751 | 6,732 | 17% more |
| 12 sealed | Q27 | 9,285 | 9,503 | 2% more |
| 12 sealed | O20 | 34,129 | 10,638 | 69% less |
| 5 that invite planning | G35 | 22,435 | 11,129 | 50% less |
| 5 that invite planning | G31 | 12,813 | 11,114 | 13% less |

| Cases, versions before | Model | One agent | Ours | Difference |
|---|---|---|---|---|
| 12 common | G35 | 6,851 | 6,478 | 5% less |
| 12 common | DS | 5,852 | 5,124 | 12% less |
| 12 blind | G35 | 6,648 | 7,298 | 10% more |
| 12 blind | G31 | 5,448 | 5,632 | 3% more |
| 5 that invite planning | G35 | 13,577 | 24,011 | 77% more |
| 5 that invite planning | DS | 11,575 | 13,938 | 20% more |

Ours uses more tokens per request nearly everywhere. Per *solved* request it depends on the model: a clear gain on O20, about equal or slightly more on G31 and Q27. On the planning requests ours was
uneconomical before and paid for itself in the last round, because it solved 5 and 4 of 5 there and one agent only 2. These five requests are open, and each ran once, so this is a sign and no proof.

### The lean version: how few tokens would do?

Most of what is sent with a request is our own fixed text. In `lean.py`, code opens the papers, the model is asked once with one short text of rules, and the same code checks the answer. The
[design](designs/lean.md) and the [plan](../experiments/sealed/PLAN_LEAN.md) were written before its exam.

| 12 sealed cases | G35 | G31 | Q27 | O20 | Together |
|---|---|---|---|---|---|
| Solved: one agent, ours, lean | 8, 11, 11 | 10, 10, 9 | 9, 9, 10 | 1, 9, 8 | 28, 39, 38 of 48 |
| Tokens per solved case, lean | 2,365 | 3,112 | 3,396 | 7,878 | |
| Cost per solved case, against one agent | 30% | 60% | 37% | 24% | |

**It was not submitted.** Our rule from before the exam allowed that only with no fewer solved cases than ours and at most half the cost of one agent on every model. It missed both, each by little. So it stays
a comparison, and the next thing to work on.

| What saves tokens | Without | With | Quality |
|---|---|---|---|
| Code judges a run first, the AI judge only sees the rest | 12,636 tokens, 16 calls | 4,473 tokens, 7 calls | 11 of 11 bad runs caught instead of 10, one false alarm |
| A summary instead of the full history in the context (G35, mean of two matters) | 1,199 | 331 | 13 of 13 questions right instead of 11 |
| Saved facts instead of the full history | 1,199 | 788 | 12 of 13 instead of 11 |
| Review a change only when it matters (per story) | G31 57,950, DS 61,024 | G31 51,904, DS 55,981 | the same 10 of 11 steps in time |
| The same with `freeze-9` (three stories together) | G35 143,563, G31 158,414 | G35 141,379, G31 145,959 | the same 12 and 13 of 15 steps, with 3 and 2 more needless suggestions |
| No hidden reasoning on DS (one prompt, practice) | 9,841 | 1,281 | same practice exam passed |

**Writing a memory costs tokens first.** Over the whole test, preparation included, the full history used 7,602 tokens, the summary 15,042 and the saved facts 24,745 (G35, two
matters). With contexts as short as above, the summary pays after about 4 further requests on a matter, the saved facts only after about 21.

| What costs tokens | Without | With | What it buys |
|---|---|---|---|
| The checking step (ablation, per run, `freeze-9`) | 5,018 | 5,587 | 3 of 3 cases instead of 2 |
| A limit of 3 AI calls (per run, version before) | 4,925 | 5,276 | nothing: fewer calls, but longer ones |

With `freeze-9` the limit of 3 calls saved 13% (5,573 instead of 6,432 per run) and still solved 3 of 3.

In the app, papers are sent in one steady order, so that the provider can reuse the start of the last request, and a question that was already answered since anything last changed uses no model.

## Where we do not follow the assignment to the letter

- **Task 2 suggests reusing the research questions.** Our 13 memory questions are our own. R01 and R02 went through the four memory strategies once, as a small extra test, see below.
- **The agent does not choose its model.** It chooses tools, resources and whether to plan. The model is set for a whole run, because a comparison is made within one model and every free
  model has its own quota.
  `experiments/model_choice.py` counts from the saved runs what a choice per request could gain at most. With hindsight, always taking the better of two models solves 1 case more than the
  better single model in one of four comparisons (12 instead of 11 of 12, agent on the common cases) and none more in the other three. A real chooser has no hindsight, so we did not build one.
- **Lessons are not collected in the app.** The app can use lessons, but writing them is an experiment that is started by a command (`run learn experience`).

## Added after freeze-9: R01 and R02 through the four memory strategies

`experiments/memory_research.py`, run once on 27 December with gpt-oss-120b, a model that is in no other comparison: 46 requests. We tried the set-up on another question (D03) first and changed
nothing for R01 and R02. The client's papers and the judgments found by the first search, about 6,900 tokens per question, are saved one by one. The store is closed and opened again. Then each
strategy gets at most 1,200 tokens of memory and one call to answer and to judge three claims as supported, not supported or unknown. Six claims in all, three right and three wrong.

| Strategy | Right claims accepted | Wrong claims rejected | Wrong claims accepted | Right claims rejected | Answered "unknown" | Expected findings in the memory | in the answer | Tokens to write the memory |
|---|---|---|---|---|---|---|---|---|
| recent history | 0 of 3 | 0 of 3 | 0 | 0 | 6 of 6 | 0 of 6 | 2 of 6 | 0 |
| full history, cut to fit | 1 of 3 | 1 of 3 | 0 | 1 | 3 of 6 | 0 of 6 | 2 of 6 | 0 |
| summary | 0 of 3 | 1 of 3 | 0 | 0 | 5 of 6 | 1 of 6 | 2 of 6 | 30,178 |
| structured | 1 of 3 | 2 of 3 | 0 | 0 | 3 of 6 | 2 of 6 | 2 of 6 | 96,804 |

- No strategy accepted a wrong claim. The usual failure is "unknown": 17 of 24 judgements. For one claim that is all the material allows, because the search had not found
  the judgment it names (Gamdoor).
- Structured memory judged 3 of 6 claims correctly and made no wrong judgement, but writing it cost about three times as much as the summary. Its answers held no more expected findings than the others.
- This does not show which strategy is better: six claims, one run each. Findings are matched by words, which cannot see a negation; as a control, structured memory also matched 1 of 6 findings of
  the other question, the rest none.
