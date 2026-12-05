"""Rule-based post filters. No AI, no database: every function is pure
(same input -> same output), which makes them easy to test.

These fix the bugs listed in OLD_SYSTEM_REVIEW.md."""

import hashlib
import re
import unicodedata
from dataclasses import dataclass, field

# ---------- emails ----------

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
URL_RE = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)

FILE_ENDINGS = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".pdf")
BLOCKED_EMAIL_PARTS = (
    "example.",
    "domain.com",
    "yourname",
    "your.email",
    "youremail",
    "email.com",
    "test@",
    "noreply",
    "no-reply",
    "donotreply",
    "sentry",
    "wixpress",
)


def normalize_email(email: str) -> str:
    """'  HR@Acme.com. ' -> 'hr@acme.com'"""
    email = email.strip().lower()
    if email.startswith("mailto:"):
        email = email[len("mailto:") :]
    return email.rstrip(".")


def is_valid_email(email: str) -> bool:
    """False for image names, placeholders and system addresses."""
    if not EMAIL_RE.fullmatch(email):
        return False
    if email.endswith(FILE_ENDINGS):
        return False
    return not any(part in email for part in BLOCKED_EMAIL_PARTS)


def extract_emails(text: str) -> list[str]:
    """All valid, normalized, unique emails in the order they appear."""
    found = []
    for raw in EMAIL_RE.findall(text):
        email = normalize_email(raw)
        if is_valid_email(email) and email not in found:
            found.append(email)
    return found


def normalize_text(text: str) -> str:
    """LinkedIn "bold" text (𝗪𝗲𝗯 𝗗𝗲𝘃𝗲𝗹𝗼𝗽𝗲𝗿) uses special Unicode letters that regexes can't see.
    NFKC turns them back into normal letters: 'Web Developer'."""
    return unicodedata.normalize("NFKC", text or "")


def split_hashtags(text: str) -> str:
    """'#SeniorFrontendEngineer' -> 'Senior Frontend Engineer' (so titles in hashtags count)."""
    return re.sub(
        r"#([A-Za-z][A-Za-z0-9]*)", lambda m: re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", m.group(1)), text
    )


def strip_emails_and_urls(text: str) -> str:
    """Remove emails and links so 'jobs@acme.net' doesn't look like '.NET'."""
    text = normalize_text(text)
    return URL_RE.sub(" ", EMAIL_RE.sub(" ", text))


def _has_any(patterns: list[str], text: str, flags=re.IGNORECASE) -> str | None:
    """Return the first regex pattern that matches, or None."""
    for pattern in patterns:
        match = re.search(pattern, text, flags)
        if match:
            return match.group(0)
    return None


# ---------- job seeker vs hiring ----------

SEEKER_PATTERNS = [
    r"\bopen to work\b",
    r"#opentowork\b",
    r"\bi am looking for\b",
    r"\bi'm looking for\b",
    r"\bim looking for\b",
    r"\bseeking new\b",
    r"\blooking for new opportunit",
    r"\bmy resume\b",
    r"\bmy cv\b",
    r"\bhire me\b",
    r"\bi am actively (?:seeking|looking)\b",
]


def is_job_seeker_post(text: str) -> bool:
    """True if the post is written BY someone looking for a job."""
    return _has_any(SEEKER_PATTERNS, text.replace("’", "'")) is not None


HIRING_PATTERNS = [
    r"\bhiring\b",
    r"\bwe(?: are|'re) looking\b",
    r"\bvacanc(?:y|ies)\b",
    r"\bopenings?\b",
    r"\b(?:send|share|drop|mail) (?:your|us your|me your) (?:cv|resume|profile)",
    r"\bapply\b",
    r"\bjoin our team\b",
    r"\bwalk[- ]in\b",
    r"\bimmediate joiners?\b",
]


def has_hiring_signal(text: str) -> bool:
    """Needs a real hiring phrase. 'looking for' / 'opportunity' alone don't count."""
    return _has_any(HIRING_PATTERNS, text.replace("’", "'")) is not None


# ---------- reject words ----------

