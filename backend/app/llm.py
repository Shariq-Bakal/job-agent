"""Talks to the AI models: free tiers of Groq and Google Gemini.

Both speak the OpenAI API format (Gemini through its OpenAI-compatible endpoint), so the
`openai` package is the only client. Each ROLE has a fallback CHAIN of "provider:model":
  - "writer"   (WRITER_MODELS)   classifies posts, writes drafts, labels replies
  - "reviewer" (REVIEWER_MODELS) reviews drafts. Never the model that wrote the draft.

For each request the chain is tried in order:
  - 429 per-minute  -> wait (Retry-After, max 60 s) and retry the same model once;
                       still limited -> try the next model for this request
  - 429 daily limit -> model marked "exhausted until reset" (ModelLimit table), next model
  - model gone (404 / decommissioned) -> marked for 7 days, next model
  - no API key for the provider -> skipped
If every model is exhausted: LLMExhaustedError (callers leave the job for the next run)
and ONE notification per role until the earliest reset.
"""

import contextvars
import json
import logging
import re
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import openai
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Session, func, select

from app import db, notify
from app.config import settings
from app.models import AppState, ModelLimit, TokenUsage

log = logging.getLogger(__name__)

PROVIDERS = {
    # provider: (base_url, api-key setting)
    "groq": ("https://api.groq.com/openai/v1", "GROQ_API_KEY"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai/", "GEMINI_API_KEY"),
}
ROLES = {"writer": "WRITER_MODELS", "reviewer": "REVIEWER_MODELS"}
# Less hidden "thinking" = far fewer output tokens. Model-id prefix -> reasoning_effort.
# (If a model refuses the setting, the request is retried without it.)
REASONING = {"openai/gpt-oss": "low", "qwen/qwen3": "none", "gemini-3": "low"}
BACKOFF_SECONDS = (2, 4, 8)  # timeouts / connection problems: waits before retry 1, 2, 3
RATE_LIMIT_WAIT = 20  # per-minute 429 without a Retry-After header
MAX_RATE_LIMIT_WAIT = 60
DAILY_LIMIT_WAIT = 600  # a 429 asking us to wait longer than this is a daily limit
REQUEST_TIMEOUT_SECONDS = 60
GONE_FOR = timedelta(days=7)  # a "not found" model is re-tried after this
GONE_REASON = "model not available"
MAX_REASON_CHARS = 300
NETWORK_ERRORS = (openai.APITimeoutError, openai.APIConnectionError)
Sleep = Callable[[float], None]


class LLMError(Exception):
    """Any LLM problem. The message is safe to show in the UI (no keys)."""


class LLMConfigError(LLMError):
    """No API key / no usable model in .env."""


class LLMFormatError(LLMError):
    """The model did not return usable JSON."""


class LLMRateLimitError(LLMError):
    """Rate limited right now. The job is left for the next run."""


class LLMExhaustedError(LLMRateLimitError):
    """Every model in the chain hit its daily limit."""


@dataclass
class Answer:
    text: str
    model: str  # the "provider:model" that answered


@dataclass
class Request:
    """One prompt, sent unchanged to each model of the chain until one answers."""

    role: str
    system: str
    user: str
    json_mode: bool
    temperature: float

    @property
    def messages(self) -> list[dict[str, str]]:
        return [{"role": "system", "content": self.system}, {"role": "user", "content": self.user}]


# ---------- clients + chains ----------

_clients: dict[str, openai.OpenAI] = {}


def chain(role: str) -> list[str]:
    return settings.writer_models if role == "writer" else settings.reviewer_models


def split_spec(spec: str) -> tuple[str, str]:
    provider, _, model = spec.partition(":")
    return provider, model


def has_key(provider: str) -> bool:
    return bool(getattr(settings, PROVIDERS[provider][1]))


def get_client(provider: str) -> openai.OpenAI:
    """One client per provider, created the first time it's needed (the app starts without keys)."""
    base_url, key_name = PROVIDERS[provider]
    api_key = getattr(settings, key_name)
    if not api_key:
        raise LLMConfigError(f"{key_name} is empty. Add it to backend/.env.")
    if provider not in _clients:
        # max_retries=0: we do our own retries so we can log and control them.
        _clients[provider] = openai.OpenAI(
            base_url=base_url, api_key=api_key, timeout=REQUEST_TIMEOUT_SECONDS, max_retries=0
        )
    return _clients[provider]


def model_name(role: str) -> str:
    """The first model of the chain that is usable right now (for labels and the Dashboard)."""
    limits = exhausted_models()
    for spec in chain(role):
        if spec not in limits and has_key(split_spec(spec)[0]):
            return spec
    return chain(role)[0] if chain(role) else ""


# ---------- cleaning the answer ----------

THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


def strip_think(text: str) -> str:
    """Some models 'think out loud' in <think>...</think> before answering. Drop that."""
    text = THINK_RE.sub("", text or "")
    # An unclosed <think> (answer was cut off): drop everything from it.
    return re.split(r"<think>", text, flags=re.IGNORECASE)[0].strip()


def parse_json(text: str) -> dict:
    """json.loads, else the first {...} block (handles ```json fences), else LLMFormatError."""
    text = strip_think(text)
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise LLMFormatError(f"No JSON object in model output: {text[:120]!r}") from None
        try:
            data = json.loads(text[start : end + 1])
        except json.JSONDecodeError as exc:
            raise LLMFormatError(f"Invalid JSON from model: {exc}") from exc
    if not isinstance(data, dict):
        raise LLMFormatError("Model returned JSON, but not an object")
    return data


# ---------- telling 429s apart ----------

DAILY_RE = re.compile(r"per[ _-]?day|PerDay|\bTPD\b|\bRPD\b|daily", re.IGNORECASE)
MINUTE_RE = re.compile(r"per[ _-]?minute|PerMinute|\bTPM\b|\bRPM\b", re.IGNORECASE)
WAIT_RE = re.compile(
    r"(?:try again|retry) in\s*(?:(\d+)h)?\s*(?:(\d+)m(?!s))?\s*(?:([\d.]+)s)?", re.IGNORECASE
)
GONE_RE = re.compile(
    r"decommissioned|model_not_found|does not exist|not found|no longer supported", re.IGNORECASE
)


def _error_text(exc: Exception) -> str:
    body = getattr(exc, "body", None)
    return f"{exc} {json.dumps(body) if body is not None else ''}"


def retry_after(exc: Exception) -> float | None:
    """Seconds the provider asked us to wait: Retry-After header, else 'try again in 1m2s'."""
    response = getattr(exc, "response", None)
    value = response.headers.get("retry-after") if response is not None else None
    try:
        return float(value)
    except (TypeError, ValueError):
        pass
    match = WAIT_RE.search(_error_text(exc))
    if match and any(match.groups()):
        h, m, s = (float(g) if g else 0.0 for g in match.groups())
        return h * 3600 + m * 60 + s
    return None


def is_daily_limit(exc: Exception) -> bool:
    """Neither provider documents the exact 429 text, so several signals are used:
    'tokens per day (TPD)' (Groq), 'PerDay' quota ids (Gemini), or a very long wait."""
    text = _error_text(exc)
    if DAILY_RE.search(text):
        return True
    if MINUTE_RE.search(text):
        return False
    wait = retry_after(exc)
    return wait is not None and wait > DAILY_LIMIT_WAIT


def is_model_gone(exc: Exception) -> bool:
    """404 "model_not_found" for an unknown model, 400 "model_decommissioned" for a retired one."""
    if isinstance(exc, openai.NotFoundError):
        return True
    return isinstance(exc, openai.BadRequestError) and bool(GONE_RE.search(_error_text(exc)))


def reset_time(provider: str, exc: Exception) -> datetime:
    """When a daily limit is expected to reset: what the provider said, else
    Gemini = midnight Pacific time (documented), Groq = midnight UTC (an estimate).
    A wrong guess only costs one more 429, which marks it again."""
    now = datetime.now(UTC)
    wait = retry_after(exc)
    if wait and wait > MAX_RATE_LIMIT_WAIT:
        return now + timedelta(seconds=wait)
    tz = ZoneInfo("America/Los_Angeles") if provider == "gemini" else UTC
    local = now.astimezone(tz)
    midnight = (local + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return midnight.astimezone(UTC)


# ---------- exhausted models (saved, so the scheduler, CLI and Dashboard agree) ----------


# A broken database must not stop an AI call, so these helpers log DB errors and carry on.


def exhausted_models() -> dict[str, dict[str, Any]]:
    """Return {spec: {"until", "reason"}} for models still blocked ({} if the DB is unavailable)."""
    try:
        with db.new_session() as session:
            rows = session.exec(select(ModelLimit).where(ModelLimit.until > datetime.now(UTC))).all()
            return {r.spec: {"until": r.until, "reason": r.reason} for r in rows}
    except SQLAlchemyError as exc:
        log.warning("Could not read model limits: %s", type(exc).__name__)
        return {}


def mark_exhausted(spec: str, until: datetime, reason: str) -> None:
    """Save that `spec` can't be used until `until`."""
    log.warning("Model %s is unavailable until %s UTC: %s", spec, until.strftime("%Y-%m-%d %H:%M"), reason)
    try:
        with db.new_session() as session:
            row = session.get(ModelLimit, spec) or ModelLimit(spec=spec, until=until, reason=reason)
            row.until, row.reason, row.updated_at = until, reason[:MAX_REASON_CHARS], datetime.now(UTC)
            session.add(row)
            session.commit()
    except SQLAlchemyError as exc:
        log.warning("Could not save model limit: %s", type(exc).__name__)


def notify_all_exhausted(role: str) -> None:
    """Send ONE message per role until the earliest reset (not one per job or per run)."""
    resets = [v["until"] for spec, v in exhausted_models().items() if spec in chain(role)]
    earliest = min(resets) if resets else datetime.now(UTC)
    if earliest.tzinfo is None:
        earliest = earliest.replace(tzinfo=UTC)
    key = f"all_exhausted_{role}"
    try:
        with db.new_session() as session:
            row = session.get(AppState, key)
            if row and row.value and row.value >= datetime.now(UTC).isoformat():
                return  # already told you; that window hasn't ended yet
            row = row or AppState(key=key)
            row.value = earliest.isoformat()
            session.add(row)
            session.commit()
    except SQLAlchemyError as exc:
        log.warning("Could not save the 'all exhausted' notice: %s", type(exc).__name__)
        return
    notify.notify(
        "AI models exhausted",
        f"All {role} models hit their daily free limit. Drafting stops until about "
        f"{earliest.strftime('%H:%M')} UTC; remaining jobs wait for the next run. "
        f"Add more models to {ROLES[role]} (or GEMINI_API_KEY) to keep going.",
    )


# ---------- calling the models ----------


def complete(
    role: str,
    system: str,
    user: str,
    json_mode: bool = True,
    temperature: float = 0.3,
    sleep: Sleep = time.sleep,
    exclude: set[str] | frozenset[str] = frozenset(),
) -> Answer:
    """Ask the first usable model of the role's chain (rules in the module docstring)."""
    candidates = [s for s in chain(role) if s not in exclude]
    if not candidates:
        raise LLMConfigError(
            f"No {role} model left (the reviewer can't be the writer). "
            f"Add another model to {ROLES[role]} in backend/.env."
        )
    request = Request(role, system, user, json_mode, temperature)
    limits = exhausted_models()
    minute_limited: list[str] = []
    errors: list[str] = []
    no_key: set[str] = set()
    for spec in candidates:
        if spec in limits:
            continue
        provider, model = split_spec(spec)
        if provider not in PROVIDERS:
            errors.append(f"{spec}: unknown provider")
            continue
        if not has_key(provider):
            no_key.add(PROVIDERS[provider][1])
            continue
        try:
            text = _call_model(provider, model, spec, request, sleep)
            return Answer(strip_think(text), spec)
        except _DailyLimit as exc:
            mark_exhausted(spec, reset_time(provider, exc.cause), f"daily limit: {_short(exc.cause)}")
        except _ModelGone as exc:
            reason = f"{GONE_REASON} (update {ROLES[role]}): {_short(exc.cause)}"
            mark_exhausted(spec, datetime.now(UTC) + GONE_FOR, reason)
        except _MinuteLimit:
            minute_limited.append(spec)
        except LLMError as exc:  # auth error, server error, ... : try the next model
            log.warning("Model %s failed (%s), trying the next one", spec, exc)
            errors.append(f"{spec}: {exc}")
    raise _no_answer_error(role, candidates, minute_limited, errors, no_key)


def _no_answer_error(
    role: str, candidates: list[str], minute_limited: list[str], errors: list[str], no_key: set[str]
) -> LLMError:
    """Pick the error that best explains why no model answered."""
    still_blocked = exhausted_models()
    usable = [s for s in candidates if split_spec(s)[0] in PROVIDERS and has_key(split_spec(s)[0])]
    if usable and all(s in still_blocked for s in usable):
        notify_all_exhausted(role)
        return LLMExhaustedError(
            f"All {role} models are at their daily limit (or unavailable). "
            "Remaining jobs wait for the next run."
        )
    if minute_limited:
        return LLMRateLimitError(
            f"Rate limit (429) on {', '.join(minute_limited)}. It will be tried again in the next run."
        )
    if errors:
        return LLMError(errors[-1][:MAX_REASON_CHARS])
    keys = " or ".join(sorted(no_key))
    return LLMConfigError(f"{keys} is empty. Add it to backend/.env (Groq is free at console.groq.com).")


class _DailyLimit(Exception):
    def __init__(self, cause: openai.RateLimitError) -> None:
        self.cause = cause


class _MinuteLimit(Exception):
    pass


class _ModelGone(Exception):
    def __init__(self, cause: openai.OpenAIError) -> None:
        self.cause = cause


def _call_model(provider: str, model: str, spec: str, request: Request, sleep: Sleep) -> str:
    """Ask one model: per-minute 429 -> wait + one retry; timeouts -> 2/4/8 s backoff."""
    client = get_client(provider)
    rate_limited, network_tries = False, 0
    while True:
        started = time.monotonic()
        try:
            text, usage = _create(client, model, request)
        except openai.RateLimitError as exc:
            if is_daily_limit(exc):
                raise _DailyLimit(exc) from exc
            if rate_limited:
                log.warning("Model %s still rate limited after one retry", spec)
                raise _MinuteLimit() from exc
            rate_limited = True
            asked = retry_after(exc)
            wait = max(1.0, min(RATE_LIMIT_WAIT if asked is None else asked, MAX_RATE_LIMIT_WAIT))
            log.warning("Model %s rate limited (per minute): waiting %ss, then one retry", spec, wait)
            sleep(wait)
        except NETWORK_ERRORS as exc:
            if network_tries == len(BACKOFF_SECONDS):
                raise LLMError(
                    f"{spec} failed after {network_tries + 1} tries: {type(exc).__name__}"
                ) from exc
            log.warning("Model %s network error attempt=%d: %s", spec, network_tries + 1, type(exc).__name__)
            sleep(BACKOFF_SECONDS[network_tries])
            network_tries += 1
        except openai.OpenAIError as exc:
            if is_model_gone(exc):
                raise _ModelGone(exc) from exc
            log.warning("Model %s failed: %s", spec, type(exc).__name__)
            raise LLMError(f"{request.role} error ({spec}): {_short(exc)}") from exc
        else:
            tokens = record_usage(spec, usage)
            elapsed = time.monotonic() - started
            log.info("LLM ok role=%s model=%s seconds=%.1f tokens=%s", request.role, spec, elapsed, tokens)
            return text


def _create(client: openai.OpenAI, model: str, request: Request) -> tuple[str, Any]:
    """Return (text, usage); retry once without JSON mode / reasoning_effort if the model rejects them."""
    kwargs: dict[str, Any] = {
        "model": model,
        "messages": request.messages,
        "temperature": request.temperature,
    }
    if request.json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    effort = next((v for prefix, v in REASONING.items() if model.startswith(prefix)), None)
    if effort:
        kwargs["reasoning_effort"] = effort
    try:
        response = client.chat.completions.create(**kwargs)
    except openai.BadRequestError as exc:
        extras = [k for k in ("response_format", "reasoning_effort") if k in kwargs]
        if not extras or is_model_gone(exc):
            raise
        for key in extras:
            kwargs.pop(key)
        response = client.chat.completions.create(**kwargs)
    return response.choices[0].message.content or "", getattr(response, "usage", None)


KEY_RE = re.compile(r"\b(?:sk|gsk|xai|AIza)[-_A-Za-z0-9*]{6,}")


def _short(exc: Exception) -> str:
    """A short, safe error text for logs and the UI. Some providers echo part of
    the API key in error messages, so anything that looks like a key is hidden."""
    status = getattr(exc, "status_code", None)
    message = KEY_RE.sub("[hidden key]", getattr(exc, "message", None) or str(exc))
    return f"HTTP {status}: {message[:200]}" if status else message[:200]


def chat(role: str, system: str, user: str, **kwargs: Any) -> str:
    return complete(role, system, user, **kwargs).text


def chat_json(role: str, system: str, user: str, **kwargs: Any) -> dict:
    return parse_json(complete(role, system, user, json_mode=True, **kwargs).text)


def chat_json_model(role: str, system: str, user: str, **kwargs: Any) -> tuple[dict, str]:
    """Like chat_json, plus WHICH model answered ("provider:model")."""
    answer = complete(role, system, user, json_mode=True, **kwargs)
    return parse_json(answer.text), answer.model


# ---------- token usage ----------


@dataclass
class TokenTracker:
    calls: list[tuple[str, int, int]] = field(default_factory=list)  # (model, prompt, completion)

    @property
    def total(self) -> int:
        return sum(p + c for _, p, c in self.calls)


_tracker: contextvars.ContextVar[TokenTracker | None] = contextvars.ContextVar("token_tracker", default=None)


@contextmanager
def track_tokens() -> Iterator[TokenTracker]:
    """Count the tokens of every AI call inside the `with` block (e.g. one draft)."""
    tracker = TokenTracker()
    token = _tracker.set(tracker)
    try:
        yield tracker
    finally:
        _tracker.reset(token)


def today() -> str:
    return datetime.now().astimezone().date().isoformat()  # your local calendar day


def record_usage(model: str, usage: Any) -> int | None:
    """Add this call's tokens to today's row for the model. Never breaks the AI call."""
    if usage is None:
        return None
    prompt = int(getattr(usage, "prompt_tokens", 0) or 0)
    completion = int(getattr(usage, "completion_tokens", 0) or 0)
    total = int(getattr(usage, "total_tokens", 0) or (prompt + completion))
    tracker = _tracker.get()
    if tracker is not None:
        tracker.calls.append((model, prompt, completion))
    try:
        # One atomic "insert, or add to the existing row" (safe with parallel threads).
        stmt = sqlite_insert(TokenUsage).values(
            day=today(),
            model=model,
            requests=1,
            prompt_tokens=prompt,
            completion_tokens=completion,
            total_tokens=total,
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=["day", "model"],
            set_={
                "requests": TokenUsage.requests + 1,
                "prompt_tokens": TokenUsage.prompt_tokens + prompt,
                "completion_tokens": TokenUsage.completion_tokens + completion,
                "total_tokens": TokenUsage.total_tokens + total,
            },
        )
        with db.new_session() as session:
            session.exec(stmt)
            session.commit()
    except SQLAlchemyError as exc:  # logging tokens must never stop a draft
        log.warning("Could not record token usage: %s", type(exc).__name__)
    return total


def model_statuses() -> list[dict]:
    """Every model in both chains with its state, for the Dashboard."""
    limits = exhausted_models()
    rows = []
    for spec in dict.fromkeys(chain("writer") + chain("reviewer")):
        provider = split_spec(spec)[0]
        roles = [r for r in ROLES if spec in chain(r)]
        if spec in limits:
            state = "gone" if limits[spec]["reason"].startswith(GONE_REASON) else "exhausted"
        elif provider not in PROVIDERS or not has_key(provider):
            state = "no key"
        else:
            state = "ok"
        rows.append(
            {
                "spec": spec,
                "roles": roles,
                "state": state,
                "until": limits.get(spec, {}).get("until"),
                "reason": limits.get(spec, {}).get("reason"),
            }
        )
    return rows


def usage_summary(session: Session, days: int = 7) -> dict:
    """Today's tokens per model, the last `days` days, and every model's state."""
    rows = session.exec(select(TokenUsage).where(TokenUsage.day == today()).order_by(TokenUsage.model)).all()
    per_day = session.exec(
        select(TokenUsage.day, func.sum(TokenUsage.total_tokens), func.sum(TokenUsage.requests))
        .group_by(TokenUsage.day)
        .order_by(TokenUsage.day.desc())
        .limit(days)
    ).all()
    return {
        "today": [
            {
                "model": r.model,
                "requests": r.requests,
                "prompt_tokens": r.prompt_tokens,
                "completion_tokens": r.completion_tokens,
                "total_tokens": r.total_tokens,
            }
            for r in rows
        ],
        "today_total": sum(r.total_tokens for r in rows),
        "days": [{"day": d, "total_tokens": t or 0, "requests": n or 0} for d, t, n in per_day],
        "writer_model": model_name("writer"),
        "reviewer_model": model_name("reviewer"),
        "models": model_statuses(),
    }
