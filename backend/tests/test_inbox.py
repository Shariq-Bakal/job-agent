"""Reply tracking with a FAKE Gmail inbox (no network), plus the Replies page routes."""

import imaplib
import json
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage

import pytest
from sqlmodel import select

from app import agent, followup, inbox, llm
from app.models import Application, ApplicationStatus, Job, JobStatus, Reply
from app.routes import replies as replies_route
from tests.fakes import PROFILE
from tests.test_mailer import FakeSMTP, factory

# ---------- a fake IMAP server ----------


class FakeIMAP:
    def __init__(self, messages, login_error=False):
        self.messages, self.login_error = [m.as_bytes() for m in messages], login_error
        self.readonly = None
        self.fetched_full = []

    def login(self, user, password):
        if self.login_error:
            raise imaplib.IMAP4.error("AUTHENTICATIONFAILED")

    def select(self, mailbox, readonly=False):
        self.readonly = readonly
        return "OK", [str(len(self.messages)).encode()]

    def search(self, charset, criteria):
        assert criteria.startswith("(SINCE ")
        return "OK", [b" ".join(str(i + 1).encode() for i in range(len(self.messages)))]

    def fetch(self, seq, what):
        raw = self.messages[int(seq) - 1]
        if "HEADER" in what:
            raw = raw.split(b"\n\n", 1)[0] + b"\n\n"
        else:
            self.fetched_full.append(int(seq))
        return "OK", [(b"1 (BODY[] {%d}" % len(raw), raw), b")"]

    def logout(self):
        pass


def email(frm, subject, body, msg_id, in_reply_to=None, references=None, **headers):
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"], msg["Message-ID"] = frm, "me@gmail.com", subject, msg_id
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
    if references:
        msg["References"] = references
    for key, value in headers.items():
        msg[key.replace("_", "-")] = value
    msg.set_content(body)
    return msg


@pytest.fixture
def setup(monkeypatch, session, engine):
    monkeypatch.setattr(inbox.settings, "GMAIL_ADDRESS", "me@gmail.com")
    monkeypatch.setattr(inbox.settings, "GMAIL_APP_PASSWORD", "app-pass")
    monkeypatch.setattr(agent, "load_profile", lambda: PROFILE)
    calls = []

    def fake_llm(replies_by_prompt):
        def chat_json(provider, system, user, **kwargs):
            calls.append(system)
            for marker, reply in replies_by_prompt.items():
                if marker in system:
                    if isinstance(reply, Exception):
                        raise reply
                    return reply
            raise AssertionError("unexpected prompt")

        monkeypatch.setattr(llm, "chat_json", chat_json)

    def sent(email_addr, msg_id, followup_id=None, days_ago=2):
        job = Job(
            email=email_addr,
            email_domain=email_addr.split("@")[1],
            status=JobStatus.sent,
            role="React Developer",
        )
        session.add(job)
        session.commit()
        app = Application(
            job_id=job.id,
            email=email_addr,
            subject="Application",
            message_id=msg_id,
            follow_up_message_id=followup_id,
            status=ApplicationStatus.sent,
            sent_at=datetime.now(UTC) - timedelta(days=days_ago),
            follow_up_on=datetime.now(UTC) + timedelta(days=3),
        )
        session.add(app)
        session.commit()
        return app

    def check(*messages, **kwargs):
        imap = FakeIMAP(messages, **kwargs)
        return inbox.check_inbox(lambda host: imap), imap

    return fake_llm, sent, check, calls


INTERVIEW = {"label": "interview", "short_reason": "invites to a call"}
ANSWER = {
    "subject": "Re: Application",
    "body": "Hi Asha,\nThank you! I'm happy to attend. "
    "Please share a suitable time.\nTest Person\n+91 1234567890",
}


# ---------- matching ----------


def test_reply_matched_by_in_reply_to(setup, session, notifications):
    fake_llm, sent, check, _ = setup
    fake_llm({"You label replies": INTERVIEW, "short, polite answer": ANSWER})
    app = sent("hr@acme.com", "<orig-1@gmail.com>")
    counts, imap = check(
        email(
            "Asha <HR@acme.com>",
            "Re: Application",
            "Can we talk tomorrow?",
            "<r1@acme.com>",
            in_reply_to="<orig-1@gmail.com>",
        )
    )

    assert imap.readonly is True  # never marks your mail as read
    assert counts["new_replies"] == 1 and counts["labels"] == {"interview": 1}
    session.refresh(app)
    assert app.status == ApplicationStatus.interview and app.replied_at is not None
    assert session.get(Job, app.job_id).status == JobStatus.interview
    reply = session.exec(select(Reply)).one()
    assert reply.label == "interview" and reply.body == "Can we talk tomorrow?"
    assert reply.draft_status == "draft" and "happy to attend" in reply.draft_body
    assert json.loads(reply.draft_problems) == []
    assert notifications == [("Recruiter replied (interview)", "hr@acme.com: Re: Application")]


