# Practice runs of 24 December

Runs made while building, after the first blind exam had been opened (`experiments/practice.py`). They helped to decide what stays in the code. They
are no measurement: the cases were known by then. The runs of the two open models are here with their misses, before and after each repair.

| Folder | Cases | Model | Solved |
|---|---|---|---|
| `24-183935-blind-main-proposed`, `24-190509-blind-main-proposed` | first blind exam, 5 and 7 cases | Gemini 3.5 Flash-Lite | 12 of 12 |
| `24-190509-practice-flash31-proposed` | practice exam | Gemini 3.1 Flash-Lite | 12 of 12 |
| `24-184125-orch-main-proposed` | orchestration, two requests | Gemini 3.5 Flash-Lite | 2 of 2 |
| `24-184125-orch-flash31-proposed` | orchestration, one request | Gemini 3.1 Flash-Lite | 0 of 1, no judgment was looked for; the check came from this miss |
| `24-184348-orch-flash31-proposed` | orchestration, three requests, among them the one just missed | Gemini 3.1 Flash-Lite | 3 of 3 |
| `24-200703-blind-judge-proposed` | first blind exam, before the repairs | gpt-oss-120b | 8 of 12 |
| `24-201703-blind-judge-proposed` | the four missed ones again, after them | gpt-oss-120b | 4 of 4 |
| `24-203659-practice-judge-proposed` | practice exam, six harder cases | gpt-oss-120b | 6 of 6 |
| `24-201704-blind-oss20-proposed` | first blind exam; the code was repaired while it ran, no case was repeated | gpt-oss-20b | 6 of 12 |
