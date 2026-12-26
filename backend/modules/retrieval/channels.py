import re
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from sqlalchemy import String, cast, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.telemetry import traced_span
from backend.database.models import (
    Chunk,
    Decision,
    Document,
    DocumentVersion,
    EmbeddingModel,
    Entity,
    Episode,
    Fact,
    KnowledgeEvidence,
    MemoryEvent,
    Relationship,
)
from backend.modules.snapshots.service import get_or_build_snapshot
from backend.providers.embeddings.service import get_embedding_provider


@dataclass(slots=True)
class RetrievedCandidate:
    candidate_id: str
    record_type: str  # chunk | fact | decision | entity | relationship | episode | memory_event | snapshot
    record_id: str
    text: str
    channel: str
    channel_rank: int
    raw_score: float
    status: str = "verified"
    confidence: float = 0.85
    metadata: dict[str, Any] = field(default_factory=dict)
    source_ref: dict[str, Any] | None = None


def _search_terms(raw: list[str]) -> list[str]:
    terms: list[str] = []
    for item in raw:
        for token in re.findall(r"[\w.\-]+", item):
            token = token.strip(".-_")
            if len(token) >= 2 and token.lower() not in terms:
                terms.append(token.lower())
    return terms


async def retrieve_dense_chunks(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    project_id: UUID,
    query_vector: list[float],
    limit: int = 20,
    filters: dict[str, Any] | None = None,
) -> list[RetrievedCandidate]:
    with traced_span("retrieval.dense", {"project_id": project_id, "limit": limit}):
        distance_expr = Chunk.embedding.cosine_distance(query_vector)
        provider = get_embedding_provider()
        model_id = await session.scalar(
            select(EmbeddingModel.id).where(
                EmbeddingModel.provider == provider.provider_name,
                EmbeddingModel.model_name == provider.model_name,
            )
        )
        stmt = (
            select(
                Chunk,
                Document.title.label("doc_title"),
                Document.filename.label("doc_filename"),
                DocumentVersion.version_number.label("doc_version"),
                (1.0 - distance_expr).label("similarity"),
            )
            .join(Document, Document.id == Chunk.document_id)
            .join(DocumentVersion, DocumentVersion.id == Chunk.document_version_id)
            .where(
                Chunk.workspace_id == workspace_id,
                Chunk.project_id == project_id,
                Chunk.embedding.is_not(None),
                Chunk.embedding_model_id == model_id,
                Document.deleted_at.is_(None),
                Document.current_version_id == Chunk.document_version_id,
                Chunk.chunk_level.in_(["child", "code_symbol", "table", "summary"]),
            )
        )
        if filters:
            if doc_ids := filters.get("document_ids"):
                stmt = stmt.where(Chunk.document_id.in_([UUID(str(d)) for d in doc_ids]))
            if levels := filters.get("chunk_levels"):
                stmt = stmt.where(Chunk.chunk_level.in_(levels))

        stmt = stmt.order_by(distance_expr.asc()).limit(limit)
        rows = (await session.execute(stmt)).all()

        results: list[RetrievedCandidate] = []
        for idx, row in enumerate(rows, start=1):
            chunk: Chunk = row[0]
            sim = float(row.similarity or 0.0)
            results.append(
                RetrievedCandidate(
                    candidate_id=f"chunk:{chunk.id}",
                    record_type="chunk",
                    record_id=str(chunk.id),
                    text=chunk.content,
                    channel="dense",
                    channel_rank=idx,
                    raw_score=sim,
                    status="verified",
                    confidence=max(min(sim, 1.0), 0.0),
                    metadata={
                        "chunk_level": chunk.chunk_level,
                        "heading_path": chunk.heading_path,
                        "page_number": chunk.page_number,
                        "token_count": chunk.token_count,
                        "filename": row.doc_filename,
                        "document_title": row.doc_title,
                    },
                    source_ref={
                        "document_id": str(chunk.document_id),
                        "document_version_id": str(chunk.document_version_id),
                        "version_number": row.doc_version,
                        "chunk_id": str(chunk.id),
                        "filename": row.doc_filename,
                        "document_title": row.doc_title,
                        "heading_path": chunk.heading_path,
                        "page_number": chunk.page_number,
                        "start_offset": chunk.start_offset,
                        "end_offset": chunk.end_offset,
                        "excerpt": chunk.content[:320],
                    },
                )
            )
        return results


