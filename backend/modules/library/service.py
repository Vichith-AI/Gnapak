"""Records as people read them: a paged list, one record in full, and the review queue."""

from typing import Any
from uuid import UUID

from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.exceptions import NotFoundError, ValidationError
from backend.database.models import AgentTask, Decision, Fact, KnowledgeEvidence, MemoryEvent
from backend.modules.memory.records import contradicts, parse_record, shorten
from backend.modules.memory.refs import find_by_ref
from backend.modules.memory.service import TRUSTED, TYPES
from backend.modules.retrieval.channels import KINDS
from backend.modules.retrieval.engine import rank
from backend.modules.retrieval.planner import build_query_plan
from backend.modules.security.service import AuthPrincipal, authorize_project_in_session

STATUSES = {
    "review": ("pending", "disputed"),
    "approved": ("approved", "consolidated"),
    "live": ("pending", "disputed", "approved", "consolidated"),
    "retired": ("superseded", "rejected"),
}
SORTS = {"newest": MemoryEvent.created_at.desc(), "oldest": MemoryEvent.created_at.asc()}


def people_status(status: str) -> str:
    """The four words people see."""
    if status in TRUSTED:
        return "approved"
    return {"proposed": "pending", "retracted": "rejected"}.get(status, status)


def _summary(event: MemoryEvent) -> dict[str, Any]:
    parsed = parse_record(event.content, event.memory_type, event.title)
    body = " ".join(s for s in parsed.statements if s.strip().rstrip(".") != parsed.title.rstrip("."))
    return {
        "id": str(event.id),
        "kind": "decision" if parsed.is_decision else KINDS.get(event.memory_type, event.memory_type),
        "title": parsed.title,
        "preview": shorten(body, 260),
        "status": people_status(event.validation_status),
        "author": (event.metadata_ or {}).get("agent_name"),
        "created_at": event.created_at.isoformat(),
        "decided_on": parsed.decided_on.isoformat() if parsed.decided_on else None,
        "task_id": str(event.task_id) if event.task_id else None,
    }


async def _flags(session: AsyncSession, events: list[MemoryEvent]) -> dict[UUID, list[dict[str, Any]]]:
    """Why a record needs a look: someone reported it, or another record says something else."""
    if not events:
        return {}
    texts = {e.id: parse_record(e.content, e.memory_type, e.title).statements for e in events}
    rows = await session.execute(
        select(KnowledgeEvidence, MemoryEvent)
        .join(MemoryEvent, MemoryEvent.id == KnowledgeEvidence.memory_event_id)
        .where(
            KnowledgeEvidence.knowledge_id.in_(list(texts)),
            KnowledgeEvidence.stance == "contradicting",
            MemoryEvent.validation_status.not_in(["rejected", "superseded"]),
        )
        .order_by(KnowledgeEvidence.created_at.desc())
        .limit(500)
    )
    out: dict[UUID, list[dict[str, Any]]] = {}
    for evidence, other in rows:
        reported = other.operation == "stale_report"
        if reported and other.validation_status != "pending":
            continue
        if not reported and not any(contradicts(s, evidence.excerpt) for s in texts[evidence.knowledge_id]):
            continue
        flags = out.setdefault(evidence.knowledge_id, [])
        if len(flags) < 3:
            flags.append(
                {
                    "kind": "reported" if reported else "conflict",
                    "text": evidence.excerpt,
                    "by": (other.metadata_ or {}).get("agent_name"),
                    "record_id": None if reported else str(other.id),
                }
            )
    return out


async def list_records(
    session: AsyncSession, *, workspace_id: UUID, project_id: UUID, principal: AuthPrincipal,
    query: str = "", kind: str | None = None, status: str = "live", sort: str = "newest",
    limit: int = 30, offset: int = 0,
) -> dict[str, Any]:
    """Browse by date, or search with the same ranking agents get."""
    await authorize_project_in_session(session, principal, workspace_id, project_id, required_scope="read")
    if status not in STATUSES:
        raise ValidationError(f"status must be one of: {', '.join(STATUSES)}")
    if kind and kind not in TYPES:
        raise ValidationError(f"kind must be one of: {', '.join(sorted(TYPES))}")
    if sort not in SORTS:
        raise ValidationError(f"sort must be one of: {', '.join(SORTS)}")
    mine = (MemoryEvent.project_id == project_id, MemoryEvent.operation != "stale_report")
    where = [*mine, MemoryEvent.validation_status.in_(STATUSES[status])]
    if kind:
        where.append(MemoryEvent.memory_type == kind)

    if query.strip():
        plan = build_query_plan(query, temporal_mode_override="current_with_history" if status == "retired" else "current")
        ranked, match, _, _ = await rank(
            session, project_id=project_id, query=query, plan=plan, filters={"channels": ["records"]}, timings={}
        )
        order = [UUID(i.id) for i in ranked]
        rows = {
            e.id: e for e in await session.scalars(select(MemoryEvent).where(*where, MemoryEvent.id.in_(order)))
        }
        hits = [rows[i] for i in order if i in rows]
        best = {UUID(i.id): i.passages[i.best] for i in ranked if i.passages}
        page, total = hits[offset : offset + limit], len(hits)
    else:
        match, best = None, {}
        page = list(
            await session.scalars(
                select(MemoryEvent).where(*where).order_by(SORTS[sort], MemoryEvent.id).limit(limit).offset(offset)
            )
        )
        total = await session.scalar(select(func.count()).select_from(MemoryEvent).where(*where)) or 0

    flags = await _flags(session, page)
    counted = await session.execute(
        select(MemoryEvent.memory_type, MemoryEvent.validation_status, func.count())
        .where(*mine)
        .group_by(MemoryEvent.memory_type, MemoryEvent.validation_status)
    )
    kinds: dict[str, int] = {}
    states = dict.fromkeys(STATUSES, 0)
    for memory_type, state, number in counted:
        for name, members in STATUSES.items():
            states[name] += number if state in members else 0
        if state in STATUSES[status]:
            kinds[memory_type] = kinds.get(memory_type, 0) + number
    items = []
    for event in page:
        item = _summary(event) | {"flags": flags.get(event.id, [])}
        if event.id in best:
            item["preview"] = shorten(best[event.id], 260)
        items.append(item)
    return {"items": items, "total": total, "match": match, "kinds": kinds, "statuses": states}


