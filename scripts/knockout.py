"""Take every function of the program away, one at a time, and see whether a test notices.

    .venv/bin/python scripts/knockout.py                      # all of src/vaidh, a few minutes
    .venv/bin/python scripts/knockout.py checks memory        # some modules only
    .venv/bin/python scripts/knockout.py checks --json out.json

A line that is executed is not yet a line that is tested. So one function at a time is replaced, in memory only, by one that does
nothing, and the tests that call it are run. If they all still pass, nobody would notice if the function broke: it needs a test, or it
is not needed. No file is changed. The idea is from the test audit of gstack (see docs/INSPIRATION.md).

First the whole suite runs once to learn which test calls which function. Functions that only run in a child process are not seen by
that and are listed as "never called".
"""

from __future__ import annotations

import argparse
import ast
import importlib
import inspect
import json
import os
import subprocess
import sys
import tempfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "src" / "vaidh"


# Functions that a test in this process cannot miss, and why that is accepted.
ACCEPTED = {
    "vaidh.store:Store.close": "closes the database; Python would do it later",
    "vaidh.common_adapter:_Process.stop": "ends a child process that ends by itself",
    "vaidh.common_adapter:_InProcess.stop": "nothing to end",
    "vaidh.story:_Worker.stop": "ends a child process that ends by itself",
    "vaidh.common_adapter:_worker_main": "runs in the child process that the restart tests kill",
    "vaidh.story:_worker": "runs in the child process of the story tests",
    "vaidh.story:_ProxyLLM.__init__": "runs in the child process of the story tests",
    "vaidh.story:_ProxyLLM.complete": "runs in the child process of the story tests",
    "vaidh.workflow:_apply_approved": "runs in the child process of the story tests, which compare the receipt",
    "vaidh.retrieval:_load_encoder": "needs the encoder, a large download",
    "vaidh.config:_load_env": "reads the keys of this computer, which no test may touch",
    "vaidh.ui:make_llm": "makes the real model client; the tests put a script in its place",
    "vaidh.llm:FakeLLM.settings": "part of the script that stands in for a model",
    "vaidh.prompts:register": "runs while the modules are loaded, before any test",
    "vaidh.common_adapter:main": "command line",
    "vaidh.story:main": "command line",
}


# -- the part that runs inside pytest (loaded with "-p knockout") ----------------------------------
def _module(path: Path) -> str:
    return ".".join(path.relative_to(ROOT / "src").with_suffix("").parts)


def _function(module: str, name: str):
    """The plain function behind a name such as "Store.execute_action", without its decorators."""
    found = importlib.import_module(module)
    for part in name.split("."):
        found = inspect.getattr_static(found, part)
    found = found.fget if isinstance(found, property) else getattr(found, "__func__", found)
    return inspect.unwrap(found)


def _nothing(function):
    """A body that does nothing, of the same kind as the function it replaces."""

    def plain(*args, **kwargs):
        return None

    def generator(*args, **kwargs):
        return
        yield

    async def coroutine(*args, **kwargs):
        return None

    return coroutine if inspect.iscoroutinefunction(function) else generator if inspect.isgeneratorfunction(function) else plain


def pytest_configure(config):
    if target := os.environ.get("KNOCKOUT"):
        function = _function(*target.split(":"))
        function.__defaults__ = function.__kwdefaults__ = None
        function.__code__ = _nothing(function).__code__
    if os.environ.get("KNOCKOUT_MAP"):
        config.pluginmanager.register(_Watcher(Path(os.environ["KNOCKOUT_MAP"])))


class _Watcher:
    """Notes which functions of the program each test calls."""

    def __init__(self, target: Path):
        self.target, self.calls, self.test = target, defaultdict(set), ""
        events = sys.monitoring
        events.use_tool_id(events.COVERAGE_ID, "knockout")
        events.register_callback(events.COVERAGE_ID, events.events.PY_START, self.started)
        events.set_events(events.COVERAGE_ID, events.events.PY_START)

    def started(self, code, offset):
        if self.test and code.co_filename.startswith(str(SOURCE)):
            self.calls[f"{_module(Path(code.co_filename))}:{code.co_qualname}"].add(self.test)
        return sys.monitoring.DISABLE  # once per test is enough

    def pytest_runtest_logstart(self, nodeid):
        self.test = nodeid
        sys.monitoring.restart_events()

    def pytest_sessionfinish(self):
        self.target.write_text(json.dumps({name: sorted(tests) for name, tests in self.calls.items()}))


# -- the part that runs the experiment -----------------------------------------------------------
def functions(only: list[str]) -> dict[str, bool]:
    """Every top-level function and method, as "module:Class.name", and whether its result is cached. Functions inside functions belong to the outer one."""
    found = {}
    for path in sorted(SOURCE.rglob("*.py")):
        if only and path.stem not in only:
            continue
        for node in ast.parse(path.read_text()).body:
            inner = [(f"{node.name}.", n) for n in node.body] if isinstance(node, ast.ClassDef) else [("", node)]
            found |= {
                f"{_module(path)}:{prefix}{n.name}": any("cache" in ast.unparse(d) for d in n.decorator_list)
                for prefix, n in inner
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
            }
    return found


def pytest(tests: list[str], **env: str) -> int:
    paths = os.pathsep.join([str(ROOT / "src"), str(ROOT / "scripts")])
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider", "-p", "knockout", *tests],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env={**os.environ, "PYTHONPATH": paths, **env},
        timeout=300,
    ).returncode


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("modules", nargs="*", help="file names without .py; all by default")
    parser.add_argument("--workers", type=int, default=max(2, (os.cpu_count() or 4) // 2))
    parser.add_argument("--json", type=Path, help="also write the result to this file")
    args = parser.parse_args()
    os.nice(10)
    with tempfile.TemporaryDirectory() as folder:
        notes = Path(folder) / "calls.json"
        if pytest([], KNOCKOUT_MAP=str(notes)) != 0:
            raise SystemExit("the tests must pass before this makes sense")
        calls = json.loads(notes.read_text())
    names = functions(args.modules)
    called = [n for n in names if n in calls]

    def noticed(name: str) -> bool:
        # A cached function runs only in the first test that needs it, so the notes know that one alone: try them all.
        return pytest([] if names[name] else calls[name], KNOCKOUT=name) != 0

    with ThreadPoolExecutor(args.workers) as pool:
        result = dict(zip(called, pool.map(noticed, called)))
    out = {
        "functions": len(names),
        "noticed": sum(result.values()),
        "not_noticed": [n for n, ok in result.items() if not ok and n not in ACCEPTED],
        "accepted": [n for n in names if n in ACCEPTED],
        "never_called": [n for n in names if n not in calls and n not in ACCEPTED],
    }
    if args.json:
        args.json.write_text(json.dumps(out, indent=1) + "\n")
    print(f"{out['functions']} functions; taking one away was noticed {out['noticed']} times")
    for title, key in (
        ("not noticed", "not_noticed"),
        ("never called by a test in its own process", "never_called"),
        ("accepted, each for a reason given in this file", "accepted"),
    ):
        print(f"\n{title}: {len(out[key])}", *out[key], sep="\n  ")


if __name__ == "__main__":
    main()
