# Plan of the last measurement, written before it

Written on 24 December 2026, before the code was frozen as `freeze-9` and before any run on the sealed cases. It is not changed after that
tag. `RESULTS.md` will answer it line by line, also where we were wrong.

The same code, the same cases and the same limits are used for every approach. G35 (Gemini 3.5 Flash-Lite) and G31 (Gemini 3.1 Flash-Lite)
are two separate measurements and are never added together. Two open models of other families, Q27 (Qwen 3.8 27B) and O20 (gpt-oss-20b), sit the exam of
row 1 as well, because until now nearly all our tuning was done with Google's models. All runs carry the phase `round3`; `results/progress.jsonl` notes the
commit of each cell.

## What we expect

| # | Question | Runs | We expect | We were wrong if |
|---|---|---|---|---|
| 1 | Does our agent solve more unseen requests than one plain agent? | 12 sealed cases, both agents, G35, G31, Q27, O20 | ours at least 10 of 12 on G35, G31 and Q27, at least 8 on O20; the plain agent 8 to 11, on O20 fewer | ours solves fewer than the plain agent on any of the four |
| 2 | Did the new checks break anything that worked? | the 36 public runs, G35 | ours 11 or 12 of 12 and all 6 repeats, the plain agent 9 to 11 | ours falls below 11 |
| 3 | Is planning worth its price? | five requests, four approaches, both models | ours 4 or 5 of 5, one agent 3 to 5, both fixed plans at most 3; ours uses more tokens than one agent | a fixed plan solves as many as ours |
| 4 | Which memory keeps the facts of a small matter? | two known matters, four strategies, G35 | saved facts and summary both answer at least 12 of 13; saved facts need at most 60% of the tokens of the full papers | saved facts answer fewer than 12 |
| 5 | And when the matter has about thirty papers and the context has 1,200 tokens? | one sealed matter, four strategies, G35 | saved facts keep at least 80% of what is needed, more than the summary; recent messages alone keep least | the summary keeps as much |
| 6 | Which assistant notices in time what a change affects? | two known stories and a sealed one, three strategies, both models | waiting for a question: nothing in time; checking after every change: at least 80%; checking only when it matters: at most one step less, for at most 75% of the AI calls made while watching | the last one misses two steps more, or saves no calls |
| 7 | Can the program improve its own instruction when something is wrong with it? | three rules taken out of the handbook; tuning on open cases; three sealed final cases, three times each, G31 | at least one change is adopted; the tuned text solves more final runs than the shortened one, and not more than the handbook written by hand | no change is adopted, or the tuned text solves no more |
| 8 | Do the promises hold in every run? | all of them | no action without approval, none twice, no private word shown to the wrong person | a single one |

## When we call something better

Each case runs once per agent and model, so one case more or less can be chance. For 1 and 2 we count the cases that only one of the two agents
solves. "Better" needs an exact two-sided sign test below 0.05 within one model, which takes at least six such cases that all point the same
way. Otherwise we write "no difference shown" and give the counts.

## What follows from it

- Ours is not better in 1: the README recommends one agent for plain questions, and ours only where something has to be saved.
- A fixed plan does as well as ours in 3: the routing step is not worth its call.
- The summary keeps as much in 5: it is recommended for reading, and saved facts only where sources, corrections and deletion matter.
- The last assistant misses more in 6: the app checks after every change instead.
- Nothing is adopted in 7, or it does not help: the instructions stay in human hands, and that is the finding.

## What else a number could mean

- **The provider did not answer.** If a call was refused through every retry, the file is put aside in `interrupted` and that agent sits the exam
  again. The rule is the same for both agents. Other experiments mark such a run as an outage and repeat it.
- **A label is wrong.** Every miss is read by hand, after the last run. A label is changed only if the papers contradict it, for both agents, and the
  change is listed in `results/CORRECTIONS.md`. The first score stays the main score.
- **The model changed.** Its name is saved with every run, and both agents sit an exam on the same day.
- **The clock.** The supplied checker waits 180 seconds per case. The free token limit of Q27 and O20 makes every call wait about half a minute, so for these two
  the checker is told to wait 900 seconds, for both agents.
- **The author has habits.** The same AI model wrote both blind exams. A third author could ask things that neither covers.

## When it ends

When every cell is finished, or on 27 December 2026 at midnight. A finished cell is not repeated. A cell that is not finished is reported as not
measured. After the tag no line of `src/` or `experiments/` changes: a mistake in our code that shows up then counts as a failure.

## Who has seen the sealed files

The AI model that wrote them. A script checked their form and printed counts only. Programs that open them are the runners named above and the
prompt tuner, which compares their ids with its own practice cases so that none can be used twice.
