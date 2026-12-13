"""Tests for app/filters.py, built from real bugs in the old project."""

from types import SimpleNamespace

import pytest

from app import filters as f

SETTINGS = SimpleNamespace(MAX_YEARS_EXPERIENCE=3, allowed_locations=[], GULF_MODE=True)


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
    assert not r.passed and "React" not in r.technologies


def test_placeholder_email_is_not_valid():
    assert f.extract_emails("contact your.email@example.com") == []
    assert evaluate("We are hiring React devs, contact your.email@example.com").reason == "no valid email"


def test_same_email_different_case_normalizes_the_same():
    assert f.normalize_email("HR@X.com") == f.normalize_email("hr@x.com") == "hr@x.com"


# ---------- normalize / extract emails ----------


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("  HR@Acme.COM ", "hr@acme.com"),
        ("hr@acme.com.", "hr@acme.com"),
        ("mailto:Jobs@Acme.io", "jobs@acme.io"),
    ],
)
def test_normalize_email(raw, expected):
    assert f.normalize_email(raw) == expected


@pytest.mark.parametrize(
    "bad",
    [
        "logo@2x.PNG",
        "icon@3x.webp",
        "noreply@company.com",
        "no-reply@x.com",
        "test@company.com",
        "abc@sentry.io",
        "user@domain.com",
        "yourname@gmail.com",
        "me@email.com",
        "x@wixpress.com",
    ],
)
def test_blocked_emails(bad):
    assert f.extract_emails(f"write to {bad} now") == []


def test_extract_emails_dedupes_and_keeps_order():
    text = "Mail HR@Acme.com or hr@acme.com, cc: talent@acme.com."
    assert f.extract_emails(text) == ["hr@acme.com", "talent@acme.com"]


# ---------- seeker / hiring ----------


@pytest.mark.parametrize(
    "text",
    [
        "#OpenToWork React developer",
        "I am looking for a frontend role",
        "Hire me! I know Node",
        "Please find my resume attached",
        "I’m looking for a job (curly apostrophe)",
    ],
)
def test_seeker_phrases(text):
    assert f.is_job_seeker_post(text)


def test_recruiter_saying_we_are_looking_is_not_a_seeker():
    assert not f.is_job_seeker_post("We are looking for a React developer")


@pytest.mark.parametrize(
    "text, expected",
    [
        ("We are hiring!", True),
        ("We're looking for a dev", True),
        ("2 openings", True),
        ("Send your CV to x", True),
        ("Apply now", True),
        ("looking for an opportunity", False),
        ("Great opportunity to learn", False),
        ("jobless and applying", False),
    ],
)
def test_hiring_signal(text, expected):
    assert f.has_hiring_signal(text) is expected


# ---------- reject words ----------


@pytest.mark.parametrize(
    "text, word",
    [
        ("Sr. React Developer", "sr."),
        ("Tech Lead - Node", "lead"),
        ("Angular developer", "angular"),
        ("ASP.NET developer", ".net"),
        ("C# .NET Core", ".net"),
        ("Unpaid internship", None),  # any pay is fine now: only a Dashboard tag
        ("W2 only, no C2C", "c2c"),
        ("Sales executive", "sales"),
        ("USC/GC only", "usc/gc"),
    ],
)
def test_reject_words(text, word):
    assert f.find_reject_word(text) == word


@pytest.mark.parametrize(
    "text",
    [
        "Send CV to jobs@company.net",
        "Leading startup",
        "Seniority not required",
        "Email the hiring manager",
        "Visit https://lead.example.org",
    ],
)
def test_reject_words_need_whole_words(text):
    assert f.find_reject_word(text) is None


# ---------- years ----------


@pytest.mark.parametrize(
    "text, years",
    [
        ("3-5 years", 3),
        ("5+ yrs", 5),
        ("2 to 4 years", 2),
        ("1 – 3 Years", 1),
        ("Experience: 2 years", 2),
        ("Freshers welcome", 0),
        ("no numbers", None),
        ("Founded 10 years ago, we need 1-2 years exp", 1),
        ("Junior 0-2 years, mid 4+ years", 0),
    ],
)
def test_min_years(text, years):
    assert f.min_years_required(text) == years


# ---------- technologies ----------


def test_technologies_whole_words():
    text = "MERN role: React.js, Node, MongoDB, full-stack, Next.js"
    assert f.detect_technologies(text) == ["React", "Next.js", "Node.js", "MongoDB", "MERN", "Full Stack"]


@pytest.mark.parametrize(
    "text",
    [
        "Great reaction!",
        "Nodes in a graph",
        "Express your interest",
        "Read the revue at the venue",
        "email react@company.dev",
    ],
)
def test_no_false_technology_matches(text):
    techs = f.detect_technologies(text)
    assert "React" not in techs and "Node.js" not in techs and "Express" not in techs
    assert "Vue.js" not in techs


