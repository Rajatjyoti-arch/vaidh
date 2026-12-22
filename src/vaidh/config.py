"""Central configuration. Override any value with environment variables."""
import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

# Supplied data pack (kept outside git; see README).
DATA_DIR = Path(os.environ.get(
    "VAIDH_DATA_DIR", REPO_ROOT.parent / "VAIDH_Agentic_AI_Data_230"))

# Local LLM via Ollama (free, no API key).
OLLAMA_URL = os.environ.get("VAIDH_OLLAMA_URL", "http://localhost:11434")
LLM_MODEL = os.environ.get("VAIDH_LLM_MODEL", "qwen2.5:7b")

# Runtime state (matter records, memory, traces) - disposable, gitignored.
STATE_DIR = Path(os.environ.get("VAIDH_STATE_DIR", REPO_ROOT / "state"))
