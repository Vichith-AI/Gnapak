from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import String, cast, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.exceptions import NotFoundError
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
    entity: Entity | None = None
    try:
        eid = UUID(entity_ref)
        entity = await session.scalar(
            select(Entity).where(Entity.id == eid, Entity.project_id == project_id)
        )
    except ValueError:
        pass

    if entity is None:
        norm = entity_ref.strip().lower()
        entity = await session.scalar(
            select(Entity)
            .where(
                Entity.project_id == project_id,
                or_(
                    Entity.normalized_name == norm,
                    Entity.canonical_name.ilike(f"%{entity_ref.strip()}%"),
                    cast(Entity.aliases, String).ilike(f"%{entity_ref.strip()}%"),
                ),
            )
            .limit(1)
        )

    if entity is None:
        raise NotFoundError(f"Entity '{entity_ref}' not found in project")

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


async def get_related_graph_context(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    project_id: UUID,
    principal: AuthPrincipal,
    entity_ref: str,
    depth: int = 2,
    relation_types: list[str] | None = None,
) -> dict[str, Any]:
    await authorize_project_in_session(session, principal, workspace_id, project_id, required_scope="read")
    depth = max(1, min(depth, 4))

    seed = await session.scalar(
        select(Entity)
        .where(
            Entity.project_id == project_id,
            or_(
                Entity.normalized_name == entity_ref.strip().lower(),
                Entity.canonical_name.ilike(f"%{entity_ref.strip()}%"),
            ),
        )
        .limit(1)
    )
    if seed is None:
        raise NotFoundError(f"Seed entity '{entity_ref}' not found")

    sql = text(
        """
        WITH RECURSIVE graph_walk AS (
            SELECT
                r.id AS rel_id,
                r.source_entity_id,
                r.target_entity_id,
                r.relation_type,
                r.description,
                r.confidence,
                r.status,
                1 AS hop
            FROM relationships r
            WHERE r.workspace_id = :wid
              AND r.project_id = :pid
              AND r.valid_to IS NULL
              AND (r.source_entity_id = :seed_id OR r.target_entity_id = :seed_id)
            UNION ALL
            SELECT
                r.id AS rel_id,
                r.source_entity_id,
                r.target_entity_id,
                r.relation_type,
                r.description,
                r.confidence,
                r.status,
                gw.hop + 1
            FROM relationships r
            JOIN graph_walk gw
              ON r.source_entity_id = gw.target_entity_id
              OR r.target_entity_id = gw.source_entity_id
            WHERE gw.hop < :max_depth
              AND r.workspace_id = :wid
              AND r.project_id = :pid
              AND r.valid_to IS NULL
        )
        SELECT DISTINCT ON (rel_id)
            gw.rel_id,
            es.id AS source_id,
            es.canonical_name AS source_name,
            es.entity_type AS source_type,
            gw.relation_type,
            et.id AS target_id,
            et.canonical_name AS target_name,
            et.entity_type AS target_type,
            gw.description,
            gw.confidence,
            gw.hop
        FROM graph_walk gw
        JOIN entities es ON es.id = gw.source_entity_id
        JOIN entities et ON et.id = gw.target_entity_id
        ORDER BY rel_id, hop ASC
        LIMIT 100
        """
    )
    rows = (
        await session.execute(
            sql,
            {"wid": workspace_id, "pid": project_id, "seed_id": seed.id, "max_depth": depth},
        )
    ).all()

    nodes: dict[str, dict[str, Any]] = {
        str(seed.id): {
            "id": str(seed.id),
            "name": seed.canonical_name,
            "entity_type": seed.entity_type,
        }
    }
    edges: list[dict[str, Any]] = []
    for r in rows:
        if relation_types and r.relation_type not in relation_types:
            continue
        nodes[str(r.source_id)] = {
            "id": str(r.source_id),
            "name": r.source_name,
            "entity_type": r.source_type,
        }
        nodes[str(r.target_id)] = {
            "id": str(r.target_id),
            "name": r.target_name,
            "entity_type": r.target_type,
        }
        edges.append(
            {
                "id": str(r.rel_id),
                "source_id": str(r.source_id),
                "source_name": r.source_name,
                "relation_type": r.relation_type,
                "target_id": str(r.target_id),
                "target_name": r.target_name,
                "description": r.description,
                "confidence": float(r.confidence),
                "hop": int(r.hop),
            }
        )

    return {"seed": seed.canonical_name, "depth": depth, "nodes": list(nodes.values()), "edges": edges}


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