# ---------- TEN ----------


@pytest.mark.parametrize(
    "text, blocked",
    [
        ("Join TEN today", True),
        ("T.E.N community hiring", True),
        ("The Entrepreneurship Network is hiring", True),
        ("the entrepreneurship network", True),
        ("We have ten openings", False),
        ("Ten developers needed", False),
        ("attention", False),
    ],
)
def test_ten(text, blocked):
    assert f.is_ten_post(text) is blocked


def test_ten_in_author_headline_is_blocked():
    settings = SimpleNamespace(MAX_YEARS_EXPERIENCE=3, allowed_locations=[], GULF_MODE=True)
    r = f.evaluate_post("We are hiring React devs, mail hr@acme.com", settings, extra_text="Founder at TEN")
    assert r.reason == "TEN post"


# ---------- location ----------


def test_location():
    assert f.location_problem("anything", []) is None
    assert f.location_problem("Remote role", ["remote", "pune"]) is None
    assert f.location_problem("Based in Mumbai", ["remote", "pune"]) is not None
    assert f.location_problem("Punearia", ["pune"]) is None  # not a known place -> the AI check decides


def test_location_rejection_in_evaluate():
    r = evaluate("We are hiring React developers in Mumbai, hr@acme.com", allowed_locations=["remote"])
    assert r.reason == "onsite outside my locations / not remote: mumbai"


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


# ---------- only software developer jobs on my stack (real examples) ----------

from tests.data.real_posts import OMAN_GYNECOLOGIST, REACT_REMOTE, SIEMENS_TECHNICAL_WRITER  # noqa: E402

MY_PLACES = ["remote", "work from home", "wfh", "srinagar", "jammu", "kashmir", "j&k"]


def check(text):
    return evaluate(text, allowed_locations=MY_PLACES)


def test_real_siemens_technical_writer_is_rejected():
    r = check(SIEMENS_TECHNICAL_WRITER)
    assert not r.passed and r.reason.startswith("not a developer role: Technical Writer")


def test_real_oman_gynecologist_is_rejected():
    r = check(OMAN_GYNECOLOGIST)
    assert not r.passed and "GYNECOLOGIST" in r.reason.upper()
    assert "Vue.js" not in f.detect_technologies(OMAN_GYNECOLOGIST)  # "Pearson VUE" is not Vue


def test_real_react_developer_remote_passes():
    r = check(REACT_REMOTE)
    assert r.passed and r.reason is None and r.technologies == ["React", "JavaScript"]


@pytest.mark.parametrize(
    "title",
    [
        "React Developer",
        "Frontend Developer",
        "Python Developer",
        "MERN Stack Developer",
        "SDE 1",
        "Node.js Backend Developer",
        "Software Engineer",
        "Full Stack Engineer (Python/Django)",
        "Java + React Full Stack Developer",
        "Vue.js Developer",
    ],
)
def test_developer_titles_pass(title):
    assert f.title_problem(title) is None


@pytest.mark.parametrize(
    "title, reason",
    [
        ("Technical Writer", "not a developer role"),
        ("Female Staff Nurse", "not a developer role"),
        ("Gynecologist", "not a developer role"),
        ("Sales Executive", "not a developer role"),
        ("HR Recruiter", "not a developer role"),
        ("UI/UX Designer", "not a developer role"),
        ("QA Engineer", "not a developer role"),
        ("DevOps Engineer", "not a developer role"),
        ("Data Scientist", "not a developer role"),
        ("AI/ML Engineer", "not a developer role"),
        ("ML Engineer", "not a developer role"),
        ("Customer Support Executive", "not a developer role"),
        ("Data Entry Operator", "not a developer role"),
        ("Accountant", "not a developer role"),
        ("Java Full Stack Developer", "wrong stack"),
        (".NET Developer", "wrong stack"),
        ("PHP Laravel Developer", "wrong stack"),
        ("Golang Backend Engineer", "wrong stack"),
        ("Android Developer", "wrong stack"),
        ("iOS Developer", "wrong stack"),
        ("Salesforce Developer", "wrong stack"),
        ("SAP ABAP Developer", "wrong stack"),
        ("ServiceNow Developer", "wrong stack"),
        ("WordPress Developer", "wrong stack"),
        ("Perl Developer", "wrong stack"),
    ],
)
def test_non_developer_and_wrong_stack_titles_are_rejected(title, reason):
    assert f.title_problem(title).startswith(reason)


def test_tech_word_in_a_non_developer_post_is_not_enough():
    post = "We are hiring a Content Writer who knows React and Python basics. Mail jobs@acme.com"
    assert check(post).reason.startswith("not a developer role: Content Writer")


