"""Preflight and catch-up.

Two things agents are bad at on long projects: noticing that what they are about
to do was already decided, tried or claimed by someone else, and finding out what
moved since they last looked.
"""

import re
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.exceptions import ValidationError
from backend.database.models import AgentTask, Document, MemoryEvent, TaskEntry
from backend.modules.ingestion.chunker import count_tokens
from backend.modules.memory.records import parse_record, shorten
from backend.modules.retrieval.engine import hybrid_search
from backend.modules.security.service import AuthPrincipal, authorize_project_in_session
from backend.modules.tasks import service as tasks

LIVE = ["approved", "consolidated", "pending", "disputed"]
_RULE = r"\yrules?\y|safety|\ynever\y|must follow|polic(y|ies)|convention"
_BUSY_WITHIN = timedelta(hours=2)
_SINCE = re.compile(r"^\s*(\d{1,4})\s*([hdw])\s*$", re.IGNORECASE)


def parse_since(value: str | None) -> datetime:
    """'6h', '3d', '2w' or an ISO date or time. Three days when not given."""
    now = datetime.now(UTC)
    if not (value or "").strip():
        return now - timedelta(days=3)
    if found := _SINCE.match(value):
        unit = {"h": "hours", "d": "days", "w": "weeks"}[found[2].lower()]
        return now - timedelta(**{unit: int(found[1])})
    try:
        moment = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValidationError("since must look like 6h, 3d, 2w or 2026-01-31") from exc
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _same_file(a: str, b: str) -> bool:
    """One path ends with the other, on whole path segments."""
    a, b = (p.replace("\\", "/").strip().lstrip("./").lower() for p in (a, b))
    short, long = sorted((a, b), key=len)
    return bool(short) and (long == short or long.endswith("/" + short))


async def check_before(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    project_id: UUID,
    principal: AuthPrincipal,
    plan: str,
    files: list[str] | None = None,
    agent: str | None = None,
    max_tokens: int = 1500,
    channel: str = "api",
    request_id: str = "",
) -> dict[str, Any]:
    """Rules, related decisions and problems, and other agents on the same files."""
    await authorize_project_in_session(session, principal, workspace_id, project_id, required_scope="read")
    plan = (plan or "").strip()
    if len(plan) < 8:
        raise ValidationError("Describe what you are about to do in a sentence")
    files = [str(f).strip() for f in (files or []) if str(f).strip()][:50]

    rules = (
        await session.scalars(
            select(MemoryEvent)
            .where(
                MemoryEvent.project_id == project_id,
                MemoryEvent.validation_status.in_(LIVE),
                MemoryEvent.operation != "stale_report",
                MemoryEvent.title.op("~*")(_RULE),
            )
            .order_by(MemoryEvent.created_at.desc())
            .limit(5)
        )
    ).all()
    rule_budget = max(60, max_tokens // 12)
    found_rules = [
        {
            "id": str(e.id)[:8],
            "title": parse_record(e.content, e.memory_type, e.title).title,
            "text": shorten(e.content, rule_budget * 4),
            "approved": e.validation_status in ("approved", "consolidated"),
        }
        for e in rules
    ]

    found = await hybrid_search(
        session, workspace_id=workspace_id, project_id=project_id, principal=principal, query=plan,
        max_tokens=max(300, int(max_tokens * 0.6)), channel=channel, request_id=request_id,
    )
    rule_ids = {r["id"] for r in found_rules}
    related = [] if found.get("match") == "weak" else [
        r for r in found.get("results", []) if r["id"] not in rule_ids
    ]

    others: list[dict[str, Any]] = []
    if files:
        mine = {principal.actor_id}
        open_tasks = (
            await session.scalars(
                select(AgentTask).where(AgentTask.project_id == project_id, AgentTask.status.in_(tasks.OPEN))
            )
        ).all()
        for task in open_tasks:
            known = (task.refs or {}).get("files") or []
            shared = [f for f in files if any(_same_file(f, k) for k in known)]
            seen = task.worker_seen_at
            # Keys can be shared, so the agent's own name is what tells two workers apart
            own = task.worker_id in mine and (agent is None or task.worker_name in (None, agent))
            if shared and not own and seen and datetime.now(UTC) - seen < _BUSY_WITHIN:
                others.append(
                    {
                        "task": str(task.id)[:8], "title": task.title, "worker": task.worker_name,
                        "files": shared, "last_seen": seen.isoformat()[:16],
                    }
                )

    if others:
        verdict, advice = "coordinate", "Another agent is working on these files. Ask the person before editing them."
    elif found_rules or related:
        verdict, advice = "read_first", "Check that your plan agrees with these rules and records before acting."
    else:
        verdict, advice = "clear", "Nothing saved speaks to this. That is not proof that it is safe."
    reply = {"verdict": verdict, "advice": advice, "rules": found_rules, "related": related,
             "others_on_these_files": others, "match": found.get("match")}
    return {k: v for k, v in reply.items() if v not in ([], None)}


async def whats_new(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    project_id: UUID,
    principal: AuthPrincipal,
    since: str | None = None,
    max_tokens: int = 2000,
    limit: int = 100,
) -> dict[str, Any]:
    """Records, task notes and files that appeared or changed, newest first."""
    await authorize_project_in_session(session, principal, workspace_id, project_id, required_scope="read")
    start = parse_since(since)

    records = (
        await session.scalars(
            select(MemoryEvent)
            .where(
                MemoryEvent.project_id == project_id,
                MemoryEvent.created_at >= start,
                MemoryEvent.operation != "stale_report",
                MemoryEvent.validation_status != "rejected",
            )
            .order_by(MemoryEvent.created_at.desc())
            .limit(limit)
        )
    ).all()
    events: list[dict[str, Any]] = [
        {
            "at": e.created_at, "kind": e.memory_type, "id": str(e.id)[:8],
            "title": parse_record(e.content, e.memory_type, e.title).title,
            "by": (e.metadata_ or {}).get("author") or e.submitted_by,
            "state": e.validation_status,
        }
        for e in records
    ]

    notes = (
        await session.execute(
            select(TaskEntry, AgentTask.title)
            .join(AgentTask, AgentTask.id == TaskEntry.task_id)
            .where(TaskEntry.project_id == project_id, TaskEntry.created_at >= start)
            .order_by(TaskEntry.created_at.desc())
            .limit(limit)
        )
    ).all()
    events += [
        {
            "at": n.created_at, "kind": f"task_{n.kind}", "id": str(n.task_id)[:8], "title": title,
            "text": shorten(n.content, 200), "by": n.author_name or n.author,
        }
        for n, title in notes
    ]

    files = (
        await session.scalars(
            select(Document)
            .where(
                Document.project_id == project_id, Document.deleted_at.is_(None),
                or_(Document.created_at >= start, Document.updated_at >= start),
            )
            .order_by(Document.updated_at.desc())
            .limit(limit)
        )
    ).all()
    events += [{"at": d.updated_at, "kind": "file", "id": str(d.id)[:8], "title": d.title} for d in files]

    events.sort(key=lambda e: e["at"], reverse=True)
    out: list[dict[str, Any]] = []
    used = 0
    for event in events[:limit]:
        event = {**event, "at": event["at"].isoformat()[:19] + "Z"}
        cost = count_tokens(str(event))
        if out and used + cost > max_tokens:
            break
        out.append(event)
        used += cost
    return {"since": start.isoformat()[:19] + "Z", "events": out, "more": max(0, len(events) - len(out))}
