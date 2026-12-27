"""Collect everything in a project that might answer a question, one row per record."""

from typing import Any
from uuid import UUID

from sqlalchemy import Float, and_, func, literal_column, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database.models import (
    AgentTask,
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
    TaskEntry,
)
from backend.modules.memory.records import parse_record, sentences, shorten
from backend.modules.retrieval.ranking import Item, Term, tsquery
from backend.providers.embeddings.service import get_embedding_provider

LIVE = ("verified", "accepted", "approved", "consolidated", "proposed", "pending", "disputed")
KINDS = {"semantic": "note", "episodic": "session note", "procedural": "how-to", "task": "to-do"}
_WEIGHTS = literal_column("'{0.1,0.2,0.4,1.0}'::float4[]")
_COMPARE_ALL = 4000  # up to this many rows, compare every vector
_READ_AT_MOST = 3000  # records ranked per question
_ANSWERING_LEVELS = ("child", "code_symbol", "table")


def _match(model: Any, terms: list[Term]) -> tuple[Any, Any]:
    """(condition, rank): any word matches; rare words weigh more."""
    lexemes: dict[str, float] = {}
    for t in terms:
        for lexeme, factor in t.lexemes.items():
            lexemes[lexeme] = max(lexemes.get(lexeme, 0.0), factor * t.weight)
    queries = {x: tsquery(x) for x in lexemes}
    # Rare words choose the candidates. Common ones only help to order them, or every record
    # holding "app" would be read for a question about one of them.
    size = {x: n for t in terms for x, n in t.found_in.items()}
    picked, read = [], 0
    for lexeme in sorted(size, key=lambda x: size[x]):
        if picked and read + size[lexeme] > _READ_AT_MOST:
            break
        picked.append(lexeme)
        read += size[lexeme]
    rank = sum(
        (func.ts_rank(_WEIGHTS, model.search_tsv, q, type_=Float) * lexemes[x] for x, q in queries.items()),
        literal_column("0.0"),
    )
    return or_(*[model.search_tsv.op("@@")(queries[x]) for x in picked or queries]), rank


async def _by_distance(session: AsyncSession, model: Any, project_id: UUID, vector: list[float]) -> tuple[Any, Any]:
    """(distance, what to sort by) for the closest rows of one project.

    The vector index covers every customer: its nearest rows may all belong to someone else, so a
    small project next to a large one would get nothing back. Small projects are therefore compared
    in full, which is exact. Large ones use the index and keep walking it until enough of their own
    rows are found.
    """
    distance = model.embedding.cosine_distance(vector)
    rows = select(literal_column("1")).where(model.project_id == project_id).limit(_COMPARE_ALL + 1).subquery()
    if (await session.scalar(select(func.count()).select_from(rows)) or 0) <= _COMPARE_ALL:
        return distance, distance + 0.0  # an expression the index cannot serve
    await session.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
    await session.execute(text("SET LOCAL hnsw.ef_search = 100"))
    return distance, distance


async def _model_id(session: AsyncSession) -> UUID | None:
    provider = get_embedding_provider()
    return await session.scalar(
        select(EmbeddingModel.id).where(
            EmbeddingModel.provider == provider.provider_name, EmbeddingModel.model_name == provider.model_name
        )
    )


def _merge(found: dict[str, Item], item: Item, channel: str) -> None:
    known = found.setdefault(item.id, item)
    known.channels.add(channel)
    if item.similarity is not None:
        known.similarity = item.similarity
    known.lexical = max(known.lexical, item.lexical)


# --- Saved records -----------------------------------------------------------

def record_item(ev: MemoryEvent) -> Item:
    parsed = parse_record(ev.content, ev.memory_type, ev.title)
    return Item(
        id=str(ev.id),
        kind="decision" if parsed.is_decision else KINDS.get(ev.memory_type, ev.memory_type),
        title=parsed.title,
        text=ev.content,
        status=ev.validation_status,
        at=parsed.decided_at or ev.created_at,
        source={"memory_event_id": str(ev.id), "excerpt": ev.content[:320]},
        extra={"record_type": "memory_event", "memory_type": ev.memory_type},
        passages=parsed.statements,
    )


