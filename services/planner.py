import json
import traceback

import aio_pika
from openai import AsyncOpenAI
from pydantic import BaseModel, ValidationError

from config.settings import settings
from db.queries import get_available_employees, get_all_skills
from messaging.schemas import (
    PlanJobMessage,
    PlanProgressMessage,
    PlanResultMessage,
    PhaseResult,
    TaskResult,
    RequiredSkillResult,
)
from messaging.publisher import publish_progress
from prompts.planning_prompt import SYSTEM_PROMPT, build_planning_prompt
from services.allocation import score_employees_for_task, _normalize_skill
from services.document_parser import parse_document
from services.minio_client import minio_client

# ---------------------------------------------------------------------------
# Langfuse setup — gracefully disabled when credentials are not configured
# ---------------------------------------------------------------------------
_langfuse = None

if settings.LANGFUSE_PUBLIC_KEY and settings.LANGFUSE_SECRET_KEY:
    try:
        from langfuse import Langfuse
        _langfuse = Langfuse(
            public_key=settings.LANGFUSE_PUBLIC_KEY,
            secret_key=settings.LANGFUSE_SECRET_KEY,
            host=settings.LANGFUSE_HOST,
        )
        print("Langfuse tracing enabled")
    except Exception as exc:
        print(f"WARNING: Langfuse init failed, tracing disabled: {exc}")


# ---------------------------------------------------------------------------
# Internal validation schemas
# ---------------------------------------------------------------------------

class _PhaseSchema(BaseModel):
    title: str
    description: str
    durationDays: int
    order: int


class _TaskSchema(BaseModel):
    title: str
    description: str
    phaseOrder: int
    effortHours: int
    requiredSkills: list[str]
    seniorityLevel: str = "MID"


class _PlanSchema(BaseModel):
    phases: list[_PhaseSchema]
    tasks: list[_TaskSchema]


# ---------------------------------------------------------------------------
# Noop span — used when Langfuse is disabled so call sites need no if-guards
# ---------------------------------------------------------------------------

class _NoopSpan:
    def end(self, **_): pass
    def update(self, **_): pass


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

async def _progress(
    job: PlanJobMessage,
    step: int,
    label: str,
    channel: aio_pika.abc.AbstractChannel | None,
) -> None:
    print(f"[{job.jobId}] step {step}: {label}")
    if channel is not None:
        try:
            await publish_progress(
                PlanProgressMessage(jobId=job.jobId, step=step, label=label),
                channel,
            )
        except Exception as exc:
            print(f"[{job.jobId}] failed to publish progress: {exc}")


def _build_team_context(employees, all_skills) -> str | None:
    if not employees and not all_skills:
        return None

    skill_names = sorted({s.name for s in all_skills}) if all_skills else []
    lines: list[str] = [
        f"Available engineers: {len(employees)}",
    ]
    if skill_names:
        sample = skill_names[:40]
        lines.append(f"Skills present in team: {', '.join(sample)}")
        if len(skill_names) > 40:
            lines.append(f"(and {len(skill_names) - 40} more)")

    depts = {}
    for e in employees:
        depts[e.department] = depts.get(e.department, 0) + 1
    if depts:
        dept_str = ", ".join(f"{d} ({n})" for d, n in sorted(depts.items()))
        lines.append(f"Departments: {dept_str}")

    return "\n".join(lines)


def _normalize_phases(phases: list[_PhaseSchema]) -> list[_PhaseSchema]:
    sorted_phases = sorted(phases, key=lambda p: p.order)
    for i, phase in enumerate(sorted_phases, start=1):
        phase.order = i
    return sorted_phases


def _validate_and_fix_plan(parsed: _PlanSchema) -> _PlanSchema:
    if len(parsed.phases) < 1:
        raise ValueError("AI returned no phases")
    if len(parsed.tasks) < 1:
        raise ValueError("AI returned no tasks")

    parsed.phases = _normalize_phases(parsed.phases)
    valid_orders = {p.order for p in parsed.phases}

    for task in parsed.tasks:
        if task.phaseOrder not in valid_orders:
            task.phaseOrder = min(valid_orders)
        task.effortHours = max(4, min(task.effortHours, 120))
        if task.seniorityLevel not in ("JUNIOR", "MID", "SENIOR"):
            task.seniorityLevel = "MID"

    for phase in parsed.phases:
        phase.durationDays = max(7, min(phase.durationDays, 90))

    return parsed