def test_reply_to_the_followup_matched_by_references(setup, session):
    fake_llm, sent, check, _ = setup
    fake_llm({"You label replies": {"label": "rejected"}})
    app = sent("hr@acme.com", "<orig-1@gmail.com>", followup_id="<fu-1@gmail.com>")
    check(
        email(
            "hr@acme.com",
            "Re: Application",
            "Sorry, the role is filled.",
            "<r2@acme.com>",
            references="<orig-1@gmail.com> <fu-1@gmail.com>",
        )
    )
    session.refresh(app)
    assert app.status == ApplicationStatus.rejected


def test_bounce_matched_by_quoted_message_id_without_ai(setup, session, notifications):
    fake_llm, sent, check, calls = setup
    fake_llm({})
    app = sent("gone@acme.com", "<orig-9@gmail.com>")
    check(
        email(
            "Mail Delivery Subsystem <mailer-daemon@googlemail.com>",
            "Delivery Status Notification",
            "Address not found.\nMessage-ID: <orig-9@gmail.com>",
            "<b1@google.com>",
        )
    )
    session.refresh(app)
    assert app.status == ApplicationStatus.bounced and app.bounced_at is not None
    assert app.replied_at is None
    assert calls == [] and notifications == []  # no AI, no "recruiter replied" ping


def test_auto_reply_does_not_stop_the_followup(setup, session):
    fake_llm, sent, check, calls = setup
    fake_llm({})
    app = sent("hr@acme.com", "<orig-1@gmail.com>")
    check(
        email(
            "hr@acme.com",
            "Out of office",
            "I'm away until Monday.",
            "<a1@acme.com>",
            in_reply_to="<orig-1@gmail.com>",
            Auto_Submitted="auto-replied",
        )
    )
    session.refresh(app)
    assert app.status == ApplicationStatus.sent and app.replied_at is None
    assert session.exec(select(Reply)).one().label == "auto_reply" and calls == []


def test_fallback_match_by_sender_address(setup, session):
    fake_llm, sent, check, _ = setup
    fake_llm({"You label replies": {"label": "asks_question"}, "short, polite answer": ANSWER})
    app = sent("hr@acme.com", "<orig-1@gmail.com>")
    check(email("hr@acme.com", "Your profile", "What is your notice period?", "<n1@acme.com>"))
    session.refresh(app)
    assert app.status == ApplicationStatus.replied


def test_unrelated_mail_is_ignored_and_not_downloaded(setup, session):
    fake_llm, sent, check, calls = setup
    fake_llm({})
    sent("hr@acme.com", "<orig-1@gmail.com>")
    counts, imap = check(email("news@shop.com", "Big sale", "Buy now", "<s1@shop.com>"))
    assert counts["new_replies"] == 0 and imap.fetched_full == [] and calls == []


def test_same_reply_is_processed_only_once(setup, session, notifications):
    fake_llm, sent, check, _ = setup
    fake_llm({"You label replies": INTERVIEW, "short, polite answer": ANSWER})
    sent("hr@acme.com", "<orig-1@gmail.com>")
    msg = email("hr@acme.com", "Re: Application", "Call?", "<r1@acme.com>", in_reply_to="<orig-1@gmail.com>")
    check(msg)
    counts, _ = check(msg)
    assert counts["new_replies"] == 0
    assert len(session.exec(select(Reply)).all()) == 1 and len(notifications) == 1


def test_a_reply_stops_the_followup(setup, session):
    fake_llm, sent, check, _ = setup
    fake_llm({"You label replies": {"label": "asks_question"}, "short, polite answer": ANSWER})
    app = sent("hr@acme.com", "<orig-1@gmail.com>", days_ago=10)
    app.follow_up_on = datetime.now(UTC) - timedelta(days=1)  # follow-up is due...
    session.add(app)
    session.commit()
    assert followup.due_followups(session) != []
    check(
        email(
            "hr@acme.com",
            "Re: Application",
            "Share your CTC?",
            "<q1@acme.com>",
            in_reply_to="<orig-1@gmail.com>",
        )
    )
    assert followup.due_followups(session) == []  # ...and the reply cancelled it


def test_ai_failure_labels_unknown_and_still_stops_followups(setup, session):
    fake_llm, sent, check, _ = setup
    fake_llm({"You label replies": llm.LLMConfigError("GROQ_API_KEY is empty")})
    app = sent("hr@acme.com", "<orig-1@gmail.com>")
    check(email("hr@acme.com", "Re: Application", "Hello", "<u1@acme.com>", in_reply_to="<orig-1@gmail.com>"))
    session.refresh(app)
    assert session.exec(select(Reply)).one().label == "unknown"
    assert app.status == ApplicationStatus.replied and app.replied_at is not None


def test_answer_with_made_up_number_is_flagged(setup, session):
    fake_llm, sent, check, _ = setup
    fake_llm(
        {
            "You label replies": {"label": "asks_question"},
            "short, polite answer": dict(ANSWER, body=ANSWER["body"] + "\nMy notice period is 30 days."),
        }
    )
    sent("hr@acme.com", "<orig-1@gmail.com>")
    check(
        email(
            "hr@acme.com",
            "Re: Application",
            "Notice period?",
            "<q2@acme.com>",
            in_reply_to="<orig-1@gmail.com>",
        )
    )
    problems = json.loads(session.exec(select(Reply)).one().draft_problems)
    assert any("30" in p for p in problems)


