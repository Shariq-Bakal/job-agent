"""Rule-based post filters: pure functions, no AI and no database.

Every regex is compiled once at import. evaluate_post() runs on every scraped post,
so per-call compiling (or re-escaping keyword lists) would dominate its cost.
"""

import hashlib
import re
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Protocol

# ---------- text clean-up ----------

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
URL_RE = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
HASHTAG_RE = re.compile(r"#([A-Za-z][A-Za-z0-9]*)")
CAMEL_CASE_GAP_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
EMOJI_RE = re.compile(r"[^\w\s&/+#.,:;!?()|\[\]'’\-–]")

FILE_ENDINGS = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".pdf")
BLOCKED_EMAIL_PARTS = (
    "example.", "domain.com", "yourname", "your.email", "youremail", "email.com",
    "test@", "noreply", "no-reply", "donotreply", "sentry", "wixpress",
)  # fmt: skip


def normalize_email(email: str) -> str:
    """Lower-case and strip 'mailto:' and a trailing dot."""
    email = email.strip().lower().removeprefix("mailto:")
    return email.rstrip(".")


def is_valid_email(email: str) -> bool:
    """False for image names, placeholders and system addresses."""
    if not EMAIL_RE.fullmatch(email) or email.endswith(FILE_ENDINGS):
        return False
    return not any(part in email for part in BLOCKED_EMAIL_PARTS)


def extract_emails(text: str) -> list[str]:
    """Valid, normalized, unique emails in the order they appear."""
    normalized = (normalize_email(raw) for raw in EMAIL_RE.findall(text))
    return list(dict.fromkeys(email for email in normalized if is_valid_email(email)))


def normalize_text(text: str | None) -> str:
    """Turn LinkedIn "bold" Unicode letters (𝗪𝗲𝗯) back into plain letters."""
    return unicodedata.normalize("NFKC", text or "")


def split_hashtags(text: str) -> str:
    """'#FrontendEngineer' -> 'Frontend Engineer', so titles inside hashtags count."""
    return HASHTAG_RE.sub(lambda m: CAMEL_CASE_GAP_RE.sub(" ", m.group(1)), text)


def strip_emails_and_urls(text: str) -> str:
    """Remove emails and links, so 'jobs@acme.net' doesn't read as '.NET'."""
    return URL_RE.sub(" ", EMAIL_RE.sub(" ", normalize_text(text)))


def _word_pattern(word: str) -> str:
    # Like \b, but also correct for words that end in "." ("node.js", "u.s.").
    return r"(?<![\w])" + re.escape(word) + r"(?![\w])"


def _any_word_re(words: tuple[str, ...], flags: int = re.IGNORECASE) -> re.Pattern[str]:
    return re.compile("|".join(_word_pattern(w) for w in words), flags)


def _mentions(words: tuple[str, ...], lowered: str) -> bool:
    # A substring test is ~6x cheaper than the whole-word regex, so the regex only runs
    # for words that actually appear in the post.
    return any(word.lower() in lowered for word in words)


# ---------- job seeker vs hiring ----------

# Every seeker pattern contains one of these words, so posts without them skip the regex.
SEEKER_WORDS = ("open to work", "opentowork", "looking for", "seeking new", "my resume", "my cv",
                "hire me", "actively")  # fmt: skip
SEEKER_RE = re.compile(
    r"\bopen to work\b|#opentowork\b|\bi am looking for\b|\bi'm looking for\b|\bim looking for\b|"
    r"\bseeking new\b|\blooking for new opportunit|\bmy resume\b|\bmy cv\b|\bhire me\b|"
    r"\bi am actively (?:seeking|looking)\b",
    re.IGNORECASE,
)
# "looking for" or "opportunity" alone are not hiring phrases.
HIRING_RE = re.compile(
    r"\bhiring\b|\bwe(?: are|'re) looking\b|\bvacanc(?:y|ies)\b|\bopenings?\b|"
    r"\b(?:send|share|drop|mail) (?:your|us your|me your) (?:cv|resume|profile)|\bapply\b|"
    r"\bjoin our team\b|\bwalk[- ]in\b|\bimmediate joiners?\b",
    re.IGNORECASE,
)


def is_job_seeker_post(text: str) -> bool:
    """True if the post is written BY someone looking for a job."""
    text = text.replace("’", "'")
    return _mentions(SEEKER_WORDS, text.lower()) and SEEKER_RE.search(text) is not None