async def records(
    session: AsyncSession, project_id: UUID, terms: list[Term], vector: list[float] | None,
    *, history: bool, limit: int = 40,
) -> list[Item]:
    statuses = [*LIVE, "superseded"] if history else list(LIVE)
    base = and_(
        MemoryEvent.project_id == project_id,
        MemoryEvent.validation_status.in_(statuses),
        MemoryEvent.operation != "stale_report",
    )
    found: dict[str, Item] = {}
    if terms:
        condition, rank = _match(MemoryEvent, terms)
        rows = await session.scalars(
            select(MemoryEvent).where(base, condition).order_by(rank.desc(), MemoryEvent.created_at.desc()).limit(limit)
        )
        for ev in rows:
            _merge(found, record_item(ev), "records")
    if vector is not None and (model_id := await _model_id(session)):
        distance, order = await _by_distance(session, MemoryEvent, project_id, vector)
        rows = await session.execute(
            select(MemoryEvent, distance)
            .where(base, MemoryEvent.embedding.is_not(None), MemoryEvent.embedding_model_id == model_id)
            .order_by(order)
            .limit(limit)
        )
        for ev, far in rows:
            item = record_item(ev)
            item.similarity = 1.0 - float(far)
            _merge(found, item, "records_by_meaning")
    await _apply_corrections(session, found, history=history)
    return list(found.values())


async def _apply_corrections(session: AsyncSession, found: dict[str, Item], *, history: bool) -> None:
    """Parts of a record that were later replaced or withdrawn must not be served as true."""
    if not found:
        return
    rows = (
        await session.scalars(
            select(Fact).where(
                Fact.memory_event_id.in_([UUID(i) for i in found]), Fact.status.in_(["superseded", "rejected", "retracted", "disputed"])
            )
        )
    ).all()
    newer = {f.superseded_by_id for f in rows if f.superseded_by_id}
    current = (
        {f.id: f for f in await session.scalars(select(Fact).where(Fact.id.in_(newer)))} if newer else {}
    )
    for fact in rows:
        item = found[fact.metadata_["memory_event_id"]]
        if item.status == "superseded" or item.status == "rejected":
            continue
        replacement = current.get(fact.superseded_by_id) if fact.superseded_by_id else None
        item.extra.setdefault("corrections", []).append(
            {
                "said": fact.statement,
                "now": replacement.statement if replacement else fact.status,
            }
        )
        if fact.status != "disputed" and len(item.passages) > 1:
            item.passages = [p for p in item.passages if p.strip() != fact.statement.strip()] or item.passages


async def loose_knowledge(
    session: AsyncSession, project_id: UUID, terms: list[Term], *, history: bool, limit: int = 20
) -> list[Item]:
    """Facts and decisions with no saved record behind them: read from files, or replaced by hand."""
    if not terms:
        return []
    out: list[Item] = []
    for model, kind in ((Fact, "fact"), (Decision, "decision")):
        condition, rank = _match(model, terms)
        stmt = select(model).where(
            model.project_id == project_id, condition, model.memory_event_id.is_(None)
        )
        if history:
            stmt = stmt.where(model.status.in_([*LIVE, "superseded"]))
        else:
            stmt = stmt.where(model.status.in_(LIVE), model.valid_to.is_(None))
        rows = (await session.scalars(stmt.order_by(rank.desc()).limit(limit))).all()
        sources = await _sources(session, [r.id for r in rows])
        for row in rows:
            body = row.statement if kind == "fact" else f"{row.summary}\n{row.rationale}".strip()
            out.append(
                Item(
                    id=str(row.id),
                    kind=kind if kind == "decision" or row.fact_type != "issue" else "issue",
                    title=shorten(row.statement) if kind == "fact" else shorten(row.title),
                    text=body,
                    status=row.status,
                    at=row.valid_from,
                    source=sources.get(row.id),
                    extra={
                        "record_type": kind,
                        "topic": row.topic,
                        "valid_to": row.valid_to.isoformat() if row.valid_to else None,
                    },
                    channels={"facts" if kind == "fact" else "decisions"},
                    passages=sentences(body) or [body],
                )
            )
    return out