def test_login_error_and_missing_config(setup, monkeypatch):
    _, sent, check, _ = setup
    sent("hr@acme.com", "<orig-1@gmail.com>")
    with pytest.raises(inbox.InboxAuthError):
        check(login_error=True)
    monkeypatch.setattr(inbox.settings, "GMAIL_APP_PASSWORD", "")
    with pytest.raises(inbox.InboxConfigError):
        inbox.check_inbox(lambda host: pytest.fail("must not connect"))


def test_quoted_older_message_is_cut_from_the_body():
    msg = email("a@b.com", "Re: x", "Sounds good.\n\nOn Mon, 1 Dec 2026, Me wrote:\n> old text", "<q@b.com>")
    assert inbox.body_text(msg) == "Sounds good."


# ---------- Replies page routes ----------


def make_reply(session, sent):
    app = sent("hr@acme.com", "<orig-1@gmail.com>")
    reply = Reply(
        application_id=app.id,
        message_id="<r1@acme.com>",
        references="<orig-1@gmail.com>",
        from_email="hr@acme.com",
        subject="Re: Application",
        body="Can we talk?",
        label="interview",
        draft_subject="Re: Application",
        draft_body=ANSWER["body"],
        draft_problems="[]",
        draft_status="draft",
    )
    session.add(reply)
    session.commit()
    return reply


def test_replies_list_edit_and_dry_run_send(setup, client, session, caplog):
    caplog.set_level("INFO")
    _, sent, _, _ = setup
    reply = make_reply(session, sent)
    r = client.get("/replies")
    assert r.status_code == 200 and r.json()["total"] == 1
    assert r.json()["items"][0]["role"] == "React Developer"

    r = client.put(
        f"/replies/{reply.id}", json={"subject": "Re: Application", "body": "Thanks! I can join in 45 days."}
    )
    assert r.status_code == 200 and any("45" in p for p in r.json()["problems"])

    r = client.post(f"/replies/{reply.id}/send")
    assert r.status_code == 200 and r.json()["reply"]["draft_status"] == "dry_run"
    assert "[DRY RUN] would send ANSWER to hr@acme.com" in caplog.text


def test_replies_list_query_count_does_not_grow_with_the_page(setup, client, session):
    _, sent, _, _ = setup
    make_reply(session, sent)
    one = int(client.get("/replies").headers["X-DB-Queries"])
    for i in range(2, 6):
        app = sent(f"hr@co{i}.com", f"<orig-{i}@gmail.com>")
        session.add(
            Reply(
                application_id=app.id,
                message_id=f"<r{i}@co{i}.com>",
                from_email=f"hr@co{i}.com",
                subject="Re: Application",
                body="Thanks",
                label="rejected",
            )
        )
    session.commit()
    r = client.get("/replies")
    assert r.json()["total"] == 5 and all(item["role"] == "React Developer" for item in r.json()["items"])
    assert int(r.headers["X-DB-Queries"]) == one  # no query per reply (was 2N+2)


def test_real_send_answer_is_threaded(setup, client, session, monkeypatch):
    _, sent, _, _ = setup
    reply = make_reply(session, sent)
    monkeypatch.setattr(replies_route.settings, "DRY_RUN", False)
    fake = factory()
    monkeypatch.setattr(replies_route, "SMTP_FACTORY", fake)
    r = client.post(f"/replies/{reply.id}/send")
    assert r.status_code == 200 and r.json()["reply"]["draft_status"] == "sent"
    [msg] = FakeSMTP.instances[0].sent
    assert msg["In-Reply-To"] == "<r1@acme.com>"
    assert msg["References"] == "<orig-1@gmail.com> <r1@acme.com>"
    assert client.post(f"/replies/{reply.id}/send").status_code == 409  # never twice


def test_rate_limited_reply_is_retried_next_run(setup, session):
    fake_llm, sent, check, _ = setup
    app = sent("hr@acme.com", "<orig-1@gmail.com>")
    msg = email(
        "hr@acme.com", "Re: Application", "Call tomorrow?", "<r1@acme.com>", in_reply_to="<orig-1@gmail.com>"
    )
    fake_llm(
        {
            "You label replies": INTERVIEW,
            "short, polite answer": llm.LLMRateLimitError("Groq rate limit (429)"),
        }
    )
    counts, _ = check(msg)
    assert "429" in counts["rate_limited"] and counts["new_replies"] == 0
    session.refresh(app)
    assert app.status == ApplicationStatus.sent  # nothing half-saved
    assert session.exec(select(Reply)).all() == []

    fake_llm({"You label replies": INTERVIEW, "short, polite answer": ANSWER})
    counts, _ = check(msg)  # next run: processed normally
    assert counts["new_replies"] == 1
