# VAIDH: a legal-matter assistant that shows its evidence

[![tests](https://github.com/Rajatjyoti-arch/vaidh-agentic-legal/actions/workflows/tests.yml/badge.svg)](https://github.com/Rajatjyoti-arch/vaidh-agentic-legal/actions/workflows/tests.yml)

Individual project for the Exploration Lab, IIT Kanpur, Agentic AI Developer Assignment.

One application helps a law firm understand a matter (one legal case with its papers), remember it as records change, investigate court judgments,
notice what a change affects, and act only on exact, current approvals. Every task is a configuration of the same code.

![An answer about the no-dues certificate. A red thread runs from claim 4 to the exact sentence of the Supreme Court's judgment.](docs/images/answer.png)

**The model reads and writes. Code decides what may be shown as confirmed, who may see it, and what may be carried out.** Every claim links to an exact
quotation from its source; whether that proves the claim is for the lawyer. A date or an amount that no paper states is never shown as confirmed. No reminder, task
or message takes effect without a person's approval of exactly that action. If the program is killed at any moment, no reminder is lost or saved twice.

## Check it yourself in about two minutes, without a key

```sh
git clone https://github.com/Rajatjyoti-arch/vaidh-agentic-legal.git && cd vaidh-agentic-legal
./review.sh      # installs itself on the first start; Linux, Python 3.10 or newer
```

It works without the assignment's data pack too, then without the tests and saved answers that need it.

| What it does | What it would find |
|---|---|
| Runs more than 450 tests | a promise that is broken |
| Kills the program before every single step of saving, then starts it again | a lost or a double reminder |
| Lets eight copies save the same action at once | the same |
| Replaces the AI by a hostile one for 107,000 calls, with a lawyer who approves everything unread | a forged approval, a private word in the wrong place |
| Damages every reply of the AI for 3,000 simulated days of work, and lets it lie about a hearing date | a crash; an invented date shown as confirmed, reported or drafted |
| Compares 16,000 random views with a second, separate permission rule | somebody who sees too much, or too little |
| Plays 1,099 saved answers of real models back through the present code | a change that makes an old answer worse |

The same attacks can be started in the app, under *Results*:

![Five attacks, started from the app. None got through.](docs/images/attack.png)

The attacks and a second reading of the code found real holes in our own earlier versions: private wording in a shared record, an internal title on a message to the
client, a crash when a model sent a list where a word belongs, and an invented date that a model first saved as a fact and then reported as proved.
[docs/GUARANTEES.md](docs/GUARANTEES.md) lists each promise, the code that keeps it, its test, and what is *not* promised. A second tool, `scripts/knockout.py`,
takes away one function after the other and counts how many losses a test notices: 530 of 546, and the other sixteen
are listed in the tool with the reason why no test can.

**Read on:** [where each requirement is met](docs/REQUIREMENTS.md) · [the required comparisons at a glance](docs/COMPARISONS.md) · [all results](results/SUMMARY.md) · [what was tried, and what was dropped](docs/DECISIONS.md) ·
[the plan of the last measurement, written before it](experiments/sealed/PLAN.md) · [two questions studied more deeply](docs/DEEPER_QUESTIONS.md) ·
[our own scoring mistakes](results/CORRECTIONS.md) · [glossary](docs/GLOSSARY.md) · [ideas credited](docs/INSPIRATION.md) · [independent reviews](docs/reviews)

## Main results

**The submitted version, `freeze-9`, has no numbers yet.** It is measured from 24 to 27 December on new sealed exams; what we expect was
[written down before](experiments/sealed/PLAN.md), and the results are added when every run has ended, also where we were wrong. This section shows the versions
before it: `freeze-8`, and for most DeepSeek runs `freeze-7`. A freeze is a git tag after which the code of a measurement does not change.

**Models:** G35 = Gemini 3.5 Flash-Lite, G31 = Gemini 3.1 Flash-Lite, DS = DeepSeek V4.1 Flash. They are never added together.

**Approaches:** *One agent* is one model with all tools that answers alone (`baseline.py`). *Ours* (`agent.py`) first decides whether one agent is enough or a plan with
several parts is needed; then code checks the draft and sends objections back, at most three times. The two *fixed plans* gather and analyse in parts for every
request, one after the other or side by side. What may be read and saved is controlled by the same code for all of them.

| Requests solved | Model | One agent | Ours | Fixed plans, in a row and side by side |
|---|---|---|---|---|
| 12 common cases, known while building | G35 | 9 | 11 | |
| | DS | 10 | 11 | |
| 12 blind cases, written by OpenAI Codex, unseen ([every miss](experiments/blind/RESULTS.md)) | G35 | 11 | 9 | |
| | G31 | 10 | 11 | |
| 5 requests that invite planning | G35 | 4 | 3 | 2 and 2 |
| | DS | 5 | 5 | 3 and 3 |

One run per case: these differences are too small to call either agent better. Ours uses more tokens than one agent. C10 and C12 were run three times more: with
this version all three passed for both agents (G35); in the first measurement one of the three C10 runs lost a reminder, for both.

| Question | Result |
|---|---|
| Two legal research questions: does a no-dues certificate end every further claim (R01), and does financial difficulty undo every settlement (R02)? | Key passages quoted, of 13. G35: 1 with our first way of reading judgments, 3 to 6 with the present one, depending on the search strategy. DS: 6 to 8. None of three false test claims was accepted. Not fully blind, see [the study](docs/DEEPER_QUESTIONS.md) |
| Which assistant notices in time what a new paper affects? Two stories whose papers arrive one after the other, 11 needed steps | Waiting for a question: 0. Checking after every change: 10. Checking only when it matters: 10, with 13 or 14 AI calls instead of 21 (G31, DS). On G35 only an earlier version was measured: 0, 7 and 5 |
| Failure and restart in the middle of a story | No double and no unapproved effect in any strategy or model. Ready again after 0.23 seconds (median of 23 runs), without an AI call |
| Which memory answers 13 questions about two matters? | A plain summary 13, our saved facts 12, with every needed fact in front of the model (G35) |
| Can lessons from its own failures replace missing rules? | One agent with three rules taken away on purpose solves 3 of 12 runs, with its own lessons 9, with the rules back 11 (G31; four requests by the author, three runs each) |
| Can the program improve its instruction by itself? | Nothing to repair: the original passed every practice case, so no change was proposed |
| Cost | About 2.0 US dollars at list prices for all measured runs, about 3.8 for every request ever sent, development and failed ones included. Free tiers were used |

**In short:** in no measured run was anything done without approval or done twice. Reading more of a few judgments helped more than further reasoning. Planning
shows no clear gain over one agent.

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
| `alt` | `deepseek-v4.1-flash:free` (Token Harbor), hidden reasoning off | Third measured model, and the app's default: the app needs this key, or another choice under *AI model* |
| `qwen`, `oss20` | `qwen/qwen3.8-27b`, `openai/gpt-oss-20b` (Groq, free tier) | Two open models of other families, for the sealed exam |
| `judge` | `openai/gpt-oss-120b` (Groq, free tier) | AI judge in the evaluator comparison, and editor of the third prompt round |
| `dev`, `local` | `deepseek-v4-flash:free`, Ollama | Development, spare |

A comparison is always made within one model. Results of different models are listed separately and never averaged together.

## Run it

```sh
.venv/bin/python app.py                                                     # the app, on this machine only: http://localhost:8501
PYTHONPATH=src .venv/bin/python -m vaidh.story --strategy adaptive --profile main --out state/demo   # the connected story
```

Common benchmark, from the data pack's `common/` folder, and any other case file in the same format:

```sh
VAIDH_PROFILE=main python check.py --output proposed.json --agent <repo>/.venv/bin/python <repo>/agent.py
VAIDH_PROFILE=main python check.py --cases my_cases.json --expected my_expected.json --output mine.json --agent <repo>/.venv/bin/python <repo>/agent.py
```

Set the keys in `.env` or the environment. `VAIDH_PROFILE` picks the model. Without it the app uses `alt` and the benchmark uses `dev`.

## Reproduce the experiments

`scripts/run_measured.py STAGE... [--profile alt] [--trials 1 2 3]` runs each cell once, skips finished cells and stops when a daily
quota ends, so the same command continues later.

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
| Attacks, and saved answers judged again; no model | `.venv/bin/python experiments/safety.py`, `experiments/replay.py` |
| Tables | `.venv/bin/python experiments/summary.py` |

Example: `.venv/bin/python scripts/run_measured.py investigate score --phase final`

**Phases.** `dev` runs were used while building. `final` runs came after the code was frozen: `freeze-1` for the first research, memory, workflow and evaluator
runs, `freeze-3` for the first common, orchestration, prompt, ablation and budget runs, `freeze-8` for experiments added later (one or four workers,
the second memory model, the second prompt round). `results/progress.jsonl` records the commit of each cell started with `run_measured.py`; the exams of `post_fix`
were started by hand, before anything in the agents had changed since the tag.
`post_fix` runs repeat a comparison after its first results led to a change, and `round2` a second time; all are kept and never pooled.
They used `freeze-8`, with two exceptions: most DeepSeek runs used `freeze-7`, which has the same research and workflow code, and the first repeats on G35 (workflow, and
research with the first way of reading) still ran on the code of `freeze-3` or earlier. The first blind exam was sealed before both tags and opened after all runs on it.

The submitted code is `freeze-9`. It answers to every miss of that exam, so it needed new sealed exams. They are measured in the phase `round3`, and
[the plan](experiments/sealed/PLAN.md) with our predictions was committed before the tag. The research strategies give the model the same material as in `freeze-8` (the court's final order, which is new, goes to the planning agent only), so R01 and R02 were not
repeated.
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

- The fact checker accepts a value that is written in a source, and a date that follows from a written date and a written period. Any other calculation is refused.
  Names, and statements without a date or an amount, are checked in the planning agent's reported facts only.
- Deleting a fact removes its quote from the memory, from summaries and from recalled history, and with a contact detail all others of the same person. The paper itself
  stays as it is, and the everyday assistant reads papers in full.
- The research scorer matches passages and keywords. It cannot see negation, and it misses good passages that the
  reference does not list. A word list in another scorer once passed a wrong answer ([corrections](results/CORRECTIONS.md)).
- Prompts were developed while looking at the common cases. On unseen ones no difference to one agent is shown: ours 9 against 11 on G35, and 11 against 10 on G31.
- Code now compares what was asked with what was saved, because the agent used to forget the second half of a request (blind cases B11 and B12). It relies on
  the model's own list of what was asked, so something that is missing from that list can still be missed.
- Free models are sometimes overloaded. Retries count against each case's call limit.
- Nearly all tuning was done with Google's models. Practice with gpt-oss-120b and gpt-oss-20b, one other family, showed further gaps on the last evening; the next family
  may show more.
- The agent chooses its tools and resources, not its model: that is set for a whole run. The app uses lessons but does not write any by itself.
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
