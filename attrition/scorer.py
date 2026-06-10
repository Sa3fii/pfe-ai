from dataclasses import dataclass

from db.queries import EmployeeData


@dataclass
class AttritionResult:
    employee_id: str
    name: str
    risk_score: float
    risk_level: str
    factors: list[str]


def compute_attrition_risk(employee: EmployeeData) -> AttritionResult:
    score = 0.0
    factors: list[str] = []

    if employee.workload_percent > 85:
        score += 0.35
        factors.append(f"Critical overload ({employee.workload_percent:.0f}%)")
    elif employee.workload_percent > 70:
        score += 0.20
        factors.append(f"High workload ({employee.workload_percent:.0f}%)")

    if employee.engagement_score < 0.4:
        score += 0.30
        factors.append("Low engagement score")
    elif employee.engagement_score < 0.6:
        score += 0.15
        factors.append("Below average engagement")

    if employee.performance_score < 0.5:
        score += 0.25
        factors.append("Low performance score")

    if employee.workload_percent == 0:
        score += 0.20
        factors.append("No active assignment (bench)")

    score = min(score, 1.0)

    if score < 0.3:
        risk_level = "LOW"
    elif score < 0.6:
        risk_level = "MEDIUM"
    else:
        risk_level = "HIGH"

    return AttritionResult(
        employee_id=employee.id,
        name=employee.name,
        risk_score=round(score, 2),
        risk_level=risk_level,
        factors=factors,
    )


def score_all_employees(employees: list[EmployeeData]) -> list[AttritionResult]:
    results = [compute_attrition_risk(emp) for emp in employees]
    results.sort(key=lambda r: r.risk_score, reverse=True)
    return results