async def _call_openai(
    client: AsyncOpenAI,
    messages: list[dict],
    job_id: str,
) -> str:
    response = await client.chat.completions.create(
        model=settings.OPENAI_MODEL,
        max_tokens=8192,
        temperature=0.3,
        response_format={"type": "json_object"},
        messages=messages,
    )
    return response.choices[0].message.content, response.usage


async def _generate_plan_with_retry(
    client: AsyncOpenAI,
    messages: list[dict],
    job_id: str,
    trace,
) -> _PlanSchema:
    generation = None
    if trace is not None:
        generation = trace.generation(
            name="openai-plan",
            model=settings.OPENAI_MODEL,
            input=messages,
            model_parameters={"max_tokens": 8192, "temperature": 0.3, "response_format": "json_object"},
        )

    print(f"[{job_id}] Calling OpenAI model {settings.OPENAI_MODEL}")
    raw_text, usage = await _call_openai(client, messages, job_id)
    print(f"[{job_id}] OpenAI response received ({len(raw_text)} chars)")

    if generation is not None:
        generation.end(
            output=raw_text,
            usage={
                "input": usage.prompt_tokens if usage else None,
                "output": usage.completion_tokens if usage else None,
                "total": usage.total_tokens if usage else None,
                "unit": "TOKENS",
            },
        )

    try:
        parsed = _PlanSchema.model_validate_json(raw_text)
        return _validate_and_fix_plan(parsed)
    except (ValidationError, ValueError, json.JSONDecodeError) as first_error:
        print(f"[{job_id}] First response invalid ({first_error}), retrying with correction prompt")

    correction_messages = messages + [
        {"role": "assistant", "content": raw_text},
        {
            "role": "user",
            "content": (
                f"Your response failed validation with this error: {first_error}\n\n"
                "Fix the JSON so it matches the schema exactly. Common issues to check:\n"
                "- Every task's phaseOrder must match an existing phase order value\n"
                "- effortHours must be an integer between 4 and 120\n"
                "- seniorityLevel must be exactly JUNIOR, MID, or SENIOR\n"
                "- requiredSkills must be a non-empty list of strings\n"
                "- No extra keys, no markdown fences\n"
                "Respond with corrected JSON only."
            ),
        },
    ]

    print(f"[{job_id}] Calling OpenAI (retry attempt)")
    raw_retry, _ = await _call_openai(client, correction_messages, job_id)
    print(f"[{job_id}] Retry response received ({len(raw_retry)} chars)")

    parsed = _PlanSchema.model_validate_json(raw_retry)
    return _validate_and_fix_plan(parsed)


# ---------------------------------------------------------------------------
# Main orchestrator
# ---------------------------------------------------------------------------

