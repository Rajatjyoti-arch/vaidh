"""Named instructions, so a prompt experiment can change the text and nothing else."""

from __future__ import annotations

import hashlib

_DEFAULTS: dict[str, str] = {}


def register(name: str, text: str) -> str:
    """Declare a default prompt at import time. Returns the name."""
    _DEFAULTS[name] = text.strip()
    return name


def get(name: str, overrides: dict[str, str] | None = None) -> str:
    return (overrides or {}).get(name) or _DEFAULTS[name]


def names() -> list[str]:
    return sorted(_DEFAULTS)


def version(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:10]