def test_post_with_both_titles_keeps_the_developer_role():
    post = "Hiring: React Developer and QA Tester (remote). Apply at jobs@acme.com"
    assert check(post).passed


def test_post_without_any_developer_role_is_rejected():
    post = "We are hiring! Knowledge of Python is a plus. Remote. Send CV to jobs@acme.com"
    assert check(post).reason == "not a developer role (no developer title in the post)"


def test_mainly_java_post_is_wrong_stack():
    post = (
        "We are hiring developers! Must know Java, Spring Boot, J2EE, Java 17, microservices "
        "in Java. Nice to have: JavaScript. Remote. jobs@acme.com"
    )
    assert check(post).reason.startswith("wrong stack")


@pytest.mark.parametrize(
    "post, ok",
    [
        ("Hiring React Developer, remote. jobs@acme.com", True),
        ("Hiring React Developer, work from home. jobs@acme.com", True),
        ("Hiring React Developer in Srinagar (onsite). jobs@acme.com", True),
        ("Hiring React Developer, hybrid, Jammu & Kashmir. jobs@acme.com", True),
        ("Hiring React Developer, onsite Chennai. jobs@acme.com", False),
        ("Hiring React Developer, onsite Bangalore. jobs@acme.com", True),  # open to relocating
        ("Hiring React Developer, hybrid in Pune. jobs@acme.com", False),
        ("Hiring React Developer in Dubai, UAE. jobs@acme.com", True),  # Gulf mode
        ("Hiring React Developer in London, UK. jobs@acme.com", False),
        ("Hiring React Developer, USA (remote). jobs@acme.com", True),  # clearly remote: OK
        ("Hiring React Developer, Mumbai. Not remote. jobs@acme.com", False),
        ("Hiring React Developer. jobs@acme.com", True),  # not stated: AI decides
    ],
)
def test_location_rules(post, ok):
    assert check(post).passed is ok


def test_french_vue_is_not_vue_js():
    assert f.detect_technologies("Poste en vue de recrutement, en VUE de") == []
    assert f.detect_technologies("Vue developer") == ["Vue.js"]
    assert f.detect_technologies("we use vue.js and Nuxt") == ["Vue.js"]


# ---------- LinkedIn "bold" Unicode text and hashtag titles ----------

BOLD_INTERN = (
    "🚀 𝗪𝗲’𝗿𝗲 𝗛𝗶𝗿𝗶𝗻𝗴 – 𝗪𝗲𝗯 𝗗𝗲𝘃𝗲𝗹𝗼𝗽𝗲𝗿 𝗜𝗻𝘁𝗲𝗿𝗻 | 𝗣𝗮𝗶𝗱 𝗜𝗻𝘁𝗲𝗿𝗻𝘀𝗵𝗶𝗽\n"
    "Skills: React.js, Next.js & Node.js. Remote. Apply: jobs@aamedia-hiring.com"
)


def test_bold_unicode_title_is_read_as_normal_text():
    assert f.normalize_text("𝗪𝗲𝗯 𝗗𝗲𝘃𝗲𝗹𝗼𝗽𝗲𝗿") == "Web Developer"
    r = check(BOLD_INTERN)
    assert r.passed, r.reason


def test_bold_unicode_non_developer_is_still_rejected():
    post = "𝗪𝗲'𝗿𝗲 𝗵𝗶𝗿𝗶𝗻𝗴: 𝗧𝗲𝗰𝗵𝗻𝗶𝗰𝗮𝗹 𝗪𝗿𝗶𝘁𝗲𝗿. Python is a plus. Remote. jobs@acme.com"
    assert check(post).reason.startswith("not a developer role: Technical Writer")


def test_title_in_a_hashtag_counts():
    assert f.split_hashtags("#SeniorFrontendEngineer #ReactJS") == "Senior Frontend Engineer React JS"
    post = "We're hiring: #FrontendEngineer 🚀 Remote. React, TypeScript. CV to jobs@acme.com"
    assert check(post).passed


# ---------- internships are kept ----------


@pytest.mark.parametrize(
    "post",
    [
        "We are hiring a Web Developer Intern (React). Remote. Send CV to jobs@acme.io",
        "Hiring: MERN Stack Trainee\nWork from home. Apply: hr@acme.io",
        "Internship opportunity! Hiring interns. Skills: React, Node.js. Remote. Mail hr@acme.io",
        "Hiring: Intern\nStack: Python, Django. Remote. Apply at jobs@acme.io",
        "We're hiring Software Development Interns (React). Remote. Email careers@acme.io",
    ],
)
def test_developer_internships_pass(post):
    result = evaluate(post, allowed_locations=["remote", "work from home"])
    assert result.passed, result.reason


