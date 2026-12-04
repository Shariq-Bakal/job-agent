"""Talks to the AI models. Everything runs on Groq (free tier), with ONE key: GROQ_API_KEY.
Two roles, each with its own model (set in .env):
  - "writer"   (WRITER_MODEL)   classifies posts, writes drafts, labels replies
  - "reviewer" (REVIEWER_MODEL) reviews drafts. A different model from the writer, so it
                                doesn't simply agree with its own mistakes.
Groq speaks the OpenAI API format, so the `openai` package is the client.
"""
import json
import logging
import re
import time
from datetime import datetime, timezone

import openai
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlmodel import Session, func, select

from app.config import settings

log = logging.getLogger(__name__)

GROQ_BASE_URL = "https://api.groq.com/openai/v1"
ROLES = {"writer": "WRITER_MODEL", "reviewer": "REVIEWER_MODEL"}  # role -> model setting
BACKOFF_SECONDS = (2, 4, 8)          # timeouts / connection problems: waits before retry 1, 2, 3
RATE_LIMIT_WAIT = 20                 # 429 without a Retry-After header: wait this long, once
MAX_RATE_LIMIT_WAIT = 60
NETWORK_ERRORS = (openai.APITimeoutError, openai.APIConnectionError)


class LLMError(Exception):
    """Any LLM problem. The message is safe to show in the UI (no keys)."""


class LLMConfigError(LLMError):
    """GROQ_API_KEY or a model name is missing in .env."""


class LLMFormatError(LLMError):
    """The model did not return usable JSON."""


class LLMRateLimitError(LLMError):
    """Groq said 429 twice in a row. The job is left for the next run."""


_client: openai.OpenAI | None = None

# WRITER_MODEL was found to be gone (not found / decommissioned): {model id: reason}.
# While the backend runs, the writer then goes straight to WRITER_FALLBACK_MODEL.
_gone_models: dict[str, str] = {}
WRITER_FALLBACK_STATE = "writer_fallback"   # AppState key, read by the Dashboard warning
GONE_RE = re.compile(r"decommissioned|model_not_found|does not exist|not found|no longer supported",
                     re.IGNORECASE)


def model_name(role: str) -> str:
    """The model actually used for a role (the backup writer if WRITER_MODEL is gone)."""
    model = getattr(settings, ROLES[role])
    if role == "writer" and model in _gone_models and settings.WRITER_FALLBACK_MODEL:
        return settings.WRITER_FALLBACK_MODEL
    return model


def is_model_gone(exc: Exception) -> bool:
    """Groq answers 404 "model_not_found" for an unknown model and 400
    "model_decommissioned" for a retired one."""
    if not isinstance(exc, (openai.NotFoundError, openai.BadRequestError)):
        return False
    code = str((getattr(exc, "body", None) or {}).get("code", "")) if isinstance(
        getattr(exc, "body", None), dict) else ""
    return isinstance(exc, openai.NotFoundError) or bool(GONE_RE.search(f"{code} {exc}"))


def switch_writer_to_fallback(model: str, exc: Exception) -> str:
    """Remember that WRITER_MODEL is gone, warn loudly, return the backup model."""
    fallback = settings.WRITER_FALLBACK_MODEL
    reason = _short(exc)
    _gone_models[model] = reason
    log.warning("!!! WRITER_MODEL %s is unavailable (%s). Using WRITER_FALLBACK_MODEL %s instead. "
                "Update WRITER_MODEL in backend/.env.", model, reason, fallback)
    try:  # saved so the Dashboard can show a warning (also after a CLI run)
        from app import db
        from app.models import AppState
        with db.new_session() as session:
            row = session.get(AppState, WRITER_FALLBACK_STATE) or AppState(key=WRITER_FALLBACK_STATE)
            row.value = json.dumps({"model": model, "fallback": fallback, "reason": reason,
                                    "at": datetime.now(timezone.utc).isoformat()})
            session.add(row)
            session.commit()
    except Exception as exc2:  # the warning must never stop the draft
        log.warning("Could not save the writer fallback warning: %s", type(exc2).__name__)
    return fallback


