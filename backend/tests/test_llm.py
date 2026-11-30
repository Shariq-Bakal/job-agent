"""llm.py tests. The OpenAI client is always fake: no real API calls."""
import pytest

from app import llm
from tests.fakes import FakeClient, auth_error, rate_limit_error, timeout_error


@pytest.fixture
def fake(monkeypatch):
    """Install a fake client for both providers; returns a setter for its replies."""
    holder = {}

    def install(replies):
        holder["client"] = FakeClient(replies)
        monkeypatch.setattr(llm, "get_client", lambda provider: holder["client"])
        monkeypatch.setattr(llm, "model_name", lambda provider: f"{provider}-model")
        return holder["client"]
    return install


# ---------- strip_think / parse_json ----------

def test_strip_think_removes_reasoning():
    assert llm.strip_think('<think>hmm {"a": 1}</think>\n{"b": 2}') == '{"b": 2}'
    assert llm.strip_think("answer <think>cut off...") == "answer"


@pytest.mark.parametrize("text, expected", [
    ('{"a": 1}', {"a": 1}),
    ('```json\n{"a": 1}\n```', {"a": 1}),
    ('Sure! Here it is: {"a": {"b": 2}} hope it helps', {"a": {"b": 2}}),
    ('<think>{"wrong": 1}</think>{"right": 1}', {"right": 1}),
])
def test_parse_json_fallbacks(text, expected):
    assert llm.parse_json(text) == expected


@pytest.mark.parametrize("bad", ["no json here", "{broken: json", "[1, 2]", ""])
def test_parse_json_bad_raises(bad):
    with pytest.raises(llm.LLMFormatError):
        llm.parse_json(bad)


# ---------- chat: retries ----------

def test_429_is_retried_with_backoff(fake):
    client = fake([rate_limit_error(), timeout_error(), '{"ok": true}'])
    waits = []
    assert llm.chat("qwen", "sys", "user", sleep=waits.append) == '{"ok": true}'
    assert waits == [2, 4]
    assert len(client.calls) == 3


def test_gives_up_after_3_retries(fake):
    fake([rate_limit_error()] * 4)
    waits = []
    with pytest.raises(llm.LLMError, match="after 4 tries"):
        llm.chat("qwen", "s", "u", sleep=waits.append)
    assert waits == [2, 4, 8]


def test_auth_error_is_not_retried(fake):
    client = fake([auth_error()])
    with pytest.raises(llm.LLMError, match="HTTP 401"):
        llm.chat("grok", "s", "u", sleep=lambda s: pytest.fail("should not wait"))
    assert len(client.calls) == 1


def test_json_mode_is_requested(fake):
    client = fake(['{"a": 1}'])
    assert llm.chat_json("qwen", "s", "u") == {"a": 1}
    assert client.calls[0]["response_format"] == {"type": "json_object"}
    assert client.calls[0]["model"] == "qwen-model"


def test_think_block_is_stripped_from_chat(fake):
    fake(['<think>planning...</think>{"x": 1}'])
    assert llm.chat_json("qwen", "s", "u") == {"x": 1}


# ---------- missing keys ----------

def test_missing_key_gives_clear_error(monkeypatch):
    monkeypatch.setattr(llm.settings, "GROQ_API_KEY", "")
    with pytest.raises(llm.LLMConfigError, match="GROQ_API_KEY is empty"):
        llm.get_client("qwen")


def test_missing_model_gives_clear_error(monkeypatch):
    monkeypatch.setattr(llm.settings, "XAI_API_KEY", "xai-test")
    monkeypatch.setattr(llm.settings, "GROK_MODEL", "")
    with pytest.raises(llm.LLMConfigError, match="GROK_MODEL is empty"):
        llm.get_client("grok")


def test_api_key_is_never_shown_in_errors(fake):
    import httpx2
    import openai
    request = httpx2.Request("POST", "https://api.test")
    leaky = openai.AuthenticationError("Incorrect API key provided: gsk_abcdef1234567890",
                                       response=httpx2.Response(401, request=request), body=None)
    fake([leaky])
    with pytest.raises(llm.LLMError) as info:
        llm.chat("qwen", "s", "u")
    assert "gsk_abcdef" not in str(info.value) and "[hidden key]" in str(info.value)