REJECT_PATTERNS = {
    "senior": r"\bsenior\b",
    "sr.": r"\bsr\b\.?",
    "lead": r"\blead\b",
    "principal": r"\bprincipal\b",
    "architect": r"\barchitect\b",
    "manager": r"\bmanager\b",
    "unpaid": r"\bunpaid\b",
    "sales": r"\bsales\b",
    "c2c": r"\bc2c\b",
    "w2": r"\bw2\b",
    "h1b": r"\bh-?1b\b",
    "usc/gc": r"\busc\s*/\s*gc\b",
    "angular": r"\bangular(?:js)?\b",
    ".net": r"(?<![\w.])(?:asp)?\.net\b|\bdot ?net\b",
}
# Common phrases that contain a reject word but are fine.
HARMLESS_PHRASES = [r"\bhiring manager\b", r"\breporting manager\b"]


def find_reject_word(text: str) -> str | None:
    """The first reject word found (whole words only), or None."""
    clean = strip_emails_and_urls(text)
    for phrase in HARMLESS_PHRASES:
        clean = re.sub(phrase, " ", clean, flags=re.IGNORECASE)
    for word, pattern in REJECT_PATTERNS.items():
        if re.search(pattern, clean, re.IGNORECASE):
            return word
    return None


# ---------- years of experience ----------

_YEARS = r"\s*\+?\s*(?:years?|yrs?)\b(?!\s*(?:ago|old))"
RANGE_RE = re.compile(r"\b(\d{1,2})\s*(?:-|–|to)\s*\d{1,2}" + _YEARS, re.IGNORECASE)
SINGLE_RE = re.compile(r"\b(\d{1,2})" + _YEARS, re.IGNORECASE)
FRESHER_RE = re.compile(r"\bfreshers?\b|\bentry[- ]level\b", re.IGNORECASE)


def min_years_required(text: str) -> int | None:
    """'3-5 years' -> 3, '5+ yrs' -> 5, '2 to 4 years' -> 2, 'freshers' -> 0, nothing -> None.
    If several roles are listed, the smallest number wins (the AI checks again later)."""
    numbers = [int(n) for n in RANGE_RE.findall(text)]
    # Remove ranges first so '3-5 years' doesn't also count as '5 years'.
    numbers += [int(n) for n in SINGLE_RE.findall(RANGE_RE.sub(" ", text))]
    numbers = [n for n in numbers if n <= 40]
    if numbers:
        return min(numbers)
    if FRESHER_RE.search(text):
        return 0
    return None


# ---------- technologies ----------

# Canonical name -> spellings. Bare "express" is left out: "express your interest".
TECH_KEYWORDS = {
    "React": ["react", "reactjs", "react.js"],
    "Next.js": ["next.js", "nextjs"],
    "Node.js": ["node", "nodejs", "node.js"],
    "Express": ["express.js", "expressjs", "express js"],
    "MongoDB": ["mongodb", "mongo db", "mongoose"],
    "MERN": ["mern"],
    "JavaScript": ["javascript"],
    "Django": ["django", "drf"],
    "Python": ["python"],
    # Bare "vue" is NOT here: it's French for "view" ("en vue de") and "Pearson VUE" is an
    # exam centre. Capitalised "Vue" is matched separately (CASE_SENSITIVE_KEYWORDS).
    "Vue.js": ["vuejs", "vue.js", "vue js", "vue3", "vue 3", "vue2", "vue 2", "nuxt", "nuxt.js"],
    "Full Stack": ["full stack", "full-stack", "fullstack"],
    "Frontend": ["frontend", "front-end", "front end"],
    "Backend": ["backend", "back-end", "back end"],
}


def _word_pattern(word: str) -> str:
    # (?<![\w]) and (?![\w]) work like \b but also behave with words ending in "."
    return r"(?<![\w])" + re.escape(word) + r"(?![\w])"


CASE_SENSITIVE_KEYWORDS = {"Vue.js": ["Vue"]}  # "Vue" yes; "vue" / "VUE" no


def detect_technologies(text: str, keywords: dict[str, list[str]] | None = None) -> list[str]:
    """Technologies mentioned as WHOLE words. 'reaction' is not React."""
    custom = keywords is not None
    keywords = keywords or TECH_KEYWORDS
    clean = strip_emails_and_urls(text)
    found = []
    for name, spellings in keywords.items():
        if any(re.search(_word_pattern(s), clean, re.IGNORECASE) for s in spellings) or (
            not custom
            and any(re.search(_word_pattern(s), clean) for s in CASE_SENSITIVE_KEYWORDS.get(name, []))
        ):
            found.append(name)
    return found


