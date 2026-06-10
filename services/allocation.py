from datetime import datetime, timezone

from db.queries import EmployeeData

_SENIORITY_MIN_LEVEL = {
    "JUNIOR": 1,
    "MID": 2,
    "SENIOR": 3,
}

_SKILL_ALIASES: dict[str, list[str]] = {
    "react": ["react.js", "reactjs"],
    "node.js": ["node", "nodejs"],
    "vue": ["vue.js", "vuejs"],
    "angular": ["angular.js", "angularjs"],
    "postgresql": ["postgres", "pg"],
    "mongodb": ["mongo"],
    "kubernetes": ["k8s"],
    "machine learning": ["ml"],
    "artificial intelligence": ["ai"],
    "ui/ux design": ["ux design", "ui design", "ux", "user experience"],
    "system architecture": ["software architecture", "solution architecture"],
    "devops": ["dev ops"],
    "data engineering": ["data engineer"],
    "security engineering": ["cybersecurity", "information security"],
}

_ALIAS_TO_CANONICAL: dict[str, str] = {
    alias: canonical
    for canonical, aliases in _SKILL_ALIASES.items()
    for alias in aliases
}


def _normalize_skill(name: str) -> str:
    lowered = name.lower().strip()
    return _ALIAS_TO_CANONICAL.get(lowered, lowered)


def score_employees_for_task(
    required_skills: list[str],
    min_level: int,
    seniority: str,
    employees: list[EmployeeData],
) -> list[str]:
    now = datetime.now(timezone.utc)
    effective_min_level = max(min_level, _SENIORITY_MIN_LEVEL.get(seniority, 2))
    required_normalized = [_normalize_skill(s) for s in required_skills]
    n_required = max(len(required_normalized), 1)

    scored: list[tuple[float, str]] = []

    for emp in employees:
        if emp.workload_percent >= 90:
            continue
        if emp.available_from is not None:
            avail = emp.available_from
            if avail.tzinfo is None:
                avail = avail.replace(tzinfo=timezone.utc)
            if avail > now:
                continue

        emp_skills_normalized = {
            _normalize_skill(s.name): s.level for s in emp.skills
        }

        skill_score = 0.0
        for req in required_normalized:
            level = emp_skills_normalized.get(req)
            if level is not None and level >= effective_min_level:
                skill_score += 1.0
            elif level is not None and level >= effective_min_level - 1:
                skill_score += 0.4
        skill_score /= n_required

        avail_score = 1.0 - (emp.workload_percent / 100.0)

        perf_score = min(max(float(emp.performance_score), 0.0), 1.0)
        engage_score = min(max(float(emp.engagement_score), 0.0), 1.0)

        composite = (
            skill_score   * 0.50 +
            avail_score   * 0.25 +
            perf_score    * 0.15 +
            engage_score  * 0.10
        )
        scored.append((composite, emp.id))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [emp_id for _, emp_id in scored[:2]]
