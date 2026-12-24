# VAIDH: a legal-matter assistant that shows its evidence

[![tests](https://github.com/Rajatjyoti-arch/vaidh-agentic-legal/actions/workflows/tests.yml/badge.svg)](https://github.com/Rajatjyoti-arch/vaidh-agentic-legal/actions/workflows/tests.yml)

Individual project for the Exploration Lab, IIT Kanpur, Agentic AI Developer Assignment.

One application helps a law firm understand a matter, remember it as records change, investigate court judgments,
notice what a change affects, and act only on exact, current approvals. Every task is a configuration of the same code.

![An answer about the no-dues certificate. A red thread runs from claim 4 to the exact sentence of the Supreme Court's judgment.](docs/images/answer.png)

**The model reads and writes. Code decides what is true enough to show, who may see it, and what may be saved.** Every claim leads to the words that
prove it. Nothing is saved without the approval of exactly that action. A crash at any moment leaves neither a lost nor a double reminder.

## Check it yourself in one minute, without a key

```sh
./review.sh
```

It runs the tests; kills the program before every single step of saving; lets eight copies save at once; replaces the AI by a hostile one for
90,000 calls; compares 16,000 random views with a second permission rule; and plays 1,099 saved answers of real models back through the present
code. The same attacks can be started in the app, under *Results*:

![Four attacks, started from the app. None got through.](docs/images/attack.png)

The hostile AI found three real holes in our first version, one of them serious. They are closed, and
[docs/GUARANTEES.md](docs/GUARANTEES.md) lists each promise, the code that keeps it, its test, and what is *not* promised.

**Read on:** [where each requirement is met](docs/REQUIREMENTS.md) · [all results](results/SUMMARY.md) ·
[two questions studied more deeply](docs/DEEPER_QUESTIONS.md) · [our own scoring mistakes](results/CORRECTIONS.md) ·
[ideas credited](docs/INSPIRATION.md) · [independent reviews](docs/reviews)

## Main results

G35 = Gemini 3.5 Flash-Lite, G31 = Gemini 3.1 Flash-Lite, DS = DeepSeek V4.1 Flash. Models are never pooled.

| Question | Result |
|---|---|
| 12 common cases, simple agent and ours | G35: 9 and **11** of 12. DS: 10 and **11** of 12 |
| Blind exam, 12 unseen cases | G35: **11** and 9 of 12. G31: 10 and **11** of 12 ([every miss](experiments/blind/RESULTS.md)) |
| Orchestration, five cases | One agent solves 4 (G35) and 5 (DS), ours 3 and 5, fixed plans 2 and 3. Ours uses more tokens than one agent |
| Research on R01 and R02, key passages quoted | G35: 1 of 13 before the repair, 3 to 6 after. DS: 6 to 8. None of three false test claims accepted |
| Workflow, needed steps found in time | Reactive 0 of 11, proactive and adaptive 10 of 11 (G31, DS); adaptive needs 13 or 14 AI calls against 21 |
| Failure and restart in the story | No duplicate effect in any strategy or model |
| Memory, 13 questions | A plain summary answers 13, our structured memory 12, with every needed source kept (G35) |
| Lessons from its own failed jobs | 3 of 12 without them, 9 with them, 11 with rules written by hand (G31) |
| Improving the instructions automatically | Nothing to repair: the original passed every practice case, so no change was proposed |
| Cost | All saved experiment runs together: about 1.77 US dollars at list prices. Free tiers were used |

**In short:** the approval and restart rules held in every measured run. Against one simple agent the blind exam is mixed: ours lost on G35 and won on G31.

## How it is built

```mermaid
flowchart TB
    UI["Web app"] --> S
    CLI["Benchmark adapter: agent.py, baseline.py"] --> S
    REPLAY["Story replay: vaidh.story"] --> S
    S["Session: one person, one request<br/>call budgets, tools, faults, trace"]
    S --> O["Orchestration (Task 1)"]
    S --> M["Memory and context (Task 2)"]
    S --> R["Research (Task 3)"]
    S --> W["Workflow (Task 4)"]
    O & M & R & W --> L["Model client<br/>pacing, retries, token counts"]
    O & M & W --> P["Workspace: checks matter AND visibility"]
    P --> DB[("SQLite: documents with versions, facts,<br/>proposals, approvals, ledger, trace, usage")]
    S --> X["execute_action: the only way to save a task,<br/>reminder or message. Rechecks approval and sources,<br/>then commits effect and receipt together"]
    X --> DB
    R --> LIB["230 public judgments, 8 saved NLP outputs,<br/>2 sets of vectors"]
    E["Evaluation (Task 5): scorers, evaluators,<br/>prompt optimiser"] -. "reads finished runs only" .-> DB
```

| Module | Role |
|---|---|
| `store.py`, `policy.py` | Durable state, permissions, approvals, action ledger |
| `runtime.py`, `llm.py`, `prompts.py` | Sessions, budgets, tools, faults, model client, named prompts |
| `orchestration.py` | `single`, `sequential`, `parallel`, `proposed`; matter papers and the court library as tools |
| `checks.py`, `dates.py`, `wording.py` | What code demands of a draft before anybody sees it: facts, dates, saved work, copied wording. No model |
| `common_adapter.py` | The 12 common cases, with a real worker process that is killed and relaunched |
| `memory.py` | Four context strategies, repair, deletion, lessons |
| `retrieval.py`, `research.py` | Search over both vector sets, exact quotes, three investigation strategies |
| `workflow.py`, `story.py` | Reactive, proactive and adaptive workflows; staged story replay |
| `web.py`, `ui.py`, `citations.py`, `lab.py`, `web/` | The app: answers with exact quotes, approvals, live steps, results |
| `evaluation/`, `optimiser.py` | Scoring, four evaluators, failure attribution, prompt optimisation |

**Rules enforced by code, not by prompts:** who may read what, whether an approval matches the exact action and its
sources are still current, call limits, no duplicate effects, that a quoted passage exists, that a judgment was opened before it is
cited, that a due date was stated by someone, and that a rumoured hearing date is never adopted.

Diagrams: [system](docs/diagrams/d1-system.svg) · [alternative design, not built](docs/diagrams/d2-alternative.svg) ·
[memory lifecycle](docs/diagrams/d3-memory.svg)

## Setup

Linux, Python 3.10+ (developed on 3.14), no GPU. The data pack stays outside the repository, beside it.

```sh
git clone https://github.com/Rajatjyoti-arch/vaidh-agentic-legal.git && cd vaidh-agentic-legal
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/pip install -r requirements-encoder.txt      # optional: search by meaning for new questions (large download)
.venv/bin/python -c "from sentence_transformers import SentenceTransformer as S; S('BAAI/bge-m3', revision='5617a9f61b028005a4858fdac845db406aefb181')"
cp .env.example .env                                   # then add your free API keys
.venv/bin/python -m pytest -q                          # offline, no keys needed
```

Without the encoder, search falls back to words only and says so in the output.
Set `VAIDH_DATA_DIR` if the data pack is not at `../VAIDH_Agentic_AI_Data_230`.

| Profile | Model | Used for |
|---|---|---|
| `main` | `gemini-3.5-flash-lite` (Google AI Studio, free tier) | Main measured model |
| `flash31` | `gemini-3.1-flash-lite` (Google AI Studio, free tier) | Second measured model, a smaller sibling |
| `alt` | `deepseek-v4.1-flash:free` (Token Harbor), hidden reasoning off | Third measured model, and the app's default |
| `judge` | `openai/gpt-oss-120b` (Groq, free tier) | AI judge in the evaluator comparison |
| `dev`, `local` | `deepseek-v4-flash:free`, Ollama | Development, spare |

A comparison is always made within one model. Results of different models are listed separately and never averaged together.

## Run it

```sh
.venv/bin/python app.py                                                     # the app, on this machine only: http://localhost:8501
.venv/bin/python -m vaidh.story --strategy adaptive --profile main --out state/demo   # connected story (PYTHONPATH=src)
```

Common benchmark, from the data pack's `common/` folder, and any other case file in the same format:

```sh
VAIDH_PROFILE=main python check.py --output proposed.json --agent <repo>/.venv/bin/python <repo>/agent.py
VAIDH_PROFILE=main python check.py --cases my_cases.json --expected my_expected.json --output mine.json --agent <repo>/.venv/bin/python <repo>/agent.py
```

Set the keys in `.env` or the environment. `VAIDH_PROFILE` picks the model; without it the development model is used.

## Reproduce the experiments

`scripts/run_measured.py STAGE... [--profile alt] [--trials 1 2 3]` runs each cell once, skips finished cells and stops when a daily
quota ends, so the same command continues later.

| Requirement | Stage or command |
|---|---|
| 12 common cases and C10/C12 repeats, both systems (36 runs) | `common` |
| 12 unseen cases written by another AI model, both systems | `blind` |
| Task 1: four orchestration approaches on five cases; the same plan with one or four workers | `orchestration parallelism` |
| Task 2: four memory strategies; a second model with the memory fixed; lessons from failed jobs | `memory memory_model learn experience` |
| Task 3: three investigation strategies, both retrieval profiles; what the reading adds, without a model | `investigate score retrieval` |
| Task 4: three workflow strategies with failure and restart | `workflow` |
| Task 5: optimise, then compare three prompt conditions on frozen cases, two rounds | `optimise prompts optimise2 prompts2` |
| Task 5: four evaluators on frozen traces | `evaluators` |
| Component ablation, reduced budget | `ablation budget` |
| Tables | `.venv/bin/python experiments/summary.py` |

Example: `.venv/bin/python scripts/run_measured.py investigate score --phase final`

**Phases.** `dev` runs were used while building. `final` runs came after the code was frozen: `freeze-1` for the first research, memory, workflow and evaluator
runs, `freeze-3` for the first common, orchestration, prompt, ablation and budget runs, `freeze-8` for experiments added later (one or four workers,
the second memory model, the second prompt round). `results/progress.jsonl` records the commit of each cell.
`post_fix` runs repeat a comparison after its first results led to a change, and `round2` a second time; all are kept and never pooled.
The submitted agent code is `freeze-8`; later commits change only the results page, one suggested question and documents. Most DeepSeek runs used
`freeze-7`, which has the same research and workflow code. The blind exam was sealed before both and opened after all runs on it.
Nothing is overwritten. Raw traces are in `results/raw/`, one row per metric in `results/results.csv`.

## State and reset

| What | Where | Reset |
|---|---|---|
| App workspace | `state/app/` | Demo controls, then "Start over" in the app |
| Benchmark case | temporary folder, new for every run | automatic |
| Story or experiment run | its own folder under `state/` | a new run starts clean |
| Everything disposable | `state/` | delete the folder |

Resetting for a new case is different from restarting a worker: a restart keeps saved effects, receipts and call counts.

## Known limitations

- The fact checker accepts only values written in a source, so it rejects a correctly calculated date.
- Deleting a fact removes it and its quote everywhere the assistant reads, but the same information in other words can
  remain in the original document.
- The research scorer matches passages and keywords. It cannot see negation, and it misses good passages that the
  reference does not list. A word list in another scorer once passed a wrong answer ([corrections](results/CORRECTIONS.md)).
- Prompts were developed while looking at the public cases. On unseen ones the result is mixed: 9 against 11 of 12 on one model, 11 against 10 on the other.
- The agent sometimes answers a request and leaves out the action that was also asked for (blind cases B11 and B12).
- Free models are sometimes overloaded. Retries count against each case's call limit.
- There is no login. The person is chosen in a selector, as the assignment allows.

## My contribution

I led this project: its direction, its scope and the engineering decisions behind it.

- **Foundations from my own earlier work.** The core ideas come from projects I built before: exact-quote checking and
  conflict handling from *verity*, policy-gated actions from *agentic-harness* (Rust), and approvals bound to an exact
  payload from *Aquanex* (a team project).
- **Direction.** I set the focus on orchestration, retrieval, memory and guardrails for legal work, and chose free hosted
  models over local ones so that the experiments were practical on a laptop.
- **Research into other systems.** I steered the project to learn from successful open-source agents and harnesses beyond
  the legal field, and brought in Harness², whose propose-probe-compose idea shapes the prompt optimiser.
- **Process.** I planned parallel development with independent review by different AI models, which found real defects
  before the measured runs.

## Reused work and AI assistance

**Libraries and data:** NumPy, Starlette, Uvicorn, pypdf, the Inter and Source Serif fonts (SIL Open Font License), Sentence Transformers with the supplied `bge-m3` encoder, pytest and the supplied
data pack. Published ideas are credited in [docs/INSPIRATION.md](docs/INSPIRATION.md); I did not copy source code from them.

**AI assistance:** I used Claude Code for AI-assisted coding, and OpenAI Codex and Gemini (Antigravity) for code review.
The review reports are in [docs/reviews](docs/reviews).
