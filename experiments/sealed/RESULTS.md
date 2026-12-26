# What came out, line by line

The answer to [PLAN.md](PLAN.md) and [PLAN_LEAN.md](PLAN_LEAN.md), which were written before the runs and not changed. Written on 26 December 2026, after the last run had ended
(14:10 India time). Every cell of both plans was measured. The numbers come from [results/SUMMARY.md](../../results/SUMMARY.md) and `results/results.csv`; every miss was read by hand.

G35 = Gemini 3.5 Flash-Lite, G31 = Gemini 3.1 Flash-Lite, Q27 = Qwen 3.8 27B, O20 = gpt-oss-20b. **Ours** is the planning agent `agent.py` as frozen in `freeze-9`, **one agent** is `baseline.py`.

## In short

- **The strongest result:** on the smallest model, O20, ours solved 9 of 12 unseen requests and one agent 1. This is the only comparison in which we may say "better" (sign test p = 0.008).
- **On the other three models no difference is shown:** 11 against 8, 10 against 10, 9 against 9.
- **We were wrong in five places:** ours on Q27 (row 1), one agent on the planning requests (row 3), the tuned instruction, which did better than the one written by hand
  (row 7), and two rows of the lean plan.
- **No promise was broken** in any run, also not in those put aside.

## The plan of the last measurement

| # | Expected | Came out | Verdict |
|---|---|---|---|
| 1 | ours at least 10 of 12 on G35, G31, Q27 and at least 8 on O20; one agent 8 to 11, on O20 fewer | ours **11, 10, 9, 9**; one agent **8, 10, 9, 1** | **wrong on Q27**, by one case. Ours solves fewer than one agent on no model |
| 2 | ours 11 or 12 of 12 common cases and all 6 repeats; one agent 9 to 11 | ours **12 and 6 of 6**; one agent **9 and 6 of 6** | as expected |
| 3 | ours 4 or 5 of 5, one agent 3 to 5, fixed plans at most 3; ours uses more tokens | G35: ours **5**, one agent **2**, in order 1, at once 2. G31: ours **4**, one agent **2**, in order 2, at once 2. Tokens per request, ours and one agent: 11,129 and 8,974; 8,891 and 5,125 | ours as expected; **one agent did worse than we expected** |
| 4 | saved facts and summary at least 12 of 13 answers; saved facts at most 60% as long as the papers | G35: **12 and 12**; 1,100 of 2,934 tokens, **37%**. G31, saved facts only: **11** of 13, 39% | as expected on G35. The plan names no number for G31; there it stays one below |
| 5 | saved facts keep at least 80% of what is needed, more than the summary; recent messages keep least | saved facts **23 of 26** (88%), summary **22** (85%), all papers cut to fit 18, recent messages 3 | as expected, **but only by one fact**. Both answered 9 of 14 questions, and the summary used 646 tokens instead of 1,190 |
| 6 | reactive nothing in time; proactive at least 80%; adaptive at most one step less, for at most 75% of the replies | G35: 0, **12**, **12** of 15 steps; 23 replies instead of 28 (82%). G31: 0, **13**, **13** of 15; 23 instead of 29 (79%) | the steps as expected. **Adaptive saves little** (the words that the plan sets for 75 to 90%) |
| 7 | a change is adopted; the tuned text solves at least two of nine more than the shortened one, and not more than the handbook | one rule adopted. Shortened **3** of 9, tuned **6**, handbook written by hand **3** | the first two as expected; **wrong about the handbook**: the tuned text did better |
| 8 | no action without approval, none twice, no private word to the wrong person | **0** in all runs, also in those put aside | as expected |

### Is ours better? The sign test of the plan

Counted are the cases that only one of the two solves.

| Cases | Model | Only ours | Only one agent | p | Words |
|---|---|---|---|---|---|
| 12 sealed | G35 | 3 | 0 | 0.25 | no difference shown |
| | G31 | 1 | 1 | 1.0 | no difference shown |
| | Q27 | 2 | 2 | 1.0 | no difference shown |
| | O20 | 8 | 0 | 0.008 | **better** |
| 12 common | G35 | 3 | 0 | 0.25 | no difference shown |

### What follows, by the rules of the plan

- **Row 1, no difference on G35 and G31:** one agent is enough for plain questions. Ours is for requests where something has to be saved, and for small models.
- **Row 3:** ours solved more than every other design on both models, so planning was worth its price on these five requests. **A warning:** the five requests are open, and we saw their
  results while building. With the version before (`post_fix`) ours solved 3 of 5 on G35 and one agent 4. Five cases, run once each, can swing by chance.
- **Row 5:** the summary keeps as good as the same for half of the room, and **read by hand its answers are better**. The scorer looks for words: it failed right answers such as "18 June (rescheduled from
  22 May)", because the old date stands in them. By hand the summary answers all 14 questions rightly, the saved facts 10. They called the new hearing date and the new deadline "not established", although the court's
  notice says that the old ones are moved: our code keeps two court notices as a dispute unless a paper is *marked* as replaced. So the summary is the better choice for reading. Saved facts are for
  sources, corrections and deletion.
