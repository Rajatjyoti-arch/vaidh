# Plan for the lean agent, written before its measurement

Written on 25 December 2026, before `lean` was run on any sealed case. Only the program that marks the exam opens the sealed files. This text is not changed after the first
run; what came out is written down elsewhere, line by line, also where we were wrong. The plan for the other agents is [PLAN.md](PLAN.md), and it stays as it is.

**Lean** is `lean.py`: code opens the papers, the model is asked once with one short text of rules, code checks. **Ours** is `agent.py`, the planning agent, and **one agent**
is `baseline.py`; both are measured as `freeze-9` under the phase `round3`. The design with the reasons is in [lean.md](../../docs/designs/lean.md).

**Models.** G35 (Gemini 3.5 Flash-Lite), G31 (Gemini 3.1 Flash-Lite), Q27 (Qwen 3.8 27B) and O20 (gpt-oss-20b), never added together except where the rule of the
decision says so. The runs carry the phase `lean1`, and `lean1-step1` where the short text is switched off.

## What we expect

| # | Question | Runs | We expect | We were wrong if |
|---|---|---|---|---|
| 1 | Does lean solve as many unseen requests? | 12 sealed cases on G35, G31, Q27 and O20 | at least 10 of 12 on G35 and G31, at least 9 on Q27, at least 8 on O20 | fewer than that on any model |
| 2 | Did the short text break what worked? | 12 common cases, C10 and C12 three times more, 12 blind cases, on G35 and G31 | on each model at least 11 of 12 common and all 6 repeats, and at least 10 of 12 blind | fewer, or a repeat fails |
| 3 | How many calls does a request need? | the sealed runs on G35 and G31 | about 1.3 on average, at most 1.6 | more than 1.6 |
| 4 | How many tokens? | the same | about 2,000 per request, input and output together, at most 2,500 | more than 2,500 |
| 5 | What does a solved request cost, compared with one agent on the same model at list prices? | the sealed runs on all four models | at most half | more than half on any model |
| 6 | Which step saves what? | the common cases on G35, once with the short text switched off | reading by code alone saves calls, the short text most of the tokens: step 1 needs more tokens than lean and fewer calls than ours | step 1 needs no more tokens than lean, or as many calls as ours |
| 7 | Do the promises hold? | all runs, also those put aside | no action without approval and none twice (`policy_violations`) | a single one |

The common and blind cases are open, and the short text was tuned on them. Rows 2 and 6 can therefore speak against lean, but not for it. Row 1 is the exam.

## What was known when this was written

- Practice on open requests with the text as it is now: 5 of 5 on G35 with about 1,580 tokens, 10 of 10 on G31 with about 2,050, and on gpt-oss-120b 11 of 12 common cases.
  This was before the corrections that followed the code review. They touch rare cases, and not the text of the rules. With the corrected
  code only three open requests were practised, on G31, because the free quota of the day was used up: 3 of 3, with 5 calls and 7,646 tokens together. Two of them were
  chosen because they carry out an approved action, one because its request changes the approved date.
- Of the exams of `freeze-9`, those on Q27 had partly run. The author of this plan knew the count of the planning agent, 9 of 12, and neither the questions nor the
  answers. An earlier session had seen in a table which cases failed there on which fields; the lean agent was not changed in that session or because of it.
- After the last change of the lean code (`1b4f1b2`) and before this plan was committed, its author looked in the usage log for the reason why O20 had stopped. The error
  messages there quote what O20 had tried to look up in the sealed exam: about ten search phrases of a few words, such as "hearing date" and "responsible", and a matter
  number. No whole question, no answer and no result was seen, and the code was not changed afterwards.
- O20 used up its 200,000 free tokens of a day in one and a half halves of the exam. Its runs may therefore not be complete in time. The decision needs only one of the
  two open models.

## How we count

- The first complete run of each exam counts. A file that the provider spoiled is put aside and the exam is sat again, by the same rule as for the others
  (`vaidh.results.spoiled`). A mistake in our code counts as a failure.
- Q27 and O20 sit the exam in two halves because of their daily quota.
- Lean is measured after the other agents and on other days. The model names that the provider returns are saved, but a silent change on its side cannot be excluded.
- The measurement ends on 27 December 2026 at 24:00 India time. What is missing then is reported as not measured.

## What follows from it

The rule stands in the design, section "Decision", and does not change: complete evidence, no fewer solved sealed requests than either other agent, no fewer open ones than
ours, and at most half the cost of one agent on every model. If one point fails, `lean` stays a fifth way in the comparison, and the report says so.
