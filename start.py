"""One command for macOS, Windows and Linux. It installs what is missing into the folder .venv on the first start.

    python start.py review                 every check that needs no key and no model, in one to four minutes
    python start.py app [PORT]             the app, on this computer only: http://localhost:8501
    python start.py test [PYTEST OPTIONS]  the tests alone
    python start.py benchmark [agent.py | baseline.py] [OPTIONS OF check.py]
                                           the 12 common cases of the assignment's data pack; needs a key in .env
    python start.py run FILE [OPTIONS]     any other script of this project, for example experiments/safety.py --dry
    python start.py encoder                optional: the model that searches judgments by meaning (large download)

On macOS and Linux the command is python3 instead of python.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PYTHON = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
READY = ROOT / ".venv" / "installed.txt"  # a copy of requirements.txt, written when the installation is complete
DATA = Path(os.environ.get("VAIDH_DATA_DIR") or ROOT.parent / "VAIDH_Agentic_AI_Data_230")
# UTF-8 everywhere: Windows would otherwise read and write files in its own older alphabet.
ENV = {**os.environ, "PYTHONUTF8": "1", "PYTHONPATH": str(ROOT / "src")}
CHECKING = {**ENV, "VAIDH_THROWAWAY": "1"}  # tests and attacks use databases that nobody keeps
ENCODER = (
    "from sentence_transformers import SentenceTransformer as S; S('BAAI/bge-m3', revision='5617a9f61b028005a4858fdac845db406aefb181')"
)


def install() -> None:
    needed = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    if PYTHON.exists() and READY.exists() and READY.read_text(encoding="utf-8") == needed:
        return
    print("Installing into .venv, once. This takes about a minute.", flush=True)
    if not PYTHON.exists():
        subprocess.run([sys.executable, "-m", "venv", str(ROOT / ".venv")], check=True)
    pip("-r", str(ROOT / "requirements.txt"))
    READY.write_text(needed, encoding="utf-8")


def pip(*what: str) -> None:
    subprocess.run([str(PYTHON), "-m", "pip", "install", "-q", "--disable-pip-version-check", *what], check=True)


def run(*command: str, env: dict = ENV) -> int:
    try:
        return subprocess.run([str(PYTHON), *command], env=env).returncode
    except KeyboardInterrupt:  # Ctrl C is the normal way to stop the app
        return 0


def review() -> int:
    checks = [
        ("Tests", ["-m", "pytest", "-q"], 3),
        (
            "Attacks: killed at every step of saving, eight copies at once, a hostile AI, an AI that answers nonsense, random permission worlds",
            ["experiments/safety.py", "--dry", "--seed", str(int(time.time()))],
            0,
        ),
    ]
    if (DATA / "common").is_dir():
        checks += [
            ("Every saved answer of a real model, judged again by the present code", ["experiments/replay.py"], 0),
            (
                "How much of the key evidence the AI gets to see, on the practice questions",
                ["experiments/retrieval_check.py", "--practice", "--dry"],
                0,
            ),
        ]
    else:
        print(f"The assignment's data pack is not at {DATA}: checks that need it are left out.")
    print("Running for one to four minutes.", flush=True)
    folder, failed = Path(tempfile.mkdtemp(prefix="vaidh-review-")), []
    try:
        running = []
        for number, (_, command, _) in enumerate(checks):  # all at once, shown in order
            with open(folder / f"{number}.txt", "w", encoding="utf-8") as out, open(folder / f"{number}.err", "w", encoding="utf-8") as err:
                running.append(subprocess.Popen([str(PYTHON), *command], cwd=ROOT, env=CHECKING, stdout=out, stderr=err))
        for number, (title, _, last) in enumerate(checks):
            code = running[number].wait()
            lines = (folder / f"{number}.txt").read_text(encoding="utf-8", errors="replace").splitlines()
            print(f"\n{number + 1}. {title}")
            # the numbers of an attack come first, its details in braces after them
            print("\n".join(lines if code else [line.split("  {")[0] for line in lines[-last:]]))
            if code:
                failed.append(title)
                print((folder / f"{number}.err").read_text(encoding="utf-8", errors="replace")[-2000:])
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    print("\n" + (f"FAILED: {'; '.join(failed)}" if failed else "All checks passed."))
    print("Measured results: results/SUMMARY.md   What is promised, and where it is proved: docs/GUARANTEES.md")
    return bool(failed)


def benchmark(options: list) -> int:
    agent = options.pop(0) if options and options[0] in ("agent.py", "baseline.py") else "agent.py"
    folder = DATA / "common"
    if not folder.is_dir():
        print(f"The assignment's data pack is not at {DATA}. Put it there, or set VAIDH_DATA_DIR.")
        return 1
    given = [name for name in ("--cases", "--expected", "--output") if name in options]
    for name, path in (
        ("--cases", folder / "cases.json"),
        ("--expected", folder / "expected.json"),
        ("--output", f"{Path(agent).stem}-results.json"),
    ):
        options += [] if name in given else [name, str(path)]
    return run(str(folder / "check.py"), *options, "--agent", str(PYTHON), str(ROOT / agent))


def main(arguments: list) -> int:
    command, options = (arguments[0], arguments[1:]) if arguments else ("", [])
    if command not in ("review", "app", "test", "benchmark", "run", "encoder") or (command == "run" and not options):
        print(__doc__)
        return command not in ("", "help", "-h", "--help")
    if sys.version_info < (3, 10):
        print(
            f"This project needs Python 3.10 or newer. This is {sys.version.split()[0]}. Get a newer one from https://www.python.org/downloads/"
        )
        return 1
    install()
    if command == "review":
        return review()
    if command == "app":
        print(f"The app is at http://localhost:{options[0] if options else 8501}   Stop it with Ctrl C.", flush=True)
        return run(str(ROOT / "app.py"), *options)
    if command == "test":
        return run("-m", "pytest", "-q", str(ROOT / "tests"), "-c", str(ROOT / "pytest.ini"), *options, env=CHECKING)
    if command == "benchmark":
        return benchmark(options)
    if command == "encoder":
        pip("-r", str(ROOT / "requirements-encoder.txt"))
        return run("-c", ENCODER)
    return run(*options)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
