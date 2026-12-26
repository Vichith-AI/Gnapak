"""Search everything a project knows, ranked for a person to read and correct."""

import re
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import String, and_, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.exceptions import NotFoundError, ValidationError
from backend.database.models import (
    AgentTask,
    Chunk,
    Decision,
    Document,
    Entity,
    Episode,
    Fact,
    KnowledgeEvidence,
    MemoryEvent,
    Relationship,
    TaskEntry,
)
from backend.modules.security.service import AuthPrincipal, authorize_project_in_session

TYPES = ("fact", "decision", "document", "memory", "session", "task")
# Records that are no longer true. Hidden unless history is requested.
_RETIRED = {"superseded", "rejected", "retracted"}
_PER_TYPE = 200


def query_terms(query: str) -> list[str]:
    terms: list[str] = []
    for token in re.findall(r"[\w.\-]+", query.lower()):
        token = token.strip(".-_")
        if len(token) >= 2 and token not in terms:
            terms.append(token)
    return terms[:10]


def _like(term: str) -> str:
    return "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _matching(columns: list[Any], terms: list[str]) -> Any:
    return or_(*[column.ilike(_like(t), escape="\\") for column in columns for t in terms])


def _score(text: str, query: str, terms: list[str]) -> float:
    if not terms:
        return 0.0
    low = text.lower()
    coverage = sum(t in low for t in terms) / len(terms)
    phrase = 0.5 if len(terms) > 1 and query.lower().strip() in low else 0.0
    return round(coverage + phrase, 4)


def _snippet(text: str, terms: list[str], width: int = 260) -> str:
    low = text.lower()
    hits = [low.find(t) for t in terms if t in low]
    start = max(0, min(hits) - 60) if hits else 0
    body = " ".join(text[start : start + width].split())
    return ("…" if start else "") + body + ("…" if start + width < len(text) else "")


def _item(
    kind: str,
    row_id: UUID,
    title: str,
    text: str,
    status: str,
    updated: datetime,
    query: str,
    terms: list[str],
    actions: list[str],
    **extra: Any,
) -> dict[str, Any]:
    return {
        "type": kind,
        "id": str(row_id),
        "title": title[:200],
        "snippet": _snippet(text, terms),
        "content": text[:8000],
        "status": status,
        "updated_at": updated.isoformat(),
        "score": _score(f"{title} {text}", query, terms),
        "actions": actions,
        **extra,
    }


