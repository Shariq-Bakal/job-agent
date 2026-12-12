"""Remote job boards, read from SAVED real responses (tests/data/sources). No network."""

import json
from pathlib import Path

import httpx
import pytest
from sqlmodel import select

from app import sources
from app.models import AppState, Job, JobStatus
from app.sources import common, remote
from app.sources.common import Fetcher

DATA = Path(__file__).parent / "data" / "sources"


def saved(name: str) -> bytes:
    return (DATA / name).read_bytes()


ROUTES = {
    "himalayas.app": "himalayas.json",
    "remoteok.com": "remoteok.json",
    "remotive.com": "remotive.json",
    "jobicy.com": "jobicy.json",
    "weworkremotely.com": "weworkremotely.rss",
}


@pytest.fixture
def fetcher():
    """Answers every request with the saved response for that website."""
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        return httpx.Response(200, content=saved(ROUTES[request.url.host]))

    f = Fetcher(httpx.Client(transport=httpx.MockTransport(handler)), pause=(0, 0))
    f.calls = calls
    return f


@pytest.fixture(autouse=True)
def any_age(monkeypatch):
    """The saved jobs get older every day: don't let the age limit decide these tests."""
    monkeypatch.setattr(common, "MAX_AGE_DAYS", 100_000)


def test_himalayas(fetcher):
    listings = remote.himalayas(fetcher)
    assert len(listings) == 3  # the same guid from 4 searches counts once
    first = listings[0]
    assert (first.title, first.location, first.source) == ("React Developer", "Remote - India", "himalayas")
    assert first.url.startswith("https://himalayas.app/companies/")
    assert listings[2].location == "Remote - Worldwide"  # no restrictions = anywhere
    assert first.posted_at is not None and "<" not in first.description
    searches = [r for r in fetcher.calls if r.url.path == "/jobs/api/search"]
    assert {r.url.params["country"] for r in searches} == {"India"}
    assert not any("page" in r.url.params for r in searches)  # robots.txt disallows &page=


def test_remoteok_skips_the_legal_notice(fetcher):
    listings = remote.remoteok(fetcher)
    assert [x.location for x in listings] == [
        "Remote - Bangalore, India - Remote",
        "Remote - US Only",
        "Remote - Worldwide",
    ]
    assert all(x.url.lower().startswith("https://remoteok.com/remote-jobs/") for x in listings)


def test_remotive_is_one_call(fetcher):
    listings = remote.remotive(fetcher)
    assert len(listings) == 3 and listings[0].location == "Remote - Worldwide"
    assert (
        len([r for r in fetcher.calls if r.url.host == "remotive.com" and r.url.path != "/robots.txt"]) == 1
    )


def test_jobicy(fetcher):
    listings = remote.jobicy(fetcher)
    assert [x.location for x in listings] == [
        "Remote - Anywhere",
        "Remote - Anywhere",
        "Remote - Philippines",
    ]
    assert listings[0].url.startswith("https://jobicy.com/jobs/")


def test_weworkremotely_splits_company_and_title(fetcher):
    listings = remote.weworkremotely(fetcher)
    assert len(listings) == 3  # three feeds, same saved items: each link once
    assert (listings[0].company, listings[0].title) == (
        "A.Team",
        "Senior Independent AI Engineer / Architect",
    )
    assert listings[0].location == "Remote - Anywhere in the World"


def test_region_filter_on_saved_jobs():
    assert common.location_problem(_listing("Remote - Worldwide"), ["remote"]) is None
    assert common.location_problem(_listing("Remote - Anywhere in the World"), ["remote"]) is None
    assert common.location_problem(_listing("Remote - Philippines"), ["remote"])
    assert common.location_problem(_listing("Remote - US Only"), ["remote"])
    assert common.location_problem(_listing("Remote - region not given"), ["remote"])


def _listing(where: str) -> common.Listing:
    return common.Listing("x", "1", "React Developer", "Acme", "https://x", location=where, remote=True)


def test_run_group_saves_jobs_and_records_each_source(fetcher, session, notifications):
    results = sources.run_group("remote", fetcher=fetcher)
    assert set(results) == {"himalayas", "remoteok", "jobicy", "weworkremotely"}  # remotive: robots.txt
    assert all("error" not in r for r in results.values()), results
    jobs = session.exec(select(Job)).all()
    # only the React Developer jobs open to India pass (senior / sales / US-only are filtered)
    assert {j.source for j in jobs} == {"himalayas"}
    assert all(j.status in (JobStatus.apply_manually, JobStatus.new) and j.apply_url for j in jobs)
    assert results["himalayas"]["apply_manually"] + results["himalayas"]["emailed"] == len(jobs) > 0
    assert results["remoteok"]["rejected"] == 3
    saved_state = session.get(AppState, "SOURCE_LAST:himalayas")
    assert json.loads(saved_state.value)["found"] == 3
    assert notifications and notifications[-1][0] == "New jobs from websites"
    # a second run finds the same jobs again: nothing new, no duplicates
    again = sources.run_group("remote", fetcher=fetcher)
    assert again["himalayas"]["known"] == len(jobs)
    assert again["himalayas"]["emailed"] + again["himalayas"]["apply_manually"] == 0
    assert len(session.exec(select(Job)).all()) == len(jobs)


def test_one_broken_source_does_not_stop_the_others(session):
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="")
        if request.url.host == "remoteok.com":
            return httpx.Response(500)
        return httpx.Response(200, content=saved(ROUTES[request.url.host]))

    f = Fetcher(httpx.Client(transport=httpx.MockTransport(handler)), pause=(0, 0))
    results = sources.run_group("remote", only=["remoteok", "jobicy"], fetcher=f)
    assert "error" in results["remoteok"] and "error" not in results["jobicy"]


def test_himalayas_search_is_allowed_by_its_real_robots_txt():
    rules = common.parse_robots("User-Agent: *\nAllow: /\nDisallow: /jobs?q=\nDisallow: /jobs*&page=\n")
    assert rules.allows("/jobs/api/search?q=react&country=India")
    assert not rules.allows("/jobs/api/search?q=react&country=India&page=2")


def test_remotive_is_off_because_its_robots_txt_disallows_the_api():
    assert "remotive" not in remote.REMOTE_SOURCES
    assert not common.parse_robots("User-agent: *\nDisallow: /api/*\n").allows("/api/remote-jobs")
