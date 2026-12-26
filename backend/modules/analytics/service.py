from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database.models import (
    Chunk,
    Decision,
    Document,
    Entity,
    Episode,
    Fact,
    McpConnection,
    MemoryEvent,
    Project,
    RetrievalLog,
    UsageRecord,
)


async def get_workspace_analytics(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    project_id: UUID | None = None,
) -> dict[str, Any]:
    """Compute real operational & usage metrics from PostgreSQL records."""
    proj_count = await session.scalar(
        select(func.count(Project.id)).where(
            Project.workspace_id == workspace_id, Project.deleted_at.is_(None)
        )
    )

    doc_stmt = select(func.count(Document.id)).where(
        Document.workspace_id == workspace_id, Document.deleted_at.is_(None)
    )
    chunk_stmt = select(func.count(Chunk.id)).where(Chunk.workspace_id == workspace_id)
    fact_stmt = select(func.count(Fact.id)).where(Fact.workspace_id == workspace_id)
    dec_stmt = select(func.count(Decision.id)).where(Decision.workspace_id == workspace_id)
    ent_stmt = select(func.count(Entity.id)).where(Entity.workspace_id == workspace_id)
    ep_stmt = select(func.count(Episode.id)).where(Episode.workspace_id == workspace_id)
    mev_stmt = select(func.count(MemoryEvent.id)).where(MemoryEvent.workspace_id == workspace_id)
    mcp_stmt = select(func.count(McpConnection.id)).where(
        McpConnection.workspace_id == workspace_id, McpConnection.status == "active"
    )
    ret_stmt = select(
        func.count(RetrievalLog.id),
        func.coalesce(func.avg(RetrievalLog.total_latency_ms), 0.0),
        func.coalesce(func.sum(RetrievalLog.tokens_returned), 0),
    ).where(RetrievalLog.workspace_id == workspace_id)

    if project_id is not None:
        doc_stmt = doc_stmt.where(Document.project_id == project_id)
        chunk_stmt = chunk_stmt.where(Chunk.project_id == project_id)
        fact_stmt = fact_stmt.where(Fact.project_id == project_id)
        dec_stmt = dec_stmt.where(Decision.project_id == project_id)
        ent_stmt = ent_stmt.where(Entity.project_id == project_id)
        ep_stmt = ep_stmt.where(Episode.project_id == project_id)
        mev_stmt = mev_stmt.where(MemoryEvent.project_id == project_id)
        mcp_stmt = mcp_stmt.where(McpConnection.project_id == project_id)
        ret_stmt = ret_stmt.where(RetrievalLog.project_id == project_id)

    ret_row = (await session.execute(ret_stmt)).one()

    usage_rows = (
        await session.execute(
            select(
                UsageRecord.metric_type,
                func.coalesce(func.sum(UsageRecord.quantity), 0.0),
                func.coalesce(func.sum(UsageRecord.estimated_cost_usd), 0.0),
            )
            .where(UsageRecord.workspace_id == workspace_id)
            .group_by(UsageRecord.metric_type)
        )
    ).all()

    recent_docs = (
        await session.scalars(
            select(Document)
            .where(Document.workspace_id == workspace_id, Document.deleted_at.is_(None))
            .order_by(Document.updated_at.desc())
            .limit(8)
        )
    ).all()

    return {
        "counts": {
            "projects": int(proj_count or 0),
            "documents": int((await session.scalar(doc_stmt)) or 0),
            "chunks": int((await session.scalar(chunk_stmt)) or 0),
            "facts": int((await session.scalar(fact_stmt)) or 0),
            "decisions": int((await session.scalar(dec_stmt)) or 0),
            "entities": int((await session.scalar(ent_stmt)) or 0),
            "episodes": int((await session.scalar(ep_stmt)) or 0),
            "memory_events": int((await session.scalar(mev_stmt)) or 0),
            "active_mcp_connections": int((await session.scalar(mcp_stmt)) or 0),
        },
        "retrieval": {
            "total_queries": int(ret_row[0] or 0),
            "avg_latency_ms": round(float(ret_row[1] or 0.0), 2),
            "total_tokens_returned": int(ret_row[2] or 0),
        },
        "usage_breakdown": [
            {
                "metric_type": r[0],
                "total_quantity": float(r[1]),
                "estimated_cost_usd": round(float(r[2]), 6),
            }
            for r in usage_rows
        ],
        "recent_documents": [
            {
                "id": str(d.id),
                "project_id": str(d.project_id),
                "title": d.title,
                "filename": d.filename,
                "status": d.status,
                "updated_at": d.updated_at.isoformat(),
            }
            for d in recent_docs
        ],
    }