async def retrieve_sparse_chunks(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    project_id: UUID,
    query: str,
    topics: list[str],
    limit: int = 20,
    filters: dict[str, Any] | None = None,
) -> list[RetrievedCandidate]:
    with traced_span("retrieval.sparse", {"project_id": project_id, "limit": limit}):
        # OR the significant terms. websearch_to_tsquery parses hyphenated and dotted
        # names (bge-m3, next.js) the same way the indexed text was parsed.
        terms = _search_terms(topics) or _search_terms(re.findall(r"[\w.\-]{2,}", query))
        if not terms:
            return []
        tsq = func.websearch_to_tsquery("english", " or ".join(terms[:12]))
        rank_expr = func.ts_rank_cd(Chunk.search_tsv, tsq)

        stmt = (
            select(
                Chunk,
                Document.title.label("doc_title"),
                Document.filename.label("doc_filename"),
                DocumentVersion.version_number.label("doc_version"),
                rank_expr.label("bm25_rank"),
            )
            .join(Document, Document.id == Chunk.document_id)
            .join(DocumentVersion, DocumentVersion.id == Chunk.document_version_id)
            .where(
                Chunk.workspace_id == workspace_id,
                Chunk.project_id == project_id,
                Document.deleted_at.is_(None),
                Document.current_version_id == Chunk.document_version_id,
                Chunk.search_tsv.op("@@")(tsq),
            )
        )
        if filters:
            if doc_ids := filters.get("document_ids"):
                stmt = stmt.where(Chunk.document_id.in_([UUID(str(d)) for d in doc_ids]))
            if levels := filters.get("chunk_levels"):
                stmt = stmt.where(Chunk.chunk_level.in_(levels))

        stmt = stmt.order_by(rank_expr.desc()).limit(limit)
        rows = (await session.execute(stmt)).all()

        results: list[RetrievedCandidate] = []
        for idx, row in enumerate(rows, start=1):
            chunk: Chunk = row[0]
            score = float(row.bm25_rank or 0.0)
            results.append(
                RetrievedCandidate(
                    candidate_id=f"chunk:{chunk.id}",
                    record_type="chunk",
                    record_id=str(chunk.id),
                    text=chunk.content,
                    channel="sparse",
                    channel_rank=idx,
                    raw_score=score,
                    status="verified",
                    confidence=min(score, 1.0),
                    metadata={
                        "chunk_level": chunk.chunk_level,
                        "heading_path": chunk.heading_path,
                        "page_number": chunk.page_number,
                        "token_count": chunk.token_count,
                        "filename": row.doc_filename,
                        "document_title": row.doc_title,
                    },
                    source_ref={
                        "document_id": str(chunk.document_id),
                        "document_version_id": str(chunk.document_version_id),
                        "version_number": row.doc_version,
                        "chunk_id": str(chunk.id),
                        "filename": row.doc_filename,
                        "document_title": row.doc_title,
                        "heading_path": chunk.heading_path,
                        "page_number": chunk.page_number,
                        "start_offset": chunk.start_offset,
                        "end_offset": chunk.end_offset,
                        "excerpt": chunk.content[:320],
                    },
                )
            )
        return results