def has_hiring_signal(text: str) -> bool:
    """True if the post contains a real hiring phrase."""
    return HIRING_RE.search(text.replace("’", "'")) is not None


# ---------- reject words ----------

# Checked in this order; the first match is the reason shown to the user.
# (word, substrings the pattern can't match without, whole-word pattern)
REJECT_WORDS = [
    (word, needles, re.compile(pattern, re.IGNORECASE))
    for word, needles, pattern in [
        ("senior", ("senior",), r"\bsenior\b"),
        ("sr.", ("sr",), r"\bsr\b\.?"),
        ("lead", ("lead",), r"\blead\b"),
        ("principal", ("principal",), r"\bprincipal\b"),
        ("architect", ("architect",), r"\barchitect\b"),
        ("manager", ("manager",), r"\bmanager\b"),
        ("sales", ("sales",), r"\bsales\b"),
        ("c2c", ("c2c",), r"\bc2c\b"),
        ("w2", ("w2",), r"\bw2\b"),
        ("h1b", ("h1b", "h-1b"), r"\bh-?1b\b"),
        ("usc/gc", ("usc",), r"\busc\s*/\s*gc\b"),
        ("angular", ("angular",), r"\bangular(?:js)?\b"),
        (".net", (".net", "dot net", "dotnet"), r"(?<![\w.])(?:asp)?\.net\b|\bdot ?net\b"),
    ]
]
# Phrases that contain a reject word but are fine.
HARMLESS_PHRASES_RE = re.compile(r"\bhiring manager\b|\breporting manager\b", re.IGNORECASE)


def find_reject_word(text: str) -> str | None:
    """The first reject word found (whole words only), or None."""
    clean = HARMLESS_PHRASES_RE.sub(" ", strip_emails_and_urls(text))
    lowered = clean.lower()
    return next(
        (
            word
            for word, needles, pattern in REJECT_WORDS
            if _mentions(needles, lowered) and pattern.search(clean)
        ),
        None,
    )


# ---------- years of experience ----------

_YEARS = r"\s*\+?\s*(?:years?|yrs?)\b(?!\s*(?:ago|old))"
RANGE_RE = re.compile(r"\b(\d{1,2})\s*(?:-|–|to)\s*\d{1,2}" + _YEARS, re.IGNORECASE)
SINGLE_RE = re.compile(r"\b(\d{1,2})" + _YEARS, re.IGNORECASE)
FRESHER_RE = re.compile(r"\bfreshers?\b|\bentry[- ]level\b", re.IGNORECASE)
MAX_PLAUSIBLE_YEARS = 40  # "100 years of history" is not an experience requirement


def min_years_required(text: str) -> int | None:
    """'3-5 years' -> 3, '5+ yrs' -> 5, 'freshers' -> 0, nothing -> None (smallest wins)."""
    lowered = text.lower()
    if "yr" not in lowered and "year" not in lowered:  # both patterns need one of these
        return 0 if FRESHER_RE.search(text) else None
    numbers = [int(n) for n in RANGE_RE.findall(text)]
    # Remove the ranges first, so '3-5 years' doesn't also count as '5 years'.
    numbers += [int(n) for n in SINGLE_RE.findall(RANGE_RE.sub(" ", text))]
    numbers = [n for n in numbers if n <= MAX_PLAUSIBLE_YEARS]
    if numbers:
        return min(numbers)
    return 0 if FRESHER_RE.search(text) else None


# ---------- tags: shown on the Dashboard, never a reason to reject ----------

# Any developer job is kept, whatever it pays. These words only tell me what to look at.
JOB_TAG_PATTERNS = {
    "bond": re.compile(r"\bbond\b|\bservice agreement\b", re.IGNORECASE),
    "stipend": re.compile(r"\bstipend\b", re.IGNORECASE),
    "training": re.compile(
        r"\btraining (?:period|program(?:me)?)\b|\bpaid training\b|\btrainees?\b", re.IGNORECASE
    ),
    "unpaid": re.compile(r"\bunpaid\b", re.IGNORECASE),
    "fresher": FRESHER_RE,
}


def job_tags(text: str) -> list[str]:
    """['bond', 'stipend', 'training', ...] found in the post, in this fixed order."""
    clean = strip_emails_and_urls(text or "")
    return [tag for tag, pattern in JOB_TAG_PATTERNS.items() if pattern.search(clean)]


