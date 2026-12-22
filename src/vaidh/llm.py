"""Minimal LLM client for a local Ollama server (stdlib only, no extra deps)."""
import json
import urllib.request
from dataclasses import dataclass

from vaidh import config


@dataclass
class ChatResult:
    text: str
    prompt_tokens: int
    completion_tokens: int


def chat(messages: list[dict], model: str = config.LLM_MODEL,
         temperature: float = 0.0, timeout: int = 300) -> ChatResult:
    body = json.dumps({
        "model": model,
        "stream": False,
        "messages": messages,
        "options": {"temperature": temperature},
    }).encode()
    req = urllib.request.Request(
        f"{config.OLLAMA_URL}/api/chat", data=body,
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read())
    return ChatResult(
        text=data["message"]["content"],
        prompt_tokens=data.get("prompt_eval_count", 0),
        completion_tokens=data.get("eval_count", 0),
    )
