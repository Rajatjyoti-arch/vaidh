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
    thinking: str | None = None  # reasoning effort sent with each call; None leaves the provider's default
    tpm: int = 0  # tokens a minute, where that is the tighter limit


_GEMINI = "https://generativelanguage.googleapis.com/v1beta/openai"
_HARBOR = "https://tokenharbor.ai/v1"
_GROQ = "https://api.groq.com/openai/v1"
PROFILES = {
    p.name: p
    for p in [
        # Measured runs. Pinned version, never a "-latest" alias.
        ModelProfile("main", _GEMINI, "GEMINI_API_KEY", "gemini-3.5-flash-lite", 14),
        # The previous release of the same model, with its own free quota: development, and the second model configuration.
        ModelProfile("flash31", _GEMINI, "GEMINI_API_KEY", "gemini-3.1-flash-lite", 14),
        # Development only.
        ModelProfile("dev", _HARBOR, "TokenHarbour_API_KEY", "deepseek-v4-flash:free", 30),
        # The app's model, and the second measured model: comparisons that need several trials (60 requests/minute, 7-day allowance).
        # Without its hidden reasoning the same prompt took 9 seconds and 1,281 tokens instead of 57 seconds and 9,841, and passed the
        # same practice exam.
        ModelProfile("alt", _HARBOR, "TokenHarbour_API_KEY", "deepseek-v4.1-flash:free", 55, thinking="none"),
        # Independent judge. Free limits of each model here: 100 requests and 200,000 tokens a day, 10 requests and 8,000 tokens a minute.
        ModelProfile("judge", _GROQ, "GROQ_API_KEY", "openai/gpt-oss-120b", 10, tpm=8000),
        # Two open models of other families, for the sealed exam only.
        ModelProfile("qwen", _GROQ, "GROQ_API_KEY", "qwen/qwen3.8-27b", 10, tpm=8000),
        ModelProfile("oss20", _GROQ, "GROQ_API_KEY", "openai/gpt-oss-20b", 10, tpm=8000),
        ModelProfile(
            "local",
            os.environ.get("VAIDH_OLLAMA_URL", "http://localhost:11434") + "/v1",
            None,
            os.environ.get("VAIDH_OLLAMA_MODEL", "qwen2.5:7b"),
            1000,
        ),
    ]
}
DEFAULT_PROFILE = os.environ.get("VAIDH_PROFILE", "dev")

# Published standard prices in US dollars per million input and output tokens, read on 24 December 2026. Every run used a free
# tier, so nothing was paid: these only turn measured tokens into an estimate of what the same calls would cost.
PRICES = {
    "gemini-3.5-flash-lite": (0.30, 2.50, "https://ai.google.dev/gemini-api/docs/pricing"),
    "gemini-3.1-flash-lite": (0.25, 1.50, "https://ai.google.dev/gemini-api/docs/pricing"),
    "openai/gpt-oss-120b": (0.33, 0.71, "https://console.groq.com/docs/models"),
    "qwen/qwen3.8-27b": (0.80, 4.00, "https://console.groq.com/docs/models"),
    "openai/gpt-oss-20b": (0.17, 0.36, "https://console.groq.com/docs/models"),
    "deepseek-v4.1-flash:free": (0.30, 1.20, "https://tokenharbor.ai/v1/models, peak price of the paid route"),
    "deepseek-v4-flash:free": (0.44, 1.32, "https://tokenharbor.ai/v1/models, peak price of the paid route"),
}
COST_NOTE = (
    "Estimate in US dollars: measured tokens at the published standard price (config.PRICES). Free tiers were used, so nothing was paid."
)


def estimated_cost(model: str, input_tokens: float | None, output_tokens: float | None) -> float | None:
    """What the tokens would cost at the published price, or None for a model or count that is not known."""
    if model not in PRICES or input_tokens is None or output_tokens is None:
        return None
    given, written, _ = PRICES[model]
    return round((input_tokens * given + output_tokens * written) / 1e6, 6)