def tags_text(text: str) -> str | None:
    """job_tags as the Job.tags column stores them: "bond, stipend" (None if there are none)."""
    return ", ".join(job_tags(text)) or None


# ---------- technologies ----------

# Canonical name -> spellings. Bare "express" is left out ("express your interest"), and bare
# "vue" too: it is French for "view" and "Pearson VUE" is an exam centre. A capitalised "Vue"
# is matched case-sensitively instead.
TECH_KEYWORDS = {
    "React": ("react", "reactjs", "react.js"),
    "Next.js": ("next.js", "nextjs"),
    "Node.js": ("node", "nodejs", "node.js"),
    "Express": ("express.js", "expressjs", "express js"),
    "MongoDB": ("mongodb", "mongo db", "mongoose"),
    "MERN": ("mern",),
    "JavaScript": ("javascript",),
    "Django": ("django", "drf"),
    "Python": ("python",),
    "Vue.js": ("vuejs", "vue.js", "vue js", "vue3", "vue 3", "vue2", "vue 2", "nuxt", "nuxt.js"),
    "Full Stack": ("full stack", "full-stack", "fullstack"),
    "Frontend": ("frontend", "front-end", "front end"),
    "Backend": ("backend", "back-end", "back end"),
}
CASE_SENSITIVE_KEYWORDS = {"Vue.js": ("Vue",)}
TECH_PATTERNS = [
    (name, spellings, _any_word_re(spellings), CASE_SENSITIVE_KEYWORDS.get(name, ()))
    for name, spellings in TECH_KEYWORDS.items()
]
EXACT_CASE_PATTERNS = {
    word: _any_word_re((word,), 0) for words in CASE_SENSITIVE_KEYWORDS.values() for word in words
}


def detect_technologies(text: str) -> list[str]:
    """Technologies mentioned as whole words ('reaction' is not React)."""
    clean = strip_emails_and_urls(text)
    lowered = clean.lower()
    return [
        name
        for name, spellings, pattern, exact_case in TECH_PATTERNS
        if (_mentions(spellings, lowered) and pattern.search(clean))
        or any(word in clean and EXACT_CASE_PATTERNS[word].search(clean) for word in exact_case)
    ]


# ---------- TEN posts ----------

TEN_ACRONYM_RE = re.compile(r"\bTEN\b|\bT\.E\.N\b")  # case-sensitive: "ten openings" is fine
TEN_NAME_RE = re.compile(r"the entrepreneurship network", re.IGNORECASE)


def is_ten_post(text: str) -> bool:
    """True for posts from 'The Entrepreneurship Network'."""
    return bool(TEN_ACRONYM_RE.search(text) or TEN_NAME_RE.search(text))


# ---------- location ----------

# Places that mean "onsite somewhere I won't work" when the post doesn't say remote.
# Order matters: the first one found is the reason shown.
OTHER_PLACES = (
    # India
    "bangalore", "bengaluru", "pune", "hyderabad", "chennai", "mumbai", "navi mumbai", "thane",
    "delhi", "new delhi", "delhi ncr", "ncr", "noida", "greater noida", "gurgaon", "gurugram",
    "kolkata", "ahmedabad", "jaipur", "indore", "kochi", "cochin", "chandigarh", "mohali",
    "coimbatore", "trivandrum", "thiruvananthapuram", "lucknow", "bhubaneswar", "nagpur",
    "vadodara", "surat", "mysore", "mysuru", "mangalore", "visakhapatnam", "vizag", "bhopal",
    "dehradun", "ludhiana", "kanpur", "patna", "ranchi", "raipur", "guwahati", "goa", "madurai",
    "nashik", "rajkot", "vijayawada", "haryana", "maharashtra", "karnataka", "tamil nadu",
    "kerala", "telangana", "gujarat", "punjab", "rajasthan", "west bengal", "uttar pradesh",
    # abroad
    "oman", "muscat", "sohar", "ibra", "uae", "dubai", "abu dhabi", "sharjah", "saudi", "ksa",
    "riyadh", "jeddah", "qatar", "doha", "kuwait", "bahrain", "usa", "u.s.", "united states",
    "uk", "united kingdom", "london", "canada", "toronto", "germany", "berlin", "france", "paris",
    "netherlands", "amsterdam", "australia", "sydney", "singapore", "malaysia", "vietnam",
    "hanoi", "hà nội", "ho chi minh", "philippines", "manila", "nigeria", "lagos", "kenya",
    "egypt", "cairo", "morocco", "casablanca", "côte d'ivoire", "ivory coast", "pakistan",
    "bangladesh", "dhaka", "sri lanka", "nepal", "japan", "tokyo", "ireland", "dublin", "poland",
    "spain", "italy", "switzerland", "sweden", "israel", "turkey", "south africa", "new york",
    "california", "texas", "san francisco",
)  # fmt: skip
OTHER_PLACE_PATTERNS = [(place, _any_word_re((place,))) for place in OTHER_PLACES]
NOT_REMOTE_RE = re.compile(r"\b(?:no|not|non)[- ]remote\b|\bremote\s+(?:is\s+)?not\b", re.IGNORECASE)


