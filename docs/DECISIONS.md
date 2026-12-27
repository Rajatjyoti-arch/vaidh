# What was tried, and what became of it

One line per idea: what we hoped, what was measured, and whether it stayed. An idea stayed if it improved a number or ended a fault that we had seen, and broke
nothing that worked. Most numbers come from practice; lines marked *measured* repeat a result from the README. "Round 3" is the last measurement, 24 to 26 December, on `freeze-9`.

The column "Since" names the version that first had the idea. The full results are in
[results/SUMMARY.md](../results/SUMMARY.md), those of round 3 line by line in [RESULTS.md](../experiments/sealed/RESULTS.md).

G35 = Gemini 3.5 Flash-Lite, G31 = Gemini 3.1 Flash-Lite, DS = DeepSeek V4.1 Flash.

## Answering a request

| Idea | Before | After | Kept | Since | Evidence |
|---|---|---|---|---|---|
| An answer sent together with a look-up is refused until the result was seen | one agent 6 of 12 | 9 of 12 | yes | earlier | `8f80973`, `results/common/dev1…`, `dev2…` |
| Four agents with a plan instead of one | one agent 9 of 12 | **4 of 12** | no, not alone |  | `results/common/dev2-before-work-checks` |
| Compare what an answer claims with what was really saved | ours 4 of 12 | 9 of 12 | yes | earlier | `64776c7`, `results/common/dev3` |
| Nobody may conclude "unknown" with unread papers on the table | two cases failed | both solved | yes; it broke a restart, a test noticed, and saved facts now count as read | earlier | `28b84cb`, `8fcd373` |
| Ask for every part of the request, and compare the list with the saved actions | first blind exam 9 of 12 | 12 of 12 on the same, now open, cases | yes. On the second blind exam (*measured*) no answer of ours forgot an action on G35 and G31, and one right answer was stopped by this check | freeze-9 | `5976112`, [RESULTS](../experiments/sealed/RESULTS.md) |
| Send an objection back up to three times, while each round mends something | 208 of 228 saved runs good | 221 of 228, none worse | yes | freeze-9 | `experiments/replay.py` |
| Work out "30 days after service" in code | a right sum was refused | accepted, a wrong one is sent back with the right one | yes | freeze-9 | `a385acb`, `d413dad` |
| Independent parts at the same time (*measured*) | parts took 24 s | 13 s (median of 3, DS) | yes for independent parts; the whole request was not faster, free servers vary too much | earlier | `results/raw/parallelism` |
| Code opens the papers and the model is asked once, with one short text of rules ("lean", *measured*) | ours 39 of 48 sealed cases, 5,610 to 7,979 tokens each | 38 of 48, 2,168 to 5,252 tokens each | no: our rule from before the exam asked for no loss and at most half the cost of one agent on every model. It missed both by little | after freeze-9 | [design](designs/lean.md), [RESULTS](../experiments/sealed/RESULTS.md) |
| No hidden reasoning on DS | 57 s, 9,841 tokens for one prompt | 9 s, 1,281 tokens, same practice exam passed | yes | earlier | `80751d0` |

## Reading judgments

| Idea | Before | After | Kept | Since | Evidence |
|---|---|---|---|---|---|
| Read on in the leading judgments instead of showing first hits | 4 of 14 key passages in front of the model | 9 of 14 | yes | earlier | `7e5802a`, [DEEPER_QUESTIONS](DEEPER_QUESTIONS.md) |
| The same, with quotations that grow to a full point | 2 of 20 quoted | 13 of 20 | yes | earlier | the same |
| Join both supplied indexes by rank | 12 of 14 with one index | **8 of 14** | no |  | `1166b01` |
| Ask for 7 to 11 findings | 13 of 20 | **10 of 20** | no |  | `1166b01` |
| Show the passages left aside a second time | 13 of 20 | 13 of 20, one call more | no |  | `1166b01` |
| Show the court's final order with every opened judgment | "restored the acquittal" (wrong) was reported | right on the same request in practice | yes | freeze-9 | `a385acb`, [CORRECTIONS](../results/CORRECTIONS.md) |

## Remembering

| Idea | Before | After | Kept | Since | Evidence |
|---|---|---|---|---|---|
| Lessons from successful work | 2 of 5 without | 2 of 5 with | no |  | [DEEPER_QUESTIONS](DEEPER_QUESTIONS.md) |
| Lessons from the agent's own failures (*measured*) | 3 of 12 | 9 of 12; rules written by hand reach 11 | yes | earlier | `results/raw/experience` |
| Shorter facts, numbered sources (*measured*) | 848 tokens, 13 of 13 facts (G35) | 584 tokens, 13 of 13 | yes, **but** in 2 of 5 runs the model listed the number instead of the paper, and code dropped its list of sources | freeze-9 | `1715321`, `results/raw/memory/structured` |
| Code compares every sentence of a paper with the saved facts and asks once for the rest | G31 lost 3 of 13 facts | G31 lost 2 of 13, G35 none (*measured*) | yes | freeze-9 | `9c5c817` |
| Delete all contact details of a person, not only the one that was noted | an address came back (3 of 6 checks passed, G31) | 6 of 6 on G31 and G35 (*measured*) | yes | freeze-9 | `9fdefb4` |

