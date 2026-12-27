# Reproduce the experiments

First the [setup](SETUP.md), with the data pack and a key. Then:

```sh
python start.py run scripts/run_measured.py STAGE... [--profile alt] [--trials 1 2 3]
```

This runs each cell once, skips finished cells and stops when a daily quota ends, so the same command continues later.

| Requirement | Stage or command |
|---|---|
| 12 common cases and C10/C12 repeats, both systems (36 runs) | `common` |
| 12 unseen cases written by OpenAI Codex, both systems; a second, sealed exam for the last version | `blind`, `sealed` |
| A sealed matter of about thirty papers, and a third sealed story | `memory_long`, `workflow_sealed` |
| Task 1: four orchestration approaches on five cases; the same plan with one or four workers | `orchestration parallelism` |
| Task 2: four memory strategies; a second model with the memory fixed; lessons from failed jobs | `memory memory_model learn experience` |
| Task 3: three investigation strategies, both retrieval profiles; what the reading adds, without a model; the evolving question R03 | `investigate score retrieval evolving` |
| Task 4: three workflow strategies with failure and restart | `workflow` |
| Task 5: optimise, then compare three prompt conditions on frozen cases, three rounds | `optimise prompts optimise2 prompts2 optimise3 prompts3` |
| Task 5: four evaluators on frozen traces | `evaluators` |
| Component ablation, reduced budget | `ablation budget` |
| Attacks, and saved answers judged again; no model | `python start.py run experiments/safety.py`, `experiments/replay.py` |
| The lean version (phase `lean1`) | on the tag `freeze-9`: `git apply docs/designs/lean.patch`, then `sealed common blind --phase lean1 --agents lean` |
| Tables | `python start.py run experiments/summary.py` |

Example: `python start.py run scripts/run_measured.py investigate score --phase final`

**Frozen versions.** Each is a commit of this repository. If your copy has no tags, use the commit instead of the name, for example `git diff a64d49d -- src`.

| Name | Commit | Date |
|---|---|---|
| `freeze-1` | `5c00ac6` | 23 December, 01:28 2026 |
| `freeze-2` | `ad7a03e` | 23 December, 01:53 2026 |
| `freeze-2-research` | `9e12cb4` | 23 December, 01:38 2026 |
| `freeze-3` | `409ea59` | 23 December, 12:58 2026 |
| `freeze-4` | `21e333a` | 23 December, 18:25 2026 |
| `freeze-5` | `e72a3a0` | 23 December, 20:30 2026 |
| `freeze-6` | `5e61548` | 24 December, 00:28 2026 |
| `freeze-7` | `4ae5d14` | 24 December, 02:14 2026 |
| `freeze-8` | `95acd3e` | 24 December, 02:40 2026 |
| `freeze-9` | `a64d49d` | 24 December, 21:55 2026 |

**Phases.** `dev` runs were used while building. `final` runs came after the code was frozen: `freeze-1` for the first research, memory, workflow and evaluator
runs, `freeze-3` for the first common, orchestration, prompt, ablation and budget runs, `freeze-8` for experiments added later (one or four workers,
the second memory model, the second prompt round). `results/progress.jsonl` records the commit of each cell started with `run_measured.py`; the exams of `post_fix`
were started by hand, before anything in the agents had changed since the tag.
`post_fix` runs repeat a comparison after its first results led to a change, and `round2` a second time; all are kept and never pooled.
They used `freeze-8`, with two exceptions: most DeepSeek runs used `freeze-7`, which has the same research and workflow code, and the first repeats on G35 (workflow, and
research with the first way of reading) still ran on the code of `freeze-3` or earlier. The first blind exam was sealed before both tags and opened after all runs on it.

The submitted code is `freeze-9`. It answers to every miss of that exam, so it needed new sealed exams. They were measured in the phase `round3`, and
[the plan](../experiments/sealed/PLAN.md) with our predictions was committed before the tag; [RESULTS.md](../experiments/sealed/RESULTS.md) answers it line by line. The research strategies give the model the same material as in `freeze-8` (the court's final order, which is new, goes to the planning agent only), so R01 and R02 were not
repeated.

The tag `freeze-9` is exactly what was measured. This version differs from it in three small things, and `git diff freeze-9 -- src scripts experiments/*.py` shows them all:

- **Windows:** locking, deleting and waiting for files work there too, and the tests do not wait for the disk after every step.
- **One crash, found on 26 December after the last run:** in research, when the model asked for a judgment by something that is not a name, such as a list. It came in 5 of 1,200 research days
  with a damaged model, and in 0 of the first 500 of the same days after the correction.
- **The results page of the app** shows one more table.

Every prompt stays the same: 220 scripted request runs send the same messages with both versions.

Nothing is overwritten. Raw traces are in `results/raw/`, one row per metric in `results/results.csv`.

