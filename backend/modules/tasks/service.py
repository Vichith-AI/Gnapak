"""Task tracking for long work: scope, plan, who is on it, what happened, and a handover brief."""

import re
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.secrets import refuse_secrets
from backend.core.exceptions import NotFoundError, ValidationError
from backend.database.models import AgentTask, MemoryEvent, TaskEntry
from backend.modules.ingestion.chunker import count_tokens
from backend.modules.memory.refs import find_by_ref
from backend.modules.security.service import AuthPrincipal, authorize_project_in_session

TASK_STATUSES = {"active", "blocked", "done", "abandoned"}
STEP_STATUSES = {"pending", "in_progress", "done", "skipped"}
ENTRY_KINDS = {"progress", "decision", "blocker", "handoff"}
REF_KINDS = ("files", "branches", "commits", "links")
OPEN = ("active", "blocked")
STALE_AFTER = timedelta(days=3)
WORKING_WITHIN = timedelta(hours=2)
_MAX_REFS = 200


def _check(value: str, allowed: set[str], label: str) -> str:
    if value not in allowed:
        raise ValidationError(f"{label} must be one of {', '.join(sorted(allowed))}")
    return value


def _new_steps(titles: list[str], start: int) -> list[dict[str, Any]]:
    clean = [str(t).strip() for t in titles if t and str(t).strip()]
    return [
        {"id": start + i, "title": t[:500], "status": "pending", "note": ""} for i, t in enumerate(clean)
    ]


def _merge_refs(known: dict[str, Any], added: dict[str, list[str]] | None) -> dict[str, list[str]]:
    """Add files, branches, commits and links, newest last, without repeats."""
    out = {k: list(known.get(k) or []) for k in REF_KINDS}
    for kind, values in (added or {}).items():
        if kind not in REF_KINDS:
            raise ValidationError(f"refs can hold: {', '.join(REF_KINDS)}")
        if isinstance(values, str) or not isinstance(values, list):
            raise ValidationError(f"{kind} must be a list of texts")
        for value in values:
            text = str(value).strip()[:500]
            if not text:
                continue
            if kind == "links" and not re.match(r"https?://", text):
                raise ValidationError("links must start with http:// or https://")
            if text in out[kind]:
                out[kind].remove(text)
            out[kind].append(text)
        out[kind] = out[kind][-_MAX_REFS:]
    return {k: v for k, v in out.items() if v}


def next_step(task: AgentTask) -> dict[str, Any] | None:
    for status in ("in_progress", "pending"):
        if step := next((s for s in task.steps if s["status"] == status), None):
            return step
    return None


def is_stale(task: AgentTask) -> bool:
    return task.status in OPEN and datetime.now(UTC) - task.updated_at > STALE_AFTER


def summarize(task: AgentTask) -> dict[str, Any]:
    done = sum(s["status"] in ("done", "skipped") for s in task.steps)
    upcoming = next_step(task)
    return {
        "id": str(task.id),
        "project_id": str(task.project_id),
        "title": task.title,
        "goal": task.goal,
        "scope": task.scope,
        "status": task.status,
        "steps_done": done,
        "steps_total": len(task.steps),
        "next_step": upcoming["title"] if upcoming else None,
        "worker": task.worker_name,
        "worker_seen_at": task.worker_seen_at.isoformat() if task.worker_seen_at else None,
        "stale": is_stale(task),
        "created_at": task.created_at.isoformat(),
        "updated_at": task.updated_at.isoformat(),
    }


async def _load(
    session: AsyncSession,
    principal: AuthPrincipal,
    workspace_id: UUID,
    task_id: UUID | str,
    *,
    scope: str,
    lock: bool = False,
) -> AgentTask:
    task = await find_by_ref(session, workspace_id, task_id, (AgentTask,))
    if task is None:
        raise NotFoundError(f"No task with id '{task_id}'. Call list_tasks to see the ids.")
    await authorize_project_in_session(
        session, principal, workspace_id, task.project_id, required_scope=scope
    )
    if lock:
        await session.refresh(task, with_for_update=True)
    return task


