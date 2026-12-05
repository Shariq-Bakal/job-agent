"""One-time import: addresses the OLD scripts already emailed -> PreviouslyEmailed table.

After this, the mailer skips those addresses ("already emailed by the old script").

    cd backend && .venv/bin/python -m scripts.import_old_sent
    cd backend && .venv/bin/python -m scripts.import_old_sent path/to/a.json path/to/b.json

Safe to run again: addresses that are already in the table are skipped.
The old files are only READ, never changed.
"""

import json
import sys
from pathlib import Path

from sqlmodel import Session, select

from app import db
from app.models import PreviouslyEmailed

OLD_DIR = Path.home() / "Desktop" / "linkedinmails"
OLD_FILES = [OLD_DIR / "sent_emails_tech.json", OLD_DIR / "sent_emails.json"]
CHUNK = 500  # SQLite limits how many values fit in one "IN (...)" query


def read_sent_file(path: Path) -> list[str]:
    """The old format is {"sent": ["a@x.com", ...], "last_updated": "..."}."""
    with open(path, encoding="utf-8") as f:  # read-only
        data = json.load(f)
    sent = data.get("sent", []) if isinstance(data, dict) else data
    return [item for item in sent if isinstance(item, str)]


def clean_emails(raw: list[str]) -> tuple[list[str], int]:
    """Lowercase + trim, drop blanks/non-emails, remove duplicates (keeps first-seen order).
    Returns (unique emails, how many were not emails)."""
    unique, invalid = {}, 0
    for item in raw:
        email = item.strip().lower().rstrip(".")
        if "@" not in email or " " in email:
            invalid += 1
            continue
        unique[email] = True  # a dict keeps insertion order and ignores repeats
    return list(unique), invalid


def import_emails(session: Session, emails: list[str], source: str = "old_script") -> int:
    """Insert addresses that are not in the table yet. Returns how many were added."""
    existing = set()
    for i in range(0, len(emails), CHUNK):
        chunk = emails[i : i + CHUNK]
        existing.update(
            session.exec(select(PreviouslyEmailed.email).where(PreviouslyEmailed.email.in_(chunk))).all()
        )
    new = [e for e in emails if e not in existing]
    session.add_all(PreviouslyEmailed(email=e, source=source) for e in new)
    session.commit()
    return len(new)


def run(paths: list[Path]) -> dict:
    raw = []
    for path in paths:
        if not path.exists():
            print(f"Not found, skipped: {path}")
            continue
        found = read_sent_file(path)
        print(f"{path.name}: {len(found)} entries")
        raw.extend(found)

    emails, invalid = clean_emails(raw)
    db.create_db_and_tables()  # makes sure the PreviouslyEmailed table exists
    with db.new_session() as session:
        imported = import_emails(session, emails)

    counts = {
        "found": len(raw),
        "imported": imported,
        "skipped": len(raw) - imported,
        "skipped_duplicates": len(raw) - invalid - len(emails),
        "skipped_invalid": invalid,
        "skipped_already_imported": len(emails) - imported,
    }
    print(f"\nEmails found:    {counts['found']}")
    print(f"Imported:        {counts['imported']}")
    print(
        f"Skipped:         {counts['skipped']}"
        f"  (duplicates {counts['skipped_duplicates']}, not an email {counts['skipped_invalid']},"
        f" already imported {counts['skipped_already_imported']})"
    )
    return counts


if __name__ == "__main__":
    args = [Path(a) for a in sys.argv[1:]]
    run(args or OLD_FILES)