## Surviving what a model may send

| Idea | Before | After | Kept | Since | Evidence |
|---|---|---|---|---|---|
| Damage every reply at random and let each part of the program work with it | 309 of 3,000 days ended in a crash | 0 of 3,000 | yes | freeze-9 | `experiments/safety.py garble`, `4891f45` |
| Accept looser formats as well | 1,654 real replies hold none that was not handled already |  | no, nobody needs it |  |  |
| A summary that comes as a list or as numbered fields becomes text | two of 297 real replies were shown with brackets and quotes | plain points | yes | freeze-9 | `4891f45` |
| Answer before the checker stops waiting (180 s), with what is there | three requests without a reply ended a run without a result | an answer after 170 s at the latest | yes | freeze-9 | `8355405` |
| Keep the draft when the provider fails during a repair | the draft was lost | the proved facts stay | yes | freeze-9 | `8355405` |
| Practise with a model of another family (gpt-oss-120b) | 8 of 12 on the open cases; two ended with an error of the provider, two were lost by our own checks | 12 of 12 after the next four lines (the four missed cases repeated) | yes | freeze-9 | `fef5f46`, `07d361f` |
| Ask again when the provider cannot read what the model wrote | a request ended at once with "model called a tool" | asked for plain text, answered | yes | freeze-9 | `07d361f` |
| Object to a fact's name only when a telling word matches | "due_date" was called wrong because of "date", and the repair dropped every fact | no objection | yes | freeze-9 | `fef5f46` |
| A repair may not lose a fact that was already proved | the model sent back an empty list | the proved facts stay | yes | freeze-9 | `fef5f46` |
| A date the court confirmed also replaces the saved one | the old date stayed in memory when the answer used the other field name | corrected | yes | freeze-9 | `fef5f46` |
| Practise with a small open model (gpt-oss-20b) as well | it saved a wish under another name, saved our own instructions as wishes of the client, and claimed an update it had not made | one usual name per fact; only what the person said; a claim is compared with what was written | yes | freeze-9 | `d38c609`, `99c93b1` |
| Ask for a value by name when it stands in a sentence only | "Owner: Rosa Alvarez" in the answer, nothing in the facts | asked for once; an owner is read from the saved task | yes | freeze-9 | `bfa81d5` |
| Ask for a confirmed date by name as well | two good answers were sent back for nothing | asked for only when no hearing date is given at all; code derives it from the current date | no |  | `bfa81d5` |
| Do not believe the model's own list of what was asked without a second sign | "remind me who owns this file" was listed as a reminder, and our check demanded a calendar entry for a right answer | the list counts only where the goal or an approval on file calls for an action | yes; our own check was wrong | freeze-9 | `5df6431` |
| Take back a proposal nobody asked for | two of 322 saved runs held one, both were wrong; 94 right proposals would not be touched | withdrawn, answered without it | yes | freeze-9 | `5df6431` |
| Go back to the earlier draft when a repair raises more objections | 222 of 227 saved runs good | the same 222 | no |  | tried in a copy, `experiments/replay.py` |
| Code corrects a saved fact itself when the new value is proved and the model was told and did not | "Not completed" although everything was known | done, and visible in the trace as a step of the check | yes | freeze-9 | `4ff7a3c` |
| Demand a correction of a saved date only when the new date is proved | a date from a mere message was demanded as well | only a proved value | yes; our own check was wrong | freeze-9 | `4ff7a3c` |
| Keep a requested value that has no name on our list | a right fee was cut away in four saved replies | kept when code finds it in a paper | yes | freeze-9 | `2141704` |
| Look up every date and amount of an answer, not only the reported facts | one of 209 answers of the everyday assistant named an invented date (13 June), and nobody had noticed | that one is found, and none of 932 statements is objected to by mistake | yes | freeze-9 | `cc947c9`, `checks.unfounded` |
| A paper confirms only a date that stands in it | an order could lend its rank to a date that only an e-mail named | "not confirmed", with the reason | yes | freeze-9 | `cc947c9` |
| Let the attacking model lie | on 9 of 3,000 days an invented date, saved as a fact with the order as its source, was reported as proved | 0 of 3,000: what a model saved proves nothing by itself | yes | freeze-9 | `cc947c9`, `checks._vouched` |