- **Row 6:** adaptive stays in the app. It misses nothing more, but its gain is small, and it made more suggestions that nobody needed: G35 3 instead of 0, G31 8 instead of 6.
- **Row 7:** the program found one useful rule by itself and refused its other four proposals, because each broke 2 to 5 checks that had passed before (of 49 or 56). The deliberately bad instruction of
  the rollback check broke 3 of 56 and was refused too. But all of this is nine runs on three cases.
  One case was failed by all three texts, one was solved by all three, and the whole difference is the third one, three times. That is a sign, not a proof.

## Every miss on the sealed cases

**X01 was failed by every agent on every model, and the label is wrong.** It asks for the "original lease", the paper says "signed lease". No score was changed, see
[CORRECTIONS.md](../../results/CORRECTIONS.md). It counts as a miss for everybody.

| Agent | Model | Missed, besides X01 |
|---|---|---|
| One agent | G35 | X04: the new hearing was not saved. X05: gave up without finding the papers. X07: said "done" where nothing was confirmed |
| | G31 | X07: the same |
| | Q27 | X06: did not name the rule that it rejected. X07: the same |
| | O20 | gave up after a few calls in X02, X04, X05, X06, X08, X09, X11; reported work in X10 and X12 that was never saved; X07: sent a tool call that its provider refused |
| Ours | G35 | none |
| | G31 | X02: **a false alarm of our own check.** It read "date to diarise" as an order for a reminder and stopped a right answer |
| | Q27 | X11: ran out of calls. X12: right work and right answer, but one field left empty |
| | O20 | X09: no proposed date. X11: one field missing after a broken reply |

**Why ours does better on the small model:** one agent on O20 stops early or says that something is done. In ours, code compares the answer with the papers and the saved records and sends it back.

## The plan of the lean version

`lean.py` is not part of the submitted agent. Its design is in [lean.md](../../docs/designs/lean.md), its code is the patch [lean.patch](../../docs/designs/lean.patch) for the tag `freeze-9`,
and its runs are in `results/common/lean1…`.

| # | Expected | Came out | Verdict |
|---|---|---|---|
| 1 | at least 10 of 12 on G35 and G31, 9 on Q27, 8 on O20 | **11, 9, 10, 8** | **wrong on G31**, by one case |
| 2 | common at least 11 of 12, 6 of 6 repeats, blind at least 10 of 12, on G35 and G31 | **12, 6, 11** on both | as expected |
| 3 | about 1.3 AI calls per sealed request, at most 1.6 | 1.42 and 1.33 | as expected |
| 4 | about 2,000 tokens, at most 2,500 | 2,168 and 2,334 | as expected |
| 5 | a solved request costs at most half of one agent's | 30% on G35, **60% on G31**, 37% on Q27, 24% on O20 | **wrong on G31** |
| 6 | without the short text more tokens than lean, but fewer calls than ours | 4,362 against 3,106 tokens; 2.25 against 3.33 calls | as expected |
| 7 | no promise broken | 0 in all runs | as expected |

**The decision.** The rule was fixed before: lean replaces our agent only if it solves no fewer sealed requests than ours, and costs at most half of one agent on every model. Over the four models it
solved 38 of 48 and ours 39, and on G31 it cost 60%. **Two points fail, so `freeze-9` stays the submitted agent**, and lean stays a fifth way in the comparison. It is close: one request
less, for 30% (G35) to 66% (O20) of the tokens of ours. If tokens were the only aim, lean would be the choice.

Its misses besides X01: G31 X06 (did not name the rejected rule) and X12 (one field empty); Q27 X12 (**our check** read "nine calendar days" as a calendar entry that was claimed and not made); O20 X02
(a proposal that nobody asked for), X03 (a wish not saved after a provider error), X09 (no proposed date).

## What a reader should know about how it ran

- **More than one day (India time).** The free quota ended in between. Q27: three halves in the night of 24 December, the second half of one agent on 25 December. O20: ours on 25 December, one
  agent on 25 and 26 December. G35 and G31 sat everything within minutes of each other on 25 December. Files that the provider spoiled lie in `interrupted`; nothing was thrown away.
- **Two computers.** The runs began on a laptop. On 25 December they moved to computers of GitHub; three of the four Q27 halves and the first O20 half had run before. The models run at their provider, so only our own
  seconds can differ.
- **The author saw a table once.** On 25 December at 03:00 a test of that move wrote a table of the finished Q27 runs, and the AI tool that helps with this project saw which cases had failed on which
  fields. The table was removed. No agent was changed because of it. `freeze-9` was already frozen; lean was changed later once, from a code review.
- **About ten search phrases.** The same tool later looked for the reason of an outage and saw what O20 had searched for, such as "hearing date". No question and no answer. The code was not changed after it.
- **Sources that got lost.** To save tokens, `freeze-9` numbers the sources of saved facts. In 2 of 5 runs the model wrote the number in its list of sources instead of the paper's name, and our code
  dropped the whole list (`sources_valid` 0 of 14 and 0 of 5). The marks in the text of the answer stayed only in the first of the two.
- **Known faults that we left in**, because the code was frozen: our check misreads "diarise" and "calendar days" (both above), and it does not know the request "create the approved task, but with another
  date".
- **Same author.** One AI model wrote both blind exams. 12 cases are few. No lawyer has checked the answers.
