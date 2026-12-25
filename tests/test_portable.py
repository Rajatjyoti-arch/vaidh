"""What has to work the same on macOS, Windows and Linux."""

import os
import subprocess
import sys
from pathlib import Path

from vaidh import portable

ROOT = Path(__file__).resolve().parents[1]
ADD_ONE = """
import sys
from vaidh import portable
for _ in range(40):
    with open(sys.argv[1], "r+") as handle:
        portable.lock(handle)
        number = int(handle.read())
        handle.seek(0)
        handle.write(str(number + 1))
"""


def test_a_lock_keeps_four_processes_apart(tmp_path):
    counter = tmp_path / "counter.txt"
    counter.write_text("0")
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    adders = [subprocess.Popen([sys.executable, "-c", ADD_ONE, str(counter)], env=env) for _ in range(4)]
    assert [adder.wait(50) for adder in adders] == [0] * 4
    assert counter.read_text() == "160"


def test_delete_accepts_a_file_that_is_gone(tmp_path):
    (tmp_path / "a").write_text("x")
    portable.delete(tmp_path / "a")
    portable.delete(tmp_path / "a")
    assert not list(tmp_path.iterdir())


def test_the_start_command_explains_itself():
    ask = lambda *words: subprocess.run([sys.executable, str(ROOT / "start.py"), *words], capture_output=True, text=True)
    assert ask().returncode == 0 and "python start.py review" in ask().stdout
    assert ask("nonsense").returncode == 1
