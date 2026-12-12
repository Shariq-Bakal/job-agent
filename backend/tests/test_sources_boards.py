"""Company career pages (Greenhouse, Lever, Ashby), read from SAVED real responses. No network."""

import json
from pathlib import Path

import httpx
import pytest
import yaml
from sqlmodel import select

from app import sources
from app.models import Job, JobStatus
from app.sources import boards, common
from app.sources.common import Fetcher

DATA = Path(__file__).parent / "data" / "sources"
HOSTS = {
    "boards-api.greenhouse.io": "greenhouse.json",
    "api.lever.co": "lever.json",
    "api.ashbyhq.com": "ashby.json",
}


def fetcher_for(answers: dict[str, bytes], calls: list | None = None) -> Fetcher:
    def handler(request: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(request)
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /embed/")
        body = answers.get(request.url.host)
        return httpx.Response(200, content=body) if body is not None else httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(handler), headers={"User-Agent": common.USER_AGENT})
    return Fetcher(client, pause=(0, 0))


@pytest.fixture
def saved():
    return {host: (DATA / name).read_bytes() for host, name in HOSTS.items()}


@pytest.fixture(autouse=True)
def any_age(monkeypatch):
    monkeypatch.setattr(common, "MAX_AGE_DAYS", 100_000)


def test_the_company_list_is_valid_and_big_enough():
    data = boards.load_boards()
    total = sum(len(v) for v in data.values())
    assert total >= 100
    for platform, companies in data.items():
        names = [c["board"] for c in companies]
        assert len(names) == len(set(names)), f"{platform}: a board is listed twice"
        assert all(c.get("name") for c in companies)


def test_greenhouse(saved):
    jobs = boards.greenhouse_jobs(fetcher_for(saved), {"board": "druva", "name": "Druva"})
    assert len(jobs) == 3
    first = jobs[0]
    assert (first.source, first.company, first.location) == ("greenhouse", "Druva", "Santa Clara, CA")
    assert first.external_id.startswith("druva/") and first.url.startswith("https://")
    assert "<" not in first.description and "&lt;" not in first.description


def test_lever_marks_india_jobs(saved):
    jobs = boards.lever_jobs(fetcher_for(saved), {"board": "fampay", "name": "Fam", "country": "India"})
    assert [j.location for j in jobs] == ["Bengaluru, India"] * 3
    assert jobs[0].url.startswith("https://jobs.lever.co/fampay/") and jobs[0].india_company
    assert jobs[0].posted_at is not None


def test_ashby_remote_and_country(saved):
    jobs = boards.ashby_jobs(fetcher_for(saved), {"board": "atlan", "name": "Atlan"})
    assert jobs[0].location == "Remote - India" and jobs[0].remote
    assert jobs[2].location == "United States" and not jobs[2].remote


def test_daily_run_reads_the_yaml_and_keeps_only_my_jobs(saved, session, monkeypatch, tmp_path):
    lever = json.loads(saved["api.lever.co"])
    lever[0] |= {"text": "Frontend Developer (React)", "descriptionPlain": "React, TypeScript. 1-3 years."}
    saved["api.lever.co"] = json.dumps(lever).encode()
    path = tmp_path / "company_boards.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "greenhouse": [{"name": "Druva", "board": "druva"}],
                "lever": [{"name": "Fam", "board": "fampay", "country": "India"}],
                "ashby": [{"name": "Atlan", "board": "atlan"}],
            }
        )
    )
    monkeypatch.setattr(boards, "BOARDS_FILE", path)
    calls = []
    results = sources.run_group("boards", fetcher=fetcher_for(saved, calls))
    assert {k: v["found"] for k, v in results.items()} == {"greenhouse": 3, "lever": 3, "ashby": 3}
    job = session.exec(select(Job)).one()  # sales / analyst / senior jobs are filtered out
    assert (job.role, job.company) == ("Frontend Developer (React)", "Fam")
    assert job.status == JobStatus.apply_manually
    assert job.apply_url.startswith("https://jobs.lever.co/fampay/")
    assert all(r.headers["User-Agent"] == common.USER_AGENT for r in calls)


def test_the_real_fetcher_sends_only_the_generic_user_agent():
    fetcher = Fetcher()
    assert fetcher.client.headers["User-Agent"] == "job-agent/1.0 (personal job search tool)"
    fetcher.close()


def test_a_closed_board_is_skipped_not_fatal(saved, monkeypatch, tmp_path, engine):
    path = tmp_path / "company_boards.yaml"
    path.write_text("lever:\n  - {name: Gone, board: gone}\n  - {name: Fam, board: fampay}\n")
    monkeypatch.setattr(boards, "BOARDS_FILE", path)
    del saved["api.lever.co"]  # every lever board answers 404
    result = sources.run_group("boards", only=["lever"], fetcher=fetcher_for(saved))["lever"]
    assert "error" not in result and result["found"] == 0
