"""Is this the same job we already have? "Same company + similar title", across all sources.

"Razorpay Software Pvt. Ltd." and "razorpay" give the same company key; "Sr. Frontend Engineer
(Remote, India)" and "Front-End Developer" give similar title keys.
"""

import re
import unicodedata

# Words that don't tell two companies apart: "Acme Technologies Pvt Ltd" == "Acme".
COMPANY_FILLER = {
    "pvt", "private", "ltd", "limited", "llc", "llp", "inc", "incorporated", "corp", "corporation",
    "co", "company", "gmbh", "plc", "sa", "bv", "ag", "technologies", "technology", "tech",
    "solutions", "software", "labs", "lab", "systems", "services", "group", "global", "india",
    "the", "and", "hq", "io", "ai", "app", "apps", "digital", "consulting", "infotech", "it",
}  # fmt: skip

# Different spellings of the same role word.
TITLE_SYNONYMS = {
    "frontend": "frontend", "front": "frontend", "backend": "backend", "back": "backend",
    "fullstack": "fullstack", "full": "fullstack", "engineer": "dev", "engineers": "dev",
    "developer": "dev", "developers": "dev", "dev": "dev", "sde": "dev", "programmer": "dev",
    "swe": "dev", "reactjs": "react", "nodejs": "node", "nextjs": "next", "js": "javascript",
}  # fmt: skip
# Words that say where, how senior or which team: the same job is posted with and without them.
TITLE_NOISE = {
    "remote", "india", "bangalore", "bengaluru", "hyderabad", "onsite", "hybrid", "apac", "asia",
    "worldwide", "global", "anywhere", "contract", "full", "time", "fulltime", "part", "parttime",
    "junior", "jr", "mid", "level", "i", "ii", "iii", "1", "2", "3", "associate", "entry", "the",
    "a", "an", "and", "of", "for", "with", "in", "at", "to", "stack", "end", "team", "role",
    "position", "opening", "hiring", "urgent", "immediate", "joiner", "joiners",
}  # fmt: skip
SIMILAR_TITLE = 0.75  # share of title words in common (Jaccard) that counts as "the same job"

WORD_RE = re.compile(r"[a-z0-9]+")


def _words(text: str | None) -> list[str]:
    plain = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    plain = plain.replace(".js", "js").replace("full-stack", "fullstack").replace("full stack", "fullstack")
    plain = plain.replace("front-end", "frontend").replace("front end", "frontend")
    plain = plain.replace("back-end", "backend").replace("back end", "backend")
    return WORD_RE.findall(plain)


def company_key(company: str | None) -> str | None:
    """'Razorpay Software Pvt. Ltd.' -> 'razorpay'. None when nothing is left."""
    words = _words(company)
    kept = [w for w in words if w not in COMPANY_FILLER]
    key = " ".join(kept or words)
    return key or None


def title_words(title: str | None) -> frozenset[str]:
    """The words that identify a role: 'Sr. Front-End Engineer (Remote)' -> {'frontend', 'dev'}."""
    words = (TITLE_SYNONYMS.get(w, w) for w in _words(title))
    return frozenset(w for w in words if w not in TITLE_NOISE and w not in {"sr", "senior"})


def similar_titles(a: str | None, b: str | None) -> bool:
    """True when two titles name the same role (or one of them is unknown)."""
    wa, wb = title_words(a), title_words(b)
    if not wa or not wb:
        return not wa and not wb  # two unknown titles at one company: treat as the same post
    return len(wa & wb) / len(wa | wb) >= SIMILAR_TITLE