async def read_record(
    session: AsyncSession, *, workspace_id: UUID, principal: AuthPrincipal, ref: str
) -> dict[str, Any]:
    """One record in full, with where it came from and what replaced it."""
    row = await find_by_ref(session, workspace_id, ref, (MemoryEvent, Fact, Decision))
    if row is None:
        raise NotFoundError("This record does not exist, or it belongs to another workspace")
    await authorize_project_in_session(session, principal, workspace_id, row.project_id, required_scope="read")
    if not isinstance(row, MemoryEvent):
        parent = (row.metadata_ or {}).get("memory_event_id")
        event = await session.get(MemoryEvent, UUID(parent)) if parent else None
        if event is None:
            return await _loose(session, row)
        row = event
    parsed = parse_record(row.content, row.memory_type, row.title)
    meta = row.metadata_ or {}
    task = await session.get(AgentTask, row.task_id) if row.task_id else None

    async def link(event_id: str | None) -> dict[str, Any] | None:
        other = await session.get(MemoryEvent, UUID(event_id)) if event_id else None
        return _summary(other) if other is not None and other.project_id == row.project_id else None

    parts = (
        await session.scalars(
            select(Fact).where(
                Fact.metadata_["memory_event_id"].astext == str(row.id),
                Fact.status.in_(["superseded", "rejected", "retracted", "disputed"]),
            )
        )
    ).all()
    return _summary(row) | {
        "project_id": str(row.project_id),
        "content": row.content,
        "statements": parsed.statements,
        "reason": parsed.rationale,
        "decided_by": parsed.decided_by,
        "evidence": row.evidence,
        "change_reason": meta.get("reason"),
        "flags": (await _flags(session, [row])).get(row.id, []),
        "task": {"id": str(task.id), "title": task.title} if task else None,
        "replaces": await link(meta.get("supersedes_id")),
        "replaced_by": await link(meta.get("superseded_by")),
        "no_longer_true": [p.statement for p in parts if p.status != "disputed"]
        if row.validation_status not in STATUSES["retired"] else [],
    }


async def _loose(session: AsyncSession, row: Fact | Decision) -> dict[str, Any]:
    """A statement read out of a file, with no saved record behind it."""
    decision = isinstance(row, Decision)
    text = row.summary if decision else row.statement
    evidence = await session.scalars(select(KnowledgeEvidence).where(KnowledgeEvidence.knowledge_id == row.id))
    return {
        "id": str(row.id),
        "project_id": str(row.project_id),
        "kind": "decision" if decision else "fact",
        "title": shorten(row.title if decision else text),
        "preview": shorten(text, 260),
        "content": text,
        "statements": [text],
        "reason": row.rationale if decision else "",
        "status": people_status(row.status),
        "created_at": row.valid_from.isoformat(),
        "evidence": [{"excerpt": e.excerpt, "stance": e.stance} for e in evidence],
        "flags": [],
    }


async def review_queue(
    session: AsyncSession, *, workspace_id: UUID, project_id: UUID, principal: AuthPrincipal,
    kind: str | None = None, author: str | None = None, flagged: bool | None = None,
    limit: int = 50, offset: int = 0,
) -> dict[str, Any]:
    """Records waiting for a person. Reported ones come first, then the oldest."""
    await authorize_project_in_session(session, principal, workspace_id, project_id, required_scope="read")
    name = MemoryEvent.metadata_["agent_name"].astext
    waiting = [
        MemoryEvent.project_id == project_id,
        MemoryEvent.operation != "stale_report",
        MemoryEvent.validation_status.in_(STATUSES["review"]),
    ]
    where = list(waiting)
    if kind:
        where.append(MemoryEvent.memory_type == kind)
    if author:
        where.append(name == author)
    if flagged is not None:
        about = select(KnowledgeEvidence.knowledge_id).where(
            KnowledgeEvidence.project_id == project_id, KnowledgeEvidence.stance == "contradicting"
        )
        needs = or_(MemoryEvent.validation_status == "disputed", MemoryEvent.id.in_(about))
        where.append(needs if flagged else ~needs)
    page = list(
        await session.scalars(
            select(MemoryEvent)
            .where(*where)
            .order_by(case((MemoryEvent.validation_status == "disputed", 0), else_=1), MemoryEvent.created_at, MemoryEvent.id)
            .limit(limit)
            .offset(offset)
        )
    )
    flags = await _flags(session, page)

    async def tally(column: Any) -> dict[str, int]:
        rows = await session.execute(select(column, func.count()).where(*waiting).group_by(column))
        return {str(k): n for k, n in rows if k}

    return {
        "items": [_summary(e) | {"content": e.content, "flags": flags.get(e.id, [])} for e in page],
        "total": await session.scalar(select(func.count()).select_from(MemoryEvent).where(*where)) or 0,
        "waiting": await session.scalar(select(func.count()).select_from(MemoryEvent).where(*waiting)) or 0,
        "kinds": await tally(MemoryEvent.memory_type),
        "authors": await tally(name),
    }