# ---------- TEN, location, hash ----------


def is_ten_post(text: str) -> bool:
    """Block 'The Entrepreneurship Network'. 'TEN' is matched CASE-SENSITIVELY,
    so 'we have ten openings' is fine."""
    if re.search(r"\bTEN\b|\bT\.E\.N\b", text):
        return True
    return re.search(r"the entrepreneurship network", text, re.IGNORECASE) is not None


def matches_location(text: str, allowed: list[str]) -> bool:
    """True if the location is OK (see location_problem)."""
    return location_problem(text, allowed) is None


# Places that mean "not remote and not J&K" when the post doesn't say remote.
OTHER_PLACES = [
    # India (cities and states)
    "bangalore",
    "bengaluru",
    "pune",
    "hyderabad",
    "chennai",
    "mumbai",
    "navi mumbai",
    "thane",
    "delhi",
    "new delhi",
    "delhi ncr",
    "ncr",
    "noida",
    "greater noida",
    "gurgaon",
    "gurugram",
    "kolkata",
    "ahmedabad",
    "jaipur",
    "indore",
    "kochi",
    "cochin",
    "chandigarh",
    "mohali",
    "coimbatore",
    "trivandrum",
    "thiruvananthapuram",
    "lucknow",
    "bhubaneswar",
    "nagpur",
    "vadodara",
    "surat",
    "mysore",
    "mysuru",
    "mangalore",
    "visakhapatnam",
    "vizag",
    "bhopal",
    "dehradun",
    "ludhiana",
    "kanpur",
    "patna",
    "ranchi",
    "raipur",
    "guwahati",
    "goa",
    "madurai",
    "nashik",
    "rajkot",
    "vijayawada",
    "haryana",
    "maharashtra",
    "karnataka",
    "tamil nadu",
    "kerala",
    "telangana",
    "gujarat",
    "punjab",
    "rajasthan",
    "west bengal",
    "uttar pradesh",
    # abroad
    "oman",
    "muscat",
    "sohar",
    "ibra",
    "uae",
    "dubai",
    "abu dhabi",
    "sharjah",
    "saudi",
    "ksa",
    "riyadh",
    "jeddah",
    "qatar",
    "doha",
    "kuwait",
    "bahrain",
    "usa",
    "u.s.",
    "united states",
    "uk",
    "united kingdom",
    "london",
    "canada",
    "toronto",
    "germany",
    "berlin",
    "france",
    "paris",
    "netherlands",
    "amsterdam",
    "australia",
    "sydney",
    "singapore",
    "malaysia",
    "vietnam",
    "hanoi",
    "hà nội",
    "ho chi minh",
    "philippines",
    "manila",
    "nigeria",
    "lagos",
    "kenya",
    "egypt",
    "cairo",
    "morocco",
    "casablanca",
    "côte d'ivoire",
    "ivory coast",
    "pakistan",
    "bangladesh",
    "dhaka",
    "sri lanka",
    "nepal",
    "japan",
    "tokyo",
    "ireland",
    "dublin",
    "poland",
    "spain",
    "italy",
    "switzerland",
    "sweden",
    "israel",
    "turkey",
    "south africa",
    "new york",
    "california",
    "texas",
    "san francisco",
]
NOT_REMOTE_RE = re.compile(r"\b(?:no|not|non)[- ]remote\b|\bremote\s+(?:is\s+)?not\b", re.IGNORECASE)


def location_problem(text: str, allowed: list[str]) -> str | None:
    """None = OK. `allowed` = words that make a job OK (remote, wfh, srinagar, j&k...).
    1. an allowed word is mentioned (and not "no remote")  -> OK
    2. another known city/state/country is mentioned       -> rejected: onsite elsewhere
    3. the post doesn't say where                          -> OK here, the AI check decides"""
    if not allowed:
        return None
    clean = strip_emails_and_urls(text)
    clean_no_neg = NOT_REMOTE_RE.sub(" ", clean)
    if any(re.search(_word_pattern(place), clean_no_neg, re.IGNORECASE) for place in allowed):
        return None
    for place in OTHER_PLACES:
        if re.search(_word_pattern(place), clean, re.IGNORECASE):
            return f"onsite outside my locations / not remote: {place}"
    return None


