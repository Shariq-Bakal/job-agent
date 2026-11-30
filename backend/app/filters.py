"""Rule-based post filters. No AI, no database: every function is pure
(same input -> same output), which makes them easy to test.

These fix the bugs listed in OLD_SYSTEM_REVIEW.md."""
import hashlib
import re
from dataclasses import dataclass, field

# ---------- emails ----------

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
URL_RE = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)

FILE_ENDINGS = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".pdf")
BLOCKED_EMAIL_PARTS = (
    "example.", "domain.com", "yourname", "your.email", "youremail", "email.com",
    "test@", "noreply", "no-reply", "donotreply", "sentry", "wixpress",
)


def normalize_email(email: str) -> str:
    """'  HR@Acme.com. ' -> 'hr@acme.com'"""
    email = email.strip().lower()
    if email.startswith("mailto:"):
        email = email[len("mailto:"):]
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


def strip_emails_and_urls(text: str) -> str:
    """Remove emails and links so 'jobs@acme.net' doesn't look like '.NET'."""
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
    r"\bopen to work\b", r"#opentowork\b", r"\bi am looking for\b", r"\bi'm looking for\b",
    r"\bim looking for\b", r"\bseeking new\b", r"\blooking for new opportunit",
    r"\bmy resume\b", r"\bmy cv\b", r"\bhire me\b", r"\bi am actively (?:seeking|looking)\b",
]


def is_job_seeker_post(text: str) -> bool:
    """True if the post is written BY someone looking for a job."""
    return _has_any(SEEKER_PATTERNS, text.replace("’", "'")) is not None


HIRING_PATTERNS = [
    r"\bhiring\b", r"\bwe(?: are|'re) looking\b", r"\bvacanc(?:y|ies)\b", r"\bopenings?\b",
    r"\b(?:send|share|drop|mail) (?:your|us your|me your) (?:cv|resume|profile)",
    r"\bapply\b", r"\bjoin our team\b", r"\bwalk[- ]in\b", r"\bimmediate joiners?\b",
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
    "Vue.js": ["vue", "vuejs", "vue.js"],
    "Full Stack": ["full stack", "full-stack", "fullstack"],
    "Frontend": ["frontend", "front-end", "front end"],
    "Backend": ["backend", "back-end", "back end"],
}


def _word_pattern(word: str) -> str:
    # (?<![\w]) and (?![\w]) work like \b but also behave with words ending in "."
    return r"(?<![\w])" + re.escape(word) + r"(?![\w])"


def detect_technologies(text: str, keywords: dict[str, list[str]] | None = None) -> list[str]:
    """Technologies mentioned as WHOLE words. 'reaction' is not React."""
    keywords = keywords or TECH_KEYWORDS
    clean = strip_emails_and_urls(text)
    found = []
    for name, spellings in keywords.items():
        if any(re.search(_word_pattern(s), clean, re.IGNORECASE) for s in spellings):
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
    """True if no locations are configured, or the text mentions one of them."""
    if not allowed:
        return True
    return any(re.search(_word_pattern(place), text, re.IGNORECASE) for place in allowed)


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
    if not techs:
        return reject("no matching technology")
    if not matches_location(text, settings.allowed_locations):
        return reject("location not allowed")
    return FilterResult(True, None, email, techs, years)
