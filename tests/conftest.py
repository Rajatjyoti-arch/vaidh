"""The assignment's data pack is not part of the repository. Without it, the tests named in needs_data.txt are skipped."""

from pathlib import Path

import pytest

from vaidh import config

NEEDS_DATA = set(Path(__file__).with_name("needs_data.txt").read_text().split())


def pytest_collection_modifyitems(items):
    if (config.DATA_DIR / "documents").exists():
        return
    skip = pytest.mark.skip(reason="needs the assignment's data pack (see README, Setup)")
    for item in items:
        if item.nodeid.split("[")[0] in NEEDS_DATA or "client" in getattr(item, "fixturenames", ()):  # the app opens the supplied story
            item.add_marker(skip)
