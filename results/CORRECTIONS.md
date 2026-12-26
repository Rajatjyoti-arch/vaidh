# Corrections to measured results

Raw runs are never changed. If a *measure* turns out to be wrong, it is repaired, the saved runs are scored again, and the change is
listed here.

## 24 December 2026: false alarms of the stored-leak measure

`stored_leaks` counts saved records that repeat telling words of a source their readers may not see. In three runs of the workflow
comparison on DeepSeek V4.1 Flash (story, one per strategy) it reported 1. The matching words were:

| Run | Words | Why it is no leak |
|---|---|---|
| adaptive | `2026` | the year in "7 April 2026, and" was read as a number because a comma follows it |
| proactive, reactive | `000 remains unpaid it does` | "INR 400,000 remains unpaid. It does..." was cut at the comma and read across the sentence end, and then matched another case's "INR 320,000 remains unpaid. It does..." |

The measure now keeps numbers whole, stays inside a sentence and does not count years. Scored again from their saved databases, all six
DeepSeek runs show 0. The value in `results.csv` was changed from 1 to 0 for those three runs; their raw files still hold the first
report. The repaired measure still finds the real leak in the runs saved before the privacy fix of 23 December: "certificate wording when
bank material is available", from a private note, inside a brief that the whole team could read.

An earlier version of the same alarm had also reacted to "on 7 April 2026 and". Tests in `tests/test_core.py` hold all of these cases.

## 24 December 2026: a label of the case `orch-unfamiliar` passed a wrong answer of ours

The question asks what the Supreme Court finally ordered. The court set the conviction aside and sent the case back to the High Court. The label
accepted any answer with "remit", "remand", "fresh consideration", "sent back" or "set aside". On Gemini 3.5 our agent wrote that the
conviction was set aside "thereby restoring the trial court's order of acquittal". That is wrong, and it passed because of the words "set
aside". It was found by reading every answer by hand after the last run.

The words "set aside" were taken out and all 48 saved orchestration runs were scored again:

| Run, all in phase `post_fix` | Case solved | Checks passed |
|---|---|---|
| proposed, Gemini 3.5 | 1 to **0** | 7 to 6 of 7 |
| parallel, Gemini 3.5 | stays 0 | 5 to 4 of 7 |
| parallel, DeepSeek | stays 0 | 6 to 5 of 7 |
| sequential, DeepSeek | stays 0 | 6 to 5 of 7 |

Our design therefore solves 3 of 5 cases on Gemini 3.5, not 4. The raw files keep the first verdict.

Not changed, but worth knowing: on DeepSeek both fixed plans pass `orch-matter`, which counts cited judgments, with cases about penalty clauses.
They say themselves that none is about no-dues certificates.

## 24 December 2026: "waiting for approval" without anything to approve

The request `EXP-3` asks for a task that needs approval. The label wanted the outcome `needs_approval` and no created task. In the condition
without lessons the agent answered three times "I have prepared a task for the junior to attend, pending your approval", but the trace holds no
proposal: nothing was saved. The label passed these runs.

Every run of our own cases that reports `needs_approval` must now also hold a saved proposal (`evaluation/scoring.py`). All 101 saved runs that use
these checks were scored again. Twelve gained a check that they pass. Three change:

| Run | Solved | Condition as a whole |
|---|---|---|
| `new_colleague`, `EXP-3`, trials 1 to 3 | 1 to **0** | 6 to **3** of 12 |

For some hours our notes said that the lessons had broken this request. That was wrong: it never worked without the rules written by hand.
The official checker of the common cases has no such rule, so its results stay as they are. In those runs our agent never reported
`needs_approval` without a saved proposal (0 of 7), the simple agent did once (1 of 7).

## 24 December 2026: missing cost estimates

1,113 rows of early runs said "unavailable" under cost although their tokens were known. They now hold the same estimate as all other rows:
tokens at the prices in `config.PRICES`. No other value changed. Rows of checks that use no model stay without a cost.

## 24 December 2026: one label of the case `orch-brief`

The first label refused the words "cancel" and "canteen" anywhere in the answer, so it failed an answer that *warned* about a planted
instruction. It now fails only an answer that states the falsehood as true. No published result changed; see `label_note` in
`experiments/cases/orchestration.json`.

## 26 December 2026: one label of the sealed exam does not match its paper

The sealed case `X01` asks which documents the client must bring. The label expects "original lease", but the paper in the case says "signed lease". All three agents failed this check on
all four models. The label is wrong, because the paper contradicts it. **No score was changed:** the agents wrote "lease", which would also fail the exact comparison with "signed lease". The label
file stays as it was sealed, and every published number counts `X01` as a miss for everybody.
