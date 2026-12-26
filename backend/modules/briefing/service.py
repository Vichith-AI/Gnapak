"""The page that brings a new agent, or a person, up to speed on a project."""

import re
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database.models import AgentTask, Decision, Document, MemoryEvent, Project
from backend.modules.ingestion.chunker import count_tokens
from backend.modules.memory.records import ParsedRecord, parse_record, shorten
from backend.modules.security.service import AuthPrincipal, authorize_project_in_session
from backend.modules.tasks import service as tasks

LIVE = ["approved", "consolidated", "pending", "disputed"]
_ABOUT = re.compile(
    r"start here|read (this |me )?first|overview|introduction|what .{0,40}\bis\b|\babout\b|vision|positioning|summary of the project",
    re.IGNORECASE,
)
_RULES = re.compile(
    r"\brules?\b|safety|never|must follow|governance|polic(y|ies)|convention|standards?|how .{0,40}(agents?|we) (to )?work",
    re.IGNORECASE,
)


def _fit(parsed: ParsedRecord, budget: int) -> str:
    out: list[str] = []
    used = 0
    for line in parsed.statements:
        cost = count_tokens(line)
        if out and used + cost > budget:
            out.append("…")
            break
        out.append(line if cost <= budget else shorten(line, budget * 4))
        used += cost
    return " ".join(out)


async def waiting_for_review(session: AsyncSession, project_id: UUID) -> int:
    return (
        await session.scalar(
            select(func.count())
            .select_from(MemoryEvent)
            .where(
                MemoryEvent.project_id == project_id,
                MemoryEvent.validation_status.in_(["pending", "disputed"]),
                MemoryEvent.operation != "stale_report",
            )
        )
        or 0
    )