# ---------- is it a SOFTWARE DEVELOPER role on MY stack? ----------

# Words that make a job title a developer title (whole words).
DEV_TITLE_RE = re.compile(
    r"\b(?:developers?|engineers?|sde(?:[- ]?\d)?|programmers?|full[- ]?stack|front[- ]?end|back[- ]?end|"
    r"mern|react(?:\.?js)?|node(?:\.?js)?|python|django|vue(?:\.?js)?|javascript|software)\b",
    re.IGNORECASE,
)

# Titles that are NOT developer jobs, even if the post mentions a tech word.
NON_DEV_TITLE_RE = re.compile(
    r"\b(?:(?:technical |content |copy)?writer|doctor|physician|nurse|gyn(?:a)?ecologist|"
    r"surgeon|dentist|pharmacist|medical|sales|marketing|business development|bde|hr|"
    r"human resources?|recruiter|talent acquisition|accountant|accounts|finance|teacher|tutor|"
    r"trainer|faculty|professor|lecturer|mentor|(?:ui/?ux |graphic |web |product )?designer|"
    r"data entry|customer support|technical support|support (?:engineer|executive|specialist)|"
    r"help ?desk|tester|qa|quality assurance|sdet|test(?:ing)? engineer|automation test(?:er|ing)?|"
    r"devops|sre|site reliability|cloud engineer|infrastructure engineer|data scientist|"
    r"data analyst|(?:ai\s*/\s*ml|ml|machine learning|ai|deep learning|nlp|computer vision|"
    r"prompt|mlops) (?:engineer|developer|specialist|intern)|machine learning|content creator|"
    r"intern(?:ship)? (?:in|for) (?:hr|sales|marketing)|commercial|stagiaire)\b",
    re.IGNORECASE,
)

# Stacks that are not mine. In the TITLE they decide; in the post they decide only if they
# clearly outnumber my stack.
WRONG_STACK_RE = re.compile(
    r"(?<![\w.])(?:java(?!\s*script)(?:\s*/\s*j2ee)?|j2ee|spring boot|\.net|dotnet|asp\.net|c#|"
    r"php|laravel|golang|go(?= developer| engineer)|salesforce|sap|servicenow|android|ios|swift|"
    r"kotlin|flutter|ruby|rails|perl|c\+\+|embedded|iot|mainframe|cobol|unity|unreal|"
    r"wordpress|shopify|magento|drupal|blockchain|solidity|scala|planetpress)(?![\w])",
    re.IGNORECASE,
)
# Concrete technologies of mine: only these can "rescue" a title with a wrong stack
# ("Java + React Full Stack" -> AI decides; "Java Full Stack" -> rejected).
MY_TECH_RE = re.compile(
    r"\b(?:mern|react(?:\.?js)?|next\.?js|node(?:\.?js)?|express(?:\.?js)?|mongodb|python|django|"
    r"fastapi|vue(?:\.?js)?|javascript|typescript)\b",
    re.IGNORECASE,
)
MY_STACK_RE = re.compile(
    r"\b(?:mern|react(?:\.?js)?|next\.?js|node(?:\.?js)?|express(?:\.?js)?|mongodb|python|django|"
    r"fastapi|vue(?:\.?js)?|javascript|typescript|full[- ]?stack|front[- ]?end|back[- ]?end)\b",
    re.IGNORECASE,
)

