"""Talks to the two LLMs. Both speak the OpenAI API format, so one package does both:
  - "qwen" = Qwen via Groq  (classifies posts, writes drafts)
  - "grok" = Grok via xAI   (reviews drafts)
"""
import json
import logging
import re
import time

import openai

from app.config import settings

log = logging.getLogger(__name__)

PROVIDERS = {
    # name: (base_url, api-key setting, model setting)
    "qwen": ("https://api.groq.com/openai/v1", "GROQ_API_KEY", "QWEN_MODEL"),
    "grok": ("https://api.x.ai/v1", "XAI_API_KEY", "GROK_MODEL"),
}
BACKOFF_SECONDS = (2, 4, 8)  # waits before retry 1, 2 and 3
RETRYABLE = (openai.RateLimitError, openai.APITimeoutError, openai.APIConnectionError)


class LLMError(Exception):
    """Any LLM problem. The message is safe to show in the UI (no keys)."""


class LLMConfigError(LLMError):
    """An API key or model name is missing in .env."""


class LLMFormatError(LLMError):
    """The model did not return usable JSON."""


_clients: dict[str, openai.OpenAI] = {}


def model_name(provider: str) -> str:
    return getattr(settings, PROVIDERS[provider][2])


def get_client(provider: str) -> openai.OpenAI:
    """One client per provider, created the first time it is needed.
    The app starts fine without keys; this is where a missing key is reported."""
    base_url, key_name, model_setting = PROVIDERS[provider]
    api_key = getattr(settings, key_name)
    if not api_key:
        raise LLMConfigError(f"{key_name} is empty. Add it to backend/.env to use {provider}.")
    if not getattr(settings, model_setting):
        raise LLMConfigError(f"{model_setting} is empty. Add a model id to backend/.env.")
    if provider not in _clients:
        # max_retries=0: we do our own retries below so we can log and control them.
        _clients[provider] = openai.OpenAI(base_url=base_url, api_key=api_key,
                                           timeout=60, max_retries=0)
    return _clients[provider]


# ---------- cleaning the answer ----------

THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


def strip_think(text: str) -> str:
    """Qwen may 'think out loud' in <think>...</think> before answering. Drop that."""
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

def chat(provider: str, system: str, user: str, json_mode: bool = True,
         temperature: float = 0.3, sleep=time.sleep) -> str:
    """Send one chat request. Retries rate limits / timeouts with 2, 4, 8 s backoff."""
    client = get_client(provider)
    model = model_name(provider)
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    for attempt in range(len(BACKOFF_SECONDS) + 1):
        started = time.monotonic()
        try:
            text = _create(client, model, messages, json_mode, temperature)
            log.info("LLM ok provider=%s model=%s seconds=%.1f", provider, model,
                     time.monotonic() - started)
            return strip_think(text)
        except RETRYABLE as exc:
            log.warning("LLM retryable error provider=%s model=%s attempt=%d: %s",
                        provider, model, attempt + 1, type(exc).__name__)
            if attempt == len(BACKOFF_SECONDS):
                raise LLMError(f"{provider} failed after {attempt + 1} tries: {type(exc).__name__}") from exc
            sleep(BACKOFF_SECONDS[attempt])
        except openai.OpenAIError as exc:
            log.warning("LLM failed provider=%s model=%s: %s", provider, model, type(exc).__name__)
            raise LLMError(f"{provider} error: {_short(exc)}") from exc
    raise LLMError("unreachable")  # pragma: no cover


def _create(client, model, messages, json_mode, temperature) -> str:
    kwargs = {"model": model, "messages": messages, "temperature": temperature}
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    try:
        response = client.chat.completions.create(**kwargs)
    except openai.BadRequestError:
        if not json_mode:
            raise
        # Some models don't support JSON mode: ask again without it.
        kwargs.pop("response_format")
        response = client.chat.completions.create(**kwargs)
    return response.choices[0].message.content or ""


KEY_RE = re.compile(r"\b(?:sk|gsk|xai)[-_][A-Za-z0-9_\-*]{6,}")


def _short(exc: Exception) -> str:
    """A short, safe error text for logs and the UI. Some providers echo part of
    the API key in 401 messages, so anything that looks like a key is hidden."""
    status = getattr(exc, "status_code", None)
    message = KEY_RE.sub("[hidden key]", getattr(exc, "message", None) or str(exc))
    return f"HTTP {status}: {message[:200]}" if status else message[:200]


def chat_json(provider: str, system: str, user: str, **kwargs) -> dict:
    return parse_json(chat(provider, system, user, json_mode=True, **kwargs))
