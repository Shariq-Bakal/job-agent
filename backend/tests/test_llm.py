"""llm.py tests: the fallback chain, 429 handling, Gemini, token counting.
The OpenAI client is always fake: no real API calls."""

from datetime import UTC, datetime, timedelta

import httpx2
import openai
import pytest
from sqlalchemy.exc import OperationalError
from sqlmodel import select

from app import llm
from app.models import ModelLimit
from tests.fakes import (
    FakeClient,
    auth_error,
    model_decommissioned_error,
    model_not_found_error,
    rate_limit_error,
    timeout_error,
    usage,
)

GROQ_TPD = (
    "Rate limit reached for model `writer-a` in organization `org_x` service tier `on_demand` "
    "on tokens per day (TPD): Limit 200000, Used 199800, Requested 900. "
    "Please try again in 1h2m3.5s."
)
GROQ_TPM = (
    "Rate limit reached for model `writer-a` on tokens per minute (TPM): Limit 8000, "
    "Used 7900, Requested 700. Please try again in 4.2s."
)
GEMINI_RPD = {
    "error": {
        "code": 429,
        "status": "RESOURCE_EXHAUSTED",
        "message": "Quota exceeded",
        "details": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}],
    }
}


class Clients:
    """One fake client per provider; every request is recorded as (provider, model)."""

    def __init__(self, monkeypatch):
        self.by_provider = {"groq": FakeClient([]), "gemini": FakeClient([])}
        monkeypatch.setattr(llm, "get_client", lambda provider: self.by_provider[provider])

    def replies(self, provider, *replies, usage=None):
        self.by_provider[provider].replies.extend(replies)
        self.by_provider[provider].usage = usage
        return self

    def models(self, provider="groq"):
        return [c["model"] for c in self.by_provider[provider].calls]


@pytest.fixture
def ai(monkeypatch, engine):
    """Small chains, both keys set, a fake client per provider."""
    for key, value in {
        "GROQ_API_KEY": "gsk_test",
        "GEMINI_API_KEY": "AIza-test",
        "WRITER_MODELS": "groq:writer-a,groq:writer-b,gemini:writer-c",
        "REVIEWER_MODELS": "groq:reviewer-a,gemini:reviewer-b,groq:writer-b",
    }.items():
        monkeypatch.setattr(llm.settings, key, value)
    return Clients(monkeypatch)


def blocked(session):
    session.expire_all()
    return {r.spec: r for r in session.exec(select(ModelLimit)).all()}


# ---------- strip_think / parse_json ----------


def test_strip_think_removes_reasoning():
    assert llm.strip_think('<think>hmm {"a": 1}</think>\n{"b": 2}') == '{"b": 2}'
    assert llm.strip_think("answer <think>cut off...") == "answer"


@pytest.mark.parametrize(
    "text, expected",
    [
        ('{"a": 1}', {"a": 1}),
        ('```json\n{"a": 1}\n```', {"a": 1}),
        ('Sure! Here it is: {"a": {"b": 2}} hope it helps', {"a": {"b": 2}}),
        ('<think>{"wrong": 1}</think>{"right": 1}', {"right": 1}),
    ],
)
def test_parse_json_fallbacks(text, expected):
    assert llm.parse_json(text) == expected


@pytest.mark.parametrize("bad", ["no json here", "{broken: json", "[1, 2]", ""])
def test_parse_json_bad_raises(bad):
    with pytest.raises(llm.LLMFormatError):
        llm.parse_json(bad)


# ---------- the chain ----------


def test_first_model_answers_and_says_which_one(ai):
    ai.replies("groq", '{"ok": 1}')
    data, model = llm.chat_json_model("writer", "s", "u")
    assert data == {"ok": 1} and model == "groq:writer-a"
    assert ai.models() == ["writer-a"]


def test_per_minute_429_waits_and_retries_the_same_model(ai):
    ai.replies("groq", rate_limit_error(message=GROQ_TPM), '{"ok": 1}')
    waits = []
    assert llm.chat_json("writer", "s", "u", sleep=waits.append) == {"ok": 1}
    assert waits == [4.2] and ai.models() == ["writer-a", "writer-a"]


@pytest.mark.parametrize("header, wait", [("7", 7), ("600", 60), ("0", 1)])
def test_per_minute_wait_uses_retry_after_capped(ai, header, wait):
    ai.replies("groq", rate_limit_error(retry_after=header), '{"ok": 1}')
    waits = []
    llm.chat("writer", "s", "u", sleep=waits.append)
    assert waits == [wait]