@lru_cache(maxsize=8)
def _allowed_places_re(allowed: tuple[str, ...]) -> re.Pattern[str]:
    # Cached per ALLOWED_LOCATIONS value: one compile for all posts, not one per post.
    return _any_word_re(allowed)


def allowed_place_found(text: str, allowed: list[str]) -> bool:
    """True if the post names one of MY places ("hyderabad", "remote"...), not negated
    ("not remote" doesn't count). Then the location is settled by the rules, not the AI."""
    if not allowed:
        return False
    without_negations = NOT_REMOTE_RE.sub(" ", strip_emails_and_urls(text))
    words = tuple(allowed)
    return _mentions(words, without_negations.lower()) and bool(
        _allowed_places_re(words).search(without_negations)
    )


def location_problem(text: str, allowed: list[str]) -> str | None:
    """None if the location is OK, else the reason.

    An allowed word (remote, srinagar...) makes it OK; another known place makes it onsite
    elsewhere; a post that doesn't say where is left to the AI check.
    """
    if not allowed or allowed_place_found(text, allowed):
        return None
    clean = strip_emails_and_urls(text)
    lowered = clean.lower()
    for place, pattern in OTHER_PLACE_PATTERNS:
        if place in lowered and pattern.search(clean):
            return f"onsite outside my locations / not remote: {place}"
    return None


# ---------- is it a software developer role on my stack? ----------

DEV_TITLE_RE = re.compile(
    r"\b(?:developers?|engineers?|sde(?:[- ]?\d)?|programmers?|full[- ]?stack|front[- ]?end|back[- ]?end|"
    r"mern|react(?:\.?js)?|node(?:\.?js)?|python|django|vue(?:\.?js)?|javascript|software)\b",
    re.IGNORECASE,
)
# Titles that are not developer jobs, even when the post mentions a tech word.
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
# Stacks that are not mine. In a title they decide; in the post body only when they
# clearly outnumber my stack.
WRONG_STACK_RE = re.compile(
    r"(?<![\w.])(?:java(?!\s*script)(?:\s*/\s*j2ee)?|j2ee|spring boot|\.net|dotnet|asp\.net|c#|"
    r"php|laravel|golang|go(?= developer| engineer)|salesforce|sap|servicenow|android|ios|swift|"
    r"kotlin|flutter|ruby|rails|perl|c\+\+|embedded|iot|mainframe|cobol|unity|unreal|"
    r"wordpress|shopify|magento|drupal|blockchain|solidity|scala|planetpress)(?![\w])",
    re.IGNORECASE,
)
# Only concrete technologies can rescue a wrong-stack title: "Java + React Full Stack" goes to
# the AI, "Java Full Stack" is rejected.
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
WRONG_STACK_MIN_MENTIONS = 3  # a post body counts as "wrong stack" from 3 mentions...
WRONG_STACK_RATIO = 2  # ...that outnumber my stack's mentions 2 to 1

