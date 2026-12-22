import json

from vaidh import config
from vaidh.llm import chat


def test_data_pack_present():
    assert (config.DATA_DIR / "dataset_manifest.json").exists(), config.DATA_DIR


def test_data_pack_verifies():
    import subprocess, sys
    out = subprocess.run(
        [sys.executable, str(config.DATA_DIR / "verify_data.py")],
        capture_output=True, text=True, check=True).stdout
    assert json.loads(out)["passed"] is True


def test_local_llm_responds():
    r = chat([{"role": "user", "content": "Reply with exactly: OK"}])
    assert "OK" in r.text