async def run_planning_job(
    job: PlanJobMessage,
    session,
    channel: aio_pika.abc.AbstractChannel | None = None,
) -> PlanResultMessage:

    trace = None
    if _langfuse is not None:
        trace = _langfuse.trace(
            name="plan-job",
            id=job.jobId,
            input={"projectId": job.projectId, "hasFile": job.fileKey is not None},
            metadata={"requestedAt": job.requestedAt, "title": job.title},
        )

    def _span(name: str, **kwargs):
        if trace is not None:
            return trace.span(name=name, **kwargs)
        return _NoopSpan()

    try:
        # Step 1 — Get project text
        await _progress(job, 1, "Reading requirements", channel)
        s1 = _span("fetch_document")
        if job.fileKey is not None:
            file_bytes, filename = await minio_client.get_file_bytes(job.fileKey)
            project_text = parse_document(file_bytes, filename)
        else:
            project_text = job.rawInput

        if not project_text.strip() and job.fileKey is None:
            raise ValueError("No project input provided (rawInput and fileKey are both empty)")
        if len(project_text.strip()) < 20:
            raise ValueError("Project description too short (minimum 20 characters)")

        s1.end(output={"chars": len(project_text)})
        print(f"[{job.jobId}] Project text acquired ({len(project_text)} chars)")

        # Step 2 — Fetch employees and skills from DB (skipped for pre-project plans)
        await _progress(job, 2, "Loading team data", channel)
        s2 = _span("fetch_db_data")
        if job.projectId is not None:
            employees = await get_available_employees(session, job.projectId)
            all_skills = await get_all_skills(session)
        else:
            employees = []
            all_skills = []
            print(f"[{job.jobId}] Pre-project plan — skipping employee fetch")
        skill_lookup = {_normalize_skill(s.name): s for s in all_skills}
        s2.end(output={"employees": len(employees), "skills": len(all_skills)})
        print(f"[{job.jobId}] Fetched {len(employees)} employees, {len(all_skills)} skills")

        # Step 3 — Generate plan with AI (with retry on bad output)
        await _progress(job, 3, "Generating plan with AI", channel)
        client = AsyncOpenAI(api_key=settings.OPENAI_API_KEY)
        team_context = _build_team_context(employees, all_skills)
        prompt = build_planning_prompt(project_text, title=job.title, team_context=team_context)
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ]

        parsed = await _generate_plan_with_retry(client, messages, job.jobId, trace)
        sorted_phases = parsed.phases  # already normalized and sorted by _validate_and_fix_plan

        print(f"[{job.jobId}] Plan validated: {len(sorted_phases)} phases, {len(parsed.tasks)} tasks")

        # Step 4 — Compute phase start offsets
        await _progress(job, 4, "Structuring the plan", channel)
        s4 = _span("structure_plan")
        start_offsets: dict[int, int] = {}
        cumulative = 0
        for phase in sorted_phases:
            start_offsets[phase.order] = cumulative
            cumulative += phase.durationDays
        s4.end(output={"phases": len(sorted_phases), "tasks": len(parsed.tasks), "totalDays": cumulative})

        # Step 5 — Resolve skill names to IDs and run allocation
        await _progress(job, 5, "Matching team members", channel)
        s5 = _span("allocate_employees")

        sorted_tasks = sorted(parsed.tasks, key=lambda t: t.phaseOrder)
        task_results: list[TaskResult] = []

        for task in sorted_tasks:
            resolved_skills: list[RequiredSkillResult] = []
            for skill_name in task.requiredSkills:
                key = _normalize_skill(skill_name)
                match = skill_lookup.get(key)
                if match:
                    resolved_skills.append(
                        RequiredSkillResult(skillId=match.id, skillName=match.name)
                    )
                else:
                    resolved_skills.append(
                        RequiredSkillResult(skillId=None, skillName=skill_name)
                    )

            suggested_ids = score_employees_for_task(
                required_skills=task.requiredSkills,
                min_level=1,
                seniority=task.seniorityLevel,
                employees=employees,
            )

            task_results.append(
                TaskResult(
                    title=task.title,
                    description=task.description,
                    phaseOrder=task.phaseOrder,
                    effortHours=task.effortHours,
                    status="PENDING",
                    requiredSkills=resolved_skills,
                    suggestedEmployeeIds=suggested_ids,
                )
            )

        s5.end(output={"tasks_allocated": len(task_results)})

        # Step 6 — Build result
        result = PlanResultMessage(
            jobId=job.jobId,
            status="DONE",
            phases=[
                PhaseResult(
                    title=p.title,
                    description=p.description,
                    durationDays=p.durationDays,
                    startOffset=start_offsets[p.order],
                    order=p.order,
                )
                for p in sorted_phases
            ],
            tasks=task_results,
        )

        if trace is not None:
            trace.update(
                output={
                    "status": "DONE",
                    "phases": len(sorted_phases),
                    "tasks": len(task_results),
                    "totalDays": cumulative,
                },
                level="DEFAULT",
            )

        return result

    except Exception as exc:
        print(f"[{job.jobId}] Planning failed: {exc}")
        traceback.print_exc()

        if trace is not None:
            trace.update(
                output={"status": "FAILED", "error": str(exc)},
                level="ERROR",
            )

        return PlanResultMessage(
            jobId=job.jobId,
            status="FAILED",
            errorMessage=str(exc),
        )

    finally:
        if _langfuse is not None:
            _langfuse.flush()