ROLE_NOUNS = (
    r"developer|engineer|sde|programmer|writer|nurse|doctor|gyn(?:a)?ecologist|"
    r"physician|surgeon|designer|analyst|executive|specialist|intern|consultant|"
    r"tester|scientist|accountant|teacher|recruiter|mentor|manager|associate|"
    r"trainer|creator|commercial|stagiaire|trainee|apprentice"
)
ROLE_NOUN_RE = re.compile(rf"\b(?:{ROLE_NOUNS})\b", re.IGNORECASE)
ROLE_NOUN_PLURAL_RE = re.compile(rf"\b(?:{ROLE_NOUNS})s?\b", re.IGNORECASE)
# "Hiring: Technical Writer | ...", "Position: Gynecologist", "looking for a React Developer"
TITLE_AFTER_MARKER_RE = re.compile(
    r"(?:hiring(?:\s+for)?|looking\s+for|seeking|opening\s+for|vacancy(?:\s+for)?|position|"
    r"role|job\s+title|designation|title)\s*[:\-–|]*\s*(?:an?\s+|the\s+)?"
    r"(?:(?:experienced|talented|skilled|passionate|motivated)\s+)?"
    r"(?P<title>[^\n,.;:!|()\[\]]{2,70}?)\s*(?=[\n,.;:!|()\[\]]|\s[-–]\s|\s(?:at|with|in|to|for|who)\s|$)",
    re.IGNORECASE,
)
TITLE_JOINER_RE = re.compile(r"\s+(?:and|&|or)\s+", re.IGNORECASE)
TITLE_LINES = 8  # a title written as its own line is near the top of the post
TITLE_LINE_LENGTH = range(3, 71)

# Without a clear title, the post must at least ask for a developer: "Knowledge of Python
# is a plus" could be any job.
DEV_ROLE_WORD_RE = re.compile(r"\b(?:developers?|engineers?|sde(?:[- ]?\d)?|programmers?)\b", re.IGNORECASE)

# Internships are kept (the candidate applies with 2+ years of experience). A bare "Intern"
# title says nothing about the job, so the rest of the post decides.
INTERNSHIP_RE = re.compile(r"\b(?:intern(?:s|ship|ships)?|trainees?|apprentice(?:s|ship)?)\b", re.IGNORECASE)
GENERIC_INTERN_TITLE_RE = re.compile(
    r"^(?:(?:we(?:'| a)re\s+)?(?:now\s+)?hiring(?:\s+for)?\s*[:\-–|]?\s*(?:an?\s+)?)?"
    r"(?:(?:paid|remote|summer|winter|tech|technical|it|full[- ]time)\s+)*"
    r"(?:intern(?:s|ship|ships)?|trainees?|apprentices?)(?:\s+(?:position|role|opening)s?)?$",
    re.IGNORECASE,
)

# "AI Engineer (Full Stack + AI)" is a full-stack job; "AI/ML Engineer" and "Data Scientist" are not.
FULL_STACK_RE = re.compile(r"\bfull[- ]?stack\b", re.IGNORECASE)
ML_WORDS_RE = re.compile(
    r"\b(?:ml|machine learning|data scien\w*|deep learning|mlops|nlp|computer vision)\b", re.IGNORECASE
)
AI_WORD_RE = re.compile(r"\bai\b", re.IGNORECASE)


def is_internship(text: str | None) -> bool:
    """True for 'Web Developer Intern', 'MERN Trainee', 'Internship - React'."""
    return bool(text and INTERNSHIP_RE.search(normalize_text(text)))


def find_titles(text: str) -> list[str]:
    """Job titles: phrases after 'hiring / position / looking for' and short role lines."""
    clean = EMOJI_RE.sub(" ", split_hashtags(strip_emails_and_urls(text)))
    titles = []
    for match in TITLE_AFTER_MARKER_RE.finditer(clean):
        # "React Developer and QA Tester" is two titles, each judged on its own.
        for title in TITLE_JOINER_RE.split(" ".join(match.group("title").split())):
            if ROLE_NOUN_PLURAL_RE.search(title):
                titles.append(title)
    for line in clean.splitlines()[:TITLE_LINES]:
        line = " ".join(line.split())
        # Singular only: "React Developer" is a title, "work with React developers" is not.
        if len(line) in TITLE_LINE_LENGTH and ROLE_NOUN_RE.search(line):
            titles.append(line)
    return list(dict.fromkeys(titles))


def non_developer_word(title: str) -> str | None:
    """The words that make this title a non-developer job, or None."""
    check = title
    if FULL_STACK_RE.search(title) and not ML_WORDS_RE.search(title):
        check = AI_WORD_RE.sub(" ", title)
    match = NON_DEV_TITLE_RE.search(check)
    return match.group(0).strip() if match else None


def title_problem(title: str) -> str | None:
    """None if the title is a developer role on my stack, else the reason."""
    non_dev = non_developer_word(title)
    if non_dev:
        return f"not a developer role: {title} ({non_dev})"
    wrong = WRONG_STACK_RE.search(title)
    if wrong and not MY_TECH_RE.search(title):
        return f"wrong stack: {title} ({wrong.group(0)})"
    if not DEV_TITLE_RE.search(title):
        return f"not a developer role: {title}"
    return None


