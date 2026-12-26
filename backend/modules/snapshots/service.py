from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from backend.database.models import (
    Decision,
    Document,
    Entity,
    Episode,
    Fact,
    AgentTask,
    MemoryEvent,
    MemorySnapshot,
    Project,
    Relationship,
)
from backend.modules.memory.records import parse_record
from backend.modules.security.service import AuthPrincipal, authorize_project_in_session
from backend.modules.knowledge.graph import supported_relationship


async def lock_project(session: AsyncSession, project_id: UUID) -> None:
    """Serialise per-project writes (versions, sequence numbers) until commit."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": str(project_id)}
    )


async def invalidate_snapshot(session: AsyncSession, project_id: UUID) -> None:
    """Mark the cached snapshot stale so the next read rebuilds it."""
    await lock_project(session, project_id)
    await session.execute(
        update(MemorySnapshot)
        .where(MemorySnapshot.project_id == project_id, MemorySnapshot.is_current.is_(True))
        .values(is_current=False)
    )


async def _current_snapshot(session: AsyncSession, project_id: UUID) -> MemorySnapshot | None:
    return await session.scalar(
        select(MemorySnapshot)
        .where(MemorySnapshot.project_id == project_id, MemorySnapshot.is_current.is_(True))
        .order_by(MemorySnapshot.version_number.desc())
        .limit(1)
    )


async def get_or_build_snapshot(
    session: AsyncSession, *, workspace_id: UUID, project_id: UUID
) -> MemorySnapshot:
    if existing := await _current_snapshot(session, project_id):
        return existing
    await lock_project(session, project_id)
    if existing := await _current_snapshot(session, project_id):
        return existing
    return await build_project_snapshot(session, workspace_id=workspace_id, project_id=project_id)


async def build_project_snapshot(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    project_id: UUID,
) -> MemorySnapshot:
    """Create a new immutable versioned project state snapshot from verified/active knowledge."""
    await lock_project(session, project_id)
    project = await session.scalar(select(Project).where(Project.id == project_id))
    project_name = project.name if project else "Project"
    project_desc = project.description if project else ""

    max_ver = await session.scalar(
        select(func.coalesce(func.max(MemorySnapshot.version_number), 0)).where(
            MemorySnapshot.project_id == project_id
        )
    )
    next_ver = int(max_ver or 0) + 1

    # Gather verified/accepted/proposed knowledge
    entities = (
        await session.scalars(
            select(Entity)
            .where(Entity.project_id == project_id)
            .order_by(Entity.confidence.desc(), Entity.updated_at.desc())
            .limit(40)
        )
    ).all()
    tech_stack = [
        e.canonical_name
        for e in entities
        if e.entity_type in {"framework", "model", "technology", "service", "database"}
    ][:20]

    decisions = (
        await session.scalars(
            select(Decision)
            .where(
                Decision.project_id == project_id,
                Decision.valid_to.is_(None),
                Decision.status.in_(["verified", "accepted", "proposed"]),
            )
            .order_by(Decision.transaction_at.desc())
            .limit(15)
        )
    ).all()

    facts = (
        await session.scalars(
            select(Fact)
            .where(
                Fact.project_id == project_id,
                Fact.valid_to.is_(None),
                Fact.status.in_(["verified", "accepted", "proposed", "disputed"]),
            )
            .order_by(Fact.transaction_at.desc())
            .limit(30)
        )
    ).all()

    episodes = (
        await session.scalars(
            select(Episode)
            .where(Episode.project_id == project_id)
            .order_by(Episode.started_at.desc())
            .limit(10)
        )
    ).all()

    docs = (
        await session.scalars(
            select(Document)
            .where(Document.project_id == project_id, Document.deleted_at.is_(None))
            .order_by(Document.updated_at.desc())
            .limit(25)
        )
    ).all()

    source, target = aliased(Entity), aliased(Entity)
    rels = (
        await session.execute(
            select(Relationship, source.canonical_name, target.canonical_name)
            .join(source, source.id == Relationship.source_entity_id)
            .join(target, target.id == Relationship.target_entity_id)
            .where(Relationship.project_id == project_id, supported_relationship())
            .limit(25)
        )
    ).all()

    events = (
        await session.scalars(
            select(MemoryEvent)
            .where(
                MemoryEvent.project_id == project_id,
                MemoryEvent.validation_status.in_(["approved", "consolidated", "pending", "disputed"]),
                MemoryEvent.operation != "stale_report",
                MemoryEvent.memory_type != "decision",
            )
            .order_by(MemoryEvent.created_at.desc())
            .limit(60)
        )
    ).all()
    open_tasks = (
        await session.scalars(
            select(AgentTask)
            .where(AgentTask.project_id == project_id, AgentTask.status.in_(["active", "blocked"]))
            .order_by(AgentTask.updated_at.desc())
            .limit(10)
        )
    ).all()

    def title(event: MemoryEvent) -> str:
        return parse_record(event.content, event.memory_type, event.title).title

    known_issues = [
        {"id": str(e.id), "statement": title(e), "status": e.validation_status}
        for e in events
        if e.memory_type == "issue" or e.validation_status == "disputed"
    ] + [
        {"id": str(f.id), "statement": f.statement, "status": f.status}
        for f in facts
        if (f.fact_type == "issue" or f.status == "disputed") and "memory_event_id" not in (f.metadata_ or {})
    ]
    known_issues = known_issues[:15]

    active_work: list[dict[str, Any]] = [
        {"type": "tracked_task", "id": str(t.id), "description": t.title, "status": t.status} for t in open_tasks
    ]
    for f in facts:
        if f.fact_type == "task":
            active_work.append({"type": "task", "id": str(f.id), "description": f.statement})
    for ep in episodes:
        for t in ep.unfinished_tasks or []:
            active_work.append(
                {"type": "unfinished_session_task", "session_key": ep.session_key, "description": t}
            )

    arch_lines = [title(e) for e in events if e.memory_type == "semantic"][:12]
    arch_lines += [f.statement for f in facts if f.fact_type == "technical"][: max(0, 8 - len(arch_lines))]
    architecture_summary = "\n".join(arch_lines) if arch_lines else "Architecture facts pending ingestion."

    await session.execute(
        update(MemorySnapshot)
        .where(MemorySnapshot.project_id == project_id, MemorySnapshot.is_current.is_(True))
        .values(is_current=False)
    )

    snap = MemorySnapshot(
        workspace_id=workspace_id,
        project_id=project_id,
        version_number=next_ver,
        overview=f"{project_name}: {project_desc}".strip(": "),
        architecture_summary=architecture_summary,
        tech_stack=tech_stack,
        key_decisions=[
            {"id": str(d.id), "title": d.title, "summary": d.summary, "status": d.status}
            for d in decisions
        ],
        current_status=(
            f"{len(events)} recent records, {len(docs)} files, "
            f"{len(decisions)} decisions, {len(known_issues)} known issues."
        ),
        known_issues=known_issues,
        active_work=active_work[:20],
        dependencies=[
            {
                "source": src_name,
                "relation": rel.relation_type,
                "target": target_name,
            }
            for rel, src_name, target_name in rels
        ],
        source_refs=[
            {"document_id": str(d.id), "filename": d.filename, "title": d.title, "status": d.status}
            for d in docs
        ],
        is_current=True,
        created_at=datetime.now(UTC),
    )
    session.add(snap)
    await session.flush()
    return snap


async def get_current_snapshot(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    project_id: UUID,
    principal: AuthPrincipal,
    refresh: bool = False,
) -> MemorySnapshot:
    await authorize_project_in_session(session, principal, workspace_id, project_id, required_scope="read")
    if refresh:
        return await build_project_snapshot(session, workspace_id=workspace_id, project_id=project_id)
    return await get_or_build_snapshot(session, workspace_id=workspace_id, project_id=project_id)


async def list_snapshot_history(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    project_id: UUID,
    principal: AuthPrincipal,
) -> list[MemorySnapshot]:
    await authorize_project_in_session(session, principal, workspace_id, project_id, required_scope="read")
    rows = (
        await session.scalars(
            select(MemorySnapshot)
            .where(MemorySnapshot.workspace_id == workspace_id, MemorySnapshot.project_id == project_id)
            .order_by(MemorySnapshot.version_number.desc())
            .limit(25)
        )
    ).all()
    return list(rows)
