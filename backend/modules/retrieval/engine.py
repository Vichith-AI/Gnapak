"""Search a project: collect candidates, rank them against the question, fit the reply to its budget."""

import asyncio
import json
import time
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.exceptions import ValidationError
from backend.core.logging import get_logger
from backend.core.telemetry import traced_span
from backend.database.models import KnowledgeEvidence, MemoryEvent, RetrievalLog, UsageRecord
from backend.modules.memory.freshness import changed_files
from backend.modules.ingestion.chunker import count_tokens
from backend.modules.memory.records import contradicts
from backend.modules.retrieval import channels
from backend.modules.retrieval.assembler import agent_reply, grouped_reply, passages
from backend.modules.retrieval.planner import QueryPlan, build_query_plan
from backend.modules.retrieval.ranking import Item, lexemes_of, match_strength, query_terms, score_items
from backend.modules.security.service import AuthPrincipal, authorize_project_in_session
from backend.providers.embeddings.service import get_embedding_provider
from backend.providers.reranking.service import RerankCandidate, get_reranker_provider

logger = get_logger(__name__)

TEMPORAL_MODES = {"current", "current_with_history", "historical"}
CHANNELS = {"records", "facts", "files", "sessions", "tasks", "links"}
_SCORED = 60  # candidates read closely
_EMBED_TIMEOUT = 8.0


def _validate_filters(filters: dict[str, Any] | None) -> dict[str, Any]:
    filters = dict(filters or {})
    for key in ("document_ids", "chunk_levels", "channels", "types"):
        value = filters.get(key)
        if value is not None and not isinstance(value, list):
            raise ValidationError(f"filters.{key} must be a list")
    try:
        if filters.get("document_ids"):
            filters["document_ids"] = [UUID(str(d)) for d in filters["document_ids"]]
    except ValueError as exc:
        raise ValidationError("filters.document_ids must contain valid UUIDs") from exc
    if unknown := set(map(str, filters.get("channels") or [])) - CHANNELS:
        raise ValidationError(
            f"Unknown channels: {', '.join(sorted(unknown))}. Use any of: {', '.join(sorted(CHANNELS))}"
        )
    return filters


async def _query_vector(query: str) -> tuple[list[float] | None, bool]:
    """(vector, carries meaning). The offline fallback only compares spelling, so it is not used here."""
    provider = get_embedding_provider()
    if provider.provider_name == "hash_fallback":
        return None, False
    try:
        return await asyncio.wait_for(provider.embed_query(query), _EMBED_TIMEOUT), True
    except Exception as exc:  # noqa: BLE001 - search by words must survive an embedding outage
        logger.warning("Query embedding failed; searching by words only", error=str(exc)[:200])
        return None, False


async def _rerank(query: str, ranked: list[Item]) -> list[Item]:
    """A trained reranker, when one is set, reorders the top of the list."""
    reranker = get_reranker_provider()
    head = ranked[:20]
    if reranker.provider_name == "lexical_fallback" or len(head) < 2:
        return ranked
    try:
        scored = await reranker.rerank(
            query,
            [RerankCandidate(id=i.id, text=f"{i.title}\n{passages(i, 300)}", initial_score=i.score) for i in head],
            top_k=len(head),
        )
    except Exception as exc:  # noqa: BLE001 - keep the first ranking if the reranker is down
        logger.warning("Reranker failed; keeping the first ranking", error=str(exc)[:200])
        return ranked
    values = {r.id: r.score for r in scored}
    if not values:
        return ranked
    low, high = min(values.values()), max(values.values())
    best = max(i.score for i in head)
    for item in head:
        relative = (values.get(item.id, low) - low) / ((high - low) or 1.0)
        item.score = 0.35 * item.score + 0.65 * relative * best
    return sorted(ranked, key=lambda i: i.score, reverse=True)


async def _warn_about_disputes(session: AsyncSession, items: list[Item]) -> None:
    """Attach stale reports, and wording that still looks like a contradiction today."""
    ids = {UUID(i.id): i for i in items if i.extra.get("record_type") in {"memory_event", "fact", "decision"}}
    if not ids:
        return
    saved = (await session.scalars(select(MemoryEvent).where(MemoryEvent.id.in_(list(ids))))).all()
    for event_id, message in (await changed_files(session, list(saved))).items():
        ids[event_id].extra.setdefault("warnings", []).append(message)
    rows = await session.execute(
        select(KnowledgeEvidence, MemoryEvent.operation, MemoryEvent.validation_status)
        .outerjoin(MemoryEvent, MemoryEvent.id == KnowledgeEvidence.memory_event_id)
        .where(KnowledgeEvidence.knowledge_id.in_(list(ids)), KnowledgeEvidence.stance == "contradicting")
        .order_by(KnowledgeEvidence.created_at.desc())
        .limit(60)
    )
    for ev, operation, state in rows:
        item = ids[ev.knowledge_id]
        if state in {"rejected", "superseded"}:
            continue
        if operation == "stale_report":
            message = f"Reported as out of date: {ev.excerpt[:220]}"
        elif any(contradicts(p, ev.excerpt) for p in item.passages):
            message = f"Another record says: {ev.excerpt[:220]}"
        else:
            continue
        warnings = item.extra.setdefault("warnings", [])
        if message not in warnings and len(warnings) < 2:
            warnings.append(message)