def test_per_minute_twice_moves_on_for_this_request_only(ai, session):
    ai.replies("groq", rate_limit_error(), rate_limit_error(), '{"from": "b"}')
    assert llm.chat_json("writer", "s", "u", sleep=lambda s: None) == {"from": "b"}
    assert ai.models() == ["writer-a", "writer-a", "writer-b"]
    assert blocked(session) == {}  # NOT marked exhausted


def test_per_minute_on_every_model_leaves_the_job_for_the_next_run(ai, session, monkeypatch):
    monkeypatch.setattr(llm.settings, "WRITER_MODELS", "groq:writer-a")
    ai.replies("groq", rate_limit_error(), rate_limit_error())
    with pytest.raises(llm.LLMRateLimitError, match="next run") as info:
        llm.chat("writer", "s", "u", sleep=lambda s: None)
    assert not isinstance(info.value, llm.LLMExhaustedError)


def test_daily_429_marks_the_model_exhausted_and_uses_the_next(ai, session):
    ai.replies("groq", rate_limit_error(message=GROQ_TPD), '{"from": "b"}', '{"again": "b"}')
    data, model = llm.chat_json_model("writer", "s", "u", sleep=lambda s: pytest.fail("no waiting"))
    assert data == {"from": "b"} and model == "groq:writer-b"
    limit = blocked(session)["groq:writer-a"]
    until = limit.until.replace(tzinfo=UTC)
    assert timedelta(minutes=61) < until - datetime.now(UTC) <= timedelta(minutes=63)  # "1h2m3.5s"
    assert "daily limit" in limit.reason
    llm.chat_json("writer", "s", "u")  # next call skips writer-a entirely
    assert ai.models() == ["writer-a", "writer-b", "writer-b"]


def test_gemini_per_day_quota_resets_at_midnight_pacific(ai, session, monkeypatch):
    monkeypatch.setattr(llm.settings, "WRITER_MODELS", "gemini:writer-c,groq:writer-a")
    ai.replies("gemini", rate_limit_error(message="Quota exceeded", body=GEMINI_RPD))
    ai.replies("groq", '{"ok": 1}')
    llm.chat("writer", "s", "u")
    until = blocked(session)["gemini:writer-c"].until.replace(tzinfo=UTC)
    pacific = until.astimezone(llm.ZoneInfo("America/Los_Angeles"))
    assert (pacific.hour, pacific.minute) == (0, 0)


def test_very_long_retry_after_counts_as_daily(ai, session):
    ai.replies("groq", rate_limit_error(retry_after="5400"), '{"ok": 1}')
    llm.chat("writer", "s", "u", sleep=lambda s: pytest.fail("no waiting"))
    assert "groq:writer-a" in blocked(session)


def test_all_exhausted_stops_and_notifies_once(ai, session, notifications):
    ai.replies("groq", rate_limit_error(message=GROQ_TPD), rate_limit_error(message=GROQ_TPD))
    ai.replies("gemini", rate_limit_error(body=GEMINI_RPD))
    with pytest.raises(llm.LLMExhaustedError, match="All writer models are at their daily limit"):
        llm.chat("writer", "s", "u")
    assert [t for t, _ in notifications] == ["AI models exhausted"]
    with pytest.raises(llm.LLMExhaustedError):  # next job: no calls, no 2nd message
        llm.chat("writer", "s", "u")
    assert len(ai.models("groq")) == 2 and len(ai.models("gemini")) == 1
    assert len(notifications) == 1


def test_exhausted_error_is_a_rate_limit_so_callers_leave_the_job(ai):
    assert issubclass(llm.LLMExhaustedError, llm.LLMRateLimitError)


def test_models_without_a_key_are_skipped(ai, monkeypatch, session, notifications):
    monkeypatch.setattr(llm.settings, "GEMINI_API_KEY", "")
    ai.replies("groq", rate_limit_error(message=GROQ_TPD), rate_limit_error(message=GROQ_TPD))
    with pytest.raises(llm.LLMExhaustedError):  # every model WITH a key is exhausted
        llm.chat("writer", "s", "u")
    assert ai.models("gemini") == [] and len(notifications) == 1


@pytest.mark.parametrize("error", [model_not_found_error, model_decommissioned_error])
def test_gone_model_is_skipped_for_a_week(ai, session, caplog, error):
    ai.replies("groq", error(), '{"ok": 1}')
    _, model = llm.chat_json_model("writer", "s", "u")
    assert model == "groq:writer-b"
    limit = blocked(session)["groq:writer-a"]
    assert limit.reason.startswith("model not available")
    assert limit.until.replace(tzinfo=UTC) - datetime.now(UTC) > timedelta(days=6)
    assert "Model groq:writer-a is unavailable" in caplog.text
    assert "response_format" in ai.by_provider["groq"].calls[1]  # not mistaken for a JSON-mode issue


