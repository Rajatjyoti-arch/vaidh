#!/usr/bin/env bash
# Link research skills from the local Antigravity (Feynman) and Codex skill libraries into
# .claude/skills for this project. Links are machine-local and gitignored.
set -euo pipefail
cd "$(dirname "$0")/.."
FEYNMAN="$HOME/.gemini/config/plugins/feynman/skills"
CODEX="$(ls -d "$HOME"/.codex/plugins/cache/openai-primary-runtime/pdf/*/skills/pdf 2>/dev/null | tail -1 || true)"
DOCX="$(ls -d "$HOME"/.codex/plugins/cache/openai-primary-runtime/documents/*/skills/documents 2>/dev/null | tail -1 || true)"
mkdir -p .claude/skills
for s in deep-research literature-review research-review paper-code-audit replication source-comparison pdf-explore paper-writing; do
  [ -d "$FEYNMAN/$s" ] && ln -sfn "$FEYNMAN/$s" ".claude/skills/$s" && echo "linked $s"
done
[ -n "$CODEX" ] && ln -sfn "$CODEX" ".claude/skills/pdf" && echo "linked pdf (codex)"
[ -n "$DOCX" ] && ln -sfn "$DOCX" ".claude/skills/documents" && echo "linked documents (codex)"
