"""sources/common.py + dedupe.py: filters, de-duplication, email routing, polite HTTP.
No network: HTTP goes through httpx.MockTransport."""

import httpx
import pytest
from sqlmodel import select

from app import agent
from app.dedupe import company_key, similar_titles, title_words
from app.models import Job, JobStatus, PreviouslyEmailed, RawPost
from app.sources.common import (
    USER_AGENT,
    Fetcher,
    Listing,
    RobotsBlockedError,
    html_to_text,
    ingest,
    listing_problem,
    location_problem,
    parse_robots,
    recruiter_email,
)

ALLOWED = ["remote", "srinagar", "bangalore", "bengaluru", "hyderabad"]
DESC = "We build payments. You will work with React, Node.js and TypeScript. 1-3 years of experience."


def listing(**kw) -> Listing:
    base = {
        "source": "greenhouse",
        "external_id": "1",
        "title": "Frontend Engineer",
        "company": "Acme",
        "url": "https://boards.greenhouse.io/acme/jobs/1",
        "location": "Bengaluru, India",
        "description": DESC,
    }
    return Listing(**(base | kw))


# ---------- dedupe ----------


def test_company_key_drops_legal_words():
    assert company_key("Razorpay Software Pvt. Ltd.") == "razorpay"
    assert company_key("razorpay") == "razorpay"
    assert company_key("  ") is None


@pytest.mark.parametrize(
    ("a", "b", "same"),
    [
        ("Sr. Front-End Engineer (Remote, India)", "Frontend Developer", True),
        ("Full Stack Developer", "Full-Stack Engineer - Bangalore", True),
        ("React.js Developer", "ReactJS Engineer", True),
        ("Frontend Engineer", "Backend Engineer", False),
        ("Software Engineer, Payments", "Software Engineer, Growth", False),
    ],
)
def test_similar_titles(a, b, same):
    assert similar_titles(a, b) is same


def test_title_words_ignore_level_and_place():
    assert title_words("Junior Full Stack Developer II (Remote)") == {"fullstack", "dev"}


# ---------- filters ----------


@pytest.mark.parametrize(
    ("where", "remote", "india_company", "ok"),
    [
        ("Bengaluru, Karnataka, India", False, False, True),
        ("Hyderabad", False, False, True),
        ("Pune, India", False, False, False),
        ("Remote - India", True, False, True),
        ("Anywhere in the World", True, False, True),
        ("Remote (APAC)", False, False, True),
        ("Remote - US", True, False, False),
        ("Remote", True, False, False),  # region unknown
        ("Remote", True, True, True),  # ...but the company hires in India
        ("Fully Remote", False, True, True),
        ("Remote - Europe", True, True, False),
        ("San Francisco, CA", False, False, False),
    ],
)
def test_location(where, remote, india_company, ok):
    item = listing(location=where, remote=remote, india_company=india_company)
    assert (location_problem(item, ALLOWED) is None) is ok


def test_location_india_without_city_reads_the_description():
    assert location_problem(listing(location="India", description="Hybrid in Hyderabad"), ALLOWED) is None
    assert location_problem(listing(location="India", description="Office in Pune"), ALLOWED)


def test_remote_not_allowed_when_remote_is_not_my_location():
    assert location_problem(listing(location="Remote - India"), ["bangalore"])


@pytest.mark.parametrize(
    ("kw", "reason_start"),
    [
        ({"title": "Senior Frontend Engineer"}, "reject word: senior"),
        ({"title": "Product Designer"}, "not a developer role"),
        ({"title": "Java Developer"}, "wrong stack"),
        ({"description": "React and Node. 6+ years of experience."}, "needs 6+ years"),
        ({"title": "Software Engineer", "description": "Rust and Haskell systems."}, "no matching"),
        ({"location": "London, UK"}, "onsite outside my locations"),
    ],
)
def test_listing_problem(kw, reason_start):
    assert listing_problem(listing(**kw)).startswith(reason_start)


def test_good_listing_passes():
    assert listing_problem(listing()) is None


def test_stated_years_win_over_the_description():
    assert listing_problem(listing(years=5)).startswith("needs 5+ years")


