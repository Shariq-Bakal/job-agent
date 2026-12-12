"""A short cover note for job-website application forms, written by code from my_profile.json
(no AI: instant, free, and it can never invent a fact). The Apply manually page copies it."""

from app.models import Job

MAX_SKILLS = 4


def _my_skills(profile: dict) -> list[str]:
    skills = profile.get("skills") or {}
    if isinstance(skills, dict):
        return [s for group in skills.values() for s in (group if isinstance(group, list) else [group])]
    return list(skills) if isinstance(skills, list) else []


def matching_skills(job: Job, profile: dict) -> list[str]:
    """My skills the job mentions first (in the job's order), then my main ones."""
    mine = _my_skills(profile)
    wanted = [t.strip().lower() for t in (job.technology or "").split(",") if t.strip()]
    picked = [s for w in wanted for s in mine if s.lower().replace(".js", "") == w.replace(".js", "")]
    for skill in mine:
        if len(picked) >= MAX_SKILLS:
            break
        if skill not in picked:
            picked.append(skill)
    return list(dict.fromkeys(picked))[:MAX_SKILLS]


def cover_note(job: Job, profile: dict) -> str:
    role = job.role or "this role"
    at = f" at {job.company}" if job.company else ""
    skills = matching_skills(job, profile)
    years = profile.get("years_experience")
    lines = [
        f"Hi {job.company or 'Hiring'} team,",
        "",
        f"I'm applying for the {role} role{at}. "
        + (f"I have {years} years of experience" if years else "I have hands-on experience")
        + (f" with {', '.join(skills[:-1])} and {skills[-1]}." if len(skills) > 1 else "."),
    ]
    project = next(iter(profile.get("projects") or []), None)
    if isinstance(project, dict) and project.get("name"):
        fact = next(iter(project.get("facts") or []), "").strip().rstrip(".")
        fact = fact[0].lower() + fact[1:] if fact[:1].isupper() and fact[1:2].islower() else fact
        lines.append(f"Recently I built {project['name']}" + (f": {fact}." if fact else "."))
    if profile.get("notice_period"):
        lines.append(f"Notice period: {profile['notice_period']}.")
    links = [profile.get("github"), profile.get("linkedin")]
    sign = [profile.get("name"), profile.get("phone"), *links]
    lines += ["", "Thank you,", *[x for x in sign if x]]
    return "\n".join(lines)