def _is_generic_intern_title(title: str) -> bool:
    return GENERIC_INTERN_TITLE_RE.match(title.strip().strip(" -–|")) is not None


def role_problem(text: str, role: str | None = None) -> str | None:
    """None if the post (or the AI-extracted role) is a developer job on my stack."""
    text = normalize_text(text)
    role = normalize_text(role) if role and not _is_generic_intern_title(normalize_text(role)) else None
    titles = ([role] if role else []) + [t for t in find_titles(text) if not _is_generic_intern_title(t)]
    problems = [title_problem(t) for t in titles]
    if role and problems[0]:
        return problems[0]  # the AI read the real title: trust it
    ok_titles = [t for t, problem in zip(titles, problems, strict=True) if problem is None]
    if any(MY_TECH_RE.search(t) for t in ok_titles):
        return None
    if not ok_titles and problems:
        return problems[0]  # every title found is a wrong one
    clean = strip_emails_and_urls(text)
    # "Hiring interns! Skills: React, Node" has no "developer" word but is a dev internship.
    dev_internship = INTERNSHIP_RE.search(clean) and MY_TECH_RE.search(clean)
    if not ok_titles and not DEV_ROLE_WORD_RE.search(clean) and not dev_internship:
        return "not a developer role (no developer title in the post)"
    wrong = WRONG_STACK_RE.findall(clean)
    mine = MY_STACK_RE.findall(clean)
    if len(wrong) >= WRONG_STACK_MIN_MENTIONS and len(wrong) > WRONG_STACK_RATIO * len(mine):
        return f"wrong stack: mostly {wrong[0]}"
    return None


# ---------- duplicates ----------

HASH_PREFIX_CHARS = 300  # reposts often add a different ending; the start stays the same


def text_hash(text: str) -> str:
    """sha256 of the normalized start of a post, used to spot duplicate posts."""
    normalized = " ".join(text.lower().split())[:HASH_PREFIX_CHARS]
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


# ---------- everything together ----------


class FilterSettings(Protocol):
    MAX_YEARS_EXPERIENCE: int
    GULF_MODE: bool

    @property
    def allowed_locations(self) -> list[str]: ...


@dataclass
class FilterResult:
    passed: bool
    reason: str | None
    email: str | None
    technologies: list[str] = field(default_factory=list)
    min_years: int | None = None
    country: str | None = None  # "UAE", "Saudi Arabia", "Qatar" for a Gulf job (Gulf mode)
    tier: int | None = None  # Gulf jobs: 1 developer, 2 IT, 3 office computer work
    tags: list[str] = field(default_factory=list)  # "check carefully: ...", "family visa OK"


def evaluate_post(text: str, settings: FilterSettings, extra_text: str = "") -> FilterResult:
    """Run every check in a fixed order; the first failing check is the reason.

    extra_text is the author name and headline, used only for the TEN check.
    A post for an onsite job in the Gulf (GULF_MODE) gets the Gulf rules instead of "developer
    on my stack": any computer job (see app/gulf.py). The scam check runs for every post.
    """
    from app import gulf, scam  # here, not at the top: both modules use helpers from this one

    text, extra_text = normalize_text(text), normalize_text(extra_text)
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
    if scam_reason := scam.reject_reason(text):
        return reject(scam_reason)
    if word := find_reject_word(text):
        return reject(f"reject word: {word}")
    if years is not None and years > settings.MAX_YEARS_EXPERIENCE:
        return reject(f"needs {years}+ years (max {settings.MAX_YEARS_EXPERIENCE})")
    if not has_hiring_signal(text):
        return reject("no hiring signal")
    india = allowed_place_found(text, settings.allowed_locations)
    country = (
        gulf.gulf_country(text) if settings.GULF_MODE and not india and gulf.is_gulf_onsite(text) else None
    )
    if country:
        if problem := gulf.gulf_role_problem(None, text):
            return reject(problem)
        tags = [t for t in [gulf.salary_tag(text, country)] if t] + scam.warnings(text, "-", email)
        return FilterResult(True, None, email, techs, years, country, gulf.gulf_tier(None, text), tags)
    if problem := role_problem(text):
        return reject(problem)
    if not techs:
        return reject("no matching technology")
    if place := location_problem(text, settings.allowed_locations):
        return reject(place)
    return FilterResult(True, None, email, techs, years, tags=scam.warnings(text, "-", email))