def test_other_errors_try_the_next_model(ai):
    ai.replies("groq", auth_error(), '{"ok": 1}')
    assert llm.chat_json("writer", "s", "u") == {"ok": 1}
    assert ai.models() == ["writer-a", "writer-b"]


def test_timeouts_are_retried_with_backoff_on_the_same_model(ai):
    ai.replies("groq", timeout_error(), timeout_error(), '{"ok": 1}')
    waits = []
    assert llm.chat("writer", "s", "u", sleep=waits.append) == '{"ok": 1}'
    assert waits == [2, 4] and ai.models() == ["writer-a"] * 3


# ---------- the reviewer is never the writer ----------


def test_reviewer_skips_the_model_that_wrote_the_draft(ai):
    ai.replies("gemini", '{"review": 1}')
    _, model = llm.chat_json_model("reviewer", "s", "u", exclude={"groq:reviewer-a"})
    assert model == "gemini:reviewer-b" and ai.models("groq") == []


def test_shared_model_is_skipped_when_it_was_the_writer(ai, monkeypatch):
    monkeypatch.setattr(llm.settings, "REVIEWER_MODELS", "groq:writer-b,groq:reviewer-a")
    ai.replies("groq", '{"review": 1}')
    _, model = llm.chat_json_model("reviewer", "s", "u", exclude={"groq:writer-b"})
    assert model == "groq:reviewer-a" and ai.models() == ["reviewer-a"]


def test_no_reviewer_left_is_a_clear_error(ai, monkeypatch):
    monkeypatch.setattr(llm.settings, "REVIEWER_MODELS", "groq:writer-a")
    with pytest.raises(llm.LLMConfigError, match="can't be the writer"):
        llm.chat("reviewer", "s", "u", exclude={"groq:writer-a"})


# ---------- requests ----------


def test_json_mode_and_low_reasoning_are_requested(ai, monkeypatch):
    monkeypatch.setattr(llm.settings, "WRITER_MODELS", "groq:openai/gpt-oss-20b")
    ai.replies("groq", '{"a": 1}')
    llm.chat_json("writer", "s", "u")
    call = ai.by_provider["groq"].calls[0]
    assert call["response_format"] == {"type": "json_object"} and call["reasoning_effort"] == "low"


def test_qwen_reasoning_off(ai, monkeypatch):
    monkeypatch.setattr(llm.settings, "WRITER_MODELS", "groq:qwen/qwen3.8-27b")
    ai.replies("groq", '{"a": 1}')
    llm.chat_json("writer", "s", "u")
    assert ai.by_provider["groq"].calls[0]["reasoning_effort"] == "none"


def test_rejected_extras_are_dropped_and_retried(ai, monkeypatch):
    monkeypatch.setattr(llm.settings, "WRITER_MODELS", "groq:openai/gpt-oss-20b")
    request = httpx2.Request("POST", "https://api.test")
    bad = openai.BadRequestError(
        "reasoning_effort is not supported",
        body={"code": "invalid"},
        response=httpx2.Response(400, request=request),
    )
    ai.replies("groq", bad, '{"a": 1}')
    assert llm.chat_json("writer", "s", "u") == {"a": 1}
    retry = ai.by_provider["groq"].calls[1]
    assert "reasoning_effort" not in retry and "response_format" not in retry


def test_think_block_is_stripped(ai):
    ai.replies("groq", '<think>planning...</think>{"x": 1}')
    assert llm.chat_json("writer", "s", "u") == {"x": 1}


def test_gemini_uses_its_openai_compatible_endpoint_and_own_key(monkeypatch):
    created = []
    monkeypatch.setattr(llm.openai, "OpenAI", lambda **kw: created.append(kw) or object())
    monkeypatch.setattr(llm.settings, "GROQ_API_KEY", "gsk_test")
    monkeypatch.setattr(llm.settings, "GEMINI_API_KEY", "AIza-test")
    llm.get_client("groq")
    llm.get_client("gemini")
    llm.get_client("gemini")  # cached
    assert [(c["base_url"], c["api_key"]) for c in created] == [
        ("https://api.groq.com/openai/v1", "gsk_test"),
        ("https://generativelanguage.googleapis.com/v1beta/openai/", "AIza-test"),
    ]


