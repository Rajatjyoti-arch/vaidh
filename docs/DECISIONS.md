# What was tried, and what became of it

One line per idea: what we hoped, what was measured, and whether it stayed. An idea stayed only if it improved a number and broke nothing that
worked. Practice material was used for all of it; the measured results are in [results/SUMMARY.md](../results/SUMMARY.md).

G35 = Gemini 3.5 Flash-Lite, G31 = Gemini 3.1 Flash-Lite, DS = DeepSeek V4.1 Flash.

## Answering a request

| Idea | Before | After | Kept | Evidence |
|---|---|---|---|---|
| An answer sent together with a look-up is refused until the result was seen | plain agent 6 of 12 | 9 of 12 | yes | `fe2f952`, `results/common/dev1…`, `dev2…` |
| Four agents with a plan instead of one | one agent 9 of 12 | **4 of 12** | no, not alone | `results/common/dev2-before-work-checks` |
| Compare what an answer claims with what was really saved | ours 4 of 12 | 9 of 12 | yes | `4c9b39c`, `results/common/dev3` |
| Nobody may conclude "unknown" with unread papers on the table | two cases failed | both solved | yes; it broke a restart, a test noticed, and saved facts now count as read | `d2ff0a4`, `b239544` |
| Ask for every part of the request, and compare the list with the saved actions | first blind exam 9 of 12 | 12 of 12 on the same, now open, cases | yes; the second blind exam decides | `f69fe1d`, `results/practice` |
| Send an objection back up to three times, while each round mends something | 208 of 228 saved runs good | 221 of 228, none worse | yes | `experiments/replay.py` |
| Work out "30 days after service" in code | a right sum was refused | accepted, a wrong one is sent back with the right one | yes | `ee0aa56`, `7530115` |
| Independent parts at the same time | parts took 24 s | 13 s (median of 3, DS) | yes for independent parts; the whole request was not faster, free servers vary too much | `results/raw/parallelism` |
| No hidden reasoning on DS | 57 s, 9,841 tokens for one prompt | 9 s, 1,281 tokens, same practice exam passed | yes | `81bcfbf` |

## Reading judgments

| Idea | Before | After | Kept | Evidence |
|---|---|---|---|---|
| Read on in the leading judgments instead of showing first hits | 4 of 14 key passages in front of the model | 9 of 14 | yes | `aecba5d`, [DEEPER_QUESTIONS](DEEPER_QUESTIONS.md) |
| The same, with quotations that grow to a full point | 2 of 20 quoted | 13 of 20 | yes | the same |
| Join both supplied indexes by rank | 12 of 14 with one index | **8 of 14** | no | `6495a66` |
| Ask for 7 to 11 findings | 13 of 20 | **10 of 20** | no | `6495a66` |
| Show the passages left aside a second time | 13 of 20 | 13 of 20, one call more | no | `6495a66` |
| Show the court's final order with every opened judgment | "restored the acquittal" (wrong) was reported | right on the same request in practice | yes | `ee0aa56`, [CORRECTIONS](../results/CORRECTIONS.md) |

## Remembering

| Idea | Before | After | Kept | Evidence |
|---|---|---|---|---|
| Lessons from successful work | 2 of 5 without | 2 of 5 with | no | [DEEPER_QUESTIONS](DEEPER_QUESTIONS.md) |
| Lessons from the agent's own failures | 3 of 12 | 9 of 12; rules written by hand reach 11 | yes | `results/raw/experience` |
| Shorter facts, numbered sources | 848 tokens, 13 of 13 facts (G35) | 645 tokens, 13 of 13 | yes | `9c2ac90`, `results/raw/memory/structured` |
| Code compares every sentence of a paper with the saved facts and asks once for the rest | G31 lost 3 of 13 facts without it | not measured on G31 yet; G35 lost none with it | yes; round 3 decides | `444baf4` |
| Delete all contact details of a person, not only the one that was noted | an address came back (3 of 6 checks, G31) | 6 of 6 (gpt-oss-120b), and a test | yes | `05d5c6e` |

## Surviving what a model may send

