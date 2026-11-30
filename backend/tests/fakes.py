"""Shared fakes for tests: a fake OpenAI client and a small profile."""
import json
from types import SimpleNamespace

import httpx2
import openai

PROFILE = {
    "name": "Test Person", "phone": "+91 1234567890", "linkedin": "linkedin.com/in/test",
    "github": "github.com/test", "years_experience": "2+",
    "projects": [{"name": "BlogCraft", "facts": ["8 CRUD endpoints", "~75% route coverage"]}],
}


def completion(text: str):
    """Looks like openai's ChatCompletion response."""
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text))])


def rate_limit_error():
    request = httpx2.Request("POST", "https://api.test/v1/chat/completions")
    return openai.RateLimitError("slow down", response=httpx2.Response(429, request=request), body=None)


def timeout_error():
    return openai.APITimeoutError(request=httpx2.Request("POST", "https://api.test"))


def auth_error():
    request = httpx2.Request("POST", "https://api.test")
    return openai.AuthenticationError("bad key", response=httpx2.Response(401, request=request), body=None)


class FakeClient:
    """Each create() call returns (or raises) the next item in `replies`."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, dict):
            reply = json.dumps(reply)
        return completion(reply)


# ---------- canned model answers ----------

CLASSIFY_OK = {"is_real_job_post": True, "is_recruiter_or_company": True, "role": "React Developer",
               "company": "Acme", "min_years": 1, "location": "Remote",
               "technologies": ["React", "Node.js"], "short_reason": "Company hiring"}

GOOD_BODY = ("Hi Asha,\nI saw your LinkedIn post about the React Developer role at Acme.\n"
             "- Built BlogCraft with 8 CRUD endpoints\n- ~75% route coverage with Jest\n"
             "- Django REST APIs at work\nGitHub: github.com/test\nResume attached.\n"
             "Test Person\n+91 1234567890\nlinkedin.com/in/test")

WRITE_OK = {"subject": "React Developer application", "body": GOOD_BODY.replace("~75% route", "route")}

REVIEW_OK = {"score": 8, "issues": ["could be shorter"], "made_up_claims": [],
             "improved_subject": "Application: React Developer (your post)", "improved_body": GOOD_BODY}

REVIEW_BAD = dict(REVIEW_OK, improved_body=GOOD_BODY.replace("8 CRUD", "90% faster, 8 CRUD"))
