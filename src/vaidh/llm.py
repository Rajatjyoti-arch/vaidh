"""One OpenAI-compatible client for every provider, plus a scripted fake for tests.

Every HTTP request is counted, including failures and retries, because the benchmark
counts actual requests. Pacing is shared across processes through a lock file.
"""

from __future__ import annotations

import fcntl
import http.client
import json
import os
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from . import config


class LLMError(RuntimeError):
    def __init__(self, message: str, attempts: int = 1):
        super().__init__(message)
        self.attempts = attempts


@dataclass
class Reply:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0
    model: str = ""
    attempts: int = 1  # HTTP requests made
    latency: float = 0.0  # includes pacing and retry waits
    waited: float = 0.0  # pacing and retry waits only
    finish_reason: str = "stop"
    reused_tokens: int = 0  # input the provider served from its own prefix cache, when it says so
    refused: int = 0  # attempts that the provider did not answer, as opposed to text of the model that it could not read

    @property
    def data(self) -> Any:
        """Parsed JSON object, or None when the reply is not valid JSON."""
        return parse_json(self.text)


def parse_json(text: str) -> Any:
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()
    decoder, found, position = json.JSONDecoder(), None, 0
    while match := re.compile(r"[{\[]").search(text, position):
        try:
            value, position = decoder.raw_decode(text, match.start())
        except json.JSONDecodeError:
            position = match.end()
            continue
        if isinstance(value, dict):
            return value
        found = value if found is None else found  # a list counts only when no object follows
    return found


_AS_TEXT = "No function can be called here. Write the JSON object as the text of your reply."


def own_text(error: str) -> bool:
    """The provider worked, and what the model wrote was not usable. That is the model's failure, not an outage."""
    return "failed_generation" in error or "called a tool" in error


def _pace(profile: config.ModelProfile, tokens: int = 0) -> float:
    """Reserve the next request slot for this provider; returns seconds slept. A long request takes up more of a token limit."""
    folder = config.STATE_DIR / "pacing"
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / f"{profile.name}.txt", "a+") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        handle.seek(0)
        next_slot = float(handle.read() or 0)
        now = time.time()
        slot = max(now, next_slot)
        handle.seek(0)
        handle.truncate()
        handle.write(str(slot + max(60 / profile.rpm, 60 * tokens / profile.tpm if profile.tpm else 0)))
    if slot > now:
        time.sleep(slot - now)
    return max(0.0, slot - now)


