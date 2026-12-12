"""Job-alert emails, read from a FAKE read-only Gmail inbox (no network). The alert emails
below are made up, in the shape the real ones have."""

from email.message import EmailMessage

import pytest
from sqlmodel import select

from app import sources
from app.models import Job, JobStatus, SeenAlertEmail
from app.sources import alerts

LINKEDIN_HTML = """<html><head><style>.x{color:red}</style></head><body>
<table><tr><td>
<a href="https://www.linkedin.com/comm/jobs/view/4100000001/?trackingId=abc"><img src="logo.png"></a>
</td>
<td><a href="https://www.linkedin.com/comm/jobs/view/4100000001/?trackingId=abc">React Developer</a>
<p>Acme Labs · Bengaluru, Karnataka, India (Hybrid)</p><p>Actively recruiting</p></td></tr>
<tr><td><a href="https://www.linkedin.com/comm/jobs/view/4100000002/?refId=x">Senior Java Engineer</a>
<p>Bigcorp · Pune, Maharashtra, India</p></td></tr>
<tr><td><a href="https://www.linkedin.com/comm/jobs/view/4100000003/">Full Stack Engineer (MERN)</a>
<p>Remote Co · India (Remote)</p></td></tr>
<tr><td><a href="https://www.linkedin.com/comm/jobs/search/?x=1">See all jobs</a></td></tr>
</table></body></html>"""

NAUKRI_HTML = """<html><body>
<div><a href="https://www.naukri.com/job-listings-node-js-developer-zeta-hyderabad-2-to-4-years-101224500123?src=alert">
Node.js Developer</a></div>
<div>Zeta Software</div><div>2-4 Yrs</div><div>Hyderabad</div><div>Not disclosed</div>
<div>Node.js, Express, MongoDB, REST</div>
<div><a href="https://www.naukri.com/job-listings-react-developer-x-delhi-6-to-9-years-101224500999">
React Developer</a></div>
<div>Old Corp</div><div>6-9 Yrs</div><div>Bengaluru</div>
<div><a href="https://www.naukri.com/unsubscribe">Unsubscribe</a></div>
</body></html>"""


def alert_email(frm: str, html: str, msg_id: str) -> EmailMessage:
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"], msg["Message-ID"] = frm, "me@gmail.com", "Jobs for you", msg_id
    msg.set_content("Open in HTML")
    msg.add_alternative(html, subtype="html")
    return msg


class ReadOnlyInbox:
    """A fake Gmail. Fails the test if anything would change the mailbox."""

    def __init__(self, messages):
        self.messages = [m.as_bytes() for m in messages]
        self.selected = []
        self.full_fetches = 0

    def login(self, user, password):
        pass

    def select(self, mailbox, readonly=False):
        assert readonly, "the mailbox must be opened read-only"
        self.selected.append(mailbox)
        return "OK", [b"1"]

    def search(self, charset, criteria):
        sender = criteria.split('FROM "')[1].rstrip('")')
        hits = [
            str(i + 1).encode()
            for i, raw in enumerate(self.messages)
            if sender.encode() in raw.split(b"\n\n")[0]
        ]
        return "OK", [b" ".join(hits)]

    def fetch(self, seq, what):
        assert "PEEK" in what, "fetching without PEEK would mark the email as read"
        raw = self.messages[int(seq) - 1]
        if "HEADER" in what:
            raw = raw.split(b"\n\n", 1)[0] + b"\n\n"
        else:
            self.full_fetches += 1
        return "OK", [(b"1 (BODY[] {%d}" % len(raw), raw), b")"]

    def store(self, *args):
        pytest.fail("never change flags")

    def copy(self, *args):
        pytest.fail("never copy / move")

    def expunge(self):
        pytest.fail("never delete")

    def logout(self):
        pass


@pytest.fixture
def inbox(monkeypatch):
    monkeypatch.setattr(alerts.settings, "GMAIL_ADDRESS", "me@gmail.com")
    monkeypatch.setattr(alerts.settings, "GMAIL_APP_PASSWORD", "app-pass")
    box = ReadOnlyInbox(
        [
            alert_email("LinkedIn Job Alerts <jobalerts-noreply@linkedin.com>", LINKEDIN_HTML, "<li-1@x>"),
            alert_email("Naukri <jobalert@naukri.com>", NAUKRI_HTML, "<nk-1@x>"),
            alert_email("Friend <friend@gmail.com>", "<p>hi naukri.com</p>", "<f-1@x>"),
        ]
    )
    monkeypatch.setattr(alerts, "imap_factory", lambda host: box)
    return box


def test_linkedin_alert_cards():
    msg = alert_email("jobalerts-noreply@linkedin.com", LINKEDIN_HTML, "<a@x>")
    cards = alerts.parse_alert(alerts.sender_of(msg["From"]), msg)
    assert [(c.title, c.company, c.location) for c in cards] == [
        ("React Developer", "Acme Labs", "Bengaluru, Karnataka, India (Hybrid)"),
        ("Senior Java Engineer", "Bigcorp", "Pune, Maharashtra, India"),
        ("Full Stack Engineer (MERN)", "Remote Co", "India (Remote)"),
    ]
    assert cards[0].url == "https://www.linkedin.com/jobs/view/4100000001/"  # no tracking
    assert cards[0].source == "alert:linkedin" and cards[2].remote


