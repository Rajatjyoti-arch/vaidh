#!/usr/bin/env bash
# Run the supplied checker for the baseline and proposed agents.
# Usage: scripts/run_common.sh PHASE [full|repeat|all] [baseline|agent|both]   (VAIDH_PROFILE selects the model)
set -euo pipefail
repo="$(cd "$(dirname "$0")/.." && pwd)"
phase="${1:?phase: dev, final or post_fix}"; part="${2:-all}"; who="${3:-both}"
export VAIDH_PROFILE="${VAIDH_PROFILE:-main}"
out="$repo/results/common/$phase"; mkdir -p "$out"
cd "${VAIDH_DATA_DIR:-$repo/../VAIDH_Agentic_AI_Data_230}/common"
check() { # name script extra-arguments
  local target="$out/$1.json"
  [ -e "$target" ] && { echo "$target exists; results are never overwritten"; return; }
  echo "== $1 ($VAIDH_PROFILE)"
  "$repo/.venv/bin/python" check.py "${@:3}" --output "$target" --agent "$repo/.venv/bin/python" "$repo/$2.py"
}
[ "$who" = both ] && agents="baseline agent" || agents="$who"
for a in $agents; do
  [ "$part" = repeat ] || check "$a" "$a"
  [ "$part" = full ] || check "$a-repeat" "$a" --only C10 C12 --repeat 3
done
