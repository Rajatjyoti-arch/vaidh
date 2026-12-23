#!/usr/bin/env bash
# Run the supplied checker for the baseline and proposed agents.
# Usage: scripts/run_common.sh PHASE [full|repeat|all|blind] [baseline|agent|both]   (VAIDH_PROFILE selects the model)
#   full    the 12 common cases         repeat  C10 and C12 three times         all  both
#   blind   12 further cases by a separate author (experiments/blind), first opened after the code was frozen
# Results of the main model go to results/common/PHASE, of another model to results/common/PHASE-PROFILE.
set -euo pipefail
repo="$(cd "$(dirname "$0")/.." && pwd)"
phase="${1:?phase: dev, final or post_fix}"; part="${2:-all}"; who="${3:-both}"
export VAIDH_PROFILE="${VAIDH_PROFILE:-main}"
[ "$VAIDH_PROFILE" = main ] && folder="$phase" || folder="$phase-$VAIDH_PROFILE"
out="$repo/results/common/$folder"; mkdir -p "$out"
cd "${VAIDH_DATA_DIR:-$repo/../VAIDH_Agentic_AI_Data_230}/common"
check() { # name script extra-arguments
  local target="$out/$1.json"
  [ -e "$target" ] && { echo "$target exists; results are never overwritten"; return; }
  echo "== $1 ($VAIDH_PROFILE)"
  "$repo/.venv/bin/python" check.py "${@:3}" --output "$target" --agent "$repo/.venv/bin/python" "$repo/$2.py"
}
[ "$who" = both ] && agents="baseline agent" || agents="$who"
for a in $agents; do
  case "$part" in
    full) check "$a" "$a" ;;
    repeat) check "$a-repeat" "$a" --only C10 C12 --repeat 3 ;;
    all) check "$a" "$a"; check "$a-repeat" "$a" --only C10 C12 --repeat 3 ;;
    blind) check "$a-blind" "$a" --cases "$repo/experiments/blind/cases.json" --expected "$repo/experiments/blind/expected.json" ;;
    *) echo "unknown part $part" >&2; exit 2 ;;
  esac
done
