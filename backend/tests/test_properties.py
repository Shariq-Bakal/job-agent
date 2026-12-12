"""Property-based tests (Hypothesis): instead of a few hand-picked examples, Hypothesis
generates hundreds of inputs and checks that a rule holds for every one of them.
When a rule breaks, it shrinks the input to the smallest example that still breaks it."""

import string
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest
from hypothesis import HealthCheck, assume, given, settings
from hypothesis import strategies as st
from sqlmodel import Session, SQLModel, create_engine, func, select
from sqlmodel.pool import StaticPool

from app import agent, db, filters, mailer
from app.config import Settings
from app.dedupe import company_key, similar_titles, title_words
from app.models import Application, ApplicationStatus, EmailDraft, Job, JobStatus
from app.sources.common import NOT_RECRUITER_LOCAL_RE, Listing, ingest, recruiter_email
from tests.fakes import PROFILE

FAST = settings(max_examples=150, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
SLOW = settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])

LETTERS = st.text(alphabet=string.ascii_lowercase, min_size=1, max_size=12)
WORDS = st.lists(
    st.sampled_from(["we", "are", "hiring", "team", "build", "apps", "remote", "join"]), max_size=8
)
FILTER_SETTINGS = Settings(MAX_YEARS_EXPERIENCE=4, ALLOWED_LOCATIONS="remote,bangalore")


# ---------- filters ----------


@FAST
@given(st.text(max_size=2000))
def test_the_post_filter_never_crashes(text):
    result = filters.evaluate_post(text, FILTER_SETTINGS)
    assert isinstance(result.passed, bool)
    assert result.passed or result.reason


@FAST
@given(LETTERS, LETTERS)
def test_reject_words_match_whole_words_only(before, after):
    # "seniority" or "xsenior" is one word that only CONTAINS "senior": never a reject word
    assert filters.find_reject_word(f"{before}senior{after}") is None


@FAST
@given(WORDS, WORDS)
def test_a_whole_reject_word_is_always_found(before, after):
    text = " ".join([*before, "Senior", "Developer", *after])
    assert filters.find_reject_word(text) == "senior"


@FAST
@given(st.integers(0, 30), st.integers(0, 10), st.sampled_from(["years", "yrs", "Years", "year"]), WORDS)
def test_a_years_range_counts_as_its_lower_end(low, extra, unit, words):
    text = " ".join([*words, f"{low}-{low + extra} {unit} of experience"])
    assert filters.min_years_required(text) == low


@FAST
@given(st.integers(1, 30), WORDS)
def test_n_plus_years(n, words):
    assert filters.min_years_required(" ".join([*words, f"{n}+ years experience"])) == n


@FAST
@given(st.text(max_size=300))
def test_extracted_emails_are_valid_lowercase_and_unique(text):
    emails = filters.extract_emails(text)
    assert len(emails) == len(set(emails))
    for email in emails:
        assert email == email.lower() and filters.is_valid_email(email)


# ---------- recruiter email: only real CV / application addresses ----------

ADDRESS = st.builds(
    lambda local, domain, tld: f"{local}@{domain}.{tld}",
    st.from_regex(r"[a-z]{2,10}", fullmatch=True),
    st.from_regex(r"[a-z]{3,10}", fullmatch=True),
    st.sampled_from(["com", "in", "io", "co"]),
).filter(lambda e: filters.is_valid_email(e) and not NOT_RECRUITER_LOCAL_RE.match(e.split("@")[0]))

ASKS_FOR_CV = [
    "Send your CV to {}",
    "Interested candidates can email their resume to {}.",
    "Please share your profile with {}",
    "Apply via email: {}",
]
BOILERPLATE = [
    "If you require a reasonable accommodation, please contact {}",
    "If you need an accommodation due to a disability, write to {}.",
    "To report a fraudulent job posting, contact {}",
    "For general inquiries, please contact us at {}.",
    "If you have any questions please contact {}.",
    "Questions about privacy? Email {}",
    "Beware of scams: we only write from {}",
]