class LLM:
    def __init__(
        self, profile: str | None = None, *, temperature: float = 0.0, max_tokens: int = 1500, timeout: int = 60, max_attempts: int = 4
    ):
        self.profile = config.PROFILES[profile or config.DEFAULT_PROFILE]
        if "tokenharbor" in self.profile.base_url and not self.profile.model.endswith(":free"):
            raise ValueError("Only ':free' Token Harbor models may be used")
        self.temperature, self.max_tokens = temperature, max_tokens
        self.timeout, self.max_attempts = timeout, max_attempts

    @property
    def model(self) -> str:
        return self.profile.model

    def settings(self) -> dict:
        return {
            "profile": self.profile.name,
            "model": self.model,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "thinking": self.profile.thinking or "provider default",
        }

    def complete(
        self,
        messages: list[dict],
        *,
        json_mode: bool = True,
        max_tokens: int | None = None,
        may_retry: Callable[[], bool] = lambda: True,
        deadline: float | None = None,
    ) -> Reply:
        """`may_retry` is asked before each retry, so a caller's call budget also covers retries. No request outlives the `deadline`."""
        left = lambda: float("inf") if deadline is None else deadline - time.time()
        body: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
            "max_tokens": max_tokens or self.max_tokens,
        }
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        if self.profile.thinking:
            body["reasoning_effort"] = self.profile.thinking
        started, waited, last = time.time(), 0.0, ""
        size = sum(len(m["content"]) for m in messages) // 4 + 1900  # with the reply: 1,200 tokens on average where a limit counts them
        refused = 0
        for attempt in range(1, self.max_attempts + 1):
            waited += _pace(self.profile, size)
            try:
                payload = self._post(body, max(1.0, min(self.timeout, left())))
                choice = payload["choices"][0]
                usage = payload.get("usage") or {}
                reused = (usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
                reply = Reply(
                    choice["message"].get("content") or "",
                    usage.get("prompt_tokens") or 0,
                    max(usage.get("completion_tokens") or 0, (usage.get("total_tokens") or 0) - (usage.get("prompt_tokens") or 0)),
                    payload.get("model") or self.model,  # as the provider names it: a silent change of model would show here
                    attempt,
                    time.time() - started,
                    waited,
                    finish_reason=choice.get("finish_reason") or "stop",
                    reused_tokens=reused,
                    refused=refused,
                )
                self._log(reply)
                return reply
            except urllib.error.HTTPError as error:
                last = f"HTTP {error.code}: {self._scrub(error.read().decode(errors='replace'))[:1500]}"
                self._log(None, last)
                if error.code not in (400, 408, 409, 429) and error.code < 500:
                    raise LLMError(last, attempt) from None
                # The request was fine and what the model wrote was not: a function call nobody offered, or text the provider cannot read.
                its_text = own_text(last)
                if error.code == 400 and not its_text and "json" not in last.lower():
                    raise LLMError(last, attempt) from None
                if its_text:
                    body = {**body, "messages": [*messages, {"role": "user", "content": _AS_TEXT}]}
                refused += not its_text
                delay = _retry_delay(error.headers.get("retry-after"), last, attempt)
            except (OSError, http.client.HTTPException, KeyError, IndexError, TypeError, json.JSONDecodeError) as error:
                last = self._scrub(f"{type(error).__name__}: {error}")
                self._log(None, last)
                refused += 1
                delay = 2.0 * attempt
            if attempt == self.max_attempts or left() < delay + 5 or not may_retry():
                break
            time.sleep(delay)
            waited += delay
        raise LLMError(f"{self.profile.name} failed after {attempt} attempts: {last}", attempt)

    def _post(self, body: dict, timeout: float) -> dict:
        headers = {"Content-Type": "application/json", "User-Agent": "vaidh/0.1"}
        if self.profile.key_env:
            if not (key := os.environ.get(self.profile.key_env)):
                raise LLMError(f"{self.profile.key_env} is not set", 0)
            headers["Authorization"] = f"Bearer {key}"
        request = urllib.request.Request(f"{self.profile.base_url}/chat/completions", data=json.dumps(body).encode(), headers=headers)
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read())

    def _scrub(self, text: str) -> str:
        key = os.environ.get(self.profile.key_env or "", "")
        return text.replace(key, "<key>") if len(key) > 6 else text

    def _log(self, reply: Reply | None, error: str | None = None) -> None:
        """Quota ledger: one line per HTTP request."""
        config.STATE_DIR.mkdir(parents=True, exist_ok=True)
        row = {
            "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "profile": self.profile.name,
            "model": self.model,
            "in": reply.input_tokens if reply else 0,
            "out": reply.output_tokens if reply else 0,
            "error": error,
        }
        with open(config.STATE_DIR / "api_usage.jsonl", "a") as handle:
            handle.write(json.dumps(row) + "\n")


def _retry_delay(header: str | None, message: str, attempt: int) -> float:
    try:
        return min(60.0, float(header) + 0.5)
    except (TypeError, ValueError):
        found = re.search(r"(?:retry|try again) in ([\d.]+)\s*s", message, re.I)
        return min(60.0, float(found.group(1)) + 0.5) if found else min(30.0, 3.0 * 2 ** (attempt - 1))


@dataclass
class FakeLLM:
    """Scripted model for tests. `script` is a list of replies or a function of the messages.

    Replies may be str, dict/list (sent as JSON) or an Exception to raise.
    """

    script: list | Callable[[list[dict]], Any]
    calls: list[list[dict]] = field(default_factory=list)
    model: str = "fake"

    def settings(self) -> dict:
        return {"profile": "fake", "model": self.model}

    def complete(self, messages: list[dict], **_: Any) -> Reply:
        self.calls.append(messages)
        if callable(self.script):
            out = self.script(messages)
        elif self.script:
            out = self.script.pop(0)
        else:
            raise LLMError("FakeLLM script exhausted")
        if isinstance(out, Exception):
            raise out
        text = out if isinstance(out, str) else json.dumps(out)
        return Reply(text, sum(len(m["content"]) for m in messages) // 4, len(text) // 4, self.model)
