# VAIDH: a legal-matter assistant that shows its evidence

Individual project for the Exploration Lab, IIT Kanpur, Agentic AI Developer Assignment.

One application helps a law firm understand a matter, remember it as records change, investigate court judgments,
notice what a change affects, and act only on exact, current approvals. Every task is a configuration of the same code.

**Measured results:** [results/SUMMARY.md](results/SUMMARY.md) · **Ideas studied and credited:**
[docs/INSPIRATION.md](docs/INSPIRATION.md) · **Independent code reviews:** [docs/reviews](docs/reviews)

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
| `orchestration.py` | `single`, `sequential`, `parallel`, `proposed` |
| `common_adapter.py` | The 12 common cases, with a real worker process that is killed and relaunched |
| `memory.py` | Four context strategies, repair, deletion, lessons |
| `retrieval.py`, `research.py` | Search over both vector sets, exact quotes, three investigation strategies |
| `workflow.py`, `story.py` | Reactive, proactive and adaptive workflows; staged story replay |
| `evaluation/`, `optimiser.py` | Scoring, four evaluators, failure attribution, prompt optimisation |

**Rules enforced by code, not by prompts:** who may read what, whether an approval matches the exact action and its
sources are still current, call limits, no duplicate effects, and that a quoted passage exists.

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
| `main` | `gemini-3.5-flash-lite` (Google AI Studio, free tier) | All measured runs, except the AI judge |
| `dev` | `deepseek-v4-flash:free` (Token Harbor) | Development only |
| `judge` | `openai/gpt-oss-120b` (Groq, free tier) | AI judge in the evaluator comparison |
| `alt` | `deepseek-v4.1-flash:free` (Token Harbor) | The app, unless another model is chosen; not used in measured runs |
| `local` | Ollama | Spare |

## Run it

```sh
.venv/bin/python app.py                                                     # the app, on this machine only: http://localhost:8501
.venv/bin/python -m vaidh.story --strategy adaptive --profile main --out state/demo   # connected story (PYTHONPATH=src)
```

Common benchmark, from the data pack's `common/` folder:

```sh
VAIDH_PROFILE=main python check.py --output proposed.json --agent <repo>/.venv/bin/python <repo>/agent.py
```

## Reproduce the experiments

`scripts/run_measured.py STAGE...` runs each cell once, skips finished cells and stops when a daily quota ends.

| Requirement | Stage or command |
|---|---|
| 12 common cases and C10/C12 repeats, both systems (36 runs) | `common` |
| Task 1: four orchestration approaches | `orchestration` |
| Task 2: four memory strategies, two configurations, lesson transfer | `memory` |
| Task 3: three investigation strategies, both retrieval profiles | `investigate score` |
| Task 4: three workflow strategies with failure and restart | `workflow` |
| Task 5: optimise, then compare three prompt conditions on frozen cases | `optimise prompts` |
| Task 5: four evaluators on frozen traces | `evaluators` |
| Component ablation, reduced budget | `ablation budget` |
| Tables | `.venv/bin/python experiments/summary.py` |

Example: `.venv/bin/python scripts/run_measured.py investigate score --phase final`

**Phases.** `dev` runs were used while building. `final` runs came after the code was frozen: `freeze-1` for research, memory, workflow and evaluators, `freeze-3` for the rest. `results/progress.jsonl` records the commit of each cell.
`post_fix` runs repeat a comparison after a fault was found in its final run; both are kept and never pooled.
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
  reference does not list.
- Prompts were developed while looking at the public cases, so those scores do not show how it does on unseen ones.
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