async def _sources(session: AsyncSession, ids: list[UUID]) -> dict[UUID, dict[str, Any]]:
    if not ids:
        return {}
    rows = await session.execute(
        select(KnowledgeEvidence, Chunk.document_id, Document.filename)
        .outerjoin(Chunk, Chunk.id == KnowledgeEvidence.chunk_id)
        .outerjoin(Document, Document.id == Chunk.document_id)
        .where(KnowledgeEvidence.knowledge_id.in_(ids), KnowledgeEvidence.stance == "supporting")
        .order_by(KnowledgeEvidence.created_at)
    )
    out: dict[UUID, dict[str, Any]] = {}
    for ev, document_id, filename in rows:
        ref = {
            "excerpt": ev.excerpt[:300],
            "chunk_id": str(ev.chunk_id) if ev.chunk_id else None,
            "memory_event_id": str(ev.memory_event_id) if ev.memory_event_id else None,
            "document_id": str(document_id) if document_id else None,
            "filename": filename,
        }
        out.setdefault(ev.knowledge_id, {k: v for k, v in ref.items() if v})
    return out


# --- Files -------------------------------------------------------------------

async def document_passages(
    session: AsyncSession, project_id: UUID, terms: list[Term], vector: list[float] | None,
    *, filters: dict[str, Any], limit: int = 25,
) -> list[Item]:
    def base(*columns: Any) -> Any:
        stmt = (
            select(Chunk, Document.title, Document.filename, DocumentVersion.version_number, *columns)
            .join(Document, Document.id == Chunk.document_id)
            .join(DocumentVersion, DocumentVersion.id == Chunk.document_version_id)
            .where(
                Chunk.project_id == project_id,
                Document.deleted_at.is_(None),
                Document.current_version_id == Chunk.document_version_id,
                Chunk.chunk_level.in_(filters.get("chunk_levels") or _ANSWERING_LEVELS),
            )
        )
        if ids := filters.get("document_ids"):
            stmt = stmt.where(Chunk.document_id.in_(ids))
        return stmt

    found: dict[str, Item] = {}

    def add(chunk: Chunk, title: str, filename: str, version: int, channel: str, similarity: float | None) -> None:
        heading = " › ".join(chunk.heading_path) if isinstance(chunk.heading_path, list) else chunk.heading_path
        item = Item(
            id=str(chunk.id),
            kind="document",
            title=shorten(f"{filename}{f' › {heading}' if heading else ''}", 160),
            text=chunk.content,
            status="verified",
            at=None,
            source={
                "document_id": str(chunk.document_id),
                "document_version_id": str(chunk.document_version_id),
                "version_number": version,
                "chunk_id": str(chunk.id),
                "filename": filename,
                "document_title": title,
                "heading_path": chunk.heading_path,
                "page_number": chunk.page_number,
                "excerpt": chunk.content[:320],
            },
            extra={"record_type": "chunk"},
            similarity=similarity,
            passages=sentences(chunk.content) or [chunk.content],
        )
        _merge(found, item, channel)

    if terms:
        condition, rank = _match(Chunk, terms)
        for chunk, title, filename, version in await session.execute(
            base().where(condition).order_by(rank.desc()).limit(limit)
        ):
            add(chunk, title, filename, version, "files", None)
    if vector is not None and (model_id := await _model_id(session)):
        distance, order = await _by_distance(session, Chunk, project_id, vector)
        for chunk, title, filename, version, far in await session.execute(
            base(distance)
            .where(Chunk.embedding.is_not(None), Chunk.embedding_model_id == model_id)
            .order_by(order)
            .limit(limit)
        ):
            add(chunk, title, filename, version, "files_by_meaning", 1.0 - float(far))
    return list(found.values())


