# VAIDH Agentic Legal Assistant

Individual project for the IIT Kanpur Exploration Lab Agentic AI assignment (deadline 28 Dec 2026, 11:00 IST).
A legal-team assistant that plans a matter, maintains evolving matter intelligence, investigates court
authorities, proactively handles workflow changes, and evaluates/improves its own prompts.

## Layout

```
src/vaidh/        application code (config, LLM client, ...)
tests/            setup and regression tests
scripts/          setup helpers
../VAIDH_Agentic_AI_Data_230/   supplied data pack (NOT in git)
```

## Setup (from a fresh clone)

Requires Python 3.10+, and a local LLM via Ollama.

```sh
bash scripts/setup_env.sh          # venv, deps, data check, Ollama check
ollama pull qwen2.5:7b             # if not already present
.venv/bin/python -m pytest -q      # setup tests
```

Configuration (environment variables, all optional):

| Variable | Default |
|---|---|
| `VAIDH_DATA_DIR` | `../VAIDH_Agentic_AI_Data_230` |
| `VAIDH_OLLAMA_URL` | `http://localhost:11434` |
| `VAIDH_LLM_MODEL` | `qwen2.5:7b` |
| `VAIDH_STATE_DIR` | `./state` (disposable runtime state, gitignored) |

## Model choice

`qwen2.5:7b` runs locally through Ollama: free, no API key, no GPU required (CPU inference on this machine).
Other installed Ollama models were not selected: the abliterated/coder/security-tuned variants are not
suited to a legal-advice workflow.

## Status

- [x] Repo initialised, data pack verified (230 records, 12 regression cases, 3 research questions)
- [x] Local LLM client
- [ ] Task 1: orchestration and resource selection
- [ ] Task 2: memory and context engineering
- [ ] Task 3: investigation
- [ ] Task 4: proactive workflows
- [ ] Task 5: evaluation and prompt optimisation

## Reuse and contribution (to be completed)

Libraries: numpy (vector search), Ollama (local LLM runtime). Everything else in `src/vaidh/` is original work.

## Skills and tools

`bash scripts/link_skills.sh` links research skills from the local Antigravity (Feynman) and Codex
libraries into `.claude/skills/`. Links are machine-specific and not committed.

Deliberately not connected: the Codex MCP servers are CTF and security tools (CyberChef, Ghidra, Kali over SSH,
Wireshark), and the Antigravity MCP servers are design and Supabase services. None serves this assignment, and the
Kali and Supabase connections would add access this project does not need. Most of the 947 Antigravity skill entries
are dead links to another machine's path (`/home/cyanide/...`), and the bio, chemistry and UI packs are off-topic.
