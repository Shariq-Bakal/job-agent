"""Scam detector for job posts (rules only, no AI), for Gulf and India jobs.

reject_reason(): fees or deposits, visit / tourist visa jobs, "pay after selection",
                 guaranteed visas. Such a job is never saved as a job to apply to.
warnings():      "check carefully" tags shown on the job: WhatsApp-only contact, a free email
                 address (gmail...) for a big company, no company name.

A sentence that WARNS about scams ("we never ask for any fee") is not a scam: the words
before a match are checked for a negation.
"""

import re

from app.filters import strip_emails_and_urls

FEE_RE = re.compile(
    r"\b(?:registration|processing|visa|joining|interview|training|service|placement|medical|"
    r"documentation|refundable|security|ticket|agency|consultancy)\s+(?:fees?|charges?|deposit|amount|cost)\b"
    r"|\b(?:fees?|deposit)\s+(?:of|is|:|-)?\s*(?:rs\.?|inr|₹|aed|sar|qar|usd|\$)\s*\d"
    r"|\b(?:pay|deposit|transfer)\s+(?:a\s+|the\s+|an?\s+)?(?:fee|deposit|amount|charges?)\b"
    r"|\bsecurity\s+deposit\b",
    re.IGNORECASE,
)
VISIT_VISA_RE = re.compile(r"\b(?:visit|tourist|visiting)\s+visas?\b", re.IGNORECASE)
PAY_AFTER_RE = re.compile(
    r"\bpay(?:ment)?\s+(?:only\s+)?after\s+(?:the\s+)?(?:selection|joining|visa|placement|getting\s+the\s+job)\b",
    re.IGNORECASE,
)
GUARANTEED_RE = re.compile(
    r"\b(?:guaranteed|100\s*%|assured|sure[- ]?shot)\s+(?:work\s+)?(?:visa|job|placement|selection)\b"
    r"|\bvisa\s+(?:is\s+)?guarantee(?:d)?\b|\bjob\s+guarantee(?:d)?\b",
    re.IGNORECASE,
)
NEGATION_RE = re.compile(
    r"\b(?:no|never|not|don'?t|do\s+not|without|zero|free\s+of|beware|avoid|scam|fraud)\b[^.!?\n]*$",
    re.IGNORECASE,
)
NOT_ACCEPTED_RE = re.compile(
    r"^[^.!?\n]{0,30}\b(?:not\s+(?:accepted|allowed|eligible|considered)|cannot)\b", re.I
)
LOOK_BACK_CHARS = 40

RULES = (
    (FEE_RE, "scam: asks for a fee or deposit"),
    (PAY_AFTER_RE, "scam: pay after selection"),
    (GUARANTEED_RE, "scam: guaranteed visa or job"),
    (VISIT_VISA_RE, "scam: visit / tourist visa job"),
)


def _counts(pattern: re.Pattern[str], text: str) -> str | None:
    """The first match that is not negated ("no registration fee", "visit visa not accepted")."""
    for match in pattern.finditer(text):
        before = text[max(0, match.start() - LOOK_BACK_CHARS) : match.start()]
        after = text[match.end() : match.end() + LOOK_BACK_CHARS]
        if NEGATION_RE.search(before) or NOT_ACCEPTED_RE.search(after):
            continue
        return match.group(0)
    return None


def reject_reason(text: str) -> str | None:
    clean = strip_emails_and_urls(text or "")
    for pattern, reason in RULES:
        if found := _counts(pattern, clean):
            return f"{reason} ({found.strip().lower()})"
    return None


# ---------- "check carefully" ----------

CHECK = "check carefully"
WHATSAPP_RE = re.compile(r"\bwhats\s?app\b|\bwa\.me/|\bwhatsapp\.com/", re.IGNORECASE)
FREE_MAIL_DOMAINS = {
    "gmail.com", "yahoo.com", "yahoo.co.in", "ymail.com", "outlook.com", "hotmail.com", "live.com",
    "rediffmail.com", "icloud.com", "aol.com", "protonmail.com", "mail.com",
}  # fmt: skip
BIG_COMPANY_RE = re.compile(
    r"\b(?:group|international|holding|holdings|corporation|corp|limited|ltd|llc|l\.l\.c|plc|inc|"
    r"bank|airways|airlines|technologies|pvt|enterprises|industries|emirates|aramco|adnoc|etisalat|"
    r"qatar\s+airways|ooredoo|amazon|google|microsoft|oracle|ibm|accenture|deloitte|pwc|kpmg|"
    r"infosys|wipro|tcs|hcl)\b",
    re.IGNORECASE,
)


def warnings(text: str, company: str | None, email: str | None) -> list[str]:
    """Short tags (no commas: tags are stored comma-separated)."""
    found = []
    if WHATSAPP_RE.search(text or "") and not email:
        found.append(f"{CHECK}: WhatsApp-only contact")
    domain = email.rsplit("@", 1)[-1].lower() if email and "@" in email else ""
    if domain in FREE_MAIL_DOMAINS and company and BIG_COMPANY_RE.search(company):
        found.append(f"{CHECK}: free email for a big company")
    if not (company or "").strip():
        found.append(f"{CHECK}: no company name")
    return found


def add_tags(existing: str | None, new: list[str]) -> str | None:
    """Merge tags into Job.tags ("bond, stipend"), without duplicates."""
    tags = [t for t in (existing or "").split(", ") if t]
    tags += [t for t in new if t and t not in tags]
    return ", ".join(tags) or None
