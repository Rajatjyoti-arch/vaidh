"""Finds f-strings that only Python 3.12 or newer accepts: a backslash or the outer quote inside the braces.

    python scripts/check_old_python.py    (needs Python 3.12 or newer to run)
"""
import sys
import tokenize
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def problems(path: Path) -> list[str]:
    found, stack = [], []
    with open(path, "rb") as handle:
        for token in tokenize.tokenize(handle.readline):
            name = tokenize.tok_name[token.type]
            if name == "FSTRING_START":
                quote = token.string.lstrip("rRfFbBuU")
                if stack and quote[0] == stack[-1][0] and len(stack[-1]) == 1:
                    found.append(f"{path.relative_to(ROOT)}:{token.start[0]} nested f-string with the same quote")
                stack.append(quote)
            elif name == "FSTRING_END":
                stack.pop()
            elif stack and name not in ("FSTRING_MIDDLE",):
                if "\\" in token.string:
                    found.append(f"{path.relative_to(ROOT)}:{token.start[0]} backslash inside the braces")
                elif name == "STRING" and len(stack[-1]) == 1 and token.string.lstrip("rRbBuU")[0] == stack[-1]:
                    found.append(f"{path.relative_to(ROOT)}:{token.start[0]} outer quote inside the braces")
    return found


if __name__ == "__main__":
    files = [p for folder in ("src", "experiments", "scripts", "tests") for p in (ROOT / folder).rglob("*.py")] + list(ROOT.glob("*.py"))
    bad = [line for path in sorted(files) for line in problems(path)]
    print("\n".join(bad) or f"{len(files)} files are fine for older versions")
    sys.exit(bool(bad))
