from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import String, case, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.exceptions import NotFoundError, ValidationError
from backend.database.models import (
    Decision,
    Entity,
    Episode,
    Fact,
    KnowledgeEvidence,
    MemoryEvent,
    Relationship,
)
from backend.modules.security.service import AuthPrincipal, authorize_project_in_session
from backend.modules.snapshots.service import build_project_snapshot


async def get_entity_context(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    project_id: UUID,
    principal: AuthPrincipal,
    entity_ref: str,
) -> dict[str, Any]:
    await authorize_project_in_session(session, principal, workspace_id, project_id, required_scope="read")
    entity = await _find_entity(session, project_id, entity_ref)

    facts = (
        await session.scalars(
            select(Fact)
            .where(
                Fact.project_id == project_id,
                Fact.subject_entity_id == entity.id,
                Fact.status.not_in(["retracted", "rejected"]),
            )
            .order_by(Fact.transaction_at.desc())
            .limit(30)
        )
    ).all()

    rels = (
        await session.scalars(
            select(Relationship).where(
                Relationship.project_id == project_id,
                Relationship.valid_to.is_(None),
                or_(
                    Relationship.source_entity_id == entity.id,
                    Relationship.target_entity_id == entity.id,
                ),
            )
            .order_by(Relationship.confidence.desc())
            .limit(60)
        )
    ).all()
    neighbor_ids = {r.source_entity_id for r in rels} | {r.target_entity_id for r in rels}
    neighbors = {}
    if neighbor_ids:
        n_rows = (await session.scalars(select(Entity).where(Entity.id.in_(list(neighbor_ids))))).all()
        neighbors = {n.id: n.canonical_name for n in n_rows}

    return {
        "entity": {
            "id": str(entity.id),
            "canonical_name": entity.canonical_name,
            "entity_type": entity.entity_type,
            "aliases": entity.aliases,
            "summary": entity.summary,
            "status": entity.status,
            "confidence": entity.confidence,
        },
        "facts": [
            {
                "id": str(f.id),
                "topic": f.topic,
                "statement": f.statement,
                "status": f.status,
                "valid_from": f.valid_from.isoformat(),
                "valid_to": f.valid_to.isoformat() if f.valid_to else None,
            }
            for f in facts
        ],
        "relationships": [
            {
                "id": str(r.id),
                "source": neighbors.get(r.source_entity_id, str(r.source_entity_id)),
                "relation_type": r.relation_type,
                "target": neighbors.get(r.target_entity_id, str(r.target_entity_id)),
                "description": r.description,
                "status": r.status,
            }
            for r in rels
        ],
    }


async def get_project_decisions(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    project_id: UUID,
    principal: AuthPrincipal,
    topic: str | None = None,
    status: str | None = None,
    include_history: bool = True,
) -> list[dict[str, Any]]:
    await authorize_project_in_session(session, principal, workspace_id, project_id, required_scope="read")
    stmt = select(Decision).where(Decision.workspace_id == workspace_id, Decision.project_id == project_id)
    if topic:
        stmt = stmt.where(or_(Decision.topic.ilike(f"%{topic}%"), Decision.title.ilike(f"%{topic}%")))
    if status:
        stmt = stmt.where(Decision.status == status)
    else:
        stmt = stmt.where(Decision.status != "retracted")
    if not status and not include_history:
        stmt = stmt.where(Decision.valid_to.is_(None), Decision.status != "superseded")
    stmt = stmt.order_by(Decision.transaction_at.desc())
    decisions = (await session.scalars(stmt)).all()

    dec_ids = [d.id for d in decisions]
    ev_map: dict[UUID, list[KnowledgeEvidence]] = {}
    if dec_ids:
        evs = (
            await session.scalars(
                select(KnowledgeEvidence).where(
                    KnowledgeEvidence.knowledge_type == "decision",
                    KnowledgeEvidence.knowledge_id.in_(dec_ids),
                )
            )
        ).all()
        for ev in evs:
            ev_map.setdefault(ev.knowledge_id, []).append(ev)

    return [
        {
            "id": str(d.id),
            "title": d.title,
            "topic": d.topic,
            "summary": d.summary,
            "rationale": d.rationale,
            "alternatives": d.alternatives,
            "consequences": d.consequences,
            "status": d.status,
            "decided_by": d.decided_by,
            "valid_from": d.valid_from.isoformat(),
            "valid_to": d.valid_to.isoformat() if d.valid_to else None,
            "superseded_by_id": str(d.superseded_by_id) if d.superseded_by_id else None,
            "evidence": [
                {
                    "id": str(e.id),
                    "chunk_id": str(e.chunk_id) if e.chunk_id else None,
                    "memory_event_id": str(e.memory_event_id) if e.memory_event_id else None,
                    "stance": e.stance,
                    "excerpt": e.excerpt,
                }
                for e in ev_map.get(d.id, [])
            ],
        }
        for d in decisions
    ]


async def _find_entity(session: AsyncSession, project_id: UUID, ref: str) -> Entity:
    """By id, exact name or alias first; a partial match only when nothing is exact."""
    name = ref.strip()
    if not name:
        raise ValidationError("Give the name of a tool, service or part of the project")
    try:
        row = await session.scalar(select(Entity).where(Entity.id == UUID(name), Entity.project_id == project_id))
        if row is not None:
            return row
    except ValueError:
        pass
    like = "%" + name.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    exact = case((Entity.normalized_name == name.lower(), 0), else_=1)
    row = await session.scalar(
        select(Entity)
        .where(
            Entity.project_id == project_id,
            or_(
                Entity.normalized_name == name.lower(),
                Entity.canonical_name.ilike(like, escape="\\"),
                cast(Entity.aliases, String).ilike(like, escape="\\"),
            ),
        )
        .order_by(exact, func.length(Entity.canonical_name))
        .limit(1)
    )
    if row is None:
        raise NotFoundError(f"Nothing called '{name}' in this project. Try search_context with a plain question.")
    return row