def _claim(task: AgentTask, principal: AuthPrincipal, agent: str | None) -> str | None:
    """Mark who is working on the task now. Returns a warning when someone else just was."""
    now = datetime.now(UTC)
    name = (agent or "").strip()[:120] or principal.display_name
    worker = f"{principal.actor_id}:{name.lower()}"[:255]
    warning = None
    if (
        task.worker_id
        and task.worker_id != worker
        and task.worker_seen_at
        and now - task.worker_seen_at < WORKING_WITHIN
    ):
        minutes = int((now - task.worker_seen_at).total_seconds() // 60)
        warning = (
            f"{task.worker_name} was working on this {minutes} minutes ago and may still be. "
            "Check before changing the same files."
        )
    task.worker_id, task.worker_name, task.worker_seen_at = worker, name, now
    return warning


async def create_task(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    project_id: UUID,
    principal: AuthPrincipal,
    title: str,
    goal: str = "",
    scope: str = "",
    steps: list[str] | None = None,
    refs: dict[str, list[str]] | None = None,
    agent: str | None = None,
) -> dict[str, Any]:
    await authorize_project_in_session(session, principal, workspace_id, project_id, required_scope="write")
    if not title.strip():
        raise ValidationError("Task title cannot be empty")
    refuse_secrets(title, goal, scope, steps, refs)
    twin = await session.scalar(
        select(AgentTask).where(
            AgentTask.project_id == project_id,
            AgentTask.status.in_(OPEN),
            func.lower(AgentTask.title) == title.strip()[:300].lower(),
        )
    )
    if twin is not None:
        return {
            **summarize(twin),
            "note": "An open task with this title already exists, so no new one was made. Use resume_task on it.",
        }
    task = AgentTask(
        workspace_id=workspace_id,
        project_id=project_id,
        title=title.strip()[:300],
        goal=goal.strip()[:16000],
        scope=scope.strip()[:16000],
        refs=_merge_refs({}, refs),
        status="active",
        steps=_new_steps(steps or [], 1),
        created_by=principal.actor_id,
    )
    _claim(task, principal, agent)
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
    limit: int = 100,
    offset: int = 0,
) -> list[dict[str, Any]]:
    """Open work first, then finished work, newest first. status may also be 'open'."""
    await authorize_project_in_session(session, principal, workspace_id, project_id, required_scope="read")
    stmt = select(AgentTask).where(
        AgentTask.workspace_id == workspace_id, AgentTask.project_id == project_id
    )
    if status == "open":
        stmt = stmt.where(AgentTask.status.in_(OPEN))
    elif status:
        stmt = stmt.where(AgentTask.status == _check(status, TASK_STATUSES, "status"))
    closed = case((AgentTask.status.in_(OPEN), 0), else_=1)
    rows = await session.scalars(stmt.order_by(closed, AgentTask.updated_at.desc()).limit(limit).offset(offset))
    return [summarize(t) for t in rows]


async def update_task(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    principal: AuthPrincipal,
    task_id: UUID | str,
    note: str | None = None,
    kind: str = "progress",
    step_updates: list[dict[str, Any]] | None = None,
    add_steps: list[str] | None = None,
    resolve_blockers: list[str] | None = None,
    status: str | None = None,
    title: str | None = None,
    goal: str | None = None,
    scope: str | None = None,
    refs: dict[str, list[str]] | None = None,
    agent: str | None = None,
) -> dict[str, Any]:
    task = await _load(session, principal, workspace_id, task_id, scope="write", lock=True)
    _check(kind, ENTRY_KINDS, "kind")
    refuse_secrets(note, step_updates, add_steps, title, goal, scope, refs)

    steps = [dict(s) for s in task.steps]
    by_id = {s["id"]: s for s in steps}
    for change in step_updates or []:
        number = change.get("id")
        step = by_id.get(int(number) if str(number).isdigit() else number)
        if step is None:
            raise ValidationError(
                f"Unknown step id: {number}. This task has steps {min(by_id, default=0)} to {max(by_id, default=0)}."
            )
        if "status" in change:
            step["status"] = _check(change["status"], STEP_STATUSES, "step status")
        if "note" in change:
            step["note"] = str(change["note"])[:2000]
        if change.get("title"):
            step["title"] = str(change["title"])[:500]
        if "proof" in change:
            step["proof"] = str(change["proof"] or "").strip()[:1000]
        elif step["status"] != "done":
            step.pop("proof", None)  # reopened work has to be shown again
    if add_steps:
        steps += _new_steps(add_steps, max(by_id, default=0) + 1)
    task.steps = steps

    for raw in resolve_blockers or []:
        entry = await find_by_ref(session, workspace_id, raw, (TaskEntry,))
        if entry is None or entry.task_id != task.id or entry.kind != "blocker":
            raise ValidationError(f"No blocker with id {raw} on this task")
        entry.resolved_at = datetime.now(UTC)

    warning = _claim(task, principal, agent)
    if note and note.strip():
        session.add(
            TaskEntry(
                workspace_id=workspace_id,
                project_id=task.project_id,
                task_id=task.id,
                kind=kind,
                content=note.strip()[:16000],
                author=principal.actor_id,
                author_name=task.worker_name,
            )
        )
    if refs:
        task.refs = _merge_refs(task.refs or {}, refs)
    if status:
        task.status = _check(status, TASK_STATUSES, "status")
    if title and title.strip():
        task.title = title.strip()[:300]
    if goal is not None:
        task.goal = goal.strip()[:16000]
    if scope is not None:
        task.scope = scope.strip()[:16000]
    task.updated_at = datetime.now(UTC)
    await session.flush()
    out = summarize(task)
    if warning:
        out["warning"] = warning
    unproven = [
        c.get("id") for c in step_updates or [] if c.get("status") == "done" and not str(c.get("proof") or "").strip()
    ]
    if unproven:
        out["unproven"] = (
            f"Step {', '.join(map(str, unproven))} is marked done with no proof. Run the check, then send "
            "step_updates with proof: the command and what it printed, or the commit."
        )
    if task.steps and out["steps_done"] == out["steps_total"] and task.status == "active":
        out["note"] = "Every step is finished. Set status to done if the goal is met."
    return out


