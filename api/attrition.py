from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel

from attrition.scorer import AttritionResult, score_all_employees
from config.settings import settings
from db.queries import get_available_employees
from db.session import get_session

attrition_router = APIRouter()


class AttritionResponse(BaseModel):
    employee_id: str
    name: str
    risk_score: float
    risk_level: str
    factors: list[str]


@attrition_router.get("/attrition", response_model=list[AttritionResponse])
async def get_attrition(
    x_internal_key: str | None = Header(default=None, alias="X-Internal-Key"),
):
    if x_internal_key != settings.INTERNAL_API_KEY:
        raise HTTPException(status_code=401, detail="Unauthorized")

    async with get_session() as session:
        employees = await get_available_employees(session, project_id=None)

    results: list[AttritionResult] = score_all_employees(employees)

    return [
        AttritionResponse(
            employee_id=r.employee_id,
            name=r.name,
            risk_score=r.risk_score,
            risk_level=r.risk_level,
            factors=r.factors,
        )
        for r in results
    ]
