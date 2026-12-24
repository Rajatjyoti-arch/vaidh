"""The model client against a real server on this machine: answers, retries, waiting times, and a key that is never shown."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from vaidh import config, llm, results
from vaidh.config import ModelProfile
from vaidh.llm import LLM, LLMError

KEY, ASK = "secret-key-123456", [{"role": "user", "content": "Reply in JSON."}]


def answer(text='{"ok": true}', **usage):
    return 200, {}, {"choices": [{"message": {"content": text}, "finish_reason": "stop"}], "usage": usage}


@pytest.fixture
def provider(tmp_path, monkeypatch):
    """A provider that gives the scripted replies in turn and notes what it was sent. Nobody really waits."""

    class Provider(BaseHTTPRequestHandler):
        script, seen, waits = [], [], []

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            Provider.seen.append({"key": self.headers["Authorization"], "path": self.path, **body})
            reply = Provider.script.pop(0)
            if reply == "drop":
                self.connection.close()
                return
            status, headers, content = reply
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write((content if isinstance(content, str) else json.dumps(content)).encode())

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Provider)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(config, "STATE_DIR", tmp_path)
    monkeypatch.setitem(
        config.PROFILES, "here", ModelProfile("here", f"http://127.0.0.1:{server.server_port}", "HERE_KEY", "tiny", 100_000)
    )
    monkeypatch.setenv("HERE_KEY", KEY)
    monkeypatch.setattr(llm.time, "sleep", Provider.waits.append)
    yield Provider
    server.shutdown()
    server.server_close()


def log(tmp_path):
    return [json.loads(line) for line in (tmp_path / "api_usage.jsonl").read_text().splitlines()]


def test_an_answer_brings_its_tokens_and_is_logged_without_the_key(provider, tmp_path):
    provider.script[:] = [answer(prompt_tokens=12, completion_tokens=5, total_tokens=30, prompt_tokens_details={"cached_tokens": 8})]
    reply = LLM("here", max_tokens=77).complete(ASK)
    # Hidden reasoning is in the total only, and it is paid for as well.
    assert (reply.data, reply.input_tokens, reply.output_tokens, reply.reused_tokens, reply.attempts) == ({"ok": True}, 12, 18, 8, 1)
    [sent] = provider.seen
    assert (sent["key"], sent["path"], sent["model"], sent["max_tokens"], sent["temperature"]) == (
        f"Bearer {KEY}",
        "/chat/completions",
        "tiny",
        77,
        0.0,
    )
    assert log(tmp_path) == [{**log(tmp_path)[0], "profile": "here", "in": 12, "out": 18, "error": None}]
    assert KEY not in (tmp_path / "api_usage.jsonl").read_text()


def test_a_busy_provider_is_asked_again_and_every_request_counts(provider, tmp_path):
    provider.script[:] = [(503, {}, "overloaded"), "drop", answer()]
    reply = LLM("here").complete(ASK)
    assert reply.attempts == 3 and len(provider.seen) == len(log(tmp_path)) == 3
    assert reply.waited >= sum(provider.waits) > 0


@pytest.mark.parametrize(
    "refusal, wait", [((429, {"Retry-After": "7"}, "slow down"), 7.5), ((429, {}, "Please retry in 12.3s."), 12.8), ((500, {}, ""), 3.0)]
)
def test_the_wait_is_the_one_the_provider_asks_for(provider, refusal, wait):
    provider.script[:] = [refusal, answer()]
    LLM("here").complete(ASK)
    assert provider.waits == [wait]


def test_a_refused_key_is_not_tried_again_and_never_shown(provider, tmp_path):
    provider.script[:] = [(401, {}, f"the key {KEY} is not valid")]
    with pytest.raises(LLMError) as error:
        LLM("here").complete(ASK)
    assert error.value.attempts == 1 and KEY not in str(error.value) and "<key>" in str(error.value)
    assert KEY not in (tmp_path / "api_usage.jsonl").read_text()


def test_the_call_budget_of_a_request_also_ends_the_retries(provider):
    provider.script[:] = [(503, {}, "overloaded")] * 4
    with pytest.raises(LLMError) as error:
        LLM("here").complete(ASK, may_retry=lambda: False)
    assert error.value.attempts == 1 == len(provider.seen)


def test_an_outage_is_told_apart_from_a_bad_answer(provider):
    """The experiments repeat a run only when this text says that the provider was the cause."""
    provider.script[:] = [(503, {}, "overloaded")] * 4
    with pytest.raises(LLMError) as error:
        LLM("here").complete(ASK)
    assert error.value.attempts == 4 and results.OUTAGE.search(str(error.value)) and not results.OUTAGE.search("the answer was wrong")


def test_requests_keep_the_distance_the_provider_allows(provider, monkeypatch):
    monkeypatch.setitem(config.PROFILES, "slow", ModelProfile("slow", config.PROFILES["here"].base_url, "HERE_KEY", "tiny", 30))
    provider.script[:] = [answer(), answer()]
    model = LLM("slow")
    assert model.complete(ASK).waited == 0
    assert 1.5 < model.complete(ASK).waited <= 2 and 1.5 < provider.waits[0] <= 2  # thirty a minute is one every two seconds


def test_without_a_key_nothing_is_sent(provider, monkeypatch):
    monkeypatch.delenv("HERE_KEY")
    with pytest.raises(LLMError, match="HERE_KEY is not set"):
        LLM("here").complete(ASK)
    assert provider.seen == []


def test_no_request_and_no_retry_outlives_the_deadline(provider, monkeypatch):
    allowed = []
    post = LLM._post
    monkeypatch.setattr(LLM, "_post", lambda self, body, timeout: allowed.append(timeout) or post(self, body, timeout))
    provider.script[:] = [(503, {}, "overloaded"), (429, {"Retry-After": "40"}, "later")]
    with pytest.raises(LLMError) as error:  # the second wait would end after the deadline
        LLM("here").complete(ASK, deadline=llm.time.time() + 20)
    assert error.value.attempts == 2 and all(15 < seconds <= 20 for seconds in allowed)


def test_retries_use_up_the_call_budget_of_the_request(provider):
    from vaidh.policy import Actor
    from vaidh.runtime import BudgetExceeded, Session
    from vaidh.store import Store

    provider.script[:] = [(503, {}, "overloaded")] * 5
    session = Session(Store(":memory:"), Actor("a", "O", ("M",)), LLM("here"), max_model_calls=2)
    with pytest.raises(LLMError):
        session.ask("Reply in JSON.")
    assert len(provider.seen) == session.usage()["model_calls"] == 2
    with pytest.raises(BudgetExceeded):
        session.ask("Reply in JSON.")
    assert len(provider.seen) == 2


def test_the_reduced_budget_caps_every_reply(provider):
    from vaidh.evaluation.runs import CappedLLM

    provider.script[:] = [answer(), answer()]
    model = CappedLLM("here", 300)
    model.complete(ASK, max_tokens=5000), model.complete(ASK, max_tokens=100)
    assert [sent["max_tokens"] for sent in provider.seen] == [300, 100] and model.settings()["max_tokens"] == 300
    assert {k: LLM("here").settings()[k] for k in ("profile", "model", "temperature")} == {
        "profile": "here",
        "model": "tiny",
        "temperature": 0.0,
    }


@pytest.mark.parametrize(
    "refusal", ["Tool choice is none, but model called a tool", '{"code": "output_parse_failed", "failed_generation": "We need to find"}']
)
def test_a_reply_the_provider_cannot_read_is_asked_for_again_as_text(provider, refusal):
    provider.script[:] = [(400, {}, refusal), answer()]
    assert LLM("here").complete(ASK).attempts == 2
    assert provider.seen[0]["messages"] == ASK and "No function can be called here" in provider.seen[1]["messages"][-1]["content"]


def test_long_requests_keep_the_token_limit_of_the_provider(provider, monkeypatch):
    monkeypatch.setitem(
        config.PROFILES, "tight", ModelProfile("tight", config.PROFILES["here"].base_url, "HERE_KEY", "tiny", 600, tpm=6000)
    )
    provider.script[:] = [answer()] * 2
    long = [
        {"role": "user", "content": "Reply in JSON. " + "word " * 1800}
    ]  # about 2,250 tokens, and 1,900 kept free for the reply: some forty seconds of the limit
    model = LLM("tight")
    model.complete(long)
    assert 38 < model.complete(long).waited < 45


def test_what_the_provider_refused_is_counted_apart_from_what_the_model_spoiled(provider):
    provider.script[:] = [(503, {}, "overloaded"), (400, {}, "failed_generation: We need to find"), answer()]
    reply = LLM("here").complete(ASK)
    assert (reply.attempts, reply.refused) == (3, 1)


def test_a_request_that_is_wrong_itself_is_not_repeated(provider):
    provider.script[:] = [(400, {}, "Unknown parameter: temperature")]
    with pytest.raises(LLMError) as error:
        LLM("here").complete(ASK)
    assert error.value.attempts == 1 and len(provider.seen) == 1