ROLE_NOUN = (
    r"developer|engineer|sde|programmer|writer|nurse|doctor|gyn(?:a)?ecologist|"
    r"physician|surgeon|designer|analyst|executive|specialist|intern|consultant|"
    r"tester|scientist|accountant|teacher|recruiter|mentor|manager|associate|"
    r"trainer|creator|commercial|stagiaire|trainee|apprentice"
)
# "Hiring: Technical Writer | ...", "Position: Gynecologist", "looking for a React Developer"
TITLE_AFTER_MARKER_RE = re.compile(
    r"(?:hiring(?:\s+for)?|looking\s+for|seeking|opening\s+for|vacancy(?:\s+for)?|position|"
    r"role|job\s+title|designation|title)\s*[:\-–|]*\s*(?:an?\s+|the\s+)?"
    r"(?:(?:experienced|talented|skilled|passionate|motivated)\s+)?"
    r"(?P<title>[^\n,.;:!|()\[\]]{2,70}?)\s*(?=[\n,.;:!|()\[\]]|\s[-–]\s|\s(?:at|with|in|to|for|who)\s|$)",
    re.IGNORECASE,
)


# With no clear title, the post itself must ask for a developer (tech words alone aren't enough:
# "Knowledge of Python is a plus" could be any job).
DEV_ROLE_WORD_RE = re.compile(r"\b(?:developers?|engineers?|sde(?:[- ]?\d)?|programmers?)\b", re.IGNORECASE)


# Internships and trainee roles are KEPT (the candidate applies with 2+ years of experience).
# A bare "Intern" / "Trainees" title says nothing about the job, so the rest of the post decides.
INTERNSHIP_RE = re.compile(r"\b(?:intern(?:s|ship|ships)?|trainees?|apprentice(?:s|ship)?)\b", re.IGNORECASE)
GENERIC_INTERN_TITLE_RE = re.compile(
    r"^(?:(?:we(?:'| a)re\s+)?(?:now\s+)?hiring(?:\s+for)?\s*[:\-–|]?\s*(?:an?\s+)?)?"
    r"(?:(?:paid|remote|summer|winter|tech|technical|it|full[- ]time)\s+)*"
    r"(?:intern(?:s|ship|ships)?|trainees?|apprentices?)(?:\s+(?:position|role|opening)s?)?$",
    re.IGNORECASE,
)


def is_internship(text: str | None) -> bool:
    """True for "Web Developer Intern", "MERN Trainee", "Internship - React"..."""
    return bool(text and INTERNSHIP_RE.search(normalize_text(text)))


def _strip_emoji(text: str) -> str:
    return re.sub(r"[^\w\s&/+#.,:;!?()|\[\]'’\-–]", " ", text)


def find_titles(text: str) -> list[str]:
    """Job titles in the post: phrases after "hiring / position / looking for ..." and short
    lines that contain a role word ("📢 React Developer – Remote")."""
    clean = _strip_emoji(split_hashtags(strip_emails_and_urls(text)))
    titles = []
    for match in TITLE_AFTER_MARKER_RE.finditer(clean):
        # "React Developer and QA Tester" -> two titles, each judged on its own
        for title in re.split(
            r"\s+(?:and|&|or)\s+", " ".join(match.group("title").split()), flags=re.IGNORECASE
        ):
            if re.search(rf"\b(?:{ROLE_NOUN})s?\b", title, re.IGNORECASE):
                titles.append(title)
    for line in clean.splitlines()[:8]:
        line = " ".join(line.split())
        # singular only: "React Developer" is a title, "work with React developers" is not
        if 3 <= len(line) <= 70 and re.search(rf"\b(?:{ROLE_NOUN})\b", line, re.IGNORECASE):
            titles.append(line)
    return list(dict.fromkeys(titles))


FULL_STACK_RE = re.compile(r"\bfull[- ]?stack\b", re.IGNORECASE)
ML_WORDS_RE = re.compile(
    r"\b(?:ml|machine learning|data scien\w*|deep learning|mlops|nlp|computer vision)\b", re.IGNORECASE
)


def non_developer_word(title: str) -> str | None:
    """The word that makes this title a non-developer job ("Technical Writer" -> "Technical Writer"),
    or None. "AI Engineer (Full Stack + AI)" / "AI Full Stack Developer" are full-stack jobs
    (like the Job Agent LLM work), so their "AI" doesn't count; "AI/ML Engineer",
    "ML Engineer", "Data Scientist" and a plain "AI Engineer" still do."""
    check = title
    if FULL_STACK_RE.search(title) and not ML_WORDS_RE.search(title):
        check = re.sub(r"\bai\b", " ", title, flags=re.IGNORECASE)
    match = NON_DEV_TITLE_RE.search(check)
    return match.group(0).strip() if match else None


