"""The graph is a projection of current source evidence, never a source of truth."""

from uuid import UUID

from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database.models import Chunk, Document, KnowledgeEvidence, MemoryEvent, Relationship


def current_evidence():
    return or_(
        and_(
            MemoryEvent.id == KnowledgeEvidence.memory_event_id,
            MemoryEvent.project_id == KnowledgeEvidence.project_id,
            MemoryEvent.validation_status.in_(["pending", "approved", "consolidated"]),
            MemoryEvent.operation != "stale_report",
        ),
        and_(
            KnowledgeEvidence.memory_event_id.is_(None),
            Chunk.id == KnowledgeEvidence.chunk_id,
            Document.id == Chunk.document_id,
            Document.project_id == KnowledgeEvidence.project_id,
            Document.deleted_at.is_(None),
            Document.current_version_id == Chunk.document_version_id,
        ),
    )


def evidence_query(stance: str = "supporting"):
    return (
        select(KnowledgeEvidence, MemoryEvent, Document)
        .outerjoin(MemoryEvent, MemoryEvent.id == KnowledgeEvidence.memory_event_id)
        .outerjoin(Chunk, Chunk.id == KnowledgeEvidence.chunk_id)
        .outerjoin(Document, Document.id == Chunk.document_id)
        .where(KnowledgeEvidence.knowledge_type == "relationship",
               KnowledgeEvidence.stance == stance, current_evidence())
    )


def supported_relationship():
    """Shared by graph, entity detail, traversal and search to avoid stale edges."""
    supported = evidence_query().with_only_columns(KnowledgeEvidence.id).where(
        KnowledgeEvidence.knowledge_id == Relationship.id,
        KnowledgeEvidence.project_id == Relationship.project_id,
        KnowledgeEvidence.workspace_id == Relationship.workspace_id,
    )
    denied = evidence_query("contradicting").with_only_columns(KnowledgeEvidence.id).where(
        KnowledgeEvidence.knowledge_id == Relationship.id,
        KnowledgeEvidence.project_id == Relationship.project_id,
        KnowledgeEvidence.workspace_id == Relationship.workspace_id,
    )
    return and_(
        Relationship.valid_to.is_(None),
        Relationship.status.in_(["proposed", "accepted", "verified"]),
        exists(supported),
        ~exists(denied),
    )


async def sources_for(session: AsyncSession, ids: list[UUID]) -> dict[UUID, list[dict]]:
    if not ids:
        return {}
    ranked = evidence_query().with_only_columns(
        KnowledgeEvidence.id.label("id"), func.row_number().over(
            partition_by=KnowledgeEvidence.knowledge_id,
            order_by=(KnowledgeEvidence.created_at.desc(), KnowledgeEvidence.id),
        ).label("position"),
    ).where(KnowledgeEvidence.knowledge_id.in_(ids)).subquery()
    rows = await session.execute(evidence_query().join(ranked, ranked.c.id == KnowledgeEvidence.id)
                                 .where(ranked.c.position <= 3).order_by(KnowledgeEvidence.created_at.desc()))
    out: dict[UUID, list[dict]] = {}
    for evidence, event, document in rows:
        source = event or document
        if source is None:
            continue
        items = out.setdefault(evidence.knowledge_id, [])
        if len(items) >= 3 or any(s["id"] == str(source.id) for s in items):
            continue
        items.append({
            "id": str(source.id), "type": "record" if event else "file",
            "title": source.title or (event.content[:110] if event else document.filename),
            "excerpt": evidence.excerpt,
            "status": event.validation_status if event else "indexed",
        })
    return out