# ---------- recruiter email ----------


@pytest.mark.parametrize(
    "text",
    [
        "Send your CV to careers@acme.com",
        "Interested candidates can email their resume to hiring@acme.com.",
        "To apply, share your profile with talent@acme.com",
        "Apply via email: jobs@acme.com",
    ],
)
def test_recruiter_email_when_the_post_asks_for_applications(text):
    assert recruiter_email(text).endswith("@acme.com")


# Real sentences from career pages (2026-12-12): none of these is a place to send a CV.
@pytest.mark.parametrize(
    "text",
    [
        "If you receive messages from any other domain, report the incident to: securityreporting@acme.com",
        "If you require a reasonable accommodation to apply for a job, please contact us at hr@acme.com",
        "If you need an accommodation to participate in the application process, please contact hr@acme.com",
        "We are committed to persons with disabilities. Please email accessibleinterviewing@acme.com",
        "For general and additional inquiries, please contact us at careers@acme.com.",
        "If you have any questions please contact jobs@acme.com.",
        "To report a fraudulent job posting, please contact us at talentacquisition@acme.com",
        "If you need an accommodation due to a disability, please contact us at careers@acme.com.",
        "Questions: privacy@acme.com",
        "Send your CV to jobs@remoteok.com",  # the board, not the company
        "No email here",
    ],
)
def test_no_recruiter_email_in_boilerplate(text):
    assert recruiter_email(text) is None


def test_html_to_text():
    raw = "&lt;p&gt;Hello &amp;amp; welcome&lt;/p&gt;&lt;ul&gt;&lt;li&gt;React&lt;/li&gt;&lt;/ul&gt;"
    assert html_to_text(raw) == "Hello & welcome\n\n- React"


# ---------- ingest ----------


def test_ingest_routes_by_email(session):
    with_email = listing(external_id="1", description=DESC + " Send your CV to talent@acme.com")
    without = listing(external_id="2", title="Backend Developer (Node.js)", company="Beta Labs")
    bad = listing(external_id="3", title="Senior Staff Engineer")
    counts = ingest(session, [with_email, without, bad])

    assert (counts.found, counts.emailed, counts.apply_manually, counts.rejected) == (3, 1, 1, 1)
    jobs = {j.external_id: j for j in session.exec(select(Job)).all()}
    assert set(jobs) == {"1", "2"}  # rejected listings are not stored
    emailed = jobs["1"]
    assert emailed.status == JobStatus.new and emailed.email == "talent@acme.com"
    assert emailed.email_domain == "acme.com" and emailed.source == "greenhouse"
    raw = session.get(RawPost, emailed.raw_post_id)
    assert "Apply: https://boards.greenhouse.io/acme/jobs/1" in raw.text  # the writer sees the link
    manual = jobs["2"]
    assert manual.status == JobStatus.apply_manually and manual.email is None
    assert manual.apply_url == "https://boards.greenhouse.io/acme/jobs/1"
    assert manual.company_key == "beta"


def test_ingest_skips_known_ids_and_duplicates(session):
    session.add(Job(email="hr@acme.com", email_domain="acme.com", company="ACME Pvt Ltd",
                    company_key="acme", role="Front-End Developer", source="linkedin"))  # fmt: skip
    session.commit()
    first = ingest(session, [listing(external_id="9", company="Other Co", title="Full Stack Developer")])
    again = ingest(
        session,
        [
            listing(external_id="9", company="Other Co", title="Full Stack Developer"),  # same id
            listing(external_id="10", source="lever"),  # same job as the LinkedIn one
        ],
    )
    assert first.apply_manually == 1
    assert (again.known, again.duplicates, again.apply_manually) == (1, 1, 0)


def test_ingest_never_reuses_an_email_or_one_the_old_script_used(session):
    session.add(PreviouslyEmailed(email="hr@oldco.com"))
    session.commit()
    counts = ingest(
        session, [listing(company="OldCo", description=DESC + " Send your resume to hr@oldco.com")]
    )
    assert counts.duplicates == 1 and counts.emailed == 0


