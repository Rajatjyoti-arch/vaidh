# Blind exam: results

Twelve cases written by another AI model. Their hashes are in `SHA256.txt`. The files were opened only after every run on them had finished
(24 December 2026). The code was not changed afterwards.

| Model | One agent | Ours |
|---|---|---|
| Gemini 3.5 Flash-Lite | **11 of 12** | 9 of 12 |
| Gemini 3.1 Flash-Lite | 10 of 12 | **11 of 12** |

This exam does not show that our design is better. Each case ran once per agent and model, so one or two cases can be chance.

## Every miss

| Case | Who missed it | What happened | Whose fault |
|---|---|---|---|
| B06 | all four runs | The answer was right (16 days, exception 4 days). The source list was wrong: three runs put the rule they relied on under "rejected", one did not list the misused rule as rejected. | the agents |
| B09 | one agent, Gemini 3.1 | Right date, but not reported as the proposed date, a field that both agents are told about. | the agent |
| B11 | ours, Gemini 3.5 | Found the deadline and stopped. It never prepared the client update for approval. | our agent |
| B12 | ours, Gemini 3.5 | Reported the owner and the date of an approved task, but never created it and did not say so. | our agent |

After reading the cases we found no label that had to be changed, so the raw score is also the reviewed score.

## What it shows

In B11 and B12 our agent answered the question and left out the action that was also asked for. The check before the final answer looks at
facts, sources and saved records. It does not ask "was everything requested also done?". That is the next thing to build, and a new
sealed exam would be needed to measure it.