async def retrieve_temporal_knowledge(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    project_id: UUID,
    topics: list[str],
    temporal_mode: str,
    limit: int = 15,
) -> list[RetrievedCandidate]:
    with traced_span("retrieval.temporal", {"project_id": project_id, "temporal_mode": temporal_mode}):
        results: list[RetrievedCandidate] = []
        allowed_statuses = (
            ["verified", "accepted", "proposed", "disputed", "superseded"]
            if temporal_mode in {"current_with_history", "historical"}
            else ["verified", "accepted", "proposed", "disputed"]
        )

        # Facts
        fact_stmt = select(Fact).where(
            Fact.workspace_id == workspace_id,
            Fact.project_id == project_id,
            Fact.status.in_(allowed_statuses),
        )
        if temporal_mode == "current":
            fact_stmt = fact_stmt.where(Fact.valid_to.is_(None))
        if topics:
            conds = [Fact.statement.ilike(f"%{t}%") for t in topics[:6]] + [
                Fact.topic.ilike(f"%{t}%") for t in topics[:6]
            ]
            fact_stmt = fact_stmt.where(or_(*conds))
        fact_stmt = fact_stmt.order_by(Fact.transaction_at.desc()).limit(limit)
        facts = (await session.scalars(fact_stmt)).all()

        # Preload evidence for matched facts & decisions
        fact_ids = [f.id for f in facts]
        dec_stmt = select(Decision).where(
            Decision.workspace_id == workspace_id,
            Decision.project_id == project_id,
            Decision.status.in_(allowed_statuses),
        )
        if temporal_mode == "current":
            dec_stmt = dec_stmt.where(Decision.valid_to.is_(None))
        if topics:
            d_conds = [Decision.title.ilike(f"%{t}%") for t in topics[:6]] + [
                Decision.summary.ilike(f"%{t}%") for t in topics[:6]
            ]
            dec_stmt = dec_stmt.where(or_(*d_conds))
        dec_stmt = dec_stmt.order_by(Decision.transaction_at.desc()).limit(limit)
        decisions = (await session.scalars(dec_stmt)).all()
        dec_ids = [d.id for d in decisions]

        ev_map: dict[UUID, list[KnowledgeEvidence]] = {}
        all_kids = fact_ids + dec_ids
        if all_kids:
            evs = (
                await session.scalars(
                    select(KnowledgeEvidence).where(KnowledgeEvidence.knowledge_id.in_(all_kids))
                )
            ).all()
            for ev in evs:
                ev_map.setdefault(ev.knowledge_id, []).append(ev)

        for idx, f in enumerate(facts, start=1):
            evs = ev_map.get(f.id, [])
            src_ref = None
            if evs:
                src_ref = {
                    "evidence_id": str(evs[0].id),
                    "chunk_id": str(evs[0].chunk_id) if evs[0].chunk_id else None,
                    "memory_event_id": str(evs[0].memory_event_id) if evs[0].memory_event_id else None,
                    "excerpt": evs[0].excerpt[:300],
                    "evidence_type": evs[0].evidence_type,
                }
            contradictions = [e.excerpt for e in evs if e.stance == "contradicting"]
            results.append(
                RetrievedCandidate(
                    candidate_id=f"fact:{f.id}",
                    record_type="fact",
                    record_id=str(f.id),
                    text=f"[{f.status.upper()} FACT | {f.topic}] {f.statement}",
                    channel="temporal",
                    channel_rank=idx,
                    raw_score=f.confidence,
                    status=f.status,
                    confidence=f.confidence,
                    metadata={
                        "topic": f.topic,
                        "fact_type": f.fact_type,
                        "valid_from": f.valid_from.isoformat(),
                        "valid_to": f.valid_to.isoformat() if f.valid_to else None,
                        "superseded_by_id": str(f.superseded_by_id) if f.superseded_by_id else None,
                        "contradictions": contradictions,
                    },
                    source_ref=src_ref,
                )
            )

        for idx, d in enumerate(decisions, start=1):
            evs = ev_map.get(d.id, [])
            src_ref = None
            if evs:
                src_ref = {
                    "evidence_id": str(evs[0].id),
                    "chunk_id": str(evs[0].chunk_id) if evs[0].chunk_id else None,
                    "memory_event_id": str(evs[0].memory_event_id) if evs[0].memory_event_id else None,
                    "excerpt": evs[0].excerpt[:300],
                    "evidence_type": evs[0].evidence_type,
                }
            results.append(
                RetrievedCandidate(
                    candidate_id=f"decision:{d.id}",
                    record_type="decision",
                    record_id=str(d.id),
                    text=f"[{d.status.upper()} DECISION] {d.title}: {d.summary} (Rationale: {d.rationale})",
                    channel="temporal",
                    channel_rank=idx,
                    raw_score=0.9 if d.status in {"verified", "accepted"} else 0.75,
                    status=d.status,
                    confidence=0.9 if d.status in {"verified", "accepted"} else 0.75,
                    metadata={
                        "title": d.title,
                        "topic": d.topic,
                        "rationale": d.rationale,
                        "valid_from": d.valid_from.isoformat(),
                        "valid_to": d.valid_to.isoformat() if d.valid_to else None,
                        "superseded_by_id": str(d.superseded_by_id) if d.superseded_by_id else None,
                    },
                    source_ref=src_ref,
                )
            )

        return results


