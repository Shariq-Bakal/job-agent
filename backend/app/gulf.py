"""Gulf mode: onsite jobs in the UAE, Saudi Arabia and Qatar.

India and remote jobs keep their own rules (developer roles on my stack). A Gulf job may also
be an IT or an office computer job, ranked in tiers:
  1 = developer (React, Node, MERN, full stack, frontend, backend, web, Python, Django)
  2 = IT (support, helpdesk, system / network support, QA, web designer, WordPress, Shopify)
  3 = office computer work (data entry, computer operator, MIS, document controller,
      office / admin assistant with computer skills)
Anything else (driver, sales, nurse, labour, security guard, cook...) is rejected.
"""

import re

from app.filters import MY_STACK_RE, NOT_REMOTE_RE, strip_emails_and_urls

COUNTRIES = {
    "UAE": ("uae", "u.a.e", "united arab emirates", "emirates", "dubai", "abu dhabi", "sharjah", "ajman"),
    "Saudi Arabia": (
        "saudi", "saudi arabia", "ksa", "k.s.a", "riyadh", "jeddah", "dammam", "khobar", "al khobar",
    ),
    "Qatar": ("qatar", "doha"),
}  # fmt: skip
COUNTRY_RES = {
    country: re.compile(r"\b(?:" + "|".join(re.escape(p) for p in places) + r")\b", re.IGNORECASE)
    for country, places in COUNTRIES.items()
}
GULF_PLACES = tuple(p for places in COUNTRIES.values() for p in places)
# "Emirates" alone is also an airline and "Emirates NBD" a bank: it counts only next to a city
WEAK_PLACES = {"emirates"}


def gulf_country(text: str | None) -> str | None:
    """The Gulf country the job is in (the first one named), or None."""
    clean = strip_emails_and_urls(text or "")
    found = []
    for country, pattern in COUNTRY_RES.items():
        for match in pattern.finditer(clean):
            if match.group(0).lower() not in WEAK_PLACES:
                found.append((match.start(), country))
                break
    return min(found)[1] if found else None


# ---------- role tiers ----------

DEV_WORD = r"(?:developers?|engineers?|programmers?|devs?)"
TIER1_RE = re.compile(
    rf"\b(?:(?:web|software|application|app)\s+{DEV_WORD}|{DEV_WORD}\s*[-–(]?\s*(?:react|node|mern|python|django))\b"
    rf"|\b(?:react(?:\.?js)?|node(?:\.?js)?|mern|full[- ]?stack|front[- ]?end|back[- ]?end|python|django|"
    rf"javascript|vue(?:\.?js)?)\s*(?:/\s*\w+\s*)?{DEV_WORD}\b",
    re.IGNORECASE,
)
TIER2_RE = re.compile(
    r"\b(?:it\s+(?:support|helpdesk|help\s+desk|technician|officer|assistant|executive|administrator|"
    r"coordinator|specialist|engineer)|help\s*desk|service\s+desk|desktop\s+support|system(?:s)?\s+"
    r"(?:support|administrator|admin)|network\s+(?:support|administrator|admin|technician)|"
    r"technical\s+support|qa(?:\s+(?:engineer|tester|analyst))?|quality\s+assurance|"
    r"(?:software\s+|manual\s+|automation\s+)?tester|test\s+engineer|web\s+designer|wordpress|shopify)\b",
    re.IGNORECASE,
)
TIER3_RE = re.compile(
    r"\b(?:data\s+entry|computer\s+operator|mis\s+(?:executive|analyst|coordinator|assistant)|"
    r"document\s+controller|document\s+control(?:ler)?\s+(?:assistant|officer)|typist)\b",
    re.IGNORECASE,
)
# office / admin assistants count only when the job asks for computer skills
OFFICE_RE = re.compile(
    r"\b(?:office|admin(?:istrative|istration)?)\s+(?:assistant|clerk|coordinator|executive|administrator)\b",
    re.IGNORECASE,
)
COMPUTER_SKILLS_RE = re.compile(
    r"\b(?:computer|ms\s+office|microsoft\s+office|excel|word\s+processing|typing|data\s+entry|erp|sap|"
    r"tally|email\s+correspondence|filing\s+system|google\s+sheets)\b",
    re.IGNORECASE,
)
NON_COMPUTER_RE = re.compile(
    r"\b(?:(?:heavy|light|bus|truck|taxi|delivery|company|personal)\s+)?drivers?\b|\bdriving\b|"
    r"\bsales(?:man|men|\s+(?:executive|representative|associate|staff|officer|consultant|girl|boy))?\b|"
    r"\bnurses?\b|\bnursing\b|\blabou?r(?:er|ers)?\b|\bhelpers?\b|\bsecurity\s+(?:guards?|officers?|staff)\b|"
    r"\bguards?\b|\bcooks?\b|\bchefs?\b|\bwaiters?\b|\bwaitress\b|\bcleaners?\b|\bcleaning\b|\bhousekeeping\b|"
    r"\bmasons?\b|\belectricians?\b|\bplumbers?\b|\bcarpenters?\b|\bwelders?\b|\bhvac\b|\briders?\b|"
    r"\bcashiers?\b|\bbaristas?\b|\bbeauticians?\b|\bnann(?:y|ies)\b|\bmaids?\b|\bcaregivers?\b|"
    r"\bwarehouse\b|\bforklift\b|\bpainters?\b|\btailors?\b|\bfarm\b|\bpackers?\b|\bpicker\b|"
    r"\bmerchandisers?\b|\bpromoters?\b|\btelesales\b|\bdoctors?\b|\bpharmacists?\b",
    re.IGNORECASE,
)


