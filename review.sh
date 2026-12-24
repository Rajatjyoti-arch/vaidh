#!/usr/bin/env bash
# Everything that can be checked without a key and without a model, in about a minute:  ./review.sh
# Set VAIDH_DATA_DIR if the assignment's data pack is not at ../VAIDH_Agentic_AI_Data_230. Without it, tests that need it are skipped.
cd "$(dirname "$0")" || exit 1
py=.venv/bin/python
[ -x $py ] || { echo "Installing into .venv, once"; python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt || exit 1; }
step() { printf '\n\033[1m%s\033[0m\n' "$1"; }
step "1. Tests"
$py -m pytest -q 2>&1 | tail -n 3
step "2. Attacks: killed at every step of saving, eight copies at once, a hostile AI, an AI that answers nonsense, random permission worlds"
$py experiments/safety.py --dry --seed "$(date +%s)" 2>/dev/null | sed -E 's/  \{.*//'
if [ -d "${VAIDH_DATA_DIR:-../VAIDH_Agentic_AI_Data_230}/common" ]; then
  step "3. Every saved answer of a real model, judged again by the present code"
  $py experiments/replay.py
  step "4. How much of the key evidence the AI gets to see, on the practice questions"
  $py experiments/retrieval_check.py --practice --dry 2>/dev/null
fi
step "Next"
echo "Measured results: results/SUMMARY.md   What is promised and where it is proved: docs/GUARANTEES.md   The app: $py app.py"