def test_linkedin_job_retires_the_website_copy(session):
    website = Job(source="lever", external_id="x", company="Acme", company_key="acme",
                  role="Frontend Engineer", status=JobStatus.apply_manually)  # fmt: skip
    linkedin = Job(
        email="hr@acme.com", email_domain="acme.com", company="Acme Inc", role="Frontend Developer"
    )
    session.add(website)
    session.add(linkedin)
    session.commit()
    agent.retire_website_duplicates(session, linkedin)
    session.commit()
    assert linkedin.company_key == "acme"
    assert website.status == JobStatus.rejected
    assert website.reject_reason == f"duplicate of #{linkedin.id} (has an email)"


# ---------- robots.txt + polite HTTP ----------

ROBOTS = """
User-agent: ClaudeBot
Disallow: /

User-agent: *
Crawl-delay: 1
Disallow: /*?offset=0
Disallow: /feed$
Allow: /feed/jobs
Disallow: /private
"""


def test_robots_wildcards_and_longest_match():
    rules = parse_robots(ROBOTS)
    assert rules.crawl_delay == 1
    assert rules.allows("/api/jobs?count=50")
    assert not rules.allows("/jobs?offset=0")
    assert not rules.allows("/feed")
    assert rules.allows("/feed/jobs")
    assert not rules.allows("/private/x")


def test_robots_picks_our_own_group_first():
    assert not parse_robots("User-agent: job-agent\nDisallow: /\n\nUser-agent: *\nAllow: /").allows("/x")


def _fetcher(handler) -> Fetcher:
    return Fetcher(httpx.Client(transport=httpx.MockTransport(handler), headers={"User-Agent": USER_AGENT}),
                   pause=(0, 0))  # fmt: skip


def test_fetcher_respects_robots_and_sends_a_generic_user_agent():
    seen = []

    def handler(request):
        seen.append(request)
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /private")
        return httpx.Response(200, json={"ok": True})

    fetcher = _fetcher(handler)
    assert fetcher.get("https://example.com/api", q="react").json() == {"ok": True}
    with pytest.raises(RobotsBlockedError):
        fetcher.get("https://example.com/private/jobs")
    assert all(r.headers["User-Agent"] == "job-agent/1.0 (personal job search tool)" for r in seen)
    assert [r.url.path for r in seen].count("/robots.txt") == 1  # cached per website


def test_fetcher_missing_robots_means_allowed_but_server_error_means_stop():
    ok = _fetcher(lambda r: httpx.Response(404) if r.url.path == "/robots.txt" else httpx.Response(200))
    assert ok.get("https://a.example/x").status_code == 200
    down = _fetcher(lambda r: httpx.Response(503))
    with pytest.raises(RobotsBlockedError):
        down.get("https://b.example/x")


def test_age_limit_applies_to_job_boards_not_career_pages():
    from datetime import UTC, datetime, timedelta

    old = datetime.now(UTC) - timedelta(days=90)
    assert listing_problem(listing(source="jobicy", posted_at=old)).startswith("older than")
    assert listing_problem(listing(source="greenhouse", posted_at=old)) is None


@pytest.mark.parametrize(
    "title",
    ["Staff Software Engineer", "Network Engineer", "Security Engineer Intern", "Software Engineer in Test",
     "Data Engineer", "Forward Deployed Engineer", "FinOps Engineer"],
)  # fmt: skip
def test_website_titles_off_my_stack_are_rejected(title):
    assert listing_problem(listing(title=title)).startswith("not my kind of role")


def test_posted_date_is_kept_in_utc_and_filled_in_later(session):
    from datetime import datetime, timedelta, timezone

    new_york = timezone(timedelta(hours=-4))
    posted = datetime(2026, 12, 1, 20, 0, tzinfo=new_york)  # = 2 Dec 00:00 UTC
    ingest(session, [listing(external_id="d1", posted_at=posted)])
    job = session.exec(select(Job)).one()
    assert job.posted_at.replace(tzinfo=None) == datetime(2026, 12, 2, 0, 0)
    job.posted_at = None  # a job saved before dates were kept
    session.commit()
    counts = ingest(session, [listing(external_id="d1", posted_at=posted)])
    assert counts.known == 1 and session.get(Job, job.id).posted_at is not None
