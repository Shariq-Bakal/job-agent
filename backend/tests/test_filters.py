"""Tests for app/filters.py, built from real bugs in the old project."""
from types import SimpleNamespace

import pytest

from app import filters as f

SETTINGS = SimpleNamespace(MAX_YEARS_EXPERIENCE=3, allowed_locations=[])


def evaluate(text, **kw):
    settings = SimpleNamespace(**{**vars(SETTINGS), **kw})
    return f.evaluate_post(text, settings)


# ---------- the cases from the old project ----------

def test_job_seeker_post_is_rejected():
    r = evaluate("I'm looking for new opportunities as a MERN Stack Developer, reach me at x@gmail.com")
    assert not r.passed and r.reason == "job seeker post"


def test_real_hiring_post_passes_with_lowercase_email():
    r = evaluate("We are hiring a React developer (1-3 years). Send your CV to HR@Company.com")
    assert r.passed, r.reason
    assert r.email == "hr@company.com"
    assert r.min_years == 1
    assert "React" in r.technologies


def test_senior_role_is_rejected():
    r = evaluate("Hiring Senior Front End Developer 3+ years, mail jobs@abc.com")
    assert not r.passed and r.reason == "reject word: senior"


def test_too_many_years_is_rejected():
    r = evaluate("We are hiring Applied AI Engineer 6-9 years jobs@x.io")
    assert not r.passed and r.reason.startswith("needs 6+ years")


def test_ten_openings_is_not_a_ten_post():
    r = evaluate("We have ten openings for React developers, apply at a@b.com")
    assert r.passed, r.reason


def test_reaction_is_not_react():
    r = evaluate("Great reaction from the team! hiring at a@b.com")
    assert not r.passed and r.reason == "no matching technology"


def test_placeholder_email_is_not_valid():
    assert f.extract_emails("contact your.email@example.com") == []
    assert evaluate("We are hiring React devs, contact your.email@example.com").reason == "no valid email"


def test_same_email_different_case_normalizes_the_same():
    assert f.normalize_email("HR@X.com") == f.normalize_email("hr@x.com") == "hr@x.com"


# ---------- normalize / extract emails ----------

@pytest.mark.parametrize("raw, expected", [
    ("  HR@Acme.COM ", "hr@acme.com"),
    ("hr@acme.com.", "hr@acme.com"),
    ("mailto:Jobs@Acme.io", "jobs@acme.io"),
])
def test_normalize_email(raw, expected):
    assert f.normalize_email(raw) == expected


@pytest.mark.parametrize("bad", [
    "logo@2x.PNG", "icon@3x.webp", "noreply@company.com", "no-reply@x.com", "test@company.com",
    "abc@sentry.io", "user@domain.com", "yourname@gmail.com", "me@email.com", "x@wixpress.com",
])
def test_blocked_emails(bad):
    assert f.extract_emails(f"write to {bad} now") == []


def test_extract_emails_dedupes_and_keeps_order():
    text = "Mail HR@Acme.com or hr@acme.com, cc: talent@acme.com."
    assert f.extract_emails(text) == ["hr@acme.com", "talent@acme.com"]


# ---------- seeker / hiring ----------

@pytest.mark.parametrize("text", [
    "#OpenToWork React developer", "I am looking for a frontend role", "Hire me! I know Node",
    "Please find my resume attached", "I’m looking for a job (curly apostrophe)",
])
def test_seeker_phrases(text):
    assert f.is_job_seeker_post(text)


def test_recruiter_saying_we_are_looking_is_not_a_seeker():
    assert not f.is_job_seeker_post("We are looking for a React developer")


@pytest.mark.parametrize("text, expected", [
    ("We are hiring!", True), ("We're looking for a dev", True), ("2 openings", True),
    ("Send your CV to x", True), ("Apply now", True),
    ("looking for an opportunity", False), ("Great opportunity to learn", False),
    ("jobless and applying", False),
])
def test_hiring_signal(text, expected):
    assert f.has_hiring_signal(text) is expected