def title_problem(title: str) -> str | None:
    """None if this title is a developer role on my stack, else why not."""
    non_dev = non_developer_word(title)
    if non_dev:
        return f"not a developer role: {title} ({non_dev})"
    wrong = WRONG_STACK_RE.search(title)
    if wrong and not MY_TECH_RE.search(title):
        return f"wrong stack: {title} ({wrong.group(0)})"
    if not DEV_TITLE_RE.search(title):
        return f"not a developer role: {title}"
    return None


def role_problem(text: str, role: str | None = None) -> str | None:
    """None if the post (or the AI-extracted `role`) is a developer job on my stack.
    - a developer title on my stack anywhere -> OK (a post may list several roles)
    - only non-developer / wrong-stack titles -> rejected with the first title
    - no clear title: no developer word at all -> rejected;
      wrong stack clearly outnumbers my stack -> rejected"""
    text = normalize_text(text)
    role = normalize_text(role) if role else None
    if role and GENERIC_INTERN_TITLE_RE.match(role.strip()):
        role = None  # "Intern" alone: let the post decide
    titles = ([role] if role else []) + [
        t for t in find_titles(text) if not GENERIC_INTERN_TITLE_RE.match(t.strip(" -–|"))
    ]
    problems = [title_problem(t) for t in titles]
    if role and problems[0]:
        return problems[0]  # the AI read the title: trust it
    ok_titles = [t for t, p in zip(titles, problems) if p is None]
    if any(MY_TECH_RE.search(t) for t in ok_titles):
        return None  # e.g. "React Developer": clearly mine
    if not ok_titles and problems:
        return problems[0]
    clean = strip_emails_and_urls(text)
    # "Hiring interns! Skills: React, Node" has no "developer" word but is clearly a dev internship
    dev_internship = INTERNSHIP_RE.search(clean) and MY_TECH_RE.search(clean)
    if not ok_titles and not DEV_ROLE_WORD_RE.search(clean) and not dev_internship:
        return "not a developer role (no developer title in the post)"
    # A generic title ("Developers", "Software Engineer") or none: is the stack mostly not mine?
    wrong = WRONG_STACK_RE.findall(clean)
    mine = MY_STACK_RE.findall(clean)
    if len(wrong) >= 3 and len(wrong) > 2 * len(mine):
        return f"wrong stack: mostly {wrong[0]}"
    return None


def text_hash(text: str) -> str:
    """sha256 of the normalized first 300 characters, used to spot duplicate posts."""
    normalized = " ".join(text.lower().split())[:300]
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


# ---------- everything together ----------


@dataclass
class FilterResult:
    passed: bool
    reason: str | None
    email: str | None
    technologies: list[str] = field(default_factory=list)
    min_years: int | None = None


def evaluate_post(text: str, settings, extra_text: str = "") -> FilterResult:
    """Run every check in a fixed order. The first failing check gives the reason.

    `settings` needs MAX_YEARS_EXPERIENCE and allowed_locations.
    `extra_text` is the author name + headline (only used for the TEN check)."""
    text, extra_text = normalize_text(text), normalize_text(extra_text)  # bold Unicode -> plain
    emails = extract_emails(text)
    email = emails[0] if emails else None
    techs = detect_technologies(text)
    years = min_years_required(text)

    def reject(reason: str) -> FilterResult:
        return FilterResult(False, reason, email, techs, years)

    if email is None:
        return reject("no valid email")
    if is_job_seeker_post(text):
        return reject("job seeker post")
    if is_ten_post(f"{extra_text} {text}"):
        return reject("TEN post")
    word = find_reject_word(text)
    if word:
        return reject(f"reject word: {word}")
    if years is not None and years > settings.MAX_YEARS_EXPERIENCE:
        return reject(f"needs {years}+ years (max {settings.MAX_YEARS_EXPERIENCE})")
    if not has_hiring_signal(text):
        return reject("no hiring signal")
    role = role_problem(text)
    if role:
        return reject(role)
    if not techs:
        return reject("no matching technology")
    place = location_problem(text, settings.allowed_locations)
    if place:
        return reject(place)
    return FilterResult(True, None, email, techs, years)
