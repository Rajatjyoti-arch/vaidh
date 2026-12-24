import json
from pathlib import Path
import os
import subprocess
import sys

import pytest

from vaidh import config, data
from vaidh.llm import LLM


def test_data_pack_verifies():
    out = subprocess.run([sys.executable, str(config.DATA_DIR / "verify_data.py")], capture_output=True, text=True,
                         check=True).stdout
    assert json.loads(out)["passed"] is True


@pytest.mark.parametrize("name", ["common/expected.json", "research/reference_evidence.json"])
def test_scoring_files_are_unreachable(name):
    with pytest.raises(PermissionError):
        data.read_json(name)


def test_chunk_offsets_match_their_own_source():
    chunk = data.chunks("plain")[100]
    text = data.source_text(chunk["document_id"], chunk["source_version"])
    assert text[chunk["source_start"]:chunk["source_end"]] == chunk["text"]
    assert data.vectors("plain").shape == (3262, 1024)


@pytest.mark.skipif(not os.environ.get("VAIDH_LIVE"), reason="set VAIDH_LIVE=1 to call real models")
@pytest.mark.parametrize("profile", ["main", "dev", "alt", "judge"])
def test_live_model(profile):
    reply = LLM(profile, max_attempts=1).complete([{"role": "user", "content": 'Reply with only {"status":"ok"} as JSON'}])
    print(profile, reply)
    assert reply.data == {"status": "ok"} and reply.input_tokens > 0


@pytest.mark.skipif(sys.version_info < (3, 12), reason="the check itself reads the tokens of Python 3.12")
def test_the_code_also_runs_on_the_oldest_supported_python():
    done = subprocess.run([sys.executable, str(Path(__file__).resolve().parents[1] / "scripts" / "check_old_python.py")], capture_output=True, text=True)
    assert done.returncode == 0, done.stdout
