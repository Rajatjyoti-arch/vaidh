# Two questions studied more deeply

Each part gives the hypothesis, the alternatives, what was held fixed, every result including the failures, and the decision
that followed. Practice material was used to decide; the measured runs came after the code was frozen (`freeze-7`; `freeze-8` has the same research code).

## Question 6 (Task 3): when is more retrieval worthwhile, and when more reasoning?

**Situation.** In the first measured runs the research accepted none of the three false test claims, but quoted only 1, 2, 1, 1 of 13 key
passages in the four variants. After a first small fix it was 1 in all four; those runs are called "before" below.

**Hypothesis.** The search finds the right judgments, and the reasoning or the checking loses the evidence afterwards.

**Test without a model.** `experiments/retrieval_check.py` counts how many key passages are inside the text a first round would put
in front of the model. No model takes part, so reasoning cannot influence the count.

**Practice material.** Another AI model wrote three questions on other legal topics (natural justice, dying declarations,
seniority) with a checked answer key: `experiments/cases/research_dev.json`. It names 20 key passages, 14 in judgments and 6 in the client's papers. R01 and R02
have 13: 10 in judgments and 3 in the client's papers. The test without a model counts only passages in judgments, so 14 and 10.

**The strategies.** *Search once*: one search per issue, then findings from what was read (`retrieve_verify`). *Search again*: open issues lead to further searches,
until nothing new is expected (`iterative`). *With a challenger*: a second role looks for the opposite reading and what would defeat it (`adversarial`). *Metadata*:
search once, on the supplied index whose texts begin with generated keywords. In all of them code rejects a finding whose quotation it cannot find.

**First result: the hypothesis was half wrong.** The right judgment was found for 13 of 14 passages. The right paragraph was shown
for 4 of 14. The model could not quote what it never saw, so no better prompt could have helped.

| What is put in front of the model | Practice, plain and metadata index | R01 and R02, plain and metadata index | Kept |
|---|---|---|---|
| First hits, cut to 1,300 characters (first measured version) | 4 and 5 of 14 | 1 and 1 of 10 | no |
| The same hits in full | 6 and 7 of 14 | 1 and 1 of 10 | no |
| Reading on in the three leading judgments | 9 and 11 of 14 | 3 and 2 of 10 | no |
| The same, passages of court reasoning first (supplied rhetorical labels) | 8 and 12 of 14 | 6 and 5 of 10 | **yes** |

**One choice was not blind.** On practice the last two lines are equal, 20 of 28 each. When we kept the last one, both had also been counted once on R01 and R02, where it
was one passage ahead on one index and equal on the other. Everything after that was chosen on practice alone. A count without a model is not an answer, but
"3 to 6 of 13" should be read with this in mind.

**Alternatives that were tried**

| Change | Result on practice material | Kept |
|---|---|---|
| Three passages from each of five judgments, or five from each of three | 8 of 14 on both profiles; then 8 (plain) and 12 (metadata) | five from three |
| Searches written as a court would phrase the point, not as key words | 9 of 14 against 7 of 14 | yes |
| Also reading where a judgment discusses other library cases | no gain | no |
| A second search phrased around exceptions | no gain | no |
| Both supplied indexes joined by rank | 8 of 14 shown, the metadata index alone 12 of 14 | no |
| Asking for 7 to 11 findings, with rule, limit and facts apart | 10 of 20 quoted against 13 (one run per question) | no |
| Showing the passages that were left aside a second time | 13 of 20 quoted, as before, for one more call | no |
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

