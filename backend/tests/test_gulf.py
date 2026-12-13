"""Gulf mode: countries, role tiers, the scam detector, the UAE salary tag, and the Gulf path
through LinkedIn posts, website listings and job-alert emails (saved samples, no network)."""

from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlmodel import select

from app import agent, gulf, scam, sources
from app.filters import evaluate_post
from app.models import Job, JobStatus
from app.sources import alerts, common
from app.sources.common import Listing
from tests.fakes import AI_PART, CLASSIFY_OK, FOOTER, PROFILE, REVIEW_OK
from tests.test_sources_alerts import ReadOnlyInbox, alert_email

DATA = Path(__file__).parent / "data" / "gulf"
SETTINGS = SimpleNamespace(MAX_YEARS_EXPERIENCE=4, allowed_locations=["remote", "srinagar"], GULF_MODE=True)


def check(text, **kw):
    return evaluate_post(text, SimpleNamespace(**{**vars(SETTINGS), **kw}))


# ---------- countries and tiers ----------


@pytest.mark.parametrize(
    ("text", "country"),
    [
        ("Hiring in Dubai", "UAE"),
        ("Location: Ajman, U.A.E", "UAE"),
        ("Abu Dhabi office", "UAE"),
        ("Riyadh, KSA", "Saudi Arabia"),
        ("Al Khobar / Dammam", "Saudi Arabia"),
        ("Jeddah", "Saudi Arabia"),
        ("Doha, Qatar", "Qatar"),
        ("Emirates NBD is hiring in Pune", None),  # "Emirates" alone is a company name
        ("jobs@dubai-careers.com, Bangalore", None),  # an email is not a place
        ("Bangalore", None),
    ],
)
def test_gulf_country(text, country):
    assert gulf.gulf_country(text) == country


@pytest.mark.parametrize(
    ("title", "tier"),
    [
        ("React Developer", 1),
        ("MERN Stack Developer", 1),
        ("Full Stack Developer", 1),
        ("Web Developer", 1),
        ("Python Django Developer", 1),
        ("IT Support Engineer", 2),
        ("Helpdesk Technician", 2),
        ("Desktop Support", 2),
        ("Network Administrator", 2),
        ("QA Tester", 2),
        ("Web Designer", 2),
        ("WordPress Specialist", 2),
        ("Data Entry Operator", 3),
        ("Computer Operator", 3),
        ("MIS Executive", 3),
        ("Document Controller", 3),
        ("Heavy Driver", None),
        ("Sales Executive", None),
        ("Staff Nurse", None),
    ],
)
def test_gulf_tier_from_the_title(title, tier):
    assert gulf.gulf_tier(title) == tier


def test_office_assistant_counts_only_with_computer_skills():
    assert gulf.gulf_tier("Office Assistant", "MS Office and Excel, filing") == 3
    assert gulf.gulf_tier("Office Assistant", "Make tea and greet guests") is None


@pytest.mark.parametrize(
    ("title", "reason"),
    [
        ("Light Driver", "gulf: not a computer job: light driver"),
        ("Security Guard", "gulf: not a computer job: security guard"),
        ("Cook", "gulf: not a computer job: cook"),
        ("Construction Labour", "gulf: not a computer job: labour"),
        ("Accountant", "gulf: not a developer, IT or office computer job"),
        ("Data Entry Clerk", None),
    ],
)
def test_gulf_role_problem(title, reason):
    assert gulf.gulf_role_problem(title, "") == reason


# ---------- the scam detector ----------


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("Registration fee of Rs 2000 required", "scam: asks for a fee or deposit (registration fee)"),
        ("Visa charges AED 3000 to be paid by candidate", "scam: asks for a fee or deposit (visa charges)"),
        ("Refundable security deposit", "scam: asks for a fee or deposit (security deposit)"),
        ("Payment after selection only", "scam: pay after selection (payment after selection)"),
        ("100% guaranteed visa in 7 days", "scam: guaranteed visa or job (guaranteed visa)"),
        ("Visit visa holders can apply", "scam: visit / tourist visa job (visit visa)"),
        ("Jobs on tourist visa", "scam: visit / tourist visa job (tourist visa)"),
    ],
)
def test_scams_are_rejected(text, reason):
    assert scam.reject_reason(f"Hiring IT support in Dubai. {text}. Call now.") == reason


