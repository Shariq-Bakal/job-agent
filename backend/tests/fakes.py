"""Shared fakes for tests: a fake OpenAI client and a small profile."""

import json
from types import SimpleNamespace

import httpx2
import openai

PROFILE = {
    "name": "Test Person",
    "phone": "+91 1234567890",
    "linkedin": "linkedin.com/in/test",
    "github": "github.com/test",
    "years_experience": "2+",
    "projects": [
        {
            "name": "BlogCraft",
            "stack": "MERN Stack",
            "facts": ["8 CRUD endpoints", "~75% route coverage with Jest"],
        }
    ],
}


def completion(text: str, usage=None):
    """Looks like openai's ChatCompletion response (usage = token counts, optional)."""
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text))], usage=usage)


def usage(prompt: int, completion_tokens: int):
    return SimpleNamespace(
        prompt_tokens=prompt, completion_tokens=completion_tokens, total_tokens=prompt + completion_tokens
    )


def rate_limit_error(retry_after: str | None = None, message: str = "slow down", body=None):
    request = httpx2.Request("POST", "https://api.test/v1/chat/completions")
    headers = {"retry-after": retry_after} if retry_after else {}
    return openai.RateLimitError(
        message, body=body, response=httpx2.Response(429, request=request, headers=headers)
    )


def install_llm(monkeypatch, fake):
    """Replace llm.chat_json AND llm.chat_json_model with one fake(role, system, user, **kw).
    The answering model is "groq:<role>-model"; if that one is excluded (the reviewer
    may not be the writer) it's "groq:<role>-model-2"."""
    from app import llm

    def with_model(role, system, user, **kwargs):
        data = fake(role, system, user, **kwargs)
        spec = f"groq:{role}-model"
        if spec in kwargs.get("exclude", ()):
            spec += "-2"
        return data, spec

    monkeypatch.setattr(llm, "chat_json", fake)
    monkeypatch.setattr(llm, "chat_json_model", with_model)


def model_not_found_error(model="qwen/old"):
    request = httpx2.Request("POST", "https://api.test/v1/chat/completions")
    message = f"The model `{model}` does not exist or you do not have access to it."
    return openai.NotFoundError(
        message,
        response=httpx2.Response(404, request=request),
        body={"code": "model_not_found", "message": message},
    )


def model_decommissioned_error(model="qwen/old"):
    request = httpx2.Request("POST", "https://api.test/v1/chat/completions")
    message = f"The model `{model}` has been decommissioned and is no longer supported."
    return openai.BadRequestError(
        message,
        response=httpx2.Response(400, request=request),
        body={"code": "model_decommissioned", "message": message},
    )


def timeout_error():
    return openai.APITimeoutError(request=httpx2.Request("POST", "https://api.test"))


def auth_error():
    request = httpx2.Request("POST", "https://api.test")
    return openai.AuthenticationError("bad key", response=httpx2.Response(401, request=request), body=None)


class FakeClient:
    """Each create() call returns (or raises) the next item in `replies`."""

    def __init__(self, replies, usage=None):
        self.replies = list(replies)
        self.usage = usage
        self.calls = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, dict):
            reply = json.dumps(reply)
        return completion(reply, self.usage)


# ---------- canned model answers ----------

CLASSIFY_OK = {
    "is_real_job_post": True,
    "is_recruiter_or_company": True,
    "role": "React Developer",
    "company": "Acme",
    "min_years": 1,
    "location": "Remote",
    "technologies": ["React", "Node.js"],
    "short_reason": "Company hiring",
    "is_software_dev_role": True,
    "matches_my_stack": True,
    "location_ok": True,
    "reason": "Remote React developer role",
}

# What the AI writes: greeting, opening, 3 bullets. Code adds FOOTER (agent.email_footer(PROFILE)).
AI_PART = (
    "Hi Asha,\nI saw your LinkedIn post about the React Developer role at Acme.\n"
    "I have 2+ years of experience.\n"
    "- Built BlogCraft with 8 CRUD endpoints\n- ~75% route coverage with Jest on BlogCraft\n"
    "- Deployed BlogCraft with a React front end"
)
FOOTER = (
    "github.com/test\nAvailable to join immediately.\nResume attached.\n\n"
    "Test Person\n+91 1234567890\nlinkedin.com/in/test"
)
GOOD_BODY = AI_PART + "\n\n" + FOOTER  # a finished email
# An AI that still writes its own sign-off anyway: polish() drops it and adds FOOTER.
AI_WITH_OWN_SIGNOFF = (
    AI_PART + "\nGitHub: github.com/test\nAvailable to join immediately.\nResume attached.\n"
    "Best regards,\nTest Person\n+91 1234567890\nlinkedin.com/in/test"
)

WRITE_OK = {"subject": "React Developer application", "body": AI_PART.replace("~75% route", "route")}

REVIEW_OK = {
    "score": 8,
    "job_fits_candidate": True,
    "issues": ["could be shorter"],
    "made_up_claims": [],
    "improved_subject": "Application: React Developer (your post)",
    "improved_body": AI_WITH_OWN_SIGNOFF,
}

REVIEW_BAD = dict(REVIEW_OK, improved_body=AI_PART.replace("8 CRUD", "90% faster, 8 CRUD"))