| Idea | Before | After | Kept | Evidence |
|---|---|---|---|---|
| Damage every reply at random and let each part of the program work with it | 309 of 3,000 days ended in a crash | 0 of 3,000 | yes | `experiments/safety.py garble`, `6be9b0e` |
| Accept looser formats as well | 1,654 real replies hold none that was not handled already | | no, nobody needs it | |
| A summary that comes as a list or as numbered fields becomes text | two of 297 real replies were shown with brackets and quotes | plain points | yes | `6be9b0e` |
| Answer before the checker stops waiting (180 s), with what is there | three requests without a reply ended a run without a result | an answer after 170 s at the latest | yes | `e345891` |
| Keep the draft when the provider fails during a repair | the draft was lost | the proved facts stay | yes | `e345891` |
| Practise with a model of another family (gpt-oss-120b) | 8 of 12 on the open cases; two ended with an error of the provider, two were lost by our own checks | 12 of 12 after the next five lines (the four missed cases repeated) | yes | `92017ef`, `25216cd` |
| Ask again when the provider cannot read what the model wrote | a request ended at once with "model called a tool" | asked for plain text, answered | yes | `25216cd` |
| Object to a fact's name only when a telling word matches | "due_date" was called wrong because of "date", and the repair dropped every fact | no objection | yes | `92017ef` |
| A repair may not lose a fact that was already proved | the model sent back an empty list | the proved facts stay | yes | `92017ef` |
| A date the court confirmed also replaces the saved one | the old date stayed in memory when the answer used the other field name | corrected | yes | `92017ef` |
| Practise with a small open model (gpt-oss-20b) as well | it saved a wish under another name, saved our own instructions as wishes of the client, and claimed an update it had not made | one usual name per fact; only what the person said; a claim is compared with what was written | yes | `6d652e7`, `a7207fa` |
| Ask for a value by name when it stands in a sentence only | "Owner: Rosa Alvarez" in the answer, nothing in the facts | asked for once; an owner is read from the saved task | yes | `2b879fc` |
| Believe the model's own list of what was asked | "remind me who owns this file" was listed as a reminder, and our check demanded a calendar entry for a right answer | the list counts only where the goal or an approval on file calls for an action | yes, a mistake in our own check | `ab1ff71` |
| Take back a proposal nobody asked for | two of 322 saved runs held one, both were wrong; 94 right proposals would not be touched | withdrawn, answered without it | yes | `ab1ff71` |
| Go back to the earlier draft when a repair raises more objections | 222 of 227 saved runs good | the same 222 | no | tried in a copy, `experiments/replay.py` |
| The same for a confirmed date | two good answers were sent back for nothing | left out, code derives it from the current date | no | `2b879fc` |
| Code corrects a saved fact itself when the new value is proved and the model was told and did not | "Not completed" although everything was known | done, and visible in the trace as a step of the check | yes | `d474f0f` |
| Demand a correction of a saved date from any new date in the answer | a date from a mere message was demanded as well | only a proved value | yes, a mistake in our own check | `d474f0f` |
| Keep a requested value that has no name on our list | a right fee was cut away in four saved replies | kept when code finds it in a paper | yes | `359e7d4` |

`review.sh` uses new random numbers every time. On its first run in a fresh copy it found one more crash in 3,000 days, in a function that was an hour old: the owner of a
task was an object (`31dc17e`). 60,000 further days were clean.

The same damaged replies were then sent all the way to the page of the app: 4 of 2,000 answers ended with an error, a plan whose arguments were a single word. Now none
does (`bf7302a`).

## Testing the tests

| Idea | Before | After | Kept | Evidence |
|---|---|---|---|---|
| Take away one function after the other and see whether a test fails | unnoticed for 73 of 525 functions, among them the whole model client and the cost estimate | noticed for 507 of 523; the other sixteen are listed in the tool, each with its reason | yes | `scripts/knockout.py` |
| Remove what no test and no caller needs | a cache for replies that nothing ever used, old page helpers | gone | yes | `6be9b0e` |

## Acting on changes

| Idea | Before | After | Kept | Evidence |
|---|---|---|---|---|
| Point out a need that no task takes up | adaptive 10 of 11 steps in time (DS) | 11 of 11 in practice | yes; round 3 decides | `9bf4de8` |
| Replace the model by a hostile one | a private word got into a shared record on 3,000 of 3,000 days | 0 of 3,000 | yes, three holes closed | `7ed6876`, `results/raw/safety` |
| The same hostile model, which now also writes titles, and a lawyer who approves everything unread | the client could read an internal title on 31 of 3,000 days | 0 of 3,000 | yes | `6be9b0e` |
| Kill the program before every single database step | not tested | 173 crashes, nothing lost, nothing twice | yes | `experiments/safety.py` |
| Write the message instead of a note "tell somebody" | only a to-do line | a text to approve, refused if it repeats private wording | yes | `e07b5fb`, `03037e7`, `8b5b098` |

## Improving its own instructions

| Idea | Before | After | Kept | Evidence |
|---|---|---|---|---|
| Tune the instruction on our own practice cases | all passed | nothing to propose | the finding is kept | `results/prompts` |
| The same on harder cases by another author | all passed | nothing to propose; a text that asks for bad work still solved 5 of 6 practice cases | the finding is kept: the checks in code mend what a bad text breaks | `results/prompts/round2` |
| Tune the plain agent without those checks, with three rules missing | | sealed exam pending | decided by [the plan](../experiments/sealed/PLAN.md) | `3c3020e` |

## Mistakes in our own measuring

Five were found after the runs, most of them by reading every answer by hand. One had made our own design look better than it was. They are listed
with every changed number in [results/CORRECTIONS.md](../results/CORRECTIONS.md).
