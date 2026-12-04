"""llm.py tests. The OpenAI client is always fake: no real API calls."""
import pytest

from app import llm
from tests.fakes import (FakeClient, auth_error, model_decommissioned_error, model_not_found_error,
                         rate_limit_error, timeout_error, usage)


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

def test_429_waits_and_retries_once(fake):
    client = fake([rate_limit_error(), '{"ok": true}'])
    waits = []
    assert llm.chat("writer", "sys", "user", sleep=waits.append) == '{"ok": true}'
    assert waits == [llm.RATE_LIMIT_WAIT] and len(client.calls) == 2


@pytest.mark.parametrize("header, wait", [("7", 7), ("600", 60), ("0", 1), ("soon", llm.RATE_LIMIT_WAIT)])
def test_429_uses_retry_after_header_capped(fake, header, wait):
    fake([rate_limit_error(retry_after=header), '{"ok": true}'])
    waits = []
    llm.chat("writer", "s", "u", sleep=waits.append)
    assert waits == [wait]


def test_second_429_gives_up_so_the_job_waits_for_the_next_run(fake):
    client = fake([rate_limit_error(), rate_limit_error(), '{"never": "reached"}'])
    waits = []
    with pytest.raises(llm.LLMRateLimitError, match="next run"):
        llm.chat("reviewer", "s", "u", sleep=waits.append)
    assert waits == [llm.RATE_LIMIT_WAIT] and len(client.calls) == 2   # retried exactly once


def test_timeouts_are_retried_with_backoff(fake):
    client = fake([timeout_error(), timeout_error(), '{"ok": true}'])
    waits = []
    assert llm.chat("writer", "s", "u", sleep=waits.append) == '{"ok": true}'
    assert waits == [2, 4] and len(client.calls) == 3


def test_gives_up_after_3_network_retries(fake):
    fake([timeout_error()] * 4)
    waits = []
    with pytest.raises(llm.LLMError, match="after 4 tries"):
        llm.chat("writer", "s", "u", sleep=waits.append)
    assert waits == [2, 4, 8]


def test_auth_error_is_not_retried(fake):
    client = fake([auth_error()])
    with pytest.raises(llm.LLMError, match="HTTP 401"):
        llm.chat("reviewer", "s", "u", sleep=lambda s: pytest.fail("should not wait"))
    assert len(client.calls) == 1


def test_json_mode_is_requested(fake):
    client = fake(['{"a": 1}'])
    assert llm.chat_json("writer", "s", "u") == {"a": 1}
    assert client.calls[0]["response_format"] == {"type": "json_object"}
    assert client.calls[0]["model"] == "writer-model"


def test_think_block_is_stripped_from_chat(fake):
    fake(['<think>planning...</think>{"x": 1}'])
    assert llm.chat_json("writer", "s", "u") == {"x": 1}


# ---------- missing keys ----------

def test_missing_key_gives_clear_error(monkeypatch):
    monkeypatch.setattr(llm.settings, "GROQ_API_KEY", "")
    for role in ("writer", "reviewer"):
        with pytest.raises(llm.LLMConfigError, match="GROQ_API_KEY is empty"):
            llm.get_client(role)


def test_missing_model_gives_clear_error(monkeypatch):
    monkeypatch.setattr(llm.settings, "GROQ_API_KEY", "gsk_test")
    monkeypatch.setattr(llm.settings, "REVIEWER_MODEL", "")
    with pytest.raises(llm.LLMConfigError, match="REVIEWER_MODEL is empty"):
        llm.get_client("reviewer")


def test_both_roles_use_groq_with_one_key_and_their_own_model(monkeypatch):
    created = []
    monkeypatch.setattr(llm.openai, "OpenAI", lambda **kw: created.append(kw) or object())
    monkeypatch.setattr(llm, "_client", None)
    monkeypatch.setattr(llm.settings, "GROQ_API_KEY", "gsk_test")
    assert llm.get_client("writer") is llm.get_client("reviewer")      # one shared client
    assert created == [{"base_url": "https://api.groq.com/openai/v1", "api_key": "gsk_test",
                        "timeout": 60, "max_retries": 0}]
    defaults = type(llm.settings).model_fields
    assert defaults["WRITER_MODEL"].default == "qwen/qwen3.8-27b"
    assert defaults["REVIEWER_MODEL"].default == "openai/gpt-oss-120b"
    assert llm.model_name("writer") == llm.settings.WRITER_MODEL


def test_no_xai_settings_any_more():
    assert not hasattr(llm.settings, "XAI_API_KEY") and not hasattr(llm.settings, "GROK_MODEL")


def test_api_key_is_never_shown_in_errors(fake):
    import httpx2
    import openai
    request = httpx2.Request("POST", "https://api.test")
    leaky = openai.AuthenticationError("Incorrect API key provided: gsk_abcdef1234567890",
                                       response=httpx2.Response(401, request=request), body=None)
    fake([leaky])
    with pytest.raises(llm.LLMError) as info:
        llm.chat("writer", "s", "u")
    assert "gsk_abcdef" not in str(info.value) and "[hidden key]" in str(info.value)



