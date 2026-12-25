# Working on this project

```sh
python start.py review                   # everything that can be checked without a key
python start.py test tests/test_core.py  # one file
```

- **Code decides, the model proposes.** Permissions, approvals, budgets and duplicates are never left to a prompt.
- **No answers in the code.** No case ids, names or dates of the supplied data in source or prompts.
- **A fault gets a test that fails first**, then the repair.
- **A measured version does not change.** Freeze it with a tag, write down what you expect, then run. Keep the runs that went wrong.
- **A key never enters a file that git knows.** Keys belong in `.env`.
- Format and lint with `ruff format .` and `ruff check .` (version 0.17.8). Every push to `main` runs the checks on macOS, Windows and Linux.
- Keep it small: use what is there, then the standard library, and only then a new package.
