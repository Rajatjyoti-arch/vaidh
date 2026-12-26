# Setup on macOS, Windows and Linux

You need [Python 3.10 or newer](https://www.python.org/downloads/) and nothing else. No GPU, no Docker. `start.py` installs what is missing into the folder `.venv` on its first
start and changes nothing outside the project folder.

| | macOS and Linux | Windows |
|---|---|---|
| Open a terminal in the project folder | Terminal | right-click the folder, *Open in Terminal* |
| Check everything, no key needed | `python3 start.py review` | `python start.py review` |
| Open the app | `python3 start.py app` | `python start.py app` |

The app is then at <http://localhost:8501>, on this computer only. `Ctrl C` stops it. The other documents write `python`; on macOS and Linux type `python3`.

## 1. The data pack

The assignment's data is not part of this repository. Put the folder `VAIDH_Agentic_AI_Data_230` beside the project folder, or set `VAIDH_DATA_DIR` to its place:

```
some folder/
├── vaidh-agentic-legal/          this project
└── VAIDH_Agentic_AI_Data_230/    the data pack
```

`review` works without it and leaves out the checks that need it. The app and the benchmark need it.

## 2. A free key

Only for new questions to an AI model. Copy `.env.example` to `.env` and fill in the keys you have; the links are in the file. Git ignores `.env`.
`VAIDH_PROFILE` picks the model. Without it the app uses `alt` and the benchmark uses `dev`. In the app the model can also be chosen under *AI model*.

| Profile | Model | Used for |
|---|---|---|
| `main` | `gemini-3.5-flash-lite` (Google AI Studio, free tier) | Main measured model |
| `flash31` | `gemini-3.1-flash-lite` (Google AI Studio, free tier) | Second measured model, a smaller sibling |
| `alt` | `deepseek-v4.1-flash:free` (Token Harbor), hidden reasoning off | Third measured model, and the app's default: the app needs this key, or another choice under *AI model* |
| `qwen`, `oss20` | `qwen/qwen3.8-27b`, `openai/gpt-oss-20b` (Groq, free tier) | Two open models of other families, for the sealed exam |
| `judge` | `openai/gpt-oss-120b` (Groq, free tier) | AI judge in the evaluator comparison, and editor of the third prompt round |
| `dev`, `local` | `deepseek-v4-flash:free`, Ollama | Development, spare |


A comparison is always made within one model. Results of different models are listed separately and never averaged together.

## 3. Search by meaning (optional)

```sh
python start.py encoder
```

This fetches the supplied `bge-m3` encoder (more than 2 GB). It needs Python 3.11 or newer, and on a Mac also Apple silicon with macOS 14. Without it, search falls back to words
only and says so in the output.

## All commands

| Command | What it does |
|---|---|
| `python start.py review` | tests, attacks and saved answers judged again, in one to four minutes |
| `python start.py app [PORT]` | the app |
| `python start.py test` | the tests alone; options of pytest can follow |
| `python start.py benchmark [agent.py or baseline.py] [--only C01 C02]` | the 12 common cases with the supplied `check.py`; needs a key |
| `python start.py run FILE [OPTIONS]` | any other script, for example `experiments/safety.py --dry` |

The connected story: `python start.py run -m vaidh.story --strategy adaptive --profile main --out state/demo`

**The supplied checker by hand**, for your own cases in the same format. On Windows the interpreter is `.venv\Scripts\python.exe`, and `set PYTHONUTF8=1` comes first.

```sh
VAIDH_PROFILE=main python3 check.py --cases my_cases.json --expected my_expected.json --output mine.json --agent <repo>/.venv/bin/python <repo>/agent.py
```

## State and reset

| What | Where | Reset |
|---|---|---|
| App workspace | `state/app/` | Demo controls, then "Start over" in the app |
| Benchmark case | temporary folder, new for every run | automatic |
| Story or experiment run | its own folder under `state/` | a new run starts clean |
| Everything disposable | `state/` | delete the folder |

Resetting for a new case is different from restarting a worker: a restart keeps saved effects, receipts and call counts.


## Where this was tested

| System | What was run | Result |
|---|---|---|
| Linux, Python 3.10, 3.13 and 3.14 | the whole `review` and the start of the app; with 3.13 also everything that needs the data pack | passes |
| macOS 26 on Apple silicon, Python 3.13 | the whole `review` without the data pack, start of the app | passes, about 1 minute |
| Windows Server on GitHub's computers, Python 3.13 | the whole `review` without the data pack, start of the app | passes, about 4 minutes |
| Windows build of Python 3.13 under Wine 11, a Windows emulation on Linux | every part of `review` with the data pack, start of the app | passes |

Tested on 26 December 2026. "Windows Server" is Windows Server 2025. Without the data pack about 100 of the 466 tests are skipped, and the review says so. Not tested: a Mac with an Intel processor, the everyday editions of Windows, and
the optional encoder on macOS and Windows.

Two things differ between the systems and are handled in `src/vaidh/portable.py`: locking a file, and deleting one that is still being read. `start.py` uses Python only, no shell
commands. The workflow `.github/workflows/tests.yml` runs `review` on all three systems.

## If something goes wrong

| What you see | What to do |
|---|---|
| `python` is not found, or opens the Microsoft Store | install Python from python.org and tick *Add python.exe to PATH*; or try `py start.py review` |
| "This project needs Python 3.10 or newer" on a Mac | the Python of Apple's tools is older; install the one from python.org |
| "No module named venv" or "ensurepip is not available" on Debian or Ubuntu | `sudo apt install python3-venv` |
| "address already in use" | choose another port: `python start.py app 8600` |
| The installation was cut off | delete the folder `.venv` and start again |