@pytest.mark.parametrize(
    "text",
    [
        "We never ask for any registration fee.",
        "No visa charges: the company pays for the visa.",
        "Visit visa not accepted.",
        "Beware of fake agents asking for a deposit.",
        "Hiring React developer, salary AED 7000, visa and ticket provided.",
    ],
)
def test_honest_posts_are_not_scams(text):
    assert scam.reject_reason(text) is None


def test_check_carefully_tags():
    assert scam.warnings("WhatsApp your CV to +971 50 000 0000", "Acme", None) == [
        "check carefully: WhatsApp-only contact"
    ]
    assert scam.warnings("WhatsApp or email hr@acme.ae", "Acme", "hr@acme.ae") == []
    assert scam.warnings("", "Emirates Group", "emirates.jobs@gmail.com") == [
        "check carefully: free email for a big company"
    ]
    assert scam.warnings("", "Small Shop", "smallshop@gmail.com") == []
    assert scam.warnings("", "", "hr@acme.ae") == ["check carefully: no company name"]
    assert scam.add_tags("bond", ["bond", "check carefully: no company name"]) == (
        "bond, check carefully: no company name"
    )


# ---------- UAE salary: enough for a family visa? ----------


@pytest.mark.parametrize(
    ("text", "tag"),
    [
        ("Salary AED 4,500 per month", "family visa OK"),
        ("Salary: 4000 AED", "family visa OK"),
        ("AED 3,200 + accommodation", "family visa OK"),
        ("AED 3,200, no accommodation", "below family-visa salary"),
        ("Salary 2500 - 3000 AED", "below family-visa salary"),
        ("AED 60,000 per annum", "family visa OK"),  # 5,000 a month
        ("Dhs 3500 plus housing", "family visa OK"),
        ("Attractive salary", None),
    ],
)
def test_uae_salary_tag(text, tag):
    assert gulf.salary_tag(text, "UAE") == tag


def test_salary_tag_is_uae_only():
    assert gulf.salary_tag("Salary AED 2000", "Qatar") is None


# ---------- LinkedIn posts ----------

GULF_DEV_POST = """We are hiring a React Developer for our office in Dubai, UAE (onsite).
1-3 years of experience with React and Node.js. Salary AED 7,000 per month.
Send your CV to careers@bluewave.ae"""

GULF_IT_POST = """Hiring: IT Support Technician in Riyadh, Saudi Arabia.
Windows, networking, printers, helpdesk tickets. 2 years experience.
Send CV to jobs@alnoor-it.sa"""

GULF_DRIVER_POST = "Hiring heavy driver in Doha, Qatar. 3 years GCC license. Send CV to hr@movers.qa"


def test_a_gulf_developer_post_passes_as_tier_1():
    result = check(GULF_DEV_POST)
    assert result.passed, result.reason
    assert (result.country, result.tier, result.tags) == ("UAE", 1, ["family visa OK"])


def test_a_gulf_it_post_passes_as_tier_2_without_my_stack():
    result = check(GULF_IT_POST)
    assert result.passed, result.reason
    assert (result.country, result.tier) == ("Saudi Arabia", 2)


def test_a_gulf_driver_post_is_rejected():
    assert check(GULF_DRIVER_POST).reason == "gulf: not a computer job: heavy driver"


def test_gulf_mode_off_keeps_the_old_rule():
    assert not check(GULF_DEV_POST, GULF_MODE=False).passed


def test_a_scam_post_is_rejected_in_india_too():
    post = "Hiring React developer in Srinagar. Registration fee Rs 1500. hr@acme.in"
    assert check(post).reason == "scam: asks for a fee or deposit (registration fee)"


def test_india_rules_are_unchanged():
    assert check("Hiring React developer in Srinagar, 1 year. hr@acme.in").country is None
    # an IT support job is a Gulf-only tier: in India it is still not a developer role
    assert not check("Hiring IT support executive in Srinagar. hr@acme.in").passed


# ---------- website listings ----------


