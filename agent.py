"""Common-benchmark adapter: proposed approach. Usage: python agent.py CASE.json"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from vaidh.common_adapter import main  # noqa: E402

if __name__ == "__main__":
    main("proposed")
