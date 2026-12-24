#!/usr/bin/env bash
# Commit only when every test passes and no key is in the change: scripts/commit.sh "message"
cd "$(dirname "$0")/.." || exit 1
[ -x .venv/bin/ruff ] && { .venv/bin/ruff check --fix -q . || exit 1; .venv/bin/ruff format -q .; }
out=$(scripts/test_all.sh); echo "$out"
grep -qE "failed|error" <<< "$out" && { echo "not committed"; exit 1; }
git add -A
if [ -f .env ]; then
  while IFS='=' read -r _ value; do value="${value//[\"\']/}"; [ ${#value} -gt 8 ] && git diff --cached | grep -qF -- "$value" && { echo "a key is in the change: not committed"; exit 1; }; done < <(grep -v '^#' .env)
fi
git commit -q -m "$1" && git push -q 2>&1 | tail -1; git log -1 --format='%h %s'