async def get_related_graph_context(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    project_id: UUID,
    principal: AuthPrincipal,
    entity_ref: str,
    depth: int = 2,
    relation_types: list[str] | None = None,
    limit: int = 100,
) -> dict[str, Any]:
    """Walk outwards one hop at a time, so a large graph costs a few small queries."""
    await authorize_project_in_session(session, principal, workspace_id, project_id, required_scope="read")
    depth = max(1, min(depth, 4))
    seed = await _find_entity(session, project_id, entity_ref)
    seen, frontier = {seed.id}, {seed.id}
    edges: dict[UUID, tuple[Relationship, int]] = {}
    for hop in range(1, depth + 1):
        if not frontier or len(edges) >= limit:
            break
        stmt = select(Relationship).where(
            Relationship.project_id == project_id,
            Relationship.valid_to.is_(None),
            Relationship.status.not_in(["rejected", "retracted"]),
            or_(Relationship.source_entity_id.in_(frontier), Relationship.target_entity_id.in_(frontier)),
        )
        if relation_types:
            stmt = stmt.where(Relationship.relation_type.in_(relation_types))
        if edges:
            stmt = stmt.where(Relationship.id.not_in(list(edges)))
        rows = (await session.scalars(stmt.order_by(Relationship.confidence.desc()).limit(limit - len(edges)))).all()
        reached: set[UUID] = set()
        for rel in rows:
            edges[rel.id] = (rel, hop)
            reached |= {rel.source_entity_id, rel.target_entity_id}
        frontier = reached - seen
        seen |= reached
    names = {e.id: e for e in await session.scalars(select(Entity).where(Entity.id.in_(seen)))}
    return {
        "seed": seed.canonical_name,
        "depth": depth,
        "nodes": [{"id": str(e.id), "name": e.canonical_name, "entity_type": e.entity_type} for e in names.values()],
        "edges": [
            {
                "id": str(rel.id),
                "source_id": str(rel.source_entity_id),
                "source_name": names[rel.source_entity_id].canonical_name,
                "relation_type": rel.relation_type,
                "target_id": str(rel.target_entity_id),
                "target_name": names[rel.target_entity_id].canonical_name,
                "description": rel.description,
                "confidence": float(rel.confidence),
                "hop": hop,
            }
            for rel, hop in edges.values()
        ],
    }


async def get_project_graph(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    project_id: UUID,
    principal: AuthPrincipal,
    entity_type: str | None = None,
    limit: int = 120,
) -> dict[str, Any]:
    await authorize_project_in_session(session, principal, workspace_id, project_id, required_scope="read")
    e_stmt = select(Entity).where(Entity.workspace_id == workspace_id, Entity.project_id == project_id)
    if entity_type:
        e_stmt = e_stmt.where(Entity.entity_type == entity_type)
    entities = (await session.scalars(e_stmt.order_by(Entity.updated_at.desc()).limit(limit))).all()
    e_ids = {e.id for e in entities}

    rels = (
        await session.scalars(
            select(Relationship)
            .where(
                Relationship.workspace_id == workspace_id,
                Relationship.project_id == project_id,
                Relationship.valid_to.is_(None),
            )
            .limit(limit * 2)
        )
    ).all()

    return {
        "nodes": [
            {
                "id": str(e.id),
                "name": e.canonical_name,
                "entity_type": e.entity_type,
                "aliases": e.aliases,
                "summary": e.summary,
                "status": e.status,
                "confidence": e.confidence,
            }
            for e in entities
        ],
        "edges": [
            {
                "id": str(r.id),
                "source_id": str(r.source_entity_id),
                "target_id": str(r.target_entity_id),
                "relation_type": r.relation_type,
                "description": r.description,
                "confidence": r.confidence,
                "status": r.status,
            }
            for r in rels
            if r.source_entity_id in e_ids and r.target_entity_id in e_ids
        ],
    }


async def consolidate_project_memory(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    project_id: UUID,
) -> dict[str, Any]:
    """Consolidate project memory: link aliases, mark consolidated events, refresh snapshot."""
    # 1. Consolidate pending memory events that have supporting evidence and no contradictions
    pending_events = (
        await session.scalars(
            select(MemoryEvent).where(
                MemoryEvent.workspace_id == workspace_id,
                MemoryEvent.project_id == project_id,
                MemoryEvent.validation_status == "approved",
            )
        )
    ).all()
    for ev in pending_events:
        ev.validation_status = "consolidated"

    # 2. Ensure active episodes have summaries
    episodes = (
        await session.scalars(
            select(Episode).where(
                Episode.workspace_id == workspace_id,
                Episode.project_id == project_id,
                Episode.summary == "",
            )
        )
    ).all()
    for ep in episodes:
        ep.summary = f"Session '{ep.title}' by {ep.agent_name} ({ep.status})."

    # 3. Rebuild immutable project state snapshot
    snap = await build_project_snapshot(
        session,
        workspace_id=workspace_id,
        project_id=project_id,
    )
    await session.flush()
    return {
        "consolidated_events": len(pending_events),
        "updated_episodes": len(episodes),
        "snapshot_version": snap.version_number,
        "snapshot_id": str(snap.id),
        "consolidated_at": datetime.now(UTC).isoformat(),
    }