`start.py review` uses new random numbers every time. On its first run in a fresh copy it found one more crash in 3,000 days, in a function that was an hour old: the owner of a
task was an object (`9538b75`). 760,000 further days were clean, and 200,000 more after the attack had learned to lie.

**The 0 of 3,000 holds for the days that were tried, not in general.** This attack met the research on one day in 200 only. When it was aimed at research after `freeze-9`, 5 of 1,200 days ended in an error: a reply
asked for a judgment by a list instead of a name. That is corrected after the measurement (0 of 500 since), with a test.

The same damaged replies were then sent all the way to the page of the app: 4 of 2,000 answers ended with an error, a plan whose arguments were a single word. Now none
does (`ffd708c`).

## Letting strangers read it

Three AI reviewers who knew nothing of the work got one task each: compare the documents with the code, read the project as a stranger, and ask whether the last measurement
measures what its plan says. The method is Google's [Elephant-Goldfish](INSPIRATION.md). They made 49 remarks; [each one, and what became of it](reviews/fresh-readers.md). The most important:

| What they found | What it would have done | Now | Since |
|---|---|---|---|
| Refused calls disappeared in the memory experiment | an overloaded minute would have counted as "0 of 6 right"; the request log shows that it had not happened in the saved runs | the run is marked, and goes on where it stopped | freeze-9 |
| The prompt editor had never been asked a real question | its first real proposals were **all** refused: a paper names a day in May, and the instruction says what an approval "may" cover | ordinary words are told apart from names; tried with the real editor | freeze-9 |
| An exam that ran out of quota was thrown away as a whole | on a model with 100 requests a day it might never have ended | two halves, and each agent goes first once | freeze-9 |
| The plan could not say "better" even if we solved everything | a decision made before the exam | the plan says so, and names what follows from each result | freeze-9 |
| The everyday assistant's own sentences were not checked, only its quotations | a wrong date under the title "confirmed" | the three lines above | freeze-9 |
| "Nothing is saved without approval" | true for reminders, tasks and messages, not for facts and notes | the sentence says what is true | freeze-9 |

## Testing the tests

| Idea | Before | After | Kept | Since | Evidence |
|---|---|---|---|---|---|
| Take away one function after the other and see whether a test fails | unnoticed for 73 of 525 functions, among them the whole model client and the cost estimate | noticed for 530 of 546; the other sixteen are listed in the tool, each with its reason | yes | freeze-9 | `scripts/knockout.py` |
| Remove what no test and no caller needs | a cache for replies that nothing ever used, old page helpers | gone | yes | freeze-9 | `4891f45` |

## Acting on changes

| Idea | Before | After | Kept | Since | Evidence |
|---|---|---|---|---|---|
| Point out a need that no task takes up | adaptive 10 of 11 steps in time (DS, *measured*) | 11 of 11 in practice, but in round 3 (*measured*) 8 of 11 on G35 and 9 of 11 on G31 | yes, without a proven gain | freeze-9 | `edc0a47` |
| Replace the model by a hostile one | a private word got into a shared record on 3,000 of 3,000 days | 0 of 3,000 | yes, three holes closed | freeze-9 | `6442c35`, `results/raw/safety` |
| The same hostile model, which now also writes titles, and a lawyer who approves everything unread | the client could read an internal title on 31 of 3,000 days | 0 of 3,000 | yes | freeze-9 | `4891f45` |
| Kill the program before every single database step | not tested | 191 crashes, nothing lost, nothing twice | yes | freeze-9 | `experiments/safety.py` |
| Write the message instead of a note "tell somebody" | only a to-do line | a text to approve, refused if it repeats private wording | yes | freeze-9 | `cb3486d`, `0e9909b`, `e802a27` |

## Improving its own instructions

| Idea | Before | After | Kept | Since | Evidence |
|---|---|---|---|---|---|
| Tune the instruction on our own practice cases | all passed | nothing to propose | the finding is kept | earlier | `results/prompts` |
| The same on harder cases by another author | all passed | nothing to propose; a text that asks for bad work still solved 5 of 6 practice cases | the finding is kept: the checks in code mend what a bad text breaks | earlier | `results/prompts/round2` |
| Tune one agent without those checks, with three rules missing | 3 of 9 final runs with the shortened text | 6 of 9 with the rule that the program found, 3 of 9 with the handbook written by hand (*measured*, three cases) | the way of testing a change: yes. The rule is not in the handbook, because nine runs are too few | freeze-9 | `a7ef4b4` |

## Mistakes in our own measuring

Six were found after the runs, most of them by reading every answer by hand. One had made our own design look better than it was. They are listed
with every changed number in [results/CORRECTIONS.md](../results/CORRECTIONS.md).
