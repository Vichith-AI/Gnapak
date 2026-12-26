"""Task tracking for long-horizon work: plan, progress log, blockers and a resume brief."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.exceptions import NotFoundError, ValidationError
from backend.database.models import AgentTask, TaskEntry
from backend.modules.ingestion.chunker import count_tokens
from backend.modules.security.service import AuthPrincipal, authorize_project_in_session

TASK_STATUSES = {"active", "blocked", "done", "abandoned"}
STEP_STATUSES = {"pending", "in_progress", "done", "skipped"}
ENTRY_KINDS = {"progress", "decision", "blocker", "handoff"}


def _check(value: str, allowed: set[str], label: str) -> str:
    if value not in allowed:
        raise ValidationError(f"{label} must be one of {', '.join(sorted(allowed))}")
    return value


def _new_steps(titles: list[str], start: int) -> list[dict[str, Any]]:
    clean = [t.strip() for t in titles if t and t.strip()]
    return [
        {"id": start + i, "title": t[:500], "status": "pending", "note": ""} for i, t in enumerate(clean)
    ]


def summarize(task: AgentTask) -> dict[str, Any]:
    done = sum(s["status"] in ("done", "skipped") for s in task.steps)
    return {
        "id": str(task.id),
        "project_id": str(task.project_id),
        "title": task.title,
        "goal": task.goal,
        "status": task.status,
        "steps_done": done,
        "steps_total": len(task.steps),
        "updated_at": task.updated_at.isoformat(),
    }


async def _load(
    session: AsyncSession,
    principal: AuthPrincipal,
    workspace_id: UUID,
    task_id: UUID,
    *,
    scope: str,
    lock: bool = False,
) -> AgentTask:
    stmt = select(AgentTask).where(AgentTask.id == task_id, AgentTask.workspace_id == workspace_id)
    task = await session.scalar(stmt.with_for_update() if lock else stmt)
    if task is None:
        raise NotFoundError("Task not found")
    await authorize_project_in_session(
        session, principal, workspace_id, task.project_id, required_scope=scope
    )
    return task


async def create_task(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    project_id: UUID,
    principal: AuthPrincipal,
    title: str,
    goal: str = "",
    steps: list[str] | None = None,
) -> dict[str, Any]:
    await authorize_project_in_session(session, principal, workspace_id, project_id, required_scope="write")
    if not title.strip():
        raise ValidationError("Task title cannot be empty")
    task = AgentTask(
        workspace_id=workspace_id,
        project_id=project_id,
        title=title.strip()[:300],
        goal=goal.strip(),
        status="active",
        steps=_new_steps(steps or [], 1),
        created_by=principal.actor_id,
    )
    session.add(task)
    await session.flush()
    return summarize(task)


async def list_tasks(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    project_id: UUID,
    principal: AuthPrincipal,
    status: str | None = None,
) -> list[dict[str, Any]]:
    await authorize_project_in_session(session, principal, workspace_id, project_id, required_scope="read")
    stmt = select(AgentTask).where(
        AgentTask.workspace_id == workspace_id, AgentTask.project_id == project_id
    )
    if status:
        stmt = stmt.where(AgentTask.status == _check(status, TASK_STATUSES, "status"))
    rows = await session.scalars(stmt.order_by(AgentTask.updated_at.desc()).limit(100))
    return [summarize(t) for t in rows]


async def update_task(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    principal: AuthPrincipal,
    task_id: UUID,
    note: str | None = None,
    kind: str = "progress",
    step_updates: list[dict[str, Any]] | None = None,
    add_steps: list[str] | None = None,
    resolve_blockers: list[str] | None = None,
    status: str | None = None,
    title: str | None = None,
    goal: str | None = None,
) -> dict[str, Any]:
    task = await _load(session, principal, workspace_id, task_id, scope="write", lock=True)

    steps = [dict(s) for s in task.steps]
    by_id = {s["id"]: s for s in steps}
    for change in step_updates or []:
        step = by_id.get(change.get("id"))
        if step is None:
            raise ValidationError(f"Unknown step id: {change.get('id')}")
        if "status" in change:
            step["status"] = _check(change["status"], STEP_STATUSES, "step status")
        if "note" in change:
            step["note"] = str(change["note"])[:2000]
        if change.get("title"):
            step["title"] = str(change["title"])[:500]
    if add_steps:
        steps += _new_steps(add_steps, max(by_id, default=0) + 1)
    task.steps = steps

    for raw in resolve_blockers or []:
        try:
            entry_id = UUID(str(raw))
        except ValueError as exc:
            raise ValidationError("resolve_blockers must contain entry ids") from exc
        entry = await session.scalar(
            select(TaskEntry).where(TaskEntry.id == entry_id, TaskEntry.task_id == task.id)
        )
        if entry is None or entry.kind != "blocker":
            raise ValidationError(f"No blocker with id {raw} on this task")
        entry.resolved_at = datetime.now(UTC)

    if note and note.strip():
        session.add(
            TaskEntry(
                workspace_id=workspace_id,
                project_id=task.project_id,
                task_id=task.id,
                kind=_check(kind, ENTRY_KINDS, "kind"),
                content=note.strip()[:16000],
                author=principal.actor_id,
            )
        )
    if status:
        task.status = _check(status, TASK_STATUSES, "status")
    if title and title.strip():
        task.title = title.strip()[:300]
    if goal is not None:
        task.goal = goal.strip()
    task.updated_at = datetime.now(UTC)
    await session.flush()
    return summarize(task)


async def resume_task(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    principal: AuthPrincipal,
    task_id: UUID,
    max_tokens: int = 3000,
) -> dict[str, Any]:
    """Everything a fresh agent needs to continue, within a token budget.

    Goal, plan, next step and open blockers are always included. Decisions, then the
    newest progress notes, fill what is left of the budget.
    """
    task = await _load(session, principal, workspace_id, task_id, scope="read")
    entries = (
        await session.scalars(
            select(TaskEntry).where(TaskEntry.task_id == task.id).order_by(TaskEntry.created_at.desc())
        )
    ).all()

    def render(e: TaskEntry) -> dict[str, Any]:
        return {"id": str(e.id), "kind": e.kind, "content": e.content, "at": e.created_at.isoformat()}

    next_step = next((s for s in task.steps if s["status"] == "in_progress"), None) or next(
        (s for s in task.steps if s["status"] == "pending"), None
    )
    brief: dict[str, Any] = {
        **summarize(task),
        "steps": task.steps,
        "next_step": next_step,
        "open_blockers": [render(e) for e in entries if e.kind == "blocker" and e.resolved_at is None],
        "decisions": [],
        "recent_progress": [],
    }
    used = count_tokens(str(brief))
    omitted = 0
    for bucket, kinds in (("decisions", {"decision"}), ("recent_progress", {"progress", "handoff"})):
        for entry in (e for e in entries if e.kind in kinds):
            item = render(entry)
            cost = count_tokens(str(item))
            if used + cost > max_tokens:
                omitted += 1
                continue
            used += cost
            brief[bucket].append(item)
    brief["older_entries_omitted"] = omitted
    return brief