@FAST
@given(ADDRESS, st.sampled_from(ASKS_FOR_CV), WORDS)
def test_an_address_the_post_asks_for_is_used(address, sentence, words):
    assume(not address.split("@")[1].startswith(("remote", "himalayas", "jobicy")))
    text = " ".join(words) + ". " + sentence.format(address)
    assert recruiter_email(text) == address


@FAST
@given(ADDRESS, st.sampled_from(BOILERPLATE), WORDS)
def test_boilerplate_addresses_are_never_used(address, sentence, words):
    assert recruiter_email(" ".join(words) + ". " + sentence.format(address)) is None


# ---------- duplicates ----------

COMPANY = st.from_regex(r"[A-Z][a-z]{3,9}", fullmatch=True)
LEGAL = st.sampled_from(["", " Pvt Ltd", " Technologies", " Inc.", " Labs", " Private Limited"])
ROLE = st.sampled_from(["React Developer", "Full Stack Engineer", "Node.js Developer", "Frontend Engineer"])
NOISE = st.sampled_from(["", " (Remote)", " - India", " - Bangalore", " II", " (Hybrid)"])


@FAST
@given(COMPANY, LEGAL, LEGAL)
def test_company_key_ignores_legal_words_and_case(name, legal_a, legal_b):
    assert company_key(name + legal_a) == company_key(name.upper() + legal_b) == name.lower()


@FAST
@given(st.text(alphabet=string.ascii_letters + " -.()", max_size=60))
def test_similar_titles_is_symmetric_and_reflexive(title):
    assert similar_titles(title, title)
    assert similar_titles(title, "React Developer") == similar_titles("React Developer", title)


@FAST
@given(ROLE, NOISE)
def test_place_and_level_words_do_not_change_the_title(role, noise):
    assert title_words(role + noise) == title_words(role)


@contextmanager
def fresh_db():
    """A new empty database for one Hypothesis example (fixtures run once per TEST)."""
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(db, "engine", engine)
        with Session(engine) as session:
            yield session, mp
    engine.dispose()


@SLOW
@given(
    COMPANY, LEGAL, LEGAL, ROLE, NOISE, st.sampled_from(["greenhouse", "lever", "himalayas", "alert:naukri"])
)
def test_the_same_job_from_two_sources_is_saved_once(name, legal_a, legal_b, role, noise, second_source):
    desc = "React, Node.js and TypeScript. 1-3 years."
    first = Listing("ashby", "1", role, name + legal_a, "https://a", "Bengaluru, India", desc)
    again = Listing(second_source, "2", role + noise, name + legal_b, "https://b", "Remote - India", desc)
    with fresh_db() as (session, _):
        assert ingest(session, [first]).apply_manually == 1
        counts = ingest(session, [again])
        assert counts.duplicates == 1 and counts.apply_manually == 0
        assert session.exec(select(func.count()).select_from(Job)).one() == 1


# ---------- text cleaning ----------

MATH_BOLD = {c: chr(0x1D400 + i) for i, c in enumerate(string.ascii_uppercase)} | {
    c: chr(0x1D41A + i) for i, c in enumerate(string.ascii_lowercase)
}


@FAST
@given(st.text(alphabet=string.ascii_letters + " ", max_size=60))
def test_linkedin_bold_letters_become_plain(text):
    bold = "".join(MATH_BOLD.get(c, c) for c in text)
    assert filters.normalize_text(bold) == text


@FAST
@given(st.text(max_size=200))
def test_normalizing_twice_changes_nothing(text):
    once = filters.normalize_text(text)
    assert filters.normalize_text(once) == once


@FAST
@given(st.lists(st.from_regex(r"[A-Z][a-z]{1,8}", fullmatch=True), min_size=1, max_size=4))
def test_hashtags_split_into_words(words):
    assert filters.split_hashtags("#" + "".join(words)) == " ".join(words)


# ---------- word count and the fixed footer ----------

FOOTER = agent.email_footer(PROFILE)