# ---------- reject words ----------

@pytest.mark.parametrize("text, word", [
    ("Sr. React Developer", "sr."), ("Tech Lead - Node", "lead"), ("Angular developer", "angular"),
    ("ASP.NET developer", ".net"), ("C# .NET Core", ".net"), ("Unpaid internship", "unpaid"),
    ("W2 only, no C2C", "c2c"), ("Sales executive", "sales"), ("USC/GC only", "usc/gc"),
])
def test_reject_words(text, word):
    assert f.find_reject_word(text) == word


@pytest.mark.parametrize("text", [
    "Send CV to jobs@company.net", "Leading startup", "Seniority not required",
    "Email the hiring manager", "Visit https://lead.example.org",
])
def test_reject_words_need_whole_words(text):
    assert f.find_reject_word(text) is None


# ---------- years ----------

@pytest.mark.parametrize("text, years", [
    ("3-5 years", 3), ("5+ yrs", 5), ("2 to 4 years", 2), ("1 – 3 Years", 1),
    ("Experience: 2 years", 2), ("Freshers welcome", 0), ("no numbers", None),
    ("Founded 10 years ago, we need 1-2 years exp", 1),
    ("Junior 0-2 years, mid 4+ years", 0),
])
def test_min_years(text, years):
    assert f.min_years_required(text) == years


# ---------- technologies ----------

def test_technologies_whole_words():
    text = "MERN role: React.js, Node, MongoDB, full-stack, Next.js"
    assert f.detect_technologies(text) == ["React", "Next.js", "Node.js", "MongoDB", "MERN", "Full Stack"]


@pytest.mark.parametrize("text", [
    "Great reaction!", "Nodes in a graph", "Express your interest", "Read the revue at the venue",
    "email react@company.dev",
])
def test_no_false_technology_matches(text):
    techs = f.detect_technologies(text)
    assert "React" not in techs and "Node.js" not in techs and "Express" not in techs
    assert "Vue.js" not in techs


# ---------- TEN ----------

@pytest.mark.parametrize("text, blocked", [
    ("Join TEN today", True), ("T.E.N community hiring", True),
    ("The Entrepreneurship Network is hiring", True), ("the entrepreneurship network", True),
    ("We have ten openings", False), ("Ten developers needed", False), ("attention", False),
])
def test_ten(text, blocked):
    assert f.is_ten_post(text) is blocked


def test_ten_in_author_headline_is_blocked():
    settings = SimpleNamespace(MAX_YEARS_EXPERIENCE=3, allowed_locations=[])
    r = f.evaluate_post("We are hiring React devs, mail hr@acme.com", settings, extra_text="Founder at TEN")
    assert r.reason == "TEN post"


# ---------- location ----------

def test_location():
    assert f.matches_location("anything", [])
    assert f.matches_location("Remote role", ["remote", "pune"])
    assert not f.matches_location("Based in Mumbai", ["remote", "pune"])
    assert not f.matches_location("Punearia", ["pune"])  # whole word


def test_location_rejection_in_evaluate():
    r = evaluate("We are hiring React devs in Mumbai, hr@acme.com", allowed_locations=["remote"])
    assert r.reason == "location not allowed"


# ---------- hash and check order ----------

def test_text_hash_ignores_case_and_spacing():
    assert f.text_hash("Hello   World\n") == f.text_hash("hello world")
    assert f.text_hash("a") != f.text_hash("b")


def test_text_hash_uses_first_300_chars():
    base = "x" * 300
    assert f.text_hash(base + "tail one") == f.text_hash(base + "tail two")


def test_check_order_seeker_before_reject_word():
    # Both a seeker and "senior": the seeker check runs first.
    r = evaluate("I am looking for a Senior React role, me@gmail.com")
    assert r.reason == "job seeker post"


def test_no_email_is_checked_first():
    assert evaluate("#OpenToWork senior react").reason == "no valid email"