# ---------- token usage per day ----------

def test_tokens_are_added_up_per_day_and_model(engine, session, monkeypatch):
    for model, reply_usage in [("writer-model", usage(100, 20)), ("writer-model", usage(50, 10)),
                               ("reviewer-model", usage(200, 80))]:
        client = FakeClient(['{"ok": 1}'], usage=reply_usage)
        monkeypatch.setattr(llm, "get_client", lambda role, c=client: c)
        monkeypatch.setattr(llm, "model_name", lambda role, m=model: m)
        llm.chat("writer", "s", "u")
    summary = llm.usage_summary(session)
    by_model = {row["model"]: row for row in summary["today"]}
    assert by_model["writer-model"] == {"model": "writer-model", "requests": 2, "prompt_tokens": 150,
                                        "completion_tokens": 30, "total_tokens": 180}
    assert by_model["reviewer-model"]["total_tokens"] == 280
    assert summary["today_total"] == 460
    assert summary["days"] == [{"day": llm.today(), "total_tokens": 460, "requests": 3}]


def test_usage_route(client, engine):
    llm.record_usage("writer-model", usage(10, 5))
    r = client.get("/usage")
    assert r.status_code == 200 and r.json()["today_total"] == 15
    assert r.json()["reviewer_model"] == llm.settings.REVIEWER_MODEL


def test_token_logging_failure_never_breaks_the_ai_call(fake, monkeypatch):
    fake(['{"ok": 1}']).usage = usage(1, 1)

    def broken_session():
        raise RuntimeError("database is locked")
    monkeypatch.setattr("app.db.new_session", broken_session)
    assert llm.chat_json("writer", "s", "u") == {"ok": 1}



# ---------- backup writer model ----------

@pytest.fixture
def groq(monkeypatch):
    """A fake client, with the REAL model_name() so the fallback logic runs."""
    monkeypatch.setattr(llm.settings, "WRITER_MODEL", "qwen/old")
    monkeypatch.setattr(llm.settings, "WRITER_FALLBACK_MODEL", "openai/gpt-oss-20b")
    monkeypatch.setattr(llm.settings, "REVIEWER_MODEL", "openai/gpt-oss-120b")

    def install(replies):
        client = FakeClient(replies)
        monkeypatch.setattr(llm, "get_client", lambda role: client)
        return client
    return install


@pytest.mark.parametrize("error", [model_not_found_error, model_decommissioned_error])
def test_gone_writer_model_switches_to_the_backup(groq, engine, session, caplog, error):
    client = groq([error(), '{"ok": 1}', '{"again": 1}'])
    assert llm.chat_json("writer", "s", "u") == {"ok": 1}             # same request, backup model
    assert [c["model"] for c in client.calls] == ["qwen/old", "openai/gpt-oss-20b"]
    assert "response_format" in client.calls[1]                        # not mistaken for a JSON-mode issue
    assert "WRITER_MODEL qwen/old is unavailable" in caplog.text
    assert "Using WRITER_FALLBACK_MODEL openai/gpt-oss-20b" in caplog.text

    llm.chat_json("writer", "s", "u")                                  # later calls: straight to backup
    assert [c["model"] for c in client.calls][-1] == "openai/gpt-oss-20b" and len(client.calls) == 3
    assert llm.model_name("writer") == "openai/gpt-oss-20b"

    warning = llm.usage_summary(session)["writer_fallback"]            # the Dashboard warning
    assert warning["model"] == "qwen/old" and warning["fallback"] == "openai/gpt-oss-20b"


def test_dashboard_warning_disappears_after_you_change_writer_model(groq, engine, session, monkeypatch):
    groq([model_not_found_error(), '{"ok": 1}'])
    llm.chat_json("writer", "s", "u")
    monkeypatch.setattr(llm.settings, "WRITER_MODEL", "qwen/new-model")
    assert llm.usage_summary(session)["writer_fallback"] is None


def test_reviewer_has_no_backup_and_says_what_to_fix(groq):
    groq([model_not_found_error("openai/gpt-oss-120b")])
    with pytest.raises(llm.LLMConfigError, match="Set REVIEWER_MODEL in backend/.env"):
        llm.chat("reviewer", "s", "u")


def test_backup_gone_too_gives_a_clear_error(groq):
    client = groq([model_not_found_error(), model_decommissioned_error("openai/gpt-oss-20b")])
    with pytest.raises(llm.LLMConfigError, match="Set WRITER_MODEL"):
        llm.chat("writer", "s", "u")
    assert len(client.calls) == 2                                      # no endless switching


def test_other_bad_requests_do_not_trigger_the_backup(groq):
    import httpx2
    import openai
    request = httpx2.Request("POST", "https://api.test")
    too_long = openai.BadRequestError("context length exceeded", response=httpx2.Response(400, request=request),
                                      body={"code": "context_length_exceeded"})
    client = groq([too_long, too_long])  # JSON-mode retry, then give up
    with pytest.raises(llm.LLMError):
        llm.chat_json("writer", "s", "u")
    assert all(c["model"] == "qwen/old" for c in client.calls)