async def rank(
    session: AsyncSession, *, project_id: UUID, query: str, plan: QueryPlan, filters: dict[str, Any],
    timings: dict[str, float],
) -> tuple[list[Item], str, dict[str, int], list[dict[str, Any]]]:
    clock = time.perf_counter()

    def lap(name: str) -> None:
        nonlocal clock
        now = time.perf_counter()
        timings[name] = round((now - clock) * 1000, 2)
        clock = now

    terms = await query_terms(session, project_id=project_id, query=query)
    lap("query_words")
    vector, by_meaning = await _query_vector(query)
    lap("query_embedding")

    wanted = set(filters.get("channels") or CHANNELS)
    if filters.get("document_ids") or filters.get("chunk_levels"):
        wanted &= {"files"}
    history = plan.temporal_mode != "current"
    found: list[Item] = []
    if "records" in wanted:
        found += await channels.records(session, project_id, terms, vector, history=history)
    lap("records")
    if "facts" in wanted:
        found += await channels.loose_knowledge(session, project_id, terms, history=history)
    lap("facts")
    if "files" in wanted:
        found += await channels.document_passages(session, project_id, terms, vector, filters=filters)
    lap("files")
    if "sessions" in wanted:
        found += await channels.sessions(session, project_id, terms)
    if "tasks" in wanted:
        found += await channels.tasks(session, project_id, terms)
    lap("sessions_and_tasks")
    links = await channels.links(session, project_id, [t.word for t in terms]) if "links" in wanted else []
    lap("links")
    if kinds := set(map(str, filters.get("types") or [])):
        found = [i for i in found if i.kind in kinds]
    counts: dict[str, int] = {"links": len(links)}
    for item in found:
        for name in item.channels:
            counts[name] = counts.get(name, 0) + 1

    # Read candidates closely, a sentence at a time
    texts: list[str] = []
    for item in found:
        item.passages = item.passages[:40]
        texts += [item.title, *item.passages]
    words = await lexemes_of(session, texts)
    titles, bodies, at = [], [], 0
    for item in found:
        titles.append(words[at])
        bodies.append(words[at + 1 : at + 1 + len(item.passages)])
        at += 1 + len(item.passages)
    ranked = score_items(found, terms, titles, bodies, query, wants_decision=plan.intent == "decision_lookup")
    if history:
        ranked = [i for i in ranked if plan.temporal_mode != "historical" or i.retired] or ranked
    match = match_strength(ranked, terms, by_meaning=by_meaning)
    ranked = await _rerank(query, ranked[:_SCORED])
    lap("ranking")
    await _warn_about_disputes(session, ranked[:8])
    return ranked, match, counts, links


async def hybrid_search(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    project_id: UUID,
    principal: AuthPrincipal,
    query: str,
    filters: dict[str, Any] | None = None,
    temporal_mode: str | None = None,
    max_tokens: int = 4000,
    include_sources: bool = True,
    output_mode: str = "standard",
    channel: str = "rest",
    request_id: str = "unknown",
    include_debug: bool = False,
) -> dict[str, Any]:
    """Answer a question from a project. channel="mcp" gives the short reply made for agents."""
    started = time.perf_counter()
    await authorize_project_in_session(session, principal, workspace_id, project_id, required_scope="read")
    if not query.strip():
        raise ValidationError("query is empty. Ask a plain question, for example: Where is the app hosted?")
    if temporal_mode and temporal_mode not in TEMPORAL_MODES:
        raise ValidationError(f"temporal_mode must be one of: {', '.join(sorted(TEMPORAL_MODES))}")
    filters = _validate_filters(filters)
    plan = build_query_plan(query, temporal_mode_override=temporal_mode)
    timings: dict[str, float] = {}

    with traced_span("retrieval.request", {"project_id": project_id, "channel": channel}):
        ranked, match, counts, links = await rank(
            session, project_id=project_id, query=query, plan=plan, filters=filters, timings=timings
        )
        if channel == "mcp" or output_mode == "agent":  # "agent" lets a person see what an agent gets
            reply = agent_reply(query, ranked, match, max_tokens)
            tokens = count_tokens(json.dumps(reply, ensure_ascii=False))
        else:
            reply = grouped_reply(
                query, ranked, match, max_tokens, links=links, include_sources=include_sources,
                output_mode=output_mode,
            )
            reply |= {"intent": plan.intent, "temporal_mode": plan.temporal_mode}
            tokens = reply["tokens_used"]
        total_ms = round((time.perf_counter() - started) * 1000, 2)

        session.add(
            RetrievalLog(
                workspace_id=workspace_id,
                project_id=project_id,
                request_id=request_id,
                channel=channel,
                query=query,
                query_plan={**plan.to_dict(), "match": match, "top": ranked[0].id if ranked else None},
                candidate_counts=counts,
                stage_latencies_ms=timings,
                total_latency_ms=total_ms,
                tokens_returned=tokens,
                cited_chunk_ids=[c["chunk_id"] for c in reply.get("citations", []) if c.get("chunk_id")],
                success=True,
            )
        )
        session.add(
            UsageRecord(
                workspace_id=workspace_id,
                project_id=project_id,
                metric_type="retrieval_queries",
                quantity=1.0,
                unit="requests",
                estimated_cost_usd=0.0,
                metadata_={"channel": channel, "tokens_returned": tokens},
            )
        )
        await session.flush()

        if include_debug:
            reply["debug"] = {
                "query_plan": plan.to_dict(),
                "candidate_counts": counts,
                "stage_latencies_ms": timings,
                "total_latency_ms": total_ms,
                "top": [
                    {"id": i.id, "title": i.title, "score": round(i.score, 4), "coverage": round(i.coverage, 3)}
                    for i in ranked[:10]
                ],
            }
        elif channel != "mcp":
            reply["latency_ms"] = total_ms
            reply["tokens"] = tokens
        return reply