def writer_fallback_warning(session: Session) -> dict | None:
    """The Dashboard warning, only while WRITER_MODEL is still the model that failed."""
    from app.models import AppState
    row = session.get(AppState, WRITER_FALLBACK_STATE)
    data = json.loads(row.value) if row and row.value else None
    return data if data and data.get("model") == settings.WRITER_MODEL else None


def get_client(role: str) -> openai.OpenAI:
    """One client for both roles (same key, same URL), created the first time it's needed.
    The app starts fine without a key; this is where a missing key is reported."""
    global _client
    if not settings.GROQ_API_KEY:
        raise LLMConfigError("GROQ_API_KEY is empty. Add it to backend/.env (free at console.groq.com).")
    if not model_name(role):
        raise LLMConfigError(f"{ROLES[role]} is empty. Add a model id to backend/.env.")
    if _client is None:
        # max_retries=0: we do our own retries below so we can log and control them.
        _client = openai.OpenAI(base_url=GROQ_BASE_URL, api_key=settings.GROQ_API_KEY,
                                timeout=60, max_retries=0)
    return _client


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
            raise LLMFormatError(f"No JSON object in model output: {text[:120]!r}")
        try:
            data = json.loads(text[start:end + 1])
        except json.JSONDecodeError as exc:
            raise LLMFormatError(f"Invalid JSON from model: {exc}") from exc
    if not isinstance(data, dict):
        raise LLMFormatError("Model returned JSON, but not an object")
    return data


# ---------- calling the model ----------

def chat(role: str, system: str, user: str, json_mode: bool = True,
         temperature: float = 0.3, sleep=time.sleep) -> str:
    """Send one chat request.
    429 (rate limit): wait (Retry-After, max 60 s) and retry ONCE; a second 429 raises
    LLMRateLimitError so the caller leaves the job for the next run.
    Timeouts / connection errors: retried with 2, 4, 8 s backoff."""
    client = get_client(role)
    model = model_name(role)
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    rate_limited = False
    network_tries = 0
    while True:
        started = time.monotonic()
        try:
            text, usage = _create(client, model, messages, json_mode, temperature)
        except openai.RateLimitError as exc:
            if rate_limited:
                log.warning("LLM rate limited twice role=%s model=%s: leaving it for the next run",
                            role, model)
                raise LLMRateLimitError(f"Groq rate limit (429) for {model}. "
                                        f"It will be tried again in the next run.") from exc
            rate_limited = True
            wait = retry_after(exc)
            log.warning("LLM rate limited role=%s model=%s: waiting %ss, then one retry", role, model, wait)
            sleep(wait)
        except NETWORK_ERRORS as exc:
            if network_tries == len(BACKOFF_SECONDS):
                raise LLMError(f"{role} failed after {network_tries + 1} tries: {type(exc).__name__}") from exc
            log.warning("LLM network error role=%s model=%s attempt=%d: %s",
                        role, model, network_tries + 1, type(exc).__name__)
            sleep(BACKOFF_SECONDS[network_tries])
            network_tries += 1
        except openai.OpenAIError as exc:
            fallback = settings.WRITER_FALLBACK_MODEL
            if role == "writer" and is_model_gone(exc) and fallback and model != fallback:
                model = switch_writer_to_fallback(model, exc)
                continue  # same request, backup model
            log.warning("LLM failed role=%s model=%s: %s", role, model, type(exc).__name__)
            if is_model_gone(exc):
                raise LLMConfigError(f"Model {model} is not available on Groq ({_short(exc)}). "
                                     f"Set {ROLES[role]} in backend/.env.") from exc
            raise LLMError(f"{role} error: {_short(exc)}") from exc
        else:
            tokens = record_usage(model, usage)
            log.info("LLM ok role=%s model=%s seconds=%.1f tokens=%s", role, model,
                     time.monotonic() - started, tokens)
            return strip_think(text)


