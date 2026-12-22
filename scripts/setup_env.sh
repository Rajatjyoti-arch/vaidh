#!/usr/bin/env bash
# One-time local setup: virtualenv, dependencies, data check, model check.
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -m venv .venv
.venv/bin/python -m pip install -q --upgrade pip
.venv/bin/python -m pip install -q -r requirements.txt
.venv/bin/python -m pip install -q -r ../VAIDH_Agentic_AI_Data_230/requirements.txt
.venv/bin/python ../VAIDH_Agentic_AI_Data_230/verify_data.py >/dev/null && echo "data: OK"
curl -sf http://localhost:11434/api/tags >/dev/null && echo "ollama: running" || echo "ollama: NOT running (start it: ollama serve)"
