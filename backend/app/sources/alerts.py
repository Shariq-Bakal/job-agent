"""Job-alert emails in Gmail: Naukri, LinkedIn Jobs, Instahyre, Wellfound, Cutshort, and for
Gulf mode Naukrigulf, Bayt and GulfTalent.

READ-ONLY: the mailbox is opened read-only and messages are fetched with BODY.PEEK, so nothing
is marked as read, moved or deleted. Each email is read once (its Message-ID is saved in the
SeenAlertEmail table).

From every alert we take the job cards: title, company, location, experience and the job link.
"""

import hashlib
import imaplib
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import parseaddr
from html.parser import HTMLParser

from sqlmodel import select

from app import db
from app.config import settings
from app.filters import OTHER_PLACES, normalize_text
from app.gulf import GULF_PLACES
from app.models import SeenAlertEmail
from app.sources.common import Fetcher, Listing

log = logging.getLogger(__name__)

imap_factory = imaplib.IMAP4_SSL  # tests swap in a fake inbox
MAILBOXES = ('"[Gmail]/All Mail"', "INBOX")  # All Mail also has alerts Gmail filed away
MAX_EMAILS_PER_SENDER = 100
CARD_LINES = 8  # lines after a job title that can belong to the same job card


@dataclass(frozen=True)
class AlertSender:
    name: str
    senders: tuple[str, ...]  # From address, or the end of it ("naukri.com")
    job_link: re.Pattern[str]  # group "id": the site's own job id, when the link has one


def _link(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern, re.IGNORECASE)


SENDERS = (
    AlertSender(
        "naukri",
        ("naukri.com",),
        # job page links, or the tracking links real alerts use (tr.naukri.com) around a whole card
        _link(
            r"https?://(?:www\.)?naukri\.com/job-listings-[\w-]*?(?P<id>\d{6,})|https?://tr\.naukri\.com[/?]\S+"
        ),
    ),
    AlertSender(
        "linkedin",
        ("jobalerts-noreply@linkedin.com", "jobs-noreply@linkedin.com", "jobs-listings@linkedin.com"),
        _link(r"https?://(?:[\w-]+\.)?linkedin\.com/(?:comm/)?jobs/view/(?:[\w-]*?-)?(?P<id>\d{6,})"),
    ),
    AlertSender(
        "instahyre",
        ("instahyre.com",),
        _link(r"https?://(?:www\.)?instahyre\.com/job-(?P<id>\d+)[\w-]*"),
    ),
    AlertSender(
        "wellfound",
        ("wellfound.com", "angel.co"),
        _link(
            r"https?://(?:www\.)?(?:wellfound\.com|angel\.co)/(?:company/[\w-]+/)?jobs/(?P<id>\d+)"
            r"|https?://links\.wellfound\.com/\S+"
        ),
    ),
    AlertSender(
        "cutshort",
        ("cutshort.io",),
        _link(r"https?://(?:www\.)?cutshort\.io/job/[\w-]*?(?P<id>[A-Za-z0-9]{6,})(?=[/?\"'\s]|$)"),
    ),
    # Gulf mode
    AlertSender(
        "naukrigulf",
        ("naukrigulf.com",),
        _link(r"https?://(?:www\.)?naukrigulf\.com/[\w-]*?-jid-(?P<id>\d{6,})"),
    ),
    AlertSender(
        "bayt",
        ("bayt.com",),
        _link(r"https?://(?:www\.)?bayt\.com/(?:\w{2}/)?[\w-]+/jobs/[\w-]*?-(?P<id>\d{5,})/?"),
    ),
    AlertSender(
        "gulftalent",
        ("gulftalent.com",),
        _link(r"https?://(?:www\.)?gulftalent\.com/(?:[\w-]+/)?jobs/[\w-]*?-(?P<id>\d{5,})"),
    ),
)


# ---------- HTML -> ordered text lines and links ----------


