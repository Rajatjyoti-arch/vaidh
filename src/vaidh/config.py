"""Configuration: paths, .env loading and named model profiles."""
import os
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _load_env(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


_load_env(REPO_ROOT / ".env")

DATA_DIR = Path(os.environ.get("VAIDH_DATA_DIR", REPO_ROOT.parent / "VAIDH_Agentic_AI_Data_230"))
STATE_DIR = Path(os.environ.get("VAIDH_STATE_DIR", REPO_ROOT / "state"))  # disposable, gitignored
RESULTS_DIR = Path(os.environ.get("VAIDH_RESULTS_DIR", REPO_ROOT / "results"))  # committed evidence


@dataclass(frozen=True)
class ModelProfile:
    name: str
    base_url: str
    key_env: str | None
    model: str
    rpm: int  # client-side pacing, shared between processes


_GEMINI = "https://generativelanguage.googleapis.com/v1beta/openai"
_HARBOR = "https://tokenharbor.ai/v1"
PROFILES = {
    p.name: p
    for p in [
        # Measured runs. Pinned version, never a "-latest" alias.
        ModelProfile("main", _GEMINI, "GEMINI_API_KEY", "gemini-3.5-flash-lite", 14),
        # Development only.
        ModelProfile("dev", _HARBOR, "TokenHarbour_API_KEY", "deepseek-v4-flash:free", 30),
        # Replacement for "main" if its daily quota proves too small.
        ModelProfile("alt", _HARBOR, "TokenHarbour_API_KEY", "deepseek-v4.1-flash:free", 30),
        # Independent judge: 100 requests/day, 8K tokens/minute.
        ModelProfile("judge", "https://api.groq.com/openai/v1", "GROQ_API_KEY", "openai/gpt-oss-120b", 5),
        ModelProfile("local", os.environ.get("VAIDH_OLLAMA_URL", "http://localhost:11434") + "/v1", None,
                     os.environ.get("VAIDH_OLLAMA_MODEL", "qwen2.5:7b"), 1000),
    ]
}
DEFAULT_PROFILE = os.environ.get("VAIDH_PROFILE", "dev")