async def project_brief(
    session: AsyncSession, *, workspace_id: UUID, project_id: UUID, principal: AuthPrincipal, max_tokens: int = 2000
) -> dict[str, Any]:
    """What the project is, its rules, work in progress, decisions, problems, and what else is known."""
    await authorize_project_in_session(session, principal, workspace_id, project_id, required_scope="read")
    project = await session.scalar(select(Project).where(Project.id == project_id))
    live = (
        MemoryEvent.project_id == project_id,
        MemoryEvent.validation_status.in_(LIVE),
        MemoryEvent.operation != "stale_report",
    )
    total = await session.scalar(select(func.count()).select_from(MemoryEvent).where(*live)) or 0
    trusted_first = case((MemoryEvent.validation_status.in_(["approved", "consolidated"]), 0), else_=1)

    def spent() -> int:
        return count_tokens(str(brief))

    brief: dict[str, Any] = {
        "project": {"id": str(project_id), "name": project.name if project else "", "description": project.description if project else ""},
    }

    # Who we are, and the rules: records whose title says so, approved ones first
    head = func.coalesce(MemoryEvent.title, func.left(MemoryEvent.content, 160))
    lead = (
        await session.scalars(
            select(MemoryEvent)
            .where(*live, MemoryEvent.memory_type != "decision", or_(
                head.op("~*")(_postgres(_ABOUT)), head.op("~*")(_postgres(_RULES))))
            .order_by(trusted_first, MemoryEvent.created_at.desc())
            .limit(40)
        )
    ).all()
    parsed = {e.id: parse_record(e.content, e.memory_type, e.title) for e in lead}

    def pick(pattern: re.Pattern[str], count: int, budget: int, skip: set[UUID]) -> list[dict[str, Any]]:
        def fit(e: MemoryEvent) -> tuple[int, int]:
            title = parsed[e.id].title
            first = re.search(r"start here|read (this |me )?first|overview", title, re.IGNORECASE)
            return (0 if first else 1, len(title))

        rows = [e for e in lead if e.id not in skip and pattern.search(parsed[e.id].title)]
        rows.sort(key=lambda e: (e.validation_status not in ("approved", "consolidated"), *fit(e)))
        out = []
        for e in rows[:count]:
            skip.add(e.id)
            out.append({"id": str(e.id)[:8], "title": parsed[e.id].title, "text": _fit(parsed[e.id], budget)})
        return out

    used_ids: set[UUID] = set()
    brief["rules"] = pick(_RULES, 3, int(max_tokens * 0.09), used_ids)
    brief["about"] = pick(_ABOUT, 2, int(max_tokens * 0.1), used_ids)

    # Work in progress
    work = await tasks.list_tasks(
        session, workspace_id=workspace_id, project_id=project_id, principal=principal, status="open", limit=8
    )
    brief["active_tasks"] = [
        {
            "id": t["id"][:8], "title": t["title"], "progress": f"{t['steps_done']}/{t['steps_total']}",
            "next": shorten(t["next_step"], 140) if t["next_step"] else None, "worker": t["worker"],
            "last_activity": t["updated_at"][:16], **({"stale": True} if t["stale"] else {}),
            **({"blocked": True} if t["status"] == "blocked" else {}),
        }
        for t in work
    ]

    decisions = (
        await session.scalars(
            select(Decision)
            .where(
                Decision.project_id == project_id, Decision.valid_to.is_(None),
                Decision.status.in_(["verified", "accepted", "proposed", "disputed"]),
            )
            .order_by(Decision.valid_from.desc())
            .limit(12)
        )
    ).all()
    brief["decisions"] = []
    used = spent()
    for d in decisions:
        line = f"{str(d.memory_event_id or d.id)[:8]} {d.valid_from.date().isoformat()} {_clean_title(d)}"
        used += count_tokens(line) + 4
        if used > max_tokens * 0.7:
            break
        brief["decisions"].append(line)

    troubles = (
        await session.scalars(
            select(MemoryEvent)
            .where(*live, or_(MemoryEvent.memory_type == "issue", MemoryEvent.validation_status == "disputed"))
            .order_by(MemoryEvent.created_at.desc())
            .limit(8)
        )
    ).all()
    brief["open_issues"] = [f"{str(e.id)[:8]} {parse_record(e.content, e.memory_type, e.title).title}" for e in troubles]

    # A table of contents, so the agent knows what it can ask for
    outline = (
        await session.scalars(
            select(MemoryEvent)
            .where(*live, MemoryEvent.memory_type.not_in(["decision", "issue"]), MemoryEvent.id.not_in(used_ids))
            .order_by(trusted_first, MemoryEvent.created_at.desc())
            .limit(60)
        )
    ).all()
    brief["also_saved"] = []
    used = spent()
    for e in outline:
        line = f"{str(e.id)[:8]} {parse_record(e.content, e.memory_type, e.title).title}"
        used += count_tokens(line) + 4
        if used > max_tokens * 0.93:
            break
        brief["also_saved"].append(line)
    files = await session.scalar(
        select(func.count()).select_from(Document).where(
            Document.project_id == project_id, Document.deleted_at.is_(None)
        )
    )
    week = datetime.now(UTC) - timedelta(days=7)
    brief["counts"] = {
        "records": total,
        "files": files or 0,
        "open_tasks": await session.scalar(
            select(func.count()).select_from(AgentTask).where(
                AgentTask.project_id == project_id, AgentTask.status.in_(tasks.OPEN)
            )
        ),
        "saved_this_week": await session.scalar(
            select(func.count()).select_from(MemoryEvent).where(*live, MemoryEvent.created_at >= week)
        ),
        "waiting_for_review": await waiting_for_review(session, project_id),
    }
    return {k: v for k, v in brief.items() if v not in ([], None)}


def _clean_title(d: Decision) -> str:
    """Older decisions were stored with a clipped title; read it again from the full text."""
    if len(d.title) < 178:
        return shorten(re.sub(r"^\([^)]*\):\s*", "", d.title), 140)
    return shorten(re.sub(r"^\([^)]*\):\s*", "", d.summary), 140)


def _postgres(pattern: re.Pattern[str]) -> str:
    return pattern.pattern.replace(r"\b", r"\y")