async def explore(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    project_id: UUID,
    principal: AuthPrincipal,
    query: str = "",
    types: list[str] | None = None,
    include_history: bool = False,
    sort: str = "relevance",
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    await authorize_project_in_session(session, principal, workspace_id, project_id, required_scope="read")
    wanted = set(types or TYPES)
    if unknown := wanted - set(TYPES):
        raise ValidationError(f"Unknown types: {', '.join(sorted(unknown))}")
    if sort not in ("relevance", "recent"):
        raise ValidationError("sort must be 'relevance' or 'recent'")
    terms = query_terms(query)
    items: list[dict[str, Any]] = []

    def scope(model: Any) -> Any:
        return and_(model.workspace_id == workspace_id, model.project_id == project_id)

    async def rows(model: Any, columns: list[Any], order: Any) -> list[Any]:
        stmt = select(model).where(scope(model))
        if terms:
            stmt = stmt.where(_matching(columns, terms))
        return list(await session.scalars(stmt.order_by(order.desc()).limit(_PER_TYPE)))

    review = ["edit", "verify", "flag_stale", "remove"]
    if "fact" in wanted:
        for f in await rows(Fact, [Fact.statement, Fact.topic], Fact.updated_at):
            if include_history or f.status not in _RETIRED:
                items.append(
                    _item("fact", f.id, f.topic, f.statement, f.status, f.updated_at, query, terms,
                          [] if f.status in _RETIRED else review)
                )
    if "decision" in wanted:
        columns = [Decision.title, Decision.summary, Decision.rationale, Decision.topic]
        for d in await rows(Decision, columns, Decision.updated_at):
            if include_history or d.status not in _RETIRED:
                text = f"{d.summary}\n{d.rationale}".strip()
                items.append(
                    _item("decision", d.id, d.title, text, d.status, d.updated_at, query, terms,
                          [] if d.status in _RETIRED else review, edit_text=d.summary)
                )
    if "memory" in wanted:
        for m in await rows(MemoryEvent, [MemoryEvent.content], MemoryEvent.created_at):
            if include_history or m.validation_status not in _RETIRED:
                items.append(
                    _item("memory", m.id, f"{m.memory_type} note", m.content, m.validation_status,
                          m.created_at, query, terms,
                          [] if m.validation_status in _RETIRED else ["edit", "verify", "remove"],
                          author=m.submitted_by)
                )
    if "session" in wanted:
        columns = [Episode.title, Episode.summary, Episode.goal, cast(Episode.unfinished_tasks, String)]
        for e in await rows(Episode, columns, Episode.started_at):
            open_work = "\nUnfinished: " + "; ".join(e.unfinished_tasks) if e.unfinished_tasks else ""
            items.append(
                _item("session", e.id, e.title, (e.summary or e.goal) + open_work, e.status,
                      e.started_at, query, terms, ["edit"], edit_text=e.summary, author=e.agent_name)
            )
    if "task" in wanted:
        stmt = select(AgentTask).where(scope(AgentTask))
        if terms:
            logged = select(TaskEntry.task_id).where(scope(TaskEntry), _matching([TaskEntry.content], terms))
            columns = [AgentTask.title, AgentTask.goal, cast(AgentTask.steps, String)]
            stmt = stmt.where(or_(_matching(columns, terms), AgentTask.id.in_(logged)))
        for t in await session.scalars(stmt.order_by(AgentTask.updated_at.desc()).limit(_PER_TYPE)):
            text = t.goal + "\n" + "; ".join(s["title"] for s in t.steps)
            items.append(_item("task", t.id, t.title, text, t.status, t.updated_at, query, terms, ["open"]))
    if "document" in wanted:
        items += await _documents(session, workspace_id, project_id, query, terms)

    newest = sorted(items, key=lambda i: i["updated_at"], reverse=True)
    if sort == "relevance" and terms:
        # stable sort: equal relevance stays newest first
        ordered = sorted(newest, key=lambda i: i["score"], reverse=True)
    else:
        ordered = newest
    counts = {kind: sum(i["type"] == kind for i in ordered) for kind in TYPES}

    return {
        "query": query,
        "total": len(ordered),
        "counts": counts,
        "items": ordered[offset : offset + limit],
        "related": await _related_entities(session, workspace_id, project_id, terms),
    }


async def _documents(
    session: AsyncSession, workspace_id: UUID, project_id: UUID, query: str, terms: list[str]
) -> list[dict[str, Any]]:
    """One result per document, showing its best matching passage."""
    base = (
        select(Document, Chunk.content)
        .join(Chunk, and_(Chunk.document_id == Document.id,
                          Chunk.document_version_id == Document.current_version_id))
        .where(
            Document.workspace_id == workspace_id,
            Document.project_id == project_id,
            Document.deleted_at.is_(None),
        )
    )
    if terms:
        tsq = func.websearch_to_tsquery("english", " or ".join(terms))
        stmt = base.where(
            or_(Chunk.search_tsv.op("@@")(tsq), _matching([Document.filename, Document.title], terms))
        ).order_by(func.ts_rank_cd(Chunk.search_tsv, tsq).desc())
    else:
        stmt = base.where(Chunk.chunk_index == 0).order_by(Document.updated_at.desc())

    found: dict[UUID, dict[str, Any]] = {}
    for document, content in (await session.execute(stmt.limit(_PER_TYPE * 3))).all():
        item = _item("document", document.id, document.filename, content, document.status,
                     document.updated_at, query, terms, ["edit", "remove"])
        if document.id not in found or item["score"] > found[document.id]["score"]:
            found[document.id] = item
    return list(found.values())


async def _related_entities(
    session: AsyncSession, workspace_id: UUID, project_id: UUID, terms: list[str]
) -> list[dict[str, Any]]:
    if not terms:
        return []
    seeds = list(
        await session.scalars(
            select(Entity)
            .where(Entity.workspace_id == workspace_id, Entity.project_id == project_id,
                   _matching([Entity.canonical_name], terms))
            .limit(8)
        )
    )
    if not seeds:
        return []
    ids = [s.id for s in seeds]
    links = list(
        await session.scalars(
            select(Relationship)
            .where(
                Relationship.project_id == project_id,
                Relationship.valid_to.is_(None),
                or_(Relationship.source_entity_id.in_(ids), Relationship.target_entity_id.in_(ids)),
            )
            .limit(30)
        )
    )
    names = {s.id: s.canonical_name for s in seeds}
    other = {i for link in links for i in (link.source_entity_id, link.target_entity_id)} - set(names)
    if other:
        for entity in await session.scalars(select(Entity).where(Entity.id.in_(other))):
            names[entity.id] = entity.canonical_name
    return [
        {
            "name": s.canonical_name,
            "links": [
                f"{names[link.source_entity_id]} {link.relation_type} {names[link.target_entity_id]}"
                for link in links
                if s.id in (link.source_entity_id, link.target_entity_id)
            ],
        }
        for s in seeds
    ]


async def history(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    principal: AuthPrincipal,
    kind: str,
    item_id: UUID,
) -> dict[str, Any]:
    """Earlier and later versions of a fact or decision, and what supports it."""
    model = {"fact": Fact, "decision": Decision}.get(kind)
    if model is None:
        raise ValidationError("History is available for facts and decisions")
    row = await session.scalar(select(model).where(model.id == item_id, model.workspace_id == workspace_id))
    if row is None:
        raise NotFoundError("Record not found")
    await authorize_project_in_session(
        session, principal, workspace_id, row.project_id, required_scope="read"
    )

    chain = [row]
    while len(chain) < 50:
        older = await session.scalar(select(model).where(model.superseded_by_id == chain[0].id).limit(1))
        if older is None:
            break
        chain.insert(0, older)
    while chain[-1].superseded_by_id and len(chain) < 100:
        newer = await session.get(model, chain[-1].superseded_by_id)
        if newer is None:
            break
        chain.append(newer)

    evidence = await session.scalars(
        select(KnowledgeEvidence).where(KnowledgeEvidence.knowledge_id.in_([c.id for c in chain]))
    )
    return {
        "versions": [
            {
                "id": str(c.id),
                "text": c.statement if kind == "fact" else c.summary,
                "status": c.status,
                "valid_from": c.valid_from.isoformat(),
                "valid_to": c.valid_to.isoformat() if c.valid_to else None,
            }
            for c in chain
        ],
        "evidence": [{"stance": e.stance, "excerpt": e.excerpt} for e in evidence],
    }