def listing(title, location, description="", **kw):
    return Listing(
        source=kw.pop("source", "alert:bayt"),
        external_id=kw.pop("external_id", title),
        title=title,
        company=kw.pop("company", "Acme LLC"),
        url="https://example.com/job",
        location=location,
        description=description,
        **kw,
    )


@pytest.fixture
def gulf_settings(monkeypatch):
    monkeypatch.setattr(common.settings, "GULF_MODE", True)
    monkeypatch.setattr(common.settings, "ALLOWED_LOCATIONS", "remote,srinagar")
    monkeypatch.setattr(common.settings, "MAX_YEARS_EXPERIENCE", 4)


@pytest.mark.parametrize(
    ("title", "location", "description", "problem"),
    [
        ("IT Support Engineer", "Sharjah, UAE", "", None),
        ("QA Tester", "Doha, Qatar", "", None),  # QA is rejected for India, fine for the Gulf
        ("Data Entry Operator", "Riyadh", "", None),
        ("Senior React Developer", "Dubai", "", "reject word: senior"),
        ("React Developer", "Dubai", "6+ years of experience", "needs 6+ years (max 4)"),
        ("Heavy Driver", "Ajman, UAE", "", "gulf: not a computer job: heavy driver"),
        ("Office Assistant", "Dubai", "Registration charges AED 500",
         "scam: asks for a fee or deposit (registration charges)"),
        ("IT Support Engineer", "London", "", "not a developer role: IT Support Engineer (Support Engineer)"),
    ],
)  # fmt: skip
def test_gulf_listing_problem(gulf_settings, title, location, description, problem):
    assert common.listing_problem(listing(title, location, description)) == problem


def test_a_gulf_listing_is_saved_with_country_tier_and_tags(gulf_settings, session):
    counts = common.ingest(
        session,
        [
            listing(
                "IT Support Engineer", "Sharjah, UAE", "AED 3,500 + accommodation. WhatsApp +971 50 000 0000"
            )
        ],
    )
    assert counts.apply_manually == 1
    job = session.exec(select(Job)).one()
    assert (job.country, job.gulf_tier) == ("UAE", 2)
    assert "family visa OK" in job.tags and "check carefully: WhatsApp-only contact" in job.tags


# ---------- job-alert emails (saved samples) ----------


def parse(sender, file):
    msg = alert_email(sender, (DATA / file).read_text(), "<s@x>")
    return alerts.parse_alert(alerts.sender_of(msg["From"]), msg)


def test_naukrigulf_alert_cards():
    cards = parse("Naukrigulf <jobalerts@naukrigulf.com>", "naukrigulf_alert.html")
    assert [(c.title, c.company, c.location, c.years) for c in cards] == [
        ("React Developer", "Bluewave Technologies LLC", "Dubai - United Arab Emirates", 1),
        ("IT Support Engineer", "Gulfnet Systems", "Sharjah - United Arab Emirates", 2),
        ("Heavy Driver", "Fastmove Transport", "Ajman - United Arab Emirates", 3),
    ]
    assert cards[0].external_id == "231210000123" and cards[0].source == "alert:naukrigulf"
    assert "AED 6,000" in cards[0].description


def test_bayt_alert_cards():
    cards = parse("Bayt.com <alerts@bayt.com>", "bayt_alert.html")
    assert [(c.title, c.company, c.location) for c in cards] == [
        ("Data Entry Operator", "Al Noor Trading", "Riyadh, Saudi Arabia"),
        ("Sales Executive", "Prime Motors", "Dubai, UAE"),
        ("Office Assistant", "Visa Express Services", "Dubai, UAE"),
    ]
    assert cards[0].external_id == "5012345"


def test_gulftalent_alert_cards():
    cards = parse("GulfTalent <jobs@gulftalent.com>", "gulftalent_alert.html")
    assert [(c.title, c.location, c.years) for c in cards] == [
        ("Full Stack Developer (MERN)", "Doha, Qatar", 2),
        ("Senior Python Developer", "Abu Dhabi, UAE", 8),
    ]
    assert cards[0].external_id == "412345"