| Model | Strategy | Key passages quoted | Findings covered | Claims whose quotation exists and shares 30% of their words | False claims accepted |
|---|---|---|---|---|---|
| Gemini 3.5 Flash-Lite, before | search once | 1 of 13 | 1 of 6 | 7 of 7 | 0 of 3 |
| Gemini 3.5 Flash-Lite, before | search again | 1 of 13 | 1 of 6 | 5 of 5 | 0 of 3 |
| Gemini 3.5 Flash-Lite, before | with a challenger | 1 of 13 | 1 of 6 | 22 of 23 | 0 of 3 |
| Gemini 3.5 Flash-Lite, before | search once, metadata | 1 of 13 | 1 of 6 | 9 of 9 | 0 of 3 |
| Gemini 3.5 Flash-Lite, after | search once | 3 of 13 | 2 of 6 | 16 of 16 | 0 of 3 |
| Gemini 3.5 Flash-Lite, after | search again | 4 of 13 | 3 of 6 | 17 of 17 | 0 of 3 |
| Gemini 3.5 Flash-Lite, after | with a challenger | 6 of 13 | 3 of 6 | 25 of 25 | 0 of 3 |
| Gemini 3.5 Flash-Lite, after | search once, metadata | 4 of 13 | 2 of 6 | 15 of 15 | 0 of 3 |
| DeepSeek V4.1 Flash, after | search once | 6 of 13 | 2 of 6 | 24 of 24 | 0 of 3 |
| DeepSeek V4.1 Flash, after | search again | 8 of 13 | 4 of 6 | 27 of 27 | 0 of 3 |
| DeepSeek V4.1 Flash, after | with a challenger | 7 of 13 | 3 of 6 | 27 of 27 | 0 of 3 |
| DeepSeek V4.1 Flash, after | search once, metadata | 6 of 13 | 2 of 6 | 24 of 24 | 0 of 3 |

**What it cost, both questions together**

| Model | Strategy | Key passages | AI calls | Tokens | US cents |
|---|---|---|---|---|---|
| G35, before | search once | 1 of 13 | 6 | 15,535 | 1.0 |
| G35, before | search again | 1 of 13 | 16 | 32,346 | 2.0 |
| G35, before | challenger | 1 of 13 | 24 | 55,006 | 3.6 |
| G35, after | search once | 3 of 13 | 10 | 33,380 | 2.0 |
| G35, after | search again | 4 of 13 | 12 | 44,771 | 2.6 |
| G35, after | challenger | 6 of 13 | 18 | 83,184 | 5.0 |
| DS, after | search once | 6 of 13 | 9 | 37,423 | 1.7 |
| DS, after | search again | 8 of 13 | 17 | 58,365 | 2.7 |
| DS, after | challenger | 7 of 13 | 16 | 88,872 | 4.4 |

**Decision.** Spend on reading before spending on reasoning. With the old reading, more calls hardly helped: the challenger used 24 calls and
still quoted 1 of 13. With the new reading one round quoted 3, and only then did more rounds pay on R01 and R02 (up to 6 on Gemini 3.5 and 8 on
DeepSeek). On the practice questions a second round added nothing (13 and 13 of 20). So further rounds are kept for questions with open issues.

**Why it does not reach more.** On the practice question that stays at 2 of 6, two of the four missed court passages were in front of the model
in full. It quoted the paragraph next to them, from the same judgment and on the same point. The scorer wants half of the chosen passage,
so this counts as a miss. The other two were not found by the search.

**Limits.** Three practice questions are few. The scorer counts overlap with chosen passages and gives no credit for other good
ones. "Supported" means that the quote exists and shares at least 30% of the claim's words, so it cannot see a wrong "not". With a
challenger the same point is often counted twice. On 23 December a careless search printed three lines of the reference file; they were not used, but the later change that
adds the client's papers cannot be called fully blind for R01 and R02. The practice questions are not affected.

## Question 4 (Task 2): which experience teaches the system something useful?

**Situation.** The first lesson was drawn from a tidy summary of a successful run. An answer to an unfamiliar request scored 2 of 5
with it and 2 of 5 without it.

**Hypothesis.** A lesson helps on a different request only if it comes from the agent's own mistake and names a concrete step.

**Design.** One agent (approach `single`) in three conditions that differ only in what it was told or has learned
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
| Three rules taken away | 0 of 3 | 0 of 3 | 0 of 3 | 3 of 3 | 3 of 12 |
| **The same, with its own lessons** | 3 of 3 | 3 of 3 | 0 of 3 | 3 of 3 | 9 of 12 |
| All rules, written by hand | 2 of 3 | 3 of 3 | 3 of 3 | 3 of 3 | 11 of 12 |

**Decision.** The hypothesis holds in part. Lessons from its own mistakes repaired two of the three kinds of request that failed without them (0 of 3 to 3 of 3 each) and left the control alone. The third kind, a task that still needs approval, failed with and without lessons: without them the agent claimed to have prepared the task and had saved nothing, with them it said that it had created nothing. The rules written by hand did best (11 of 12, against 9 with lessons and 3 without). So lessons can replace part of a handbook. A lesson should name the step to take, not only the mistake to avoid, and it should be tested on requests that already work before it is kept.

**Limits.** Twelve runs are only four requests, three times each, written by the author of the system. A stronger agent makes these mistakes rarely, so it
gains little.
