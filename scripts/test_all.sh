#!/usr/bin/env bash
# every test file at the same time; the research tests in three parts
cd "$HOME/IIT K/vaidh-agentic-legal"; export PYTHONPATH=src; O=$(mktemp -d); n=0
for f in tests/test_*.py; do [ "$f" = tests/test_research.py ] && continue; (timeout 100 .venv/bin/python -m pytest -q -p no:cacheprovider "$f" > "$O/$(basename $f)" 2>&1) & done
mapfile -t T < <(grep -oE "^def (test_[a-z0-9_]+)" tests/test_research.py | awk '{print $2}'); for k in 0 1 2; do A=(); for i in "${!T[@]}"; do [ $((i%3)) = $k ] && A+=("tests/test_research.py::${T[$i]}"); done; (timeout 100 .venv/bin/python -m pytest -q -p no:cacheprovider "${A[@]}" > "$O/research$k" 2>&1) & done; wait
cat $O/* | grep -E "passed|failed|error" | grep -oE "[0-9]+ (passed|failed|skipped|errors?)" | awk '{a[$2]+=$1} END {for(k in a) printf "%s %d  ",k,a[k]; print ""}'; grep -hE "^(FAILED|ERROR)|^E  " $O/* | head -${1:-12}; rm -rf "${O:?}"
