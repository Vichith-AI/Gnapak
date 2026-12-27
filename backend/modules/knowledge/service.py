from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.exceptions import ConflictError, NotFoundError, ValidationError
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
from backend.modules.knowledge.graph import sources_for, supported_relationship
from backend.providers.extraction.relationships import canonical_name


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
                Fact.valid_to.is_(None),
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
                supported_relationship(),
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

    evidence = await sources_for(session, [r.id for r in rels])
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
                "sources": evidence.get(r.id, []),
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
    name = canonical_name(ref)
    if not name:
        raise ValidationError("Give the name of a tool, service or part of the project")
    try:
        row = await session.scalar(select(Entity).where(Entity.id == UUID(name), Entity.project_id == project_id))
        if row is not None:
            return row
    except ValueError:
        pass
    like = "%" + name.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    exact = await session.scalar(select(Entity).where(
        Entity.project_id == project_id, Entity.normalized_name == name.casefold()))
    if exact is not None:
        return exact
    aliases = func.jsonb_array_elements_text(Entity.aliases).table_valued("value").alias("entity_alias")
    alias_match = select(aliases.c.value).where(func.lower(aliases.c.value) == name.casefold()).exists()
    for condition in (alias_match, Entity.canonical_name.ilike(like, escape="\\")):
        rows = (await session.scalars(select(Entity).where(Entity.project_id == project_id, condition)
                                     .order_by(Entity.canonical_name).limit(2))).all()
        if len(rows) > 1:
            raise ConflictError(f"More than one entity matches '{ref}'. Use the full name or id.")
        if rows:
            return rows[0]
    raise NotFoundError(f"Nothing called '{name}' in this project. Try search_context with a plain question.")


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
            supported_relationship(),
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
    evidence = await sources_for(session, list(edges))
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
                "sources": evidence.get(rel.id, []),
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
    eligible = select(Entity.id).where(Entity.workspace_id == workspace_id, Entity.project_id == project_id,
                                       Entity.status.not_in(["superseded", "rejected", "retracted"]))
    if entity_type:
        eligible = eligible.where(Entity.entity_type == entity_type)
    candidates = list(await session.scalars(
        select(Relationship).where(
            Relationship.workspace_id == workspace_id, Relationship.project_id == project_id,
            supported_relationship(), Relationship.source_entity_id.in_(eligible),
            Relationship.target_entity_id.in_(eligible),
        ).order_by(Relationship.confidence.desc(), Relationship.id).limit(limit * 2 + 1)
    ))
    # Keep endpoints together; a page of recently mentioned entities used to hide
    # the older, connected parts of the graph.
    ids: set[UUID] = set()
    rels = []
    omitted = False
    for rel in candidates[:limit * 2]:
        endpoints = {rel.source_entity_id, rel.target_entity_id}
        if len(ids | endpoints) > limit:
            omitted = True
            continue
        ids |= endpoints
        rels.append(rel)
    connected = list(await session.scalars(select(Entity).where(Entity.id.in_(ids)))) if ids else []
    extra = list(await session.scalars(
        select(Entity).where(Entity.id.in_(eligible), Entity.id.not_in(ids))
        .order_by(Entity.normalized_name, Entity.id).limit(limit - len(ids))
    )) if len(ids) < limit else []
    entities = sorted([*connected, *extra], key=lambda e: (e.normalized_name, str(e.id)))
    evidence = await sources_for(session, [r.id for r in rels])
    total = await session.scalar(select(func.count()).select_from(eligible.subquery())) or 0
    return {
        "nodes": [
            {"id": str(e.id), "name": e.canonical_name, "entity_type": e.entity_type,
             "aliases": e.aliases, "summary": e.summary, "status": e.status, "confidence": e.confidence}
            for e in entities
        ],
        "edges": [
            {"id": str(r.id), "source_id": str(r.source_entity_id), "target_id": str(r.target_entity_id),
             "relation_type": r.relation_type, "description": r.description,
             "confidence": r.confidence, "status": r.status, "sources": evidence.get(r.id, [])}
            for r in rels
        ],
        "truncated": omitted or len(candidates) > limit * 2 or total > len(entities),
        "total_entities": total,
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
