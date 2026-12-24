# Blind exam

Twelve cases in the format of the common benchmark, B01 to B12, one for each ability C01 to C12. A separate AI author (OpenAI Codex) wrote
them from the public guide with the instructions in `PROMPT.txt`. Their format was checked by a script, without showing any
content. They were hashed (`SHA256.txt`) and first run after the code was frozen under the tag `freeze-8`.

Run them with the unchanged official checker: `scripts/run_common.sh post_fix blind`.
A practice exam of the same kind, `experiments/cases/practice.json`, was used while building and proves nothing about unseen cases.
