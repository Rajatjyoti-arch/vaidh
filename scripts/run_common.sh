#!/usr/bin/env bash
# Run the supplied checker for the baseline and proposed agents.
# Usage: scripts/run_common.sh PHASE [full|repeat|all|blind|sealed|sealed-1|sealed-2] [baseline|agent|both]   (VAIDH_PROFILE: the model)
#   full    the 12 common cases         repeat  C10 and C12 three times         all  both
#   blind   12 further cases by another AI model (experiments/blind), opened on 24 December and practice material since then
#   sealed  12 more, sealed before the code was frozen as freeze-9 (experiments/sealed); -1 and -2 are its halves, for a small daily quota
# VAIDH_CHECK_SECONDS: patience of the checker per case, for a provider whose token limit makes every call wait. Both agents get the same.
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
  "$repo/.venv/bin/python" check.py "${@:3}" ${VAIDH_CHECK_SECONDS:+--timeout "$VAIDH_CHECK_SECONDS"} --output "$target" --agent "$repo/.venv/bin/python" "$repo/$2.py"
}
[ "$who" = both ] && agents="baseline agent" || agents="$who"
for a in $agents; do
  case "$part" in
    full) check "$a" "$a" ;;
    repeat) check "$a-repeat" "$a" --only C10 C12 --repeat 3 ;;
    all) check "$a" "$a"; check "$a-repeat" "$a" --only C10 C12 --repeat 3 ;;
    blind) check "$a-blind" "$a" --cases "$repo/experiments/blind/cases.json" --expected "$repo/experiments/blind/expected.json" ;;
    sealed) check "$a-sealed" "$a" --cases "$repo/experiments/sealed/cases.json" --expected "$repo/experiments/sealed/expected.json" ;;
    sealed-1|sealed-2)
      [ "$part" = sealed-1 ] && ids="X01 X02 X03 X04 X05 X06" || ids="X07 X08 X09 X10 X11 X12"
      check "$a-$part" "$a" --cases "$repo/experiments/sealed/cases.json" --expected "$repo/experiments/sealed/expected.json" --only $ids ;;
    *) echo "unknown part $part" >&2; exit 2 ;;
  esac
done
