"""Import of the old scripts' sent lists, and the mailer skipping those addresses.
Uses temporary JSON files and the in-memory test database, never the real files."""
import json

from sqlmodel import select

from app import mailer
from app.models import PreviouslyEmailed
from scripts import import_old_sent
from tests.test_mailer import FakeSMTP, approved_job, cfg, run  # noqa: F401  (cfg is a fixture)


def write_sent(path, emails):
    path.write_text(json.dumps({"sent": emails, "last_updated": "2026-11-01T10:00:00"}))
    return path


def test_clean_emails_lowercases_trims_and_dedupes():
    emails, invalid = import_old_sent.clean_emails(
        ["HR@Acme.com", " hr@acme.com ", "hr@acme.com.", "", "not an email", "b@x.io"])
    assert emails == ["hr@acme.com", "b@x.io"]
    assert invalid == 2


def test_import_is_safe_to_run_twice(engine, session, tmp_path, capsys):
    a = write_sent(tmp_path / "sent_emails_tech.json", ["HR@Acme.com", "b@x.io", "hr@acme.com"])
    b = write_sent(tmp_path / "sent_emails.json", ["B@X.io", "c@y.dev", ""])
    before = a.read_text()

    first = import_old_sent.run([a, b])
    assert first["found"] == 6
    assert first["imported"] == 3          # hr@acme.com, b@x.io, c@y.dev
    assert first["skipped"] == 3           # 2 duplicates + 1 blank
    assert "Emails found:    6" in capsys.readouterr().out

    second = import_old_sent.run([a, b])
    assert second["imported"] == 0
    assert second["skipped_already_imported"] == 3

    rows = session.exec(select(PreviouslyEmailed)).all()
    assert sorted(r.email for r in rows) == ["b@x.io", "c@y.dev", "hr@acme.com"]
    assert {r.source for r in rows} == {"old_script"}
    assert a.read_text() == before         # the old file is only read


def test_missing_file_is_skipped_not_a_crash(engine, tmp_path):
    counts = import_old_sent.run([tmp_path / "nope.json"])
    assert counts["found"] == 0 and counts["imported"] == 0


def test_mailer_skips_addresses_the_old_script_emailed(session, cfg, engine):  # noqa: F811
    session.add(PreviouslyEmailed(email="hr@acme.com"))
    session.commit()
    approved_job(session, "hr@acme.com")
    approved_job(session, "new@other.com")

    status = run()

    assert status.sent == 1
    assert status.skipped == [{"job_id": 1, "email": "hr@acme.com",
                               "reason": "already emailed by the old script"}]
    sent_to = [m["To"] for inst in FakeSMTP.instances for m in inst.sent]
    assert sent_to == ["new@other.com"]    # never reached Gmail for the old address


def test_old_script_check_ignores_letter_case(session):
    session.add(PreviouslyEmailed(email="hr@acme.com"))
    session.commit()
    assert mailer.emailed_by_old_script(session, " HR@Acme.com ")
    assert not mailer.emailed_by_old_script(session, "other@acme.com")