def test_gulf_alerts_end_to_end(gulf_settings, monkeypatch, session):
    monkeypatch.setattr(alerts.settings, "GMAIL_ADDRESS", "me@gmail.com")
    monkeypatch.setattr(alerts.settings, "GMAIL_APP_PASSWORD", "app-pass")
    box = ReadOnlyInbox(
        [
            alert_email("jobalerts@naukrigulf.com", (DATA / "naukrigulf_alert.html").read_text(), "<ng@x>"),
            alert_email("alerts@bayt.com", (DATA / "bayt_alert.html").read_text(), "<by@x>"),
            alert_email("jobs@gulftalent.com", (DATA / "gulftalent_alert.html").read_text(), "<gt@x>"),
        ]
    )
    monkeypatch.setattr(alerts, "imap_factory", lambda host: box)
    result = sources.run_group("alerts")["job_alerts"]
    assert "error" not in result, result
    jobs = {j.role: j for j in session.exec(select(Job)).all()}
    # kept: React (tier 1), IT support (2), data entry (3), MERN in Doha (1)
    # rejected: driver, sales, the fee-asking office job, the senior one
    assert {r: (j.country, j.gulf_tier) for r, j in jobs.items()} == {
        "React Developer": ("UAE", 1),
        "IT Support Engineer": ("UAE", 2),
        "Data Entry Operator": ("Saudi Arabia", 3),
        "Full Stack Developer (MERN)": ("Qatar", 1),
    }
    assert all(j.status == JobStatus.apply_manually for j in jobs.values())
    assert "family visa OK" in jobs["React Developer"].tags


# ---------- emails for Gulf jobs ----------

IT_PROFILE = {
    **PROFILE,
    "experience": [
        {
            "company": "Accurate Source",
            "role": "Software Developer",
            "facts": [
                "Built React dashboards for the screening team",
                "Automated criminal background screening checks with Python and Selenium",
                "Debugged and fixed data not saving correctly to PostgreSQL",
                "Ran the scripts on a Linux server",
            ],
        }
    ],
}


def test_the_gulf_footer_adds_the_passport_line():
    footer = agent.email_footer(PROFILE, gulf=True)
    line = "I am available to relocate immediately and my passport is ready."
    assert footer == FOOTER.replace("github.com/test\n", f"github.com/test\n{line}\n")
    gulf_job = Job(role="React Developer", country="UAE", gulf_tier=1)
    assert agent.footer_for(PROFILE, gulf_job) == (footer, True)
    india_job = Job(role="React Developer", location="Remote")
    assert agent.footer_for(PROFILE, india_job) == (FOOTER, False)


def test_a_gulf_email_with_the_footer_passes_the_checks():
    footer = agent.email_footer(PROFILE, gulf=True)
    body = AI_PART + "\n\n" + footer
    assert agent.code_checks("React Developer", body, PROFILE, relocation=True, footer=footer) == []


def test_the_ai_may_not_write_the_passport_line_itself():
    body = AI_PART + "\nI am available to relocate immediately and my passport is ready."
    assert "passport" not in agent.without_ai_footer(body)


@pytest.mark.parametrize(
    ("claim", "found"),
    [
        ("I am CCNA and ITIL certified.", ["CCNA", "ITIL"]),
        ("I hold CompTIA A+ and know Linux.", ["CompTIA A+"]),
        ("I am certified in network security.", ["I am certified in network security"]),
        ("I fixed printers and Linux servers.", []),
    ],
)
def test_certifications_i_do_not_have_are_caught(claim, found):
    assert agent.certifications_not_in_profile(claim, PROFILE) == found
    body = AI_PART.replace("I have 2+ years of experience.", f"I have 2+ years of experience. {claim}")
    problems = agent.code_checks("IT Support", body + "\n\n" + FOOTER, PROFILE)
    assert any(p.startswith("Claims certifications") for p in problems) is bool(found)


def test_a_certification_in_the_profile_may_be_named():
    profile = {**PROFILE, "certifications": ["ITIL Foundation"]}
    assert agent.certifications_not_in_profile("I am ITIL Foundation certified.", profile) == []