# --- Sessions and tasks ------------------------------------------------------

async def sessions(session: AsyncSession, project_id: UUID, terms: list[Term], limit: int = 10) -> list[Item]:
    if not terms:
        return []
    condition, rank = _match(Episode, terms)
    rows = await session.scalars(
        select(Episode).where(Episode.project_id == project_id, condition).order_by(rank.desc()).limit(limit)
    )
    out = []
    for ep in rows:
        left = "\n".join(f"Unfinished: {t}" for t in ep.unfinished_tasks or [])
        body = "\n".join(x for x in (ep.goal, ep.summary, left) if x)
        if body:
            out.append(
                Item(
                    id=str(ep.id), kind="session", title=shorten(ep.title), text=body, status=ep.status,
                    at=ep.started_at, extra={"record_type": "episode", "agent": ep.agent_name},
                    channels={"sessions"}, passages=sentences(body),
                )
            )
    return out


async def tasks(session: AsyncSession, project_id: UUID, terms: list[Term], limit: int = 10) -> list[Item]:
    if not terms:
        return []
    condition, rank = _match(AgentTask, terms)
    found = {
        t.id: t
        for t in await session.scalars(
            select(AgentTask)
            .where(AgentTask.project_id == project_id, condition)
            .order_by(rank.desc())
            .limit(limit)
        )
    }
    condition, rank = _match(TaskEntry, terms)
    notes = (
        await session.scalars(
            select(TaskEntry)
            .where(TaskEntry.project_id == project_id, condition)
            .order_by(rank.desc())
            .limit(limit * 2)
        )
    ).all()
    if missing := {n.task_id for n in notes} - set(found):
        for t in await session.scalars(select(AgentTask).where(AgentTask.id.in_(missing))):
            found[t.id] = t
    out = []
    for task in found.values():
        lines = [task.goal, task.scope, *(f"[{s['status']}] {s['title']}" for s in task.steps)]
        lines += [f"{n.kind.capitalize()}: {n.content}" for n in notes if n.task_id == task.id]
        body = "\n".join(x for x in lines if x)
        out.append(
            Item(
                id=str(task.id), kind="task", title=shorten(task.title), text=body, status=task.status,
                at=task.updated_at, extra={"record_type": "task"}, channels={"tasks"},
                passages=sentences(body) or [task.title],
            )
        )
    return out


# --- Links between things ----------------------------------------------------

async def links(session: AsyncSession, project_id: UUID, words: list[str], limit: int = 10) -> list[dict[str, Any]]:
    """Direct links of the things named in the question."""
    from backend.modules.knowledge.graph import supported_relationship

    if not words:
        return []
    seeds = (
        await session.scalars(
            select(Entity.id)
            .where(
                Entity.project_id == project_id,
                or_(
                    Entity.normalized_name.in_(words),
                    *[Entity.normalized_name.op("~")(rf"\m{w}\M") for w in words if w.isalnum() and len(w) > 2],
                ),
            )
            .limit(8)
        )
    ).all()
    if not seeds:
        return []
    source, target = Entity.__table__.alias("s"), Entity.__table__.alias("t")
    rows = await session.execute(
        select(
            Relationship.id, source.c.canonical_name, Relationship.relation_type, target.c.canonical_name,
            Relationship.status,
        )
        .join(source, source.c.id == Relationship.source_entity_id)
        .join(target, target.c.id == Relationship.target_entity_id)
        .where(
            Relationship.project_id == project_id,
            Relationship.valid_to.is_(None),
            Relationship.status.in_(LIVE),
            supported_relationship(),
            or_(Relationship.source_entity_id.in_(seeds), Relationship.target_entity_id.in_(seeds)),
        )
        .order_by(Relationship.confidence.desc(), text("1"))
        .limit(limit)
    )
    return [
        {"id": str(i), "content": f"{a} {verb.lower().replace('_', ' ')} {b}", "status": status}
        for i, a, verb, b, status in rows
    ]