@FAST
@given(st.integers(1, 140))
def test_too_long_exactly_when_over_the_word_limit(n):
    body = "Hi Hiring Team,\n\n" + " ".join(["word"] * (n - 3)) + "\n\n" + FOOTER
    problems = agent.code_checks("Subject line", body, PROFILE, footer=FOOTER)
    too_long = any("words before the footer" in p for p in problems)
    assert too_long == (len(body.split(FOOTER)[0].split()) > agent.MAX_WORDS)


@FAST
@given(st.text(max_size=600), st.text(max_size=80), st.one_of(st.none(), COMPANY))
def test_polish_always_ends_with_exactly_the_footer(body, subject, company):
    _, polished = agent.polish(subject, body, company, FOOTER, name=PROFILE["name"])
    assert polished.endswith("\n\n" + FOOTER)
    assert agent.split_footer(polished, FOOTER)[1]
    problems = agent.code_checks("Subject", polished, PROFILE, footer=FOOTER)
    assert not any("footer" in p.lower() for p in problems)


# ---------- sending limits, in any order of events ----------

DOMAINS = ["acme.com", "beta.io", "gamma.in", "gmail.com"]
EVENT = st.tuples(st.sampled_from(["approve", "sent_earlier", "send"]), st.sampled_from(DOMAINS))


@SLOW
@given(st.lists(EVENT, min_size=1, max_size=25), st.integers(1, 8), st.integers(1, 3))
def test_never_above_the_daily_or_per_company_limit(tmp_path_factory, events, daily, per_domain):
    pdf = tmp_path_factory.mktemp("cv") / "resume.pdf"
    pdf.write_bytes(b"%PDF-1.4 fake")
    from tests.test_mailer import factory

    with fresh_db() as (session, mp):
        for key, value in dict(DRY_RUN=False, GMAIL_ADDRESS="me@gmail.com", GMAIL_APP_PASSWORD="x",
                               RESUME_PATH=str(pdf), DAILY_LIMIT=daily, PER_DOMAIN_LIMIT=per_domain,
                               MIN_DELAY_SECONDS=0, MAX_DELAY_SECONDS=0).items():  # fmt: skip
            mp.setattr(mailer.settings, key, value)
        for i, (event, domain) in enumerate(events):
            email = f"r{i}@{domain}"
            if event == "send":
                assert mailer.try_start()
                mailer.run_queue(smtp_factory=factory(), wait=lambda s: None)
                check_limits(session, daily, per_domain)
                continue
            job = Job(email=email, email_domain=domain, role="React Dev",
                      status=JobStatus.approved if event == "approve" else JobStatus.sent)  # fmt: skip
            session.add(job)
            session.commit()
            if event == "approve":
                session.add(EmailDraft(job_id=job.id, version=2, subject="Hello", body="Body text here."))
            else:  # sent by an earlier run today (may already be at a limit)
                session.add(Application(job_id=job.id, email=email, subject="s", sent_at=datetime.now(UTC),
                                        follow_up_on=datetime.now(UTC) + timedelta(days=5)))  # fmt: skip
            session.commit()


def check_limits(session, daily, per_domain):
    """Every email the app sent must have been below both limits at the moment it was sent:
    count what was already sent today (earlier ids) before each one."""
    session.expire_all()
    rows = session.exec(
        select(Application)
        .where(Application.sent_at >= mailer.start_of_today(), Application.status == ApplicationStatus.sent)
        .order_by(Application.id)
    ).all()
    for n, app in enumerate(rows):
        if app.subject == "s":  # added by the test as "sent by an earlier run"
            continue
        assert n < daily, f"email #{n + 1} today but DAILY_LIMIT is {daily}"
        domain = app.email.split("@")[1]
        if domain != "gmail.com":  # free mail is not one company: no per-company limit
            before = sum(1 for a in rows[:n] if a.email.endswith("@" + domain))
            assert before < per_domain, (
                f"email #{before + 1} to {domain} but PER_DOMAIN_LIMIT is {per_domain}"
            )