def test_missing_keys_give_a_clear_error(monkeypatch, engine):
    monkeypatch.setattr(llm.settings, "GROQ_API_KEY", "")
    monkeypatch.setattr(llm.settings, "GEMINI_API_KEY", "")
    with pytest.raises(llm.LLMConfigError, match="GEMINI_API_KEY or GROQ_API_KEY is empty"):
        llm.chat("writer", "s", "u")


def test_default_chains_use_live_free_models():
    fields = type(llm.settings).model_fields
    assert fields["WRITER_MODELS"].default.split(",") == [
        "groq:qwen/qwen3.8-27b",
        "groq:openai/gpt-oss-20b",
        "gemini:gemini-3.8-flash",
    ]
    assert fields["REVIEWER_MODELS"].default.startswith("groq:openai/gpt-oss-120b,gemini:gemini-3.8-flash")
    assert llm.settings.writer_models[0].startswith(("groq:", "gemini:"))


def test_model_without_provider_means_groq(monkeypatch):
    monkeypatch.setattr(llm.settings, "WRITER_MODELS", "qwen/qwen3.8-27b, gemini:gemini-3.8-flash")
    assert llm.settings.writer_models == ["groq:qwen/qwen3.8-27b", "gemini:gemini-3.8-flash"]


def test_api_keys_are_never_shown_in_errors(ai, monkeypatch):
    monkeypatch.setattr(llm.settings, "WRITER_MODELS", "groq:writer-a")
    request = httpx2.Request("POST", "https://api.test")
    leaky = openai.AuthenticationError(
        "Incorrect API key provided: gsk_abcdef1234567890 / AIzaSyABCDEF123456",
        response=httpx2.Response(401, request=request),
        body=None,
    )
    ai.replies("groq", leaky)
    with pytest.raises(llm.LLMError) as info:
        llm.chat("writer", "s", "u")
    assert "gsk_abcdef" not in str(info.value) and "AIzaSyABC" not in str(info.value)
    assert "[hidden key]" in str(info.value)


# ---------- Dashboard data ----------


def test_model_statuses(ai, session, monkeypatch):
    monkeypatch.setattr(llm.settings, "GEMINI_API_KEY", "")
    ai.replies("groq", rate_limit_error(message=GROQ_TPD), model_not_found_error())
    monkeypatch.setattr(llm.settings, "REVIEWER_MODELS", "groq:reviewer-a")
    with pytest.raises(llm.LLMExhaustedError):  # writer-a exhausted, writer-b gone, writer-c no key
        llm.chat("writer", "s", "u")
    states = {m["spec"]: m["state"] for m in llm.model_statuses()}
    assert states == {
        "groq:writer-a": "exhausted",
        "groq:writer-b": "gone",
        "gemini:writer-c": "no key",
        "groq:reviewer-a": "ok",
    }


# ---------- token usage ----------


def test_tokens_per_day_and_model_and_per_draft(ai, session):
    ai.replies("groq", '{"a": 1}', '{"b": 2}', usage=usage(100, 20))
    with llm.track_tokens() as tracker:
        llm.chat("writer", "s", "u")
        llm.chat("writer", "s", "u")
    assert tracker.total == 240 and [m for m, _, _ in tracker.calls] == ["groq:writer-a"] * 2
    summary = llm.usage_summary(session)
    assert summary["today"] == [
        {
            "model": "groq:writer-a",
            "requests": 2,
            "prompt_tokens": 200,
            "completion_tokens": 40,
            "total_tokens": 240,
        }
    ]
    assert summary["today_total"] == 240
    assert summary["days"] == [{"day": llm.today(), "total_tokens": 240, "requests": 2}]
    assert {m["spec"] for m in summary["models"]} >= {"groq:writer-a", "groq:reviewer-a"}


def test_usage_route(client, engine):
    llm.record_usage("groq:writer-model", usage(10, 5))
    r = client.get("/usage")
    assert r.status_code == 200 and r.json()["today_total"] == 15 and "models" in r.json()


def test_token_logging_failure_never_breaks_the_ai_call(ai, monkeypatch):
    ai.replies("groq", '{"ok": 1}', usage=usage(1, 1))
    monkeypatch.setattr(llm, "exhausted_models", lambda: {})

    def broken_session():
        raise OperationalError("INSERT", {}, Exception("database is locked"))

    monkeypatch.setattr("app.db.new_session", broken_session)
    assert llm.chat_json("writer", "s", "u") == {"ok": 1}
