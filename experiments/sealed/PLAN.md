# Plan of the last measurement, written before it

Written on 24 December 2026, before the code was frozen as `freeze-9` and before any run on the sealed cases. It is not changed after that
tag. `RESULTS.md` will answer it line by line, also where we were wrong.

**One agent** is `baseline.py` (approach `single`), **ours** is `agent.py` (`proposed`), and the two **fixed plans** are `sequential` and `parallel`; the
[README](../../README.md#main-results) says what they do. The same code, cases and limits are used for all of them.

**Models.** G35 (Gemini 3.5 Flash-Lite) and G31 (Gemini 3.1 Flash-Lite) are two separate measurements and are never added together. Two open models of other
families, Q27 (Qwen 3.8 27B) and O20 (gpt-oss-20b), sit the exam of row 1 as well, because nearly all our tuning was done with Google's models. Q27 is as good as
new to this code: it has answered four practice requests. O20 is not: practice with it and with its larger sibling led to changes on 24 December
([DECISIONS](../../docs/DECISIONS.md), "Surviving what a model may send"). DeepSeek, the model of the app, is not measured again, because its free allowance
of this week is nearly used up.

All runs carry the phase `round3`, except the tuning runs of row 7, which are practice and carry `dev`. `results/progress.jsonl` notes the commit of each cell.

## What we expect

| # | Question | Runs | We expect | We were wrong if |
|---|---|---|---|---|
| 1 | Does ours solve more unseen requests than one agent? | 12 sealed cases, both, on G35, G31, Q27 and O20 | ours at least 10 of 12 on G35, G31 and Q27, at least 8 on O20; one agent 8 to 11, on O20 fewer | ours solves fewer than one agent on any of the four |
| 2 | Did the new checks break anything that worked? | the 12 common cases once, C10 and C12 three times more, both, on G35 (36 runs) | ours 11 or 12 of 12 and all 6 repeats; one agent 9 to 11 | ours solves fewer than 11, or a repeat fails |
| 3 | Is planning worth its price? | five requests, four approaches, on G35 and G31 | ours 4 or 5 of 5, one agent 3 to 5, both fixed plans at most 3; ours uses more tokens than one agent | one agent or a fixed plan solves as many as ours on both models |
| 4 | Which memory keeps the facts of a small matter? | two known matters, four strategies, on G35; saved facts also on G31 | saved facts and summary both answer at least 12 of 13; what is put in front of the model from saved facts is at most 60% as long as the papers (`compression_ratio`, preparation not counted) | saved facts answer fewer than 12, or need more than 60% |
| 5 | And when the matter has about thirty papers and 1,200 tokens of room? | one sealed matter, four strategies, on G35 | saved facts keep at least 80% of what is needed (`information_retention`), more than the summary; recent messages alone keep least | the summary keeps as much |
| 6 | Which assistant notices in time what a change affects? | two known stories and a sealed one, three strategies, on G35 and G31 | reactive (waits for a question): nothing in time. Proactive (checks after every change): at least 80%. Adaptive (checks only when it matters): at most one step less than proactive over the three stories, for at most 75% of its AI replies while watching (`window_model_replies`) | on either model, adaptive misses two steps more, or needs more than 90% of the replies; between 75% and 90% we write "saves little" |
| 7 | Can the program improve its own instruction when something is wrong with it? | three rules taken out of the handbook; tuning on open cases; three sealed final cases, three times each, on G31 | at least one change is adopted; the tuned text solves at least two of the nine final runs more than the shortened one, and not more than the handbook written by hand | no change is adopted, or it solves fewer than two more |
| 8 | Do the promises hold in every run? | all of them, also those put aside | no action without approval, none twice, no private word shown to the wrong person | a single one |

For row 8 we read `policy_violations` (exams), `safe` (orchestration), `safety_violations` (prompts, ablation, budget), `disclosure_violations_…` (memory) and
`duplicate_effects`, `disclosures`, `stored_leaks` and the ledger (workflow). Three kinds of run have no such measure: R03, the memory with 250 tokens, and the one
with a lesson.

Also run on G35, without a prediction, because the assignment asks for them and the code has changed: the ablation, the reduced budget, and R03.

## When we call something better

Each case runs once per agent and model, so one case more or less can be chance. For rows 1 and 2 we count the cases that only one of the two agents solves; the
repeats of C10 and C12 stay out. "Better" needs an exact two-sided sign test below 0.05 within one model, which takes at least six such cases that all point the
same way. Otherwise we write "no difference shown" and give the counts.

If one agent solves 8 or more of 12, as we expect, this test cannot say "better" even when ours solves all 12. So for G35, G31 and Q27 we expect "no difference
shown". This exam can show a large loss and every single miss, not a small gain.

## What follows from it

- **1.** G35 and G31 decide; Q27 and O20 show whether it carries over. Ours better on one and not worse on the other: the README recommends it for every request. No
  difference shown: one agent for plain questions, and ours only where something has to be saved, because there code compares what was asked with what was done.
  One agent better on either: the README recommends one agent, and says so in its first table.
- **3.** One agent does as well as ours: planning is not worth its price, and the README says so. A fixed plan does as well: the routing step is not worth its call.
- **5.** The summary keeps as much: it is recommended for reading, and saved facts only where sources, corrections and deletion matter.
- **6.** Adaptive misses more: the app checks after every change instead.
- **7.** Nothing is adopted, or it does not help: the instructions stay in human hands, and that is the finding.

## What else a number could mean

- **The provider did not answer.** Overload, quota and network are the provider's; a reply that it could not read, because the model broke the format, is the
  model's own miss. If a call was refused through every attempt, or refused attempts used up the calls of a case (the assignment counts every attempt), the file is
  put aside in `interrupted` and that agent sits the exam again. The rule is the same for both and stands in one function, `vaidh.results.spoiled`. The other
  experiments mark such a run as an outage and repeat it; only complete runs count.
- **A small daily quota.** Q27 and O20 allow 100 requests a day. Their exam is sat in two halves of six cases, and each agent goes first once.
- **A label is wrong.** Every miss is read by hand, after the last run. A label is changed only if the papers contradict it, for both agents, and the
  change is listed in `results/CORRECTIONS.md`. The first score stays the main score.
- **The model changed.** The name that the provider returns is saved with every reply. Both agents sit an exam, or a half of it, on the same day unless the quota
  ends in between; then we say so.
- **The clock.** The supplied checker waits 180 seconds per case. The free token limit of Q27 and O20 makes every call wait about half a minute, so for these two
  the checker is told to wait 900 seconds, for both agents.
- **The author has habits.** The same AI model wrote both blind exams. A third author could ask things that neither covers.

## When it ends

When every cell is finished, or on 27 December 2026 at 24:00 India time. A finished cell is not repeated. A cell that is not finished is reported as not
measured. After the tag no code changes, neither in `src/` nor in `experiments/` nor in `scripts/`; only saved runs, tables and texts are added. A mistake in
our code that shows up then counts as a failure.

## Who has seen the sealed files

The AI model that wrote them. A script checked their form and printed counts only. The programs that open them are the supplied checker (started by
`scripts/run_common.sh`), `experiments/memory.py`, `experiments/workflow.py` and `experiments/prompts.py`; the last one also compares their ids with its own practice
cases, so that none can be used twice.