async def resume_task(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    principal: AuthPrincipal,
    task_id: UUID | str,
    max_tokens: int = 3000,
    agent: str | None = None,
    start_working: bool = False,
) -> dict[str, Any]:
    """Everything a fresh agent needs to continue, within a token budget.

    Goal, scope, plan, next step, open blockers and the last handover note always come first.
    Decisions, then the newest progress notes, fill what is left of the budget.
    """
    can_write = principal.has_scope("write")
    task = await _load(session, principal, workspace_id, task_id, scope="read", lock=start_working and can_write)
    entries = (
        await session.scalars(
            select(TaskEntry).where(TaskEntry.task_id == task.id).order_by(TaskEntry.created_at.desc()).limit(300)
        )
    ).all()
    saved = (
        await session.scalars(
            select(MemoryEvent)
            .where(
                MemoryEvent.task_id == task.id, MemoryEvent.validation_status.not_in(["rejected", "superseded"])
            )
            .order_by(MemoryEvent.created_at.desc())
            .limit(40)
        )
    ).all()

    def render(e: TaskEntry) -> dict[str, Any]:
        out = {"id": str(e.id), "kind": e.kind, "content": e.content, "at": e.created_at.isoformat(timespec="minutes")}
        return {**out, "by": e.author_name} if e.author_name else out

    handoff = next((e for e in entries if e.kind == "handoff"), None)
    refs = {k: v[-20:] for k, v in (task.refs or {}).items()}
    brief: dict[str, Any] = {
        **summarize(task),
        "next_step": next_step(task),
        "steps": task.steps,
        "refs": refs,
        "open_blockers": [render(e) for e in entries if e.kind == "blocker" and e.resolved_at is None],
        "last_handoff": render(handoff) if handoff else None,
    }
    if brief["stale"]:
        brief["warning"] = (
            f"Nothing was logged since {task.updated_at.date().isoformat()}. "
            "Check the code and branches before trusting the plan."
        )
    if start_working and can_write:
        if warning := _claim(task, principal, agent):
            brief["warning"] = warning
        await session.flush()

    used = count_tokens(str(brief))
    if used > max_tokens * 0.7:  # a long plan: finished steps shrink to a title
        brief["steps"] = [
            {"id": s["id"], "title": s["title"][:80], "status": s["status"]}
            if s["status"] in ("done", "skipped") else s
            for s in task.steps
        ]
        used = count_tokens(str(brief))
    brief |= {"decisions": [], "recent_progress": []}
    omitted = 0
    linked = [
        {"id": str(m.id), "kind": m.memory_type, "content": m.title or m.content[:160], "record": True,
         "at": m.created_at.isoformat(timespec="minutes")}
        for m in saved
    ]
    notes = [render(e) for e in entries if e is not handoff]
    for bucket, items in (
        ("decisions", [n for n in notes if n["kind"] == "decision"] + linked),
        ("recent_progress", [n for n in notes if n["kind"] in {"progress", "handoff"}]),
    ):
        for item in items:
            cost = count_tokens(str(item))
            if used + cost > max_tokens:
                omitted += 1
                continue
            used += cost
            brief[bucket].append(item)
    brief["older_entries_omitted"] = omitted
    return brief
