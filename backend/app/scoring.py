"""How well a job matches me, 0-100, from what is saved on the job (title, technologies,
years, location). Shown on the Apply manually page, which can sort by it.

Simple on purpose: it ranks a list, it never rejects a job (the filters already did that).
"""

import re

from sqlalchemy import event

from app.config import settings
from app.filters import MY_STACK_RE, MY_TECH_RE
from app.models import Job

TITLE_POINTS = 40  # my stack in the TITLE: the job is mostly about it
TECH_POINTS = 10  # each of my technologies the job mentions...
MAX_TECH_POINTS = 30  # ...up to 3
FEW_YEARS_POINTS = 20  # asks for 0-2 years (or says nothing)
SOME_YEARS_POINTS = 10  # asks for up to MAX_YEARS_EXPERIENCE
PLACE_POINTS = 10  # remote, or a city I would work in
EXTRA_TITLE_RE = re.compile(r"\b(?:full[- ]?stack|front[- ]?end|back[- ]?end|software|web)\b", re.IGNORECASE)


def match_score(job: Job) -> int:
    title = job.role or ""
    score = 0
    if MY_TECH_RE.search(title):
        score += TITLE_POINTS
    elif MY_STACK_RE.search(title) or EXTRA_TITLE_RE.search(title):
        score += TITLE_POINTS // 2
    mine = {m.lower().replace(".", "").replace("js", "") for m in MY_STACK_RE.findall(job.technology or "")}
    score += min(MAX_TECH_POINTS, TECH_POINTS * len(mine))
    if job.min_years is None or job.min_years <= 2:
        score += FEW_YEARS_POINTS
    elif job.min_years <= settings.MAX_YEARS_EXPERIENCE:
        score += SOME_YEARS_POINTS
    where = (job.location or "").lower()
    if "remote" in where or any(place in where for place in settings.allowed_locations):
        score += PLACE_POINTS
    return min(score, 100)


@event.listens_for(Job, "before_insert")
@event.listens_for(Job, "before_update")
def _keep_score_fresh(_mapper: object, _connection: object, job: Job) -> None:
    """Every save (scraper, website sources, the AI filling in the role) updates the score."""
    job.match_score = match_score(job)