@pytest.mark.parametrize(
    "post, reason",
    [
        ("Hiring: HR Intern. Remote. Mail hr@acme.io", "not a developer role"),
        ("Hiring: Marketing Intern. Python is a plus. Remote. Mail hr@acme.io", "not a developer role"),
        ("Hiring interns for our office. Remote. Mail hr@acme.io", "not a developer role"),
    ],
)
def test_non_developer_internships_are_rejected(post, reason):
    result = evaluate(post, allowed_locations=["remote"])
    assert not result.passed and reason in result.reason


def test_ai_role_intern_alone_lets_the_post_decide():
    assert f.role_problem("Hiring! React and Node.js internship, remote.", role="Intern") is None


@pytest.mark.parametrize(
    "title, expected",
    [
        ("Web Developer Intern", True),
        ("MERN Trainee", True),
        ("React Internship", True),
        ("Frontend Developer", False),
        ("Internal Tools Developer", False),
    ],
)
def test_is_internship(title, expected):
    assert f.is_internship(title) is expected


# ---------- relocation: Bangalore / Hyderabad allowed, other cities still need "remote" ----------

MY_PLACES = [
    "remote",
    "work from home",
    "wfh",
    "srinagar",
    "j&k",
    "bangalore",
    "bengaluru",
    "blr",
    "hyderabad",
    "hyd",
    "secunderabad",
]


@pytest.mark.parametrize("place", ["Bangalore", "Bengaluru", "BLR", "Hyderabad", "Secunderabad"])
def test_bangalore_and_hyderabad_onsite_pass(place):
    r = evaluate(
        f"Hiring: React Developer\nOnsite, {place}. Send CV to jobs@acme.io", allowed_locations=MY_PLACES
    )
    assert r.passed, r.reason


@pytest.mark.parametrize(
    "post, passed",
    [
        ("Hiring: React Developer\nOnsite, Pune. Send CV to jobs@acme.io", False),
        ("Hiring: React Developer\nPune or Remote. Send CV to jobs@acme.io", True),
        ("Hiring: React Developer\nChennai (Hybrid). Send CV to jobs@acme.io", False),
    ],
)
def test_other_cities_still_need_remote(post, passed):
    assert evaluate(post, allowed_locations=MY_PLACES).passed is passed


# ---------- AI titles: full-stack AI is a developer job, pure AI/ML is not ----------


@pytest.mark.parametrize(
    "title",
    [
        "AI Engineer (Full Stack + AI)",
        "AI Full Stack Developer Intern",
        "Full Stack AI Engineer",
        "AI-First Full Stack Engineer",
    ],
)
def test_full_stack_ai_titles_are_developer_roles(title):
    assert f.title_problem(title) is None


@pytest.mark.parametrize(
    "title",
    [
        "AI Engineer",
        "AI/ML Engineer",
        "ML Engineer",
        "Data Scientist",
        "Machine Learning Engineer (Full Stack)",
        "AI Developer",
    ],
)
def test_pure_ai_ml_titles_are_still_rejected(title):
    assert f.title_problem(title).startswith("not a developer role")


# ---------- tags: shown, never a reason to reject ----------

POST_262_LIKE = (
    "WE ARE HIRING - IT FRESHERS. Frontend Developer, React. Rs 10,000 stipend per month during the "
    "3-month training period. 2-year bond applicable. Hybrid, Hyderabad. Apply: career@orange.com"
)


@pytest.mark.parametrize(
    ("text", "tags"),
    [
        (POST_262_LIKE, ["bond", "stipend", "training", "fresher"]),
        ("Unpaid internship for React developers", ["unpaid"]),
        ("Hiring MERN trainees", ["training"]),
        ("React developer, 2 years, Bangalore", []),
        ("James Bond fan? Email bond@acme.com", ["bond"]),  # only the word in the text, not the email
    ],
)
def test_job_tags(text, tags):
    assert f.job_tags(text) == tags


def test_bond_stipend_training_and_fresher_posts_are_kept():
    result = evaluate(POST_262_LIKE, MAX_YEARS_EXPERIENCE=4)
    assert result.passed, result.reason


def test_four_years_is_kept_and_five_is_not():
    four = "Hiring React developer, 4+ years, remote. Apply: hr@acme.com"
    five = four.replace("4+", "5+")
    assert evaluate(four, MAX_YEARS_EXPERIENCE=4).passed
    assert evaluate(five, MAX_YEARS_EXPERIENCE=4).reason == "needs 5+ years (max 4)"
    assert evaluate("Hiring React developer, 3-5 years, remote. hr@acme.com", MAX_YEARS_EXPERIENCE=4).passed


def test_default_max_years_is_4():
    from app.config import Settings

    assert Settings.model_fields["MAX_YEARS_EXPERIENCE"].default == 4
