from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass
class SkillData:
    id: str
    name: str
    category: str
    level: int  # 1-5


@dataclass
class EmployeeData:
    id: str
    name: str
    title: str
    department: str
    capacity_hours: int
    performance_score: float
    engagement_score: float
    workload_percent: float
    available_from: datetime | None
    skills: list[SkillData] = field(default_factory=list)


@dataclass
class ProjectData:
    id: str
    name: str
    description: str


@dataclass
class SkillRecord:
    id: str
    name: str
    category: str


async def get_project(session: AsyncSession, project_id: str) -> ProjectData | None:
    result = await session.execute(
        text('SELECT id, name, description FROM "Project" WHERE id = :id'),
        {"id": project_id},
    )
    row = result.fetchone()
    if row is None:
        return None
    return ProjectData(id=str(row.id), name=row.name, description=row.description)


async def get_available_employees(
    session: AsyncSession,
    project_id: str | None = None,
) -> list[EmployeeData]:
    exclude_clause = ""
    params: dict = {}

    if project_id:
        exclude_clause = """
            AND e.id NOT IN (
                SELECT "employeeId" FROM "Assignment"
                WHERE "projectId" = :project_id
            )
        """
        params["project_id"] = project_id

    query = text(f"""
        SELECT
            e.id,
            e.name,
            e.title,
            e.department,
            e."capacityHours",
            e."performanceScore",
            e."engagementScore",
            e."availableFrom",
            COALESCE(
                SUM(a."hoursPerWeek")
                    FILTER (
                        WHERE a."endDate" IS NULL OR a."endDate" > NOW()
                    ),
                0
            ) AS active_hours
        FROM "Employee" e
        LEFT JOIN "Assignment" a ON a."employeeId" = e.id
        WHERE (e."availableFrom" IS NULL OR e."availableFrom" <= NOW())
          {exclude_clause}
        GROUP BY
            e.id, e.name, e.title, e.department,
            e."capacityHours", e."performanceScore",
            e."engagementScore", e."availableFrom"
    """)

    result = await session.execute(query, params)
    rows = result.fetchall()

    if not rows:
        return []

    employee_ids = [str(row.id) for row in rows]

    skills_result = await session.execute(
        text("""
            SELECT id, name, category, level, "employeeId"
            FROM "Skill"
            WHERE "employeeId" = ANY(:ids)
        """),
        {"ids": employee_ids},
    )
    skills_by_employee: dict[str, list[SkillData]] = {}
    for sr in skills_result.fetchall():
        emp_id = str(sr.employeeId)
        skills_by_employee.setdefault(emp_id, []).append(
            SkillData(
                id=str(sr.id),
                name=sr.name,
                category=sr.category,
                level=sr.level,
            )
        )

    employees: list[EmployeeData] = []
    for row in rows:
        emp_id = str(row.id)
        capacity = row.capacityHours or 1
        active_hours = float(row.active_hours or 0)
        workload_percent = (active_hours / capacity) * 100

        employees.append(
            EmployeeData(
                id=emp_id,
                name=row.name,
                title=row.title,
                department=row.department,
                capacity_hours=capacity,
                performance_score=float(row.performanceScore or 0),
                engagement_score=float(row.engagementScore or 0),
                workload_percent=workload_percent,
                available_from=row.availableFrom,
                skills=skills_by_employee.get(emp_id, []),
            )
        )

    return employees


async def get_all_skills(session: AsyncSession) -> list[SkillRecord]:
    # Skills in Prisma are per-employee; get one representative record per unique name
    result = await session.execute(
        text("""
            SELECT DISTINCT ON (name) id, name, category
            FROM "Skill"
            ORDER BY name, id
        """)
    )
    return [
        SkillRecord(id=str(row.id), name=row.name, category=row.category)
        for row in result.fetchall()
    ]
