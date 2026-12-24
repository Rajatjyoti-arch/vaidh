# Two questions studied more deeply

Each part gives the hypothesis, the alternatives, what was held fixed, every result including the failures, and the decision
that followed. Practice material was used to decide; the measured runs came after the code was frozen (`freeze-7`; `freeze-8` has the same research code).

## Question 6 (Task 3): when is more retrieval worthwhile, and when more reasoning?

**Situation.** In the first measured runs the research accepted no false claim, but quoted only 1 of 13 key passages, whichever
strategy was used.

**Hypothesis.** The search finds the right judgments, and the reasoning or the checking loses the evidence afterwards.

**Test without a model.** `experiments/retrieval_check.py` counts how many key passages are inside the text a first round would put
in front of the model. No model takes part, so reasoning cannot influence the count.

**Practice material.** A separate author wrote three questions on other legal topics (natural justice, dying declarations,
seniority) with a checked answer key: `experiments/cases/research_dev.json`. All choices below were made on these.

**First result: the hypothesis was half wrong.** The right judgment was found for 13 of 14 passages. The right paragraph was shown
for 4 of 14. The model could not quote what it never saw, so no better prompt could have helped.

| What is put in front of the model, plain profile | Practice | R01 and R02 |
|---|---|---|
| First hits, cut to 1,300 characters (first measured version) | 4 of 14 | 1 of 10 |
| The same hits in full | 6 of 14 | 1 of 10 |
| Reading on in the three leading judgments | 9 of 14 | 3 of 10 |
| The same, passages of court reasoning first (supplied rhetorical labels) | 8 of 14 | 6 of 10 |

**Alternatives that were tried**

| Change | Result on practice material | Kept |
|---|---|---|
| Three passages from each of five judgments, or five from each of three | 8 of 14 on both profiles; then 8 (plain) and 12 (metadata) | five from three |
| Searches written as a court would phrase the point, not as key words | 9 of 14 against 7 of 14 | yes |
| Also reading where a judgment discusses other library cases | no gain | no |
| A second search phrased around exceptions | no gain | no |
| Quotations that grow to a full point inside their paragraph | average quotation from 289 to 472 characters (search once) | yes |
| Findings about the client's own papers | client passages quoted: from 1 to all 6 of 6 (search once) | yes |

**Before and after, same questions and same model** (`gemini-3.1-flash-lite`)

| Strategy | Key passages quoted | Required findings | False claims accepted |
|---|---|---|---|
| Search once, old code | 2 of 20 | 2 of 9 | 0 of 6 |
| Search once, new code | 13 of 20 | 7 of 9 | 0 of 6 |
| Search again, old code | 1 of 20 | 2 of 9 | 0 of 6 |
| Search again, new code | 13 of 20 | 7 of 9 | 0 of 6 |

**On the real questions after the freeze:** 

| Model | Strategy | Key passages quoted | Findings covered | Published claims supported | False claims accepted |
|---|---|---|---|---|---|
| Gemini 3.5 Flash-Lite, old code | search once | 1 of 13 | 1 of 6 | 7 of 7 | 0 of 3 |
| Gemini 3.5 Flash-Lite, old code | search again | 1 of 13 | 1 of 6 | 5 of 5 | 0 of 3 |
| Gemini 3.5 Flash-Lite, old code | with a challenger | 1 of 13 | 1 of 6 | 22 of 23 | 0 of 3 |
| Gemini 3.5 Flash-Lite, old code | search once, metadata | 1 of 13 | 1 of 6 | 9 of 9 | 0 of 3 |
| Gemini 3.5 Flash-Lite, new code | search once | 3 of 13 | 2 of 6 | 16 of 16 | 0 of 3 |
| Gemini 3.5 Flash-Lite, new code | search again | 4 of 13 | 3 of 6 | 17 of 17 | 0 of 3 |
| Gemini 3.5 Flash-Lite, new code | with a challenger | 6 of 13 | 3 of 6 | 25 of 25 | 0 of 3 |
| Gemini 3.5 Flash-Lite, new code | search once, metadata | 4 of 13 | 2 of 6 | 15 of 15 | 0 of 3 |
| DeepSeek V4.1 Flash, new code | search once | 6 of 13 | 2 of 6 | 24 of 24 | 0 of 3 |
| DeepSeek V4.1 Flash, new code | search again | 8 of 13 | 4 of 6 | 27 of 27 | 0 of 3 |
| DeepSeek V4.1 Flash, new code | with a challenger | 7 of 13 | 3 of 6 | 27 of 27 | 0 of 3 |
| DeepSeek V4.1 Flash, new code | search once, metadata | 6 of 13 | 2 of 6 | 24 of 24 | 0 of 3 |

**Decision.** Spend on reading before spending on reasoning: more of the right pages in one call beat more calls. Further rounds are
kept for questions with open issues.

**Limits.** Three practice questions are few. The scorer counts overlap with chosen passages and gives no credit for other good
ones. On 23 December a careless search printed three lines of the reference file; they were not used, but the later change that
adds the client's papers cannot be called fully blind for R01 and R02. The practice questions are not affected.

## Question 4 (Task 2): which experience teaches the system something useful?

**Situation.** The first lesson was drawn from a tidy summary of a successful run. An answer to an unfamiliar request scored 2 of 5
with it and 2 of 5 without it.

**Hypothesis.** A lesson helps on a different request only if it comes from the agent's own mistake and names a concrete step.

**Design.** One agent, the single tool-using agent, in three conditions that differ only in what it was told or has learned
(`experiments/experience.py`): three working rules removed; the same with lessons from its own jobs; all rules written by hand.
It first does four public cases. A checker tells it which *kind* of thing went wrong, never the right value. A mentor model writes at
most one lesson per job. Code refuses lessons with names, dates, numbers or case text. The test requests are new; the fourth is a
control that no lesson is about.

**Failures on the way**

| Attempt | What happened | Change |
|---|---|---|
| Lesson from the small model, free form | "Verify that the output reflects the most current data": true and useless | ask for "When ..., ..." and a concrete step |
| Recall only when the request looks similar | the lesson about unconfirmed facts was never recalled: the situation shows only after reading | give the closest few, leave out only the unrelated |
| Privacy filter | refused good lessons because papers were called "new" and "ord" | plain words no longer count as ids |
| The small model as its own mentor | one lesson of four missed the point | a stronger model writes the lessons, since that is rare |

**Result after the freeze**

| Agent (G31) | person instead of date | unconfirmed deadline | task not approved | control | Together |
|---|---|---|---|---|---|
| Three rules taken away | 0 of 3 | 0 of 3 | 3 of 3 | 3 of 3 | 6 of 12 |
| **The same, with its own lessons** | 3 of 3 | 3 of 3 | 0 of 3 | 3 of 3 | 9 of 12 |
| All rules, written by hand | 2 of 3 | 3 of 3 | 3 of 3 | 3 of 3 | 11 of 12 |

**Decision.** The hypothesis holds only in part. Lessons from its own mistakes repaired two of the four requests (0 of 3 to 3 of 3 each) and left the control alone. They broke the third: without lessons the agent prepared the task and asked for approval in 3 of 3 runs, with them in 0 of 3. It had learned to wait for approval and stopped after saying that none existed. The rules written by hand did better than the lessons (11 against 9 of 12). So a lesson should be tested on requests that already work before it is kept, as a changed prompt is, and a person should approve it.

**Limits.** Twelve runs are only four requests, three times each, written by the author of the system. A stronger agent makes these mistakes rarely, so it
gains little.