def test_naukri_alert_cards_with_experience():
    msg = alert_email("jobalert@naukri.com", NAUKRI_HTML, "<a@x>")
    cards = alerts.parse_alert(alerts.sender_of(msg["From"]), msg)
    first = cards[0]
    assert (first.title, first.company, first.location, first.years) == (
        "Node.js Developer", "Zeta Software", "Hyderabad", 2
    )  # fmt: skip
    assert first.external_id == "101224500123"
    assert "Express" in first.description
    assert cards[1].years == 6


def test_unknown_sender_is_ignored():
    assert alerts.sender_of("Friend <friend@gmail.com>") is None
    assert alerts.sender_of("x@fakenaukri.com") is None
    assert alerts.sender_of("Naukri <info@mailer.naukri.com>").name == "naukri"


def test_run_reads_each_email_once_and_never_changes_gmail(inbox, session):
    first = sources.run_group("alerts")["job_alerts"]
    assert "error" not in first, first
    jobs = {j.role: j for j in session.exec(select(Job)).all()}
    # kept: React (Bengaluru), MERN (India remote), Node.js (Hyderabad, 2-4 yrs)
    assert set(jobs) == {"React Developer", "Full Stack Engineer (MERN)", "Node.js Developer"}
    assert all(j.status == JobStatus.apply_manually and j.apply_url for j in jobs.values())
    assert jobs["Node.js Developer"].source == "alert:naukri"
    assert {r.message_id for r in session.exec(select(SeenAlertEmail)).all()} == {"<li-1@x>", "<nk-1@x>"}
    fetched = inbox.full_fetches
    again = sources.run_group("alerts")["job_alerts"]
    assert again["found"] == 0 and inbox.full_fetches == fetched  # not read again


def test_no_gmail_settings_is_an_error_not_a_crash(monkeypatch, engine):
    monkeypatch.setattr(alerts.settings, "GMAIL_APP_PASSWORD", "")
    assert "error" in sources.run_group("alerts")["job_alerts"]


# The real alerts (checked 2026-12-12) use tracking links: Naukri puts a whole card inside one
# tr.naukri.com link; Wellfound writes the card as text, then a "Learn More" link.
NAUKRI_TRACKING_HTML = """<html><body>
<a href="https://tr.naukri.com?data=abc"><img src="logo.png"></a>
<a href="https://tr.naukri.com?data=card1"><table><tr><td><div>Mern Stack Developer</div>
<div>Acme Solutions</div><div>3.4</div><div>Pune, Bengaluru</div><div>33,333-75,000 /month</div>
<div>WhatsApp HR</div></td></tr></table></a>
<a href="https://tr.naukri.com?data=unsub">Unsubscribe</a>
</body></html>"""

WELLFOUND_HTML = """<html><body>
<p>Front-end Engineer</p><p>Taskco / 11-50 Employees</p>
<p>$120–180k | Remote only, Everywhere | years of exp | Full-time</p><p>Actively Hiring</p>
<a href="https://links.wellfound.com/s/c/one">Learn More</a>
<p>Mobile App Developer (React Native &amp; Node.js)</p><p>Botco / 1-10 Employees</p>
<p>| Remote only, India | 2 years of exp | Full-time</p>
<a href="https://links.wellfound.com/s/c/two">Learn More</a>
</body></html>"""


def test_naukri_card_inside_one_tracking_link():
    msg = alert_email("Naukri <naukrialerts@naukri.com>", NAUKRI_TRACKING_HTML, "<n@x>")
    cards = alerts.parse_alert(alerts.sender_of(msg["From"]), msg)
    assert [(c.title, c.company, c.location) for c in cards] == [
        ("Mern Stack Developer", "Acme Solutions", "Pune, Bengaluru")
    ]
    assert cards[0].url == "https://tr.naukri.com?data=card1"


def test_wellfound_text_cards():
    msg = alert_email("Wellfound <team@hi.wellfound.com>", WELLFOUND_HTML, "<w@x>")
    cards = alerts.parse_alert(alerts.sender_of(msg["From"]), msg)
    assert [(c.title, c.company, c.location, c.years) for c in cards] == [
        ("Front-end Engineer", "Taskco", "Remote - Everywhere", None),
        ("Mobile App Developer (React Native & Node.js)", "Botco", "Remote - India", 2),
    ]
    assert cards[1].url == "https://links.wellfound.com/s/c/two" and cards[1].remote


def test_plain_text_alert_email():
    msg = EmailMessage()
    msg["From"], msg["Subject"], msg["Message-ID"] = "Naukri <jobalert@naukri.com>", "Jobs", "<p-1@x>"
    msg.set_content(
        "Node.js Developer\n"
        "https://www.naukri.com/job-listings-node-js-developer-zeta-hyderabad-2-to-4-years-101224500123\n"
        "Zeta Software\n2-4 Yrs\nHyderabad\n"
    )
    items = alerts._items(msg)
    assert items[0] == (
        "link",
        "https://www.naukri.com/job-listings-node-js-developer-zeta-hyderabad-2-to-4-years-101224500123",
        "Node.js Developer",
    )
    assert ("text", "Zeta Software") in items


def test_an_alert_with_an_unknown_charset_is_skipped_not_a_crash():
    raw = (
        b"From: Naukri <jobalert@naukri.com>\r\nSubject: Jobs\r\nMessage-ID: <c-1@x>\r\n"
        b"Content-Type: text/html; charset=x-made-up-charset\r\n\r\n<a href='https://x'>Job</a>\r\n"
    )
    from email import policy
    from email.parser import BytesParser

    msg = BytesParser(policy=policy.default).parsebytes(raw)
    assert alerts._items(msg) == []
