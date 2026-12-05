"""Addresses the OLD linkedinmails scripts already emailed (the PreviouslyEmailed table,
filled once by scripts/import_old_sent.py). Used in 4 places:
  scraper (reject up front), POST /jobs, the AI pipeline (no drafting), mailer (no sending)."""

from collections.abc import Iterable

from sqlmodel import Session, select

from app.models import PreviouslyEmailed

OLD_SCRIPT_REASON = "emailed by old script"
CHUNK = 500  # SQLite limits how many values fit in one "IN (...)" query


def emailed_by_old_script(session: Session, email: str) -> bool:
    """Primary-key lookup: O(log n)."""
    return session.get(PreviouslyEmailed, email.strip().lower()) is not None


def old_script_emails(session: Session, emails: Iterable[str]) -> set[str]:
    """Which of these (lowercased) emails the old scripts emailed. One query per 500."""
    emails = list(emails)
    found: set[str] = set()
    for i in range(0, len(emails), CHUNK):
        found.update(
            session.exec(
                select(PreviouslyEmailed.email).where(PreviouslyEmailed.email.in_(emails[i : i + CHUNK]))
            ).all()
        )
    return found