def retry_after(exc: openai.RateLimitError) -> float:
    """Seconds to wait: Groq's Retry-After header if it sent one (capped), else the default."""
    response = getattr(exc, "response", None)
    value = response.headers.get("retry-after") if response is not None else None
    try:
        return max(1.0, min(float(value), MAX_RATE_LIMIT_WAIT))
    except (TypeError, ValueError):
        return RATE_LIMIT_WAIT


def _create(client, model, messages, json_mode, temperature):
    """Returns (text, usage). usage has prompt_tokens / completion_tokens / total_tokens."""
    kwargs = {"model": model, "messages": messages, "temperature": temperature}
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    try:
        response = client.chat.completions.create(**kwargs)
    except openai.BadRequestError as exc:
        if not json_mode or is_model_gone(exc):
            raise
        # Some models don't support JSON mode: ask again without it.
        kwargs.pop("response_format")
        response = client.chat.completions.create(**kwargs)
    return response.choices[0].message.content or "", getattr(response, "usage", None)


KEY_RE = re.compile(r"\b(?:sk|gsk|xai)[-_][A-Za-z0-9_\-*]{6,}")


def _short(exc: Exception) -> str:
    """A short, safe error text for logs and the UI. Some providers echo part of
    the API key in 401 messages, so anything that looks like a key is hidden."""
    status = getattr(exc, "status_code", None)
    message = KEY_RE.sub("[hidden key]", getattr(exc, "message", None) or str(exc))
    return f"HTTP {status}: {message[:200]}" if status else message[:200]


def chat_json(role: str, system: str, user: str, **kwargs) -> dict:
    return parse_json(chat(role, system, user, json_mode=True, **kwargs))


# ---------- token usage per day (shown on the Dashboard) ----------

def today() -> str:
    return datetime.now().astimezone().date().isoformat()  # your local calendar day


def record_usage(model: str, usage) -> int | None:
    """Add this call's tokens to today's row for the model. Never breaks the AI call."""
    if usage is None:
        return None
    prompt = int(getattr(usage, "prompt_tokens", 0) or 0)
    completion = int(getattr(usage, "completion_tokens", 0) or 0)
    total = int(getattr(usage, "total_tokens", 0) or (prompt + completion))
    try:
        from app import db
        from app.models import TokenUsage
        # One atomic "insert, or add to the existing row" (safe with parallel threads).
        stmt = sqlite_insert(TokenUsage).values(day=today(), model=model, requests=1,
                                                prompt_tokens=prompt, completion_tokens=completion,
                                                total_tokens=total)
        stmt = stmt.on_conflict_do_update(index_elements=["day", "model"], set_={
            "requests": TokenUsage.requests + 1,
            "prompt_tokens": TokenUsage.prompt_tokens + prompt,
            "completion_tokens": TokenUsage.completion_tokens + completion,
            "total_tokens": TokenUsage.total_tokens + total,
        })
        with db.new_session() as session:
            session.exec(stmt)
            session.commit()
    except Exception as exc:  # logging tokens must never stop a draft
        log.warning("Could not record token usage: %s", type(exc).__name__)
    return total


def usage_summary(session: Session, days: int = 7) -> dict:
    """Today's tokens per model, plus a total for each of the last `days` days."""
    from app.models import TokenUsage
    rows = session.exec(select(TokenUsage).where(TokenUsage.day == today())
                        .order_by(TokenUsage.model)).all()
    per_day = session.exec(select(TokenUsage.day, func.sum(TokenUsage.total_tokens),
                                  func.sum(TokenUsage.requests))
                           .group_by(TokenUsage.day).order_by(TokenUsage.day.desc()).limit(days)).all()
    return {
        "today": [{"model": r.model, "requests": r.requests, "prompt_tokens": r.prompt_tokens,
                   "completion_tokens": r.completion_tokens, "total_tokens": r.total_tokens}
                  for r in rows],
        "today_total": sum(r.total_tokens for r in rows),
        "days": [{"day": d, "total_tokens": t or 0, "requests": n or 0} for d, t, n in per_day],
        "writer_model": model_name("writer"),
        "reviewer_model": settings.REVIEWER_MODEL,
        "writer_fallback": writer_fallback_warning(session),
    }
