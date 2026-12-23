"""One OpenAI-compatible client for every provider, plus a scripted fake for tests.

Every HTTP request is counted, including failures and retries, because the benchmark
counts actual requests. Pacing is shared across processes through a lock file.
"""
from __future__ import annotations

import fcntl
import hashlib
import http.client
import json
import os
import re
import sqlite3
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
    attempts: int = 1  # HTTP requests made, 0 for a cache hit
    latency: float = 0.0  # includes pacing and retry waits
    waited: float = 0.0  # pacing and retry waits only
    cached: bool = False
    finish_reason: str = "stop"
    reused_tokens: int = 0  # input the provider served from its own prefix cache, when it says so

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


def _pace(profile: config.ModelProfile) -> float:
    """Reserve the next request slot for this provider; returns seconds slept."""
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
        handle.write(str(slot + 60 / profile.rpm))
    if slot > now:
        time.sleep(slot - now)
    return max(0.0, slot - now)


class LLM:
    def __init__(self, profile: str | None = None, *, temperature: float = 0.0, max_tokens: int = 1500,
                 cache: bool = False, timeout: int = 60, max_attempts: int = 4):
        self.profile = config.PROFILES[profile or config.DEFAULT_PROFILE]
        if "tokenharbor" in self.profile.base_url and not self.profile.model.endswith(":free"):
            raise ValueError("Only ':free' Token Harbor models may be used")
        self.temperature, self.max_tokens = temperature, max_tokens
        self.cache, self.timeout, self.max_attempts = cache, timeout, max_attempts

    @property
    def model(self) -> str:
        return self.profile.model

    def settings(self) -> dict:
        return {"profile": self.profile.name, "model": self.model, "temperature": self.temperature,
                "max_tokens": self.max_tokens, "cache": self.cache, "thinking": self.profile.thinking or "provider default"}

    def complete(self, messages: list[dict], *, json_mode: bool = True, max_tokens: int | None = None,
                 may_retry: Callable[[], bool] = lambda: True) -> Reply:
        """`may_retry` is asked before each retry, so a caller's call budget also covers retries."""
        body: dict[str, Any] = {"model": self.model, "messages": messages, "temperature": self.temperature,
                                "max_tokens": max_tokens or self.max_tokens}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        if self.profile.thinking:
            body["reasoning_effort"] = self.profile.thinking
        key = hashlib.sha256(json.dumps([self.profile.base_url, body], sort_keys=True).encode()).hexdigest()
        if self.cache and (hit := self._cache_get(key)):
            return hit
        started, waited, last = time.time(), 0.0, ""
        for attempt in range(1, self.max_attempts + 1):
            waited += _pace(self.profile)
            try:
                payload = self._post(body)
                choice = payload["choices"][0]
                usage = payload.get("usage") or {}
                reused = (usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
                reply = Reply(choice["message"].get("content") or "", usage.get("prompt_tokens") or 0,
                              max(usage.get("completion_tokens") or 0,
                                  (usage.get("total_tokens") or 0) - (usage.get("prompt_tokens") or 0)),
                              self.model, attempt, time.time() - started, waited,
                              finish_reason=choice.get("finish_reason") or "stop", reused_tokens=reused)
                self._log(reply)
                if self.cache:
                    self._cache_put(key, reply)
                return reply
            except urllib.error.HTTPError as error:
                last = f"HTTP {error.code}: {self._scrub(error.read().decode(errors='replace'))[:1500]}"
                self._log(None, last)
                if error.code not in (400, 408, 409, 429) and error.code < 500:
                    raise LLMError(last, attempt) from None
                if error.code == 400 and "json" not in last.lower():
                    raise LLMError(last, attempt) from None
                delay = _retry_delay(error.headers.get("retry-after"), last, attempt)
            except (OSError, http.client.HTTPException, KeyError, IndexError, TypeError, json.JSONDecodeError) as error:
                last = self._scrub(f"{type(error).__name__}: {error}")
                self._log(None, last)
                delay = 2.0 * attempt
            if attempt == self.max_attempts or not may_retry():
                break
            time.sleep(delay)
            waited += delay
        raise LLMError(f"{self.profile.name} failed after {attempt} attempts: {last}", attempt)

    def _post(self, body: dict) -> dict:
        headers = {"Content-Type": "application/json", "User-Agent": "vaidh/0.1"}
        if self.profile.key_env:
            if not (key := os.environ.get(self.profile.key_env)):
                raise LLMError(f"{self.profile.key_env} is not set", 0)
            headers["Authorization"] = f"Bearer {key}"
        request = urllib.request.Request(f"{self.profile.base_url}/chat/completions",
                                         data=json.dumps(body).encode(), headers=headers)
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            return json.loads(response.read())

    def _scrub(self, text: str) -> str:
        key = os.environ.get(self.profile.key_env or "", "")
        return text.replace(key, "<key>") if len(key) > 6 else text

    def _log(self, reply: Reply | None, error: str | None = None) -> None:
        """Quota ledger: one line per HTTP request."""
        config.STATE_DIR.mkdir(parents=True, exist_ok=True)
        row = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "profile": self.profile.name, "model": self.model,
               "in": reply.input_tokens if reply else 0, "out": reply.output_tokens if reply else 0, "error": error}
        with open(config.STATE_DIR / "api_usage.jsonl", "a") as handle:
            handle.write(json.dumps(row) + "\n")

    def _cache_db(self) -> sqlite3.Connection:
        config.STATE_DIR.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(config.STATE_DIR / "llm_cache.sqlite", timeout=30)
        db.execute("CREATE TABLE IF NOT EXISTS cache(key TEXT PRIMARY KEY, body TEXT)")
        return db

    def _cache_get(self, key: str) -> Reply | None:
        db = self._cache_db()
        row = db.execute("SELECT body FROM cache WHERE key=?", (key,)).fetchone()
        db.close()
        return Reply(**{**json.loads(row[0]), "attempts": 0, "cached": True, "latency": 0.0, "waited": 0.0}) if row else None

    def _cache_put(self, key: str, reply: Reply) -> None:
        db = self._cache_db()
        with db:
            db.execute("INSERT OR REPLACE INTO cache VALUES(?,?)", (key, json.dumps(reply.__dict__)))
        db.close()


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
