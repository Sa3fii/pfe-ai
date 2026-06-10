from pydantic import BaseModel
from typing import Literal


class PlanJobMessage(BaseModel):
    jobId: str
    projectId: str | None  # null for pre-project plans
    title: str | None = None  # working name when projectId is null
    rawInput: str        # project text, empty if file upload
    fileKey: str | None  # MinIO key e.g. "uploads/uuid-brief.pdf"
    requestedAt: str     # ISO 8601


class PhaseResult(BaseModel):
    title: str
    description: str
    durationDays: int
    startOffset: int     # days from project start
    order: int           # starts at 1


class RequiredSkillResult(BaseModel):
    skillId: str | None  # resolved UUID from Skill table
    skillName: str       # display name


class TaskResult(BaseModel):
    title: str
    description: str
    phaseOrder: int
    effortHours: int
    status: str = "PENDING"
    requiredSkills: list[RequiredSkillResult]
    suggestedEmployeeIds: list[str]  # max 2 UUIDs


class PlanResultMessage(BaseModel):
    jobId: str
    status: Literal["DONE", "FAILED"]
    phases: list[PhaseResult] | None = None
    tasks: list[TaskResult] | None = None
    errorMessage: str | None = None


class PlanProgressMessage(BaseModel):
    jobId: str
    step: int     # 1-based, matches PLAN_STEPS order
    label: str    # human-readable step description
