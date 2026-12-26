"""Rebuild derived graph links from current records and indexed file passages.

Source text, record status and approvals are unchanged. Duplicate service aliases
redirect derived fact subjects and link endpoints to the canonical entity.
"""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.exceptions import NotFoundError
from backend.database.models import Chunk, Document, Entity, Fact, KnowledgeEvidence, MemoryEvent, Project, Relationship
from backend.modules.snapshots.service import invalidate_snapshot, lock_project
from backend.providers.extraction.relationships import canonical_name, denied_links, explicit_links


async def rebuild_graph(session: AsyncSession, *, workspace_id: UUID, project_id: UUID, apply: bool = False) -> dict:
    project = await session.scalar(select(Project).where(
        Project.id == project_id, Project.workspace_id == workspace_id, Project.deleted_at.is_(None)))
    if project is None:
        raise NotFoundError("Project not found in this workspace")
    if apply:
        await lock_project(session, project_id)
    desired: dict[tuple[str, str, str], list[dict]] = {}
    count = 0

    def collect(text: str, **origin):
        nonlocal count
        count += 1
        for stance, links in (("supporting", explicit_links(text)), ("contradicting", denied_links(text))):
            for link in links:
                triple = (link.source, link.relation, link.target)
                desired.setdefault(triple, []).append({**origin, "stance": stance, "excerpt": link.excerpt[:1000]})

    events = await session.stream_scalars(select(MemoryEvent).where(
        MemoryEvent.project_id == project_id, MemoryEvent.operation != "stale_report",
        MemoryEvent.validation_status.in_(["pending", "approved", "consolidated"]),
    ).execution_options(yield_per=100))
    async for event in events:
        collect(event.content, memory_event_id=event.id)
    chunks = await session.stream_scalars(select(Chunk).join(Document, Document.id == Chunk.document_id).where(
        Document.project_id == project_id, Document.deleted_at.is_(None),
        Document.current_version_id == Chunk.document_version_id,
        Chunk.chunk_level.in_(["child", "code_symbol", "table"]),
    ).execution_options(yield_per=100))
    async for chunk in chunks:
        collect(chunk.content, chunk_id=chunk.id)
    previous = list(await session.scalars(select(Relationship).where(Relationship.project_id == project_id)))
    report = {"sources_scanned": count, "triples_found": len(desired), "previous_links": len(previous),
              "apply": apply, "updated": 0, "retired": 0}
    if not apply:
        return report

    entities = list(await session.scalars(select(Entity).where(Entity.project_id == project_id)))
    # Prefer the canonical entity if a legacy alias exists. Keep old ids readable;
    # unused duplicate aliases are excluded from the project graph's mention list.
    known = {e.normalized_name: e for e in entities}

    async def entity(name: str) -> Entity:
        name = canonical_name(name)
        key = name.casefold()
        row = known.get(key)
        if row is None:
            row = next((e for e in entities if canonical_name(e.canonical_name).casefold() == key), None)
        if row is None:
            row = Entity(workspace_id=workspace_id, project_id=project_id, canonical_name=name,
                         normalized_name=key, entity_type="component", aliases=[], summary="", status="proposed")
            session.add(row)
            await session.flush()
            entities.append(row)
        if row.canonical_name != name:
            row.aliases = list(dict.fromkeys([*row.aliases, row.canonical_name]))
            row.canonical_name, row.normalized_name = name, key
        known[key] = row
        return row

    existing: dict[tuple, Relationship] = {}
    aliases: dict[UUID, UUID] = {}
    for old in list(entities):
        resolved = canonical_name(old.canonical_name)
        if resolved != old.canonical_name:
            canonical = await entity(resolved)
            if canonical.id != old.id:
                aliases[old.id] = canonical.id
                canonical.aliases = list(dict.fromkeys([*canonical.aliases, old.canonical_name, *old.aliases]))
                old.attributes = {**old.attributes, "graph_alias_of": str(canonical.id)}
                old.status = "superseded"
                await session.execute(update(Fact).where(
                    Fact.project_id == project_id, Fact.subject_entity_id == old.id,
                ).values(subject_entity_id=canonical.id))
    for r in previous:
        r.source_entity_id = aliases.get(r.source_entity_id, r.source_entity_id)
        r.target_entity_id = aliases.get(r.target_entity_id, r.target_entity_id)
        key = (r.source_entity_id, r.relation_type, r.target_entity_id)
        # Rejected links are retained and never resurrected by automatic repair.
        if key not in existing or r.status == "rejected":
            existing[key] = r
    kept = set()
    now = datetime.now(UTC)
    for (source, relation, target), origins in desired.items():
        a, b = await entity(source), await entity(target)
        row = existing.get((a.id, relation, b.id))
        if row is not None and row.status in {"rejected", "retracted"}:
            kept.add(row.id)
            continue
        if row is None:
            row = Relationship(workspace_id=workspace_id, project_id=project_id, source_entity_id=a.id,
                               target_entity_id=b.id, relation_type=relation, status="proposed", confidence=0.78,
                               description=origins[0]["excerpt"], metadata_={"graph_extractor": "clauses-v2"})
            session.add(row)
            await session.flush()
        else:
            row.valid_to = None
            if row.status == "superseded":
                row.status = "proposed"
            row.description = origins[0]["excerpt"]
            row.metadata_ = {**row.metadata_, "graph_extractor": "clauses-v2"}
        kept.add(row.id)
        await session.execute(delete(KnowledgeEvidence).where(
            KnowledgeEvidence.project_id == project_id, KnowledgeEvidence.knowledge_type == "relationship",
            KnowledgeEvidence.knowledge_id == row.id,
        ))
        for origin in origins:
            session.add(KnowledgeEvidence(workspace_id=workspace_id, project_id=project_id,
                        knowledge_type="relationship", knowledge_id=row.id,
                        evidence_type="agent_observation" if origin.get("memory_event_id") else "document_excerpt",
                        confidence=0.78, **origin))
        report["updated"] += 1
    for row in previous:
        generated = any(k in (row.metadata_ or {}) for k in ("memory_event_id", "document_id", "graph_extractor"))
        if row.id not in kept and generated and row.valid_to is None and row.status not in {"rejected", "retracted"}:
            row.status, row.valid_to = "superseded", now
            row.metadata_ = {**row.metadata_, "graph_repair_reason": "No current explicit source clause"}
            report["retired"] += 1
    await session.flush()
    await invalidate_snapshot(session, project_id)
    return report