class _Cards(HTMLParser):
    """Turns an email's HTML into a list of ("text", line) and ("link", href, text) items."""

    BLOCKS = frozenset({"p", "div", "br", "tr", "td", "li", "h1", "h2", "h3", "h4", "table", "span"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.items: list[tuple] = []
        self._text: list[str] = []
        self._href: str | None = None
        self._link_text: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in ("style", "script", "head"):
            self._skip += 1
        elif tag == "a":
            self._flush()
            self._href = dict(attrs).get("href") or ""
            self._link_text = []
        elif tag in self.BLOCKS:
            if self._href is not None:
                self._link_text.append("\n")  # a card inside one link: keep its lines apart
            else:
                self._flush()

    def handle_endtag(self, tag: str) -> None:
        if tag in ("style", "script", "head"):
            self._skip = max(0, self._skip - 1)
        elif tag == "a" and self._href is not None:
            lines = (" ".join(line.split()) for line in "".join(self._link_text).split("\n"))
            self.items.append(("link", self._href, "\n".join(line for line in lines if line)))
            self._href = None
        elif tag in self.BLOCKS:
            if self._href is not None:
                self._link_text.append("\n")
            else:
                self._flush()

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        (self._link_text if self._href is not None else self._text).append(data.replace("\n", " "))

    def _flush(self) -> None:
        line = " ".join(" ".join(self._text).split())
        if line:
            self.items.append(("text", line))
        self._text = []

    def close(self) -> None:
        super().close()
        self._flush()


def _items(msg: EmailMessage) -> list[tuple]:
    part = msg.get_body(preferencelist=("html", "plain"))
    try:
        content = part.get_content() if part else ""
    except (LookupError, ValueError):
        content = ""
    if part is not None and part.get_content_type() == "text/html":
        parser = _Cards()
        parser.feed(content)
        parser.close()
        return parser.items
    items: list[tuple] = []  # plain text: a URL on its own, the title on the line before it
    for line in content.splitlines():
        line = line.strip()
        url = re.search(r"https?://\S+", line)
        if url:
            title = items.pop()[1] if items and items[-1][0] == "text" else ""
            items.append(("link", url.group(0), title))
        elif line:
            items.append(("text", line))
    return items


# ---------- one job card ----------

EXPERIENCE_RE = re.compile(
    r"\b(?P<min>\d{1,2})\s*(?:-|–|to)\s*\d{1,2}\s*(?:yrs?|years?)\b"
    r"|\b(?P<plus>\d{1,2})\s*\+?\s*(?:yrs?|years?)\b",
    re.IGNORECASE,
)
FRESHER_RE = re.compile(r"\bfreshers?\b", re.IGNORECASE)
NOISE_RE = re.compile(
    r"actively recruiting|easy apply|promoted|\bapply\b|view (?:job|all|similar)|see (?:all|more)|"
    r"early applicant|days? ago|hours? ago|just now|reviews?\b|ratings?\b|not disclosed|lpa\b|"
    r"₹|\$|€|salary|unsubscribe|job alert|recommended|matches your|^\d(?:\.\d)?$|alumni|connections?|"
    r"school|be among|hiring now|new$|^\W+$|^(?:full|part)[- ]time$|^(?:on-site|hybrid)$",
    re.IGNORECASE,
)
GENERIC_LINK_TEXT_RE = re.compile(
    r"^(?:view(?: job| details)?|apply(?: now)?|see job|more|details|\W*)$", re.IGNORECASE
)
PLACE_WORDS = tuple(
    sorted(
        set(OTHER_PLACES) | set(GULF_PLACES) | {"remote", "india", "hybrid", "on-site", "onsite", "srinagar"}
    )
)
PLACE_RE = re.compile(r"\b(?:" + "|".join(re.escape(p) for p in PLACE_WORDS) + r")\b", re.IGNORECASE)
MAX_TITLE_CHARS = 120
# "Doha Digital WLL" is a company that names a place, not a location
COMPANY_SUFFIX_RE = re.compile(
    r"\b(?:llc|l\.l\.c|wll|w\.l\.l|fze|fzco|fz-llc|ltd|limited|pvt|inc|llp|plc|group|technologies|"
    r"solutions|systems|trading|services|consultancy)\.?$",
    re.IGNORECASE,
)


def _card(sender: AlertSender, match: re.Match, title: str, lines: list[str]) -> Listing | None:
    company = location = ""
    years = None
    rest: list[str] = []
    for line in lines:
        parts = [p.strip() for p in re.split(r"\s+[·•|]\s+", line) if p.strip()]
        if (
            len(parts) > 1
            and not company
            and not NOISE_RE.search(parts[0])
            and not EXPERIENCE_RE.search(parts[0])
        ):
            company = parts.pop(0)  # "Company · Location": the company comes first
        for part in parts:
            exp = EXPERIENCE_RE.search(part)
            if exp and years is None:
                years = int(exp.group("min") or exp.group("plus"))
                continue
            if FRESHER_RE.search(part) and years is None:
                years = 0
                continue
            if (
                not location
                and PLACE_RE.search(part)
                and len(part) < 120
                and not COMPANY_SUFFIX_RE.search(part)
            ):
                location = part
                continue
            if NOISE_RE.search(part):
                continue
            if not company and len(part) < 80:
                company = part
                continue
            rest.append(part)
    if not company:
        return None
    # tracking links change in every email: then the job is known by its title + company
    job_id = match.groupdict().get("id") or _card_id(title, company)
    url = match.group(0)
    if sender.name == "linkedin":
        url = f"https://www.linkedin.com/jobs/view/{job_id}/"
    return Listing(
        source=f"alert:{sender.name}",
        external_id=job_id,
        title=title[:MAX_TITLE_CHARS],
        company=company,
        url=url,
        location=location,
        description="\n".join(rest),
        remote=bool(re.search(r"\bremote\b", location, re.IGNORECASE)),
        years=years,
    )


def _card_id(title: str, company: str) -> str:
    return hashlib.sha1(f"{title.lower()}|{company.lower()}".encode()).hexdigest()[:16]


# Wellfound alerts: "Front-end Engineer" / "Taskade / 11-50 Employees" /
# "$120–180k | Remote only, Everywhere | 2 years of exp | Full-time" ... then a "Learn More" link.
WELLFOUND_COMPANY_RE = re.compile(r"^(?P<company>.+?)\s*/\s*[\d,+\-– ]+\s*Employees\b", re.IGNORECASE)
YEARS_OF_EXP_RE = re.compile(r"(\d{1,2})\+?\s*years? of exp", re.IGNORECASE)
WELLFOUND_LOCATION_RE = re.compile(r"remote|onsite|hybrid|in office", re.IGNORECASE)


def _wellfound_text_cards(sender: AlertSender, items: list[tuple]) -> list[Listing]:
    cards = []
    for i in range(1, len(items) - 1):
        if items[i][0] != "text" or items[i - 1][0] != "text":
            continue
        company = WELLFOUND_COMPANY_RE.match(items[i][1])
        title = normalize_text(items[i - 1][1]).strip()
        if not company or not title or len(title) > MAX_TITLE_CHARS:
            continue
        details = items[i + 1][1] if items[i + 1][0] == "text" else ""
        parts = [p.strip() for p in details.split("|")]
        location = next((p for p in parts if WELLFOUND_LOCATION_RE.search(p)), "")
        years = YEARS_OF_EXP_RE.search(details)
        url = next((it[1] for it in items[i + 1 :] if it[0] == "link" and sender.job_link.search(it[1])), "")
        name = company.group("company").strip()
        cards.append(
            Listing(
                source=f"alert:{sender.name}",
                external_id=_card_id(title, name),
                title=title,
                company=name,
                url=url,
                location=location.replace("Remote only,", "Remote -").strip(),
                description=details,
                remote="remote" in location.lower(),
                years=int(years.group(1)) if years else None,
            )
        )
    return cards


def parse_alert(sender: AlertSender, msg: EmailMessage) -> list[Listing]:
    """Every job card in one alert email (each job once)."""
    items = _items(msg)
    listings: dict[str, Listing] = {}
    if sender.name == "wellfound":
        for card in _wellfound_text_cards(sender, items):
            listings.setdefault(card.external_id, card)
    for i, item in enumerate(items):
        if item[0] != "link":
            continue
        match = sender.job_link.search(item[1])
        link_lines = [normalize_text(x).strip() for x in item[2].split("\n") if x.strip()]
        title = link_lines[0] if link_lines else ""
        if not match or not title or GENERIC_LINK_TEXT_RE.match(title) or len(title) > MAX_TITLE_CHARS:
            continue
        tracking = not match.groupdict().get("id")
        if tracking and len(link_lines) < 2:
            continue  # a tracking link with one line is "Get app" / "Unsubscribe", not a job card
        lines = link_lines[1:]
        if not tracking:
            for following in items[i + 1 : i + 1 + CARD_LINES]:
                if following[0] == "link" and sender.job_link.search(following[1]):
                    break  # the next job card
                text = following[1] if following[0] == "text" else following[2]
                if text:
                    lines.append(normalize_text(text))
        listing = _card(sender, match, title, lines)
        if listing and listing.external_id not in listings:
            listings[listing.external_id] = listing
    return list(listings.values())


# ---------- the mailbox ----------


def sender_of(from_header: str) -> AlertSender | None:
    address = parseaddr(from_header)[1].lower()
    for sender in SENDERS:
        if any(address == s or address.endswith(("@" + s, "." + s)) for s in sender.senders):
            return sender
    return None


def _fetch(conn: imaplib.IMAP4, seq: bytes, what: str) -> bytes:
    _, data = conn.fetch(seq, what)
    for item in data or []:
        if isinstance(item, tuple):
            return item[1]
    return b""


def _message_key(headers: EmailMessage) -> str:
    msg_id = (headers.get("Message-ID") or "").strip()
    if msg_id:
        return msg_id
    raw = f"{headers.get('From')}|{headers.get('Date')}|{headers.get('Subject')}"
    return "no-id:" + hashlib.sha1(raw.encode()).hexdigest()


def read_alerts(fetcher: Fetcher | None = None) -> list[Listing]:
    """Read new alert emails (read-only) and return their jobs. The fetcher is not used:
    the jobs come from Gmail, nothing is downloaded from the job sites."""
    if not (settings.GMAIL_ADDRESS and settings.GMAIL_APP_PASSWORD):
        raise RuntimeError("GMAIL_ADDRESS and GMAIL_APP_PASSWORD are needed to read job-alert emails")
    since = (datetime.now() - timedelta(days=settings.JOB_ALERTS_LOOKBACK_DAYS)).strftime("%d-%b-%Y")
    listings: list[Listing] = []
    seen_now: list[SeenAlertEmail] = []
    with db.new_session() as session:
        seen = set(session.exec(select(SeenAlertEmail.message_id)).all())
    conn = imap_factory(settings.IMAP_HOST)
    try:
        conn.login(settings.GMAIL_ADDRESS, settings.GMAIL_APP_PASSWORD)
        _select_read_only(conn)
        for sender in SENDERS:
            for address in sender.senders:
                _, data = conn.search(None, f'(SINCE {since} FROM "{address}")')
                for seq in (data[0].split() if data and data[0] else [])[-MAX_EMAILS_PER_SENDER:]:
                    raw_headers = _fetch(conn, seq, "(BODY.PEEK[HEADER])")
                    headers = message_from_bytes(raw_headers, policy=policy.default)
                    key = _message_key(headers)
                    if key in seen or sender_of(headers.get("From", "")) is not sender:
                        continue
                    seen.add(key)
                    msg = message_from_bytes(_fetch(conn, seq, "(BODY.PEEK[])"), policy=policy.default)
                    jobs = parse_alert(sender, msg)
                    listings += jobs
                    seen_now.append(
                        SeenAlertEmail(message_id=key, source=f"alert:{sender.name}", jobs_found=len(jobs))
                    )
    finally:
        try:
            conn.logout()
        except (imaplib.IMAP4.error, OSError) as exc:
            log.debug("IMAP logout failed: %s", type(exc).__name__)
    with db.new_session() as session:
        for row in seen_now:
            session.merge(row)
        session.commit()
    log.info("Job alerts: %d new emails, %d jobs", len(seen_now), len(listings))
    return listings


def _select_read_only(conn: imaplib.IMAP4) -> None:
    for mailbox in MAILBOXES:
        try:
            status, _ = conn.select(mailbox, readonly=True)  # read-only: nothing changes in Gmail
        except imaplib.IMAP4.error:
            continue
        if status == "OK":
            return
    raise RuntimeError("could not open the Gmail mailbox")


ALERT_SOURCES = {"job_alerts": read_alerts}