async def retrieve_graph_context(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    project_id: UUID,
    topics: list[str],
    depth: int = 2,
    limit: int = 15,
) -> list[RetrievedCandidate]:
    with traced_span("retrieval.graph", {"project_id": project_id, "depth": depth}):
        if not topics:
            return []
        conds = [Entity.canonical_name.ilike(f"%{t}%") for t in topics[:6]] + [
            cast(Entity.aliases, String).ilike(f"%{t}%") for t in topics[:6]
        ]
        seeds = (
            await session.scalars(
                select(Entity)
                .where(
                    Entity.workspace_id == workspace_id,
                    Entity.project_id == project_id,
                    or_(*conds),
                )
                .limit(6)
            )
        ).all()
        if not seeds:
            return []

        seed_ids = [str(s.id) for s in seeds]
        # Recursive SQL CTE graph traversal bounded by depth
        cte_sql = text(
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
                  AND r.source_entity_id = ANY(:seed_ids)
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
                JOIN graph_walk gw ON r.source_entity_id = gw.target_entity_id
                WHERE gw.hop < :max_depth
                  AND r.workspace_id = :wid
                  AND r.project_id = :pid
                  AND r.valid_to IS NULL
            )
            SELECT DISTINCT ON (rel_id)
                gw.rel_id,
                es.canonical_name AS source_name,
                gw.relation_type,
                et.canonical_name AS target_name,
                gw.description,
                gw.confidence,
                gw.status,
                gw.hop
            FROM graph_walk gw
            JOIN entities es ON es.id = gw.source_entity_id
            JOIN entities et ON et.id = gw.target_entity_id
            ORDER BY rel_id, hop ASC
            LIMIT :lim
            """
        )
        rows = (
            await session.execute(
                cte_sql,
                {
                    "wid": workspace_id,
                    "pid": project_id,
                    "seed_ids": [UUID(s) for s in seed_ids],
                    "max_depth": depth,
                    "lim": limit,
                },
            )
        ).all()

        results: list[RetrievedCandidate] = []
        for idx, r in enumerate(rows, start=1):
            desc = f" ({r.description})" if r.description else ""
            results.append(
                RetrievedCandidate(
                    candidate_id=f"rel:{r.rel_id}",
                    record_type="relationship",
                    record_id=str(r.rel_id),
                    text=f"{r.source_name} --[{r.relation_type}]--> {r.target_name}{desc}",
                    channel="graph",
                    channel_rank=idx,
                    raw_score=float(r.confidence or 0.75) / max(int(r.hop), 1),
                    status=r.status,
                    confidence=float(r.confidence or 0.75),
                    metadata={
                        "source": r.source_name,
                        "relation_type": r.relation_type,
                        "target": r.target_name,
                        "hop": r.hop,
                    },
                )
            )
        return results


async def retrieve_episodic_memories(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    project_id: UUID,
    topics: list[str],
    limit: int = 10,
) -> list[RetrievedCandidate]:
    with traced_span("retrieval.episodic", {"project_id": project_id}):
        results: list[RetrievedCandidate] = []
        ep_stmt = select(Episode).where(
            Episode.workspace_id == workspace_id,
            Episode.project_id == project_id,
        )
        if topics:
            conds = [Episode.summary.ilike(f"%{t}%") for t in topics[:6]] + [
                Episode.goal.ilike(f"%{t}%") for t in topics[:6]
            ]
            ep_stmt = ep_stmt.where(or_(*conds))
        ep_stmt = ep_stmt.order_by(Episode.started_at.desc()).limit(limit)
        episodes = (await session.scalars(ep_stmt)).all()

        for idx, ep in enumerate(episodes, start=1):
            body = ep.summary or ep.goal or ep.title
            results.append(
                RetrievedCandidate(
                    candidate_id=f"episode:{ep.id}",
                    record_type="episode",
                    record_id=str(ep.id),
                    text=f"[SESSION {ep.agent_name} | {ep.status}] {ep.title}: {body}",
                    channel="episodic",
                    channel_rank=idx,
                    raw_score=0.8,
                    status=ep.status,
                    confidence=0.8,
                    metadata={
                        "session_key": ep.session_key,
                        "agent_name": ep.agent_name,
                        "unfinished_tasks": ep.unfinished_tasks,
                        "started_at": ep.started_at.isoformat(),
                    },
                )
            )

        ev_stmt = select(MemoryEvent).where(
            MemoryEvent.workspace_id == workspace_id,
            MemoryEvent.project_id == project_id,
            MemoryEvent.validation_status.in_(["approved", "consolidated", "pending"]),
        )
        if topics:
            e_conds = [MemoryEvent.content.ilike(f"%{t}%") for t in topics[:6]]
            ev_stmt = ev_stmt.where(or_(*e_conds))
        ev_stmt = ev_stmt.order_by(MemoryEvent.created_at.desc()).limit(limit)
        events = (await session.scalars(ev_stmt)).all()

        for idx, ev in enumerate(events, start=1):
            results.append(
                RetrievedCandidate(
                    candidate_id=f"memory_event:{ev.id}",
                    record_type="memory_event",
                    record_id=str(ev.id),
                    text=f"[MEMORY {ev.memory_type} | {ev.validation_status}] {ev.content}",
                    channel="episodic",
                    channel_rank=idx,
                    raw_score=0.85 if ev.validation_status in {"approved", "consolidated"} else 0.65,
                    status=ev.validation_status,
                    confidence=0.85 if ev.validation_status in {"approved", "consolidated"} else 0.65,
                    metadata={
                        "memory_type": ev.memory_type,
                        "submitted_by": ev.submitted_by,
                        "created_at": ev.created_at.isoformat(),
                    },
                    source_ref={"memory_event_id": str(ev.id), "evidence": ev.evidence},
                )
            )
        return results


async def retrieve_project_snapshot(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    project_id: UUID,
) -> list[RetrievedCandidate]:
    with traced_span("retrieval.snapshot", {"project_id": project_id}):
        snap = await get_or_build_snapshot(
            session, workspace_id=workspace_id, project_id=project_id
        )
        text_summary = (
            f"[PROJECT SNAPSHOT v{snap.version_number}] "
            f"Overview: {snap.overview}\n"
            f"Architecture: {snap.architecture_summary}\n"
            f"Status: {snap.current_status}"
        )
        return [
            RetrievedCandidate(
                candidate_id=f"snapshot:{snap.id}",
                record_type="snapshot",
                record_id=str(snap.id),
                text=text_summary,
                channel="snapshot",
                channel_rank=1,
                raw_score=0.95,
                status="verified",
                confidence=0.95,
                metadata={"version_number": snap.version_number},
            )
        ]