def gulf_tier(title: str | None, text: str = "") -> int | None:
    """1, 2 or 3 (see the module docstring), or None for a non-computer job.
    A title decides first; without a title (a LinkedIn post) the whole text does."""
    for part in (title, text):
        if not part:
            continue
        clean = strip_emails_and_urls(part)
        if TIER1_RE.search(clean) or (MY_STACK_RE.search(clean) and re.search(DEV_WORD, clean, re.I)):
            return 1
        if TIER2_RE.search(clean):
            return 2
        if TIER3_RE.search(clean):
            return 3
        if OFFICE_RE.search(clean) and COMPUTER_SKILLS_RE.search(f"{title or ''} {text}"):
            return 3
    return None


def gulf_role_problem(title: str | None, text: str) -> str | None:
    """None for a computer job (any tier), else the reject reason."""
    if gulf_tier(title, text) is not None:
        return None
    where = title or text
    if match := NON_COMPUTER_RE.search(strip_emails_and_urls(where)):
        return f"gulf: not a computer job: {match.group(0).lower()}"
    return "gulf: not a developer, IT or office computer job"


# ---------- salary (UAE): enough for a family visa? ----------

FAMILY_VISA_SALARY = 4000  # AED a month
FAMILY_VISA_SALARY_WITH_HOUSING = 3000  # AED a month + accommodation from the company
FAMILY_VISA_OK = "family visa OK"
FAMILY_VISA_LOW = "below family-visa salary"
_AMOUNT = r"(\d{1,3}(?:,\d{3})+|\d{3,6})(?:\s*(?:k)\b)?"
AED = r"(?:aed|dhs?\.?|dirhams?)"
SALARY_RE = re.compile(
    rf"{AED}\s*\.?\s*{_AMOUNT}(?:\s*(?:-|–|to)\s*(?:{AED}\s*)?{_AMOUNT})?|{_AMOUNT}(?:\s*(?:-|–|to)\s*{_AMOUNT})?\s*{AED}",
    re.IGNORECASE,
)
YEARLY_RE = re.compile(
    r"\b(?:per\s+(?:annum|year)|p\.?\s?a\.?|annual(?:ly)?|yearly|/\s*(?:year|yr))\b", re.IGNORECASE
)
HOUSING_RE = re.compile(
    r"\b(?:accommodation|housing|free\s+(?:stay|room|lodging)|room\s+provided|staff\s+accommodation)\b"
    r"(?!\s+(?:is\s+)?not\b)(?!\s+allowance\s+not\b)",
    re.IGNORECASE,
)
NO_HOUSING_RE = re.compile(r"\b(?:no|without)\s+(?:accommodation|housing)\b", re.IGNORECASE)
MIN_PLAUSIBLE_SALARY = 500  # "AED 100 fee" is not a salary


def _number(value: str | None) -> int | None:
    return int(value.replace(",", "")) if value else None


def monthly_aed(text: str) -> int | None:
    """The lowest monthly AED salary the post shows (a yearly one is divided by 12), or None."""
    for match in SALARY_RE.finditer(text):
        values = [_number(v) for v in match.groups() if v]
        low = min(v for v in values if v is not None)
        after = text[match.end() : match.end() + 25]
        if YEARLY_RE.search(after):
            low //= 12
        if low >= MIN_PLAUSIBLE_SALARY:
            return low
    return None


def salary_tag(text: str, country: str | None) -> str | None:
    """UAE only: "family visa OK" or "below family-visa salary" when a monthly salary is shown."""
    if country != "UAE":
        return None
    salary = monthly_aed(text)
    if salary is None:
        return None
    housing = HOUSING_RE.search(text) and not NO_HOUSING_RE.search(text)
    if salary >= FAMILY_VISA_SALARY or (housing and salary >= FAMILY_VISA_SALARY_WITH_HOUSING):
        return FAMILY_VISA_OK
    return FAMILY_VISA_LOW


def is_gulf_onsite(text: str) -> bool:
    """A Gulf place is named and the job isn't remote ("not remote" still counts as onsite)."""
    return gulf_country(NOT_REMOTE_RE.sub(" ", text)) is not None