def test_it_jobs_lead_with_automation_debugging_and_linux():
    job = Job(role="IT Support Engineer", country="UAE", gulf_tier=2)
    out = agent.profile_for(IT_PROFILE, job, "IT support engineer, Windows, printers, Dubai")
    facts = [f["fact"] for f in out["facts"]]
    assert "Built React dashboards for the screening team" not in facts
    assert facts[0].startswith("Automated criminal background screening")
    assert out["link"] == (
        "Alongside development, I have hands-on experience with "
        "Python/Selenium automation, debugging and Linux."
    )
    summary = agent._job_summary(job)
    assert summary["it_or_office_role"] is True
    assert "it_or_office_role" not in agent._job_summary(Job(role="React Developer", gulf_tier=1))


def test_a_developer_job_in_the_gulf_keeps_the_developer_facts():
    job = Job(role="React Developer", technology="React", country="UAE", gulf_tier=1)
    out = agent.profile_for(IT_PROFILE, job, "React developer in Dubai")
    assert out["facts"][0]["fact"] == "Built React dashboards for the screening team"


def test_the_ai_check_skips_india_rules_for_a_gulf_it_job():
    c = agent.Classification(
        is_real_job_post=True, is_software_dev_role=False, matches_my_stack=False, location_ok=False,
        role="IT Support Engineer", company="Gulfnet Systems", location="Sharjah",
    )  # fmt: skip
    gulf_job = Job(role="IT Support", country="UAE", gulf_tier=2, email="hr@gulfnet.ae")
    assert agent._apply_classification(gulf_job, c) is None
    assert gulf_job.company == "Gulfnet Systems"
    india_job = Job(role="IT Support", email="hr@x.in")
    assert agent._apply_classification(india_job, c).startswith("ai: not a software developer role")


def test_the_ai_check_adds_company_warnings():
    c = agent.Classification(**{**CLASSIFY_OK, "company": "Emirates Group"})
    job = Job(role="React Developer", country="UAE", gulf_tier=1, email="emirates.hr@gmail.com")
    assert agent._apply_classification(job, c) is None
    assert job.tags == "check carefully: free email for a big company"
    nameless = Job(role="React Developer", email="hr@acme.in")
    agent._apply_classification(nameless, agent.Classification(**{**CLASSIFY_OK, "company": None}))
    assert nameless.tags == "check carefully: no company name"


def test_the_reviewer_is_told_an_it_job_fits(monkeypatch):
    seen = {}

    def fake_chat(role, system, user, temperature, exclude):
        seen["system"] = system
        return dict(REVIEW_OK), "groq:test"

    monkeypatch.setattr(agent.llm, "chat_json_model", fake_chat)
    draft = agent.Draft(subject="Application", body=AI_PART)
    agent.review_email(draft, Job(role="Data Entry Operator", gulf_tier=3), PROFILE)
    assert "it_or_office_role" in seen["system"]
    agent.review_email(draft, Job(role="React Developer", gulf_tier=1), PROFILE)
    assert "it_or_office_role" not in seen["system"]


# ---------- the API: Gulf filter, Tier 1 first, per-country counts ----------


def test_gulf_filter_tier_order_and_country_counts(client, session):
    from tests.test_apply_manually import website_job

    website_job(session, "Data Entry Operator", location="Riyadh", country="Saudi Arabia", gulf_tier=3)
    website_job(session, "React Developer", location="Dubai", country="UAE", gulf_tier=1, days_ago=5)
    website_job(session, "IT Support", location="Sharjah", country="UAE", gulf_tier=2)
    website_job(session, "Node Developer", location="Remote - India")
    gulf_roles = [j["role"] for j in client.get("/jobs", params={"region": "gulf"}).json()["items"]]
    assert gulf_roles == ["React Developer", "IT Support", "Data Entry Operator"]  # Tier 1 first
    india = client.get("/jobs", params={"region": "india"}).json()["items"]
    assert [j["role"] for j in india] == ["Node Developer"]
    uae = client.get("/jobs", params={"country": "UAE", "status": "apply_manually"}).json()
    assert uae["total"] == 2 and {j["country"] for j in uae["items"]} == {"UAE"}
    assert client.get("/jobs", params={"region": "mars"}).status_code == 422
    assert client.get("/stats").json()["gulf_by_country"] == {"UAE": 2, "Saudi Arabia": 1}
