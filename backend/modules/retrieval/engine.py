import time
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.exceptions import ValidationError
from backend.core.telemetry import traced_span
from backend.database.models import RetrievalLog, UsageRecord
from backend.modules.retrieval.assembler import assemble_context
from backend.modules.retrieval.channels import (
    RetrievedCandidate,
    retrieve_dense_chunks,
    retrieve_episodic_memories,
    retrieve_graph_context,
    retrieve_project_snapshot,
    retrieve_sparse_chunks,
    retrieve_temporal_knowledge,
)
from backend.modules.retrieval.planner import QueryPlan, build_query_plan
from backend.modules.security.service import AuthPrincipal, authorize_project_in_session
from backend.providers.embeddings.service import get_embedding_provider
from backend.providers.reranking.service import RerankCandidate, get_reranker_provider

DEFAULT_CHANNEL_WEIGHTS: dict[str, float] = {
    "dense": 1.0,
    "sparse": 1.0,
    "temporal": 1.15,
    "graph": 0.9,
    "episodic": 0.95,
    "snapshot": 0.85,
}


def reciprocal_rank_fusion(
    channel_lists: list[list[RetrievedCandidate]],
    *,
    k: int = 60,
    weights: dict[str, float] | None = None,
) -> list[tuple[RetrievedCandidate, float]]:
    """Fuse multi-channel candidate rankings via Reciprocal Rank Fusion (RRF)."""
    w_map = weights or DEFAULT_CHANNEL_WEIGHTS
    scores: dict[str, float] = {}
    best_cand: dict[str, RetrievedCandidate] = {}

    for c_list in channel_lists:
        for cand in c_list:
            w = w_map.get(cand.channel, 1.0)
            rrf_inc = w / (k + cand.channel_rank)
            scores[cand.candidate_id] = scores.get(cand.candidate_id, 0.0) + rrf_inc
            if cand.candidate_id not in best_cand:
                best_cand[cand.candidate_id] = cand

    fused = [(best_cand[cid], score) for cid, score in scores.items()]
    fused.sort(key=lambda pair: pair[1], reverse=True)
    return fused


ALL_CHANNELS = {"dense", "sparse", "temporal", "graph", "episodic", "snapshot"}


def _validate_filters(filters: dict[str, Any] | None) -> dict[str, Any]:
    filters = dict(filters or {})
    for key in ("document_ids", "chunk_levels", "channels"):
        value = filters.get(key)
        if value is not None and not isinstance(value, list):
            raise ValidationError(f"filters.{key} must be a list")
    try:
        if filters.get("document_ids"):
            filters["document_ids"] = [UUID(str(d)) for d in filters["document_ids"]]
    except ValueError as exc:
        raise ValidationError("filters.document_ids must contain valid UUIDs") from exc
    if unknown := set(map(str, filters.get("channels") or [])) - ALL_CHANNELS:
        raise ValidationError(f"Unknown retrieval channels: {', '.join(sorted(unknown))}")
    return filters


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
    """Execute full hybrid retrieval pipeline with parallel channels, RRF, reranking, and assembly."""
    t_start = time.perf_counter()
    await authorize_project_in_session(session, principal, workspace_id, project_id, required_scope="read")

    filters = _validate_filters(filters)
    stage_latencies_ms: dict[str, float] = {}

    with traced_span("retrieval.request", {"project_id": project_id, "channel": channel}):
        # 1. Query planning
        t0 = time.perf_counter()
        plan: QueryPlan = build_query_plan(
            query,
            temporal_mode_override=temporal_mode,
            channels_override=(filters or {}).get("channels"),
        )
        stage_latencies_ms["planning"] = round((time.perf_counter() - t0) * 1000, 2)

        # 2. Query embedding (for dense channel)
        query_vec: list[float] | None = None
        if "dense" in plan.retrieval_channels:
            t_emb = time.perf_counter()
            query_vec = await get_embedding_provider().embed_query(query)
            stage_latencies_ms["query_embedding"] = round((time.perf_counter() - t_emb) * 1000, 2)

        # 3. Channel execution on the caller's session. One request holds exactly one
        # pooled connection; opening more while holding it deadlocks the pool under load.
        scope: dict[str, Any] = {"workspace_id": workspace_id, "project_id": project_id}
        channels: list[tuple[str, Callable[[], Awaitable[list[RetrievedCandidate]]]]] = [
            ("dense", lambda: retrieve_dense_chunks(
                session, **scope, query_vector=query_vec, limit=20, filters=filters)),
            ("sparse", lambda: retrieve_sparse_chunks(
                session, **scope, query=query, topics=plan.topics, limit=20, filters=filters)),
            ("temporal", lambda: retrieve_temporal_knowledge(
                session, **scope, topics=plan.topics, temporal_mode=plan.temporal_mode, limit=15)),
            ("graph", lambda: retrieve_graph_context(
                session, **scope, topics=plan.topics, depth=2, limit=15)),
            ("episodic", lambda: retrieve_episodic_memories(
                session, **scope, topics=plan.topics, limit=10)),
            ("snapshot", lambda: retrieve_project_snapshot(session, **scope)),
        ]
        channel_results: list[list[RetrievedCandidate]] = []
        for name, run in channels:
            if name not in plan.retrieval_channels or (name == "dense" and query_vec is None):
                channel_results.append([])
                continue
            t_c = time.perf_counter()
            channel_results.append(await run())
            stage_latencies_ms[name] = round((time.perf_counter() - t_c) * 1000, 2)

        candidate_counts = {
            name: len(res)
            for name, res in zip(
                ["dense", "sparse", "temporal", "graph", "episodic", "snapshot"],
                channel_results,
                strict=True,
            )
        }

        # 4. RRF Fusion
        t_fus = time.perf_counter()
        with traced_span("retrieval.fusion"):
            fused = reciprocal_rank_fusion(list(channel_results), k=60)
        stage_latencies_ms["fusion"] = round((time.perf_counter() - t_fus) * 1000, 2)

        # 5. Reranking
        t_rr = time.perf_counter()
        reranked_pairs: list[tuple[RetrievedCandidate, float]] = []
        if fused:
            with traced_span("retrieval.rerank", {"candidates": min(len(fused), 30)}):
                top_for_rerank = fused[:30]
                cand_map = {c.candidate_id: c for c, _ in top_for_rerank}
                rerank_inputs = [
                    RerankCandidate(
                        id=c.candidate_id,
                        text=f"{c.metadata.get('filename', '')}\n{c.text}".lstrip(),
                        initial_score=rrf_score,
                    )
                    for c, rrf_score in top_for_rerank
                ]
                reranker = get_reranker_provider()
                rerank_out = await reranker.rerank(query, rerank_inputs, top_k=25)
                reranked_pairs = [
                    (cand_map[r.id], r.score) for r in rerank_out if r.id in cand_map
                ]
        stage_latencies_ms["rerank"] = round((time.perf_counter() - t_rr) * 1000, 2)

        # 6. Context Assembly
        t_asm = time.perf_counter()
        assembled = assemble_context(
            query=query,
            plan=plan,
            ranked_items=reranked_pairs,
            max_tokens=max_tokens,
            output_mode=output_mode,
            include_sources=include_sources,
        )
        stage_latencies_ms["assembly"] = round((time.perf_counter() - t_asm) * 1000, 2)

        total_latency_ms = round((time.perf_counter() - t_start) * 1000, 2)
        cited_chunk_ids = [
            c["chunk_id"] for c in assembled["citations"] if c.get("chunk_id")
        ]

        # 7. Persist retrieval log & usage metrics
        log_entry = RetrievalLog(
            workspace_id=workspace_id,
            project_id=project_id,
            request_id=request_id,
            channel=channel,
            query=query,
            query_plan=plan.to_dict(),
            candidate_counts=candidate_counts,
            stage_latencies_ms=stage_latencies_ms,
            total_latency_ms=total_latency_ms,
            tokens_returned=assembled["tokens_used"],
            cited_chunk_ids=cited_chunk_ids,
            success=True,
        )
        session.add(log_entry)
        session.add(
            UsageRecord(
                workspace_id=workspace_id,
                project_id=project_id,
                metric_type="retrieval_queries",
                quantity=1.0,
                unit="requests",
                estimated_cost_usd=0.0,
                metadata_={"channel": channel, "tokens_returned": assembled["tokens_used"]},
            )
        )
        await session.flush()

        if include_debug:
            assembled["debug"] = {
                "query_plan": plan.to_dict(),
                "candidate_counts": candidate_counts,
                "stage_latencies_ms": stage_latencies_ms,
                "total_latency_ms": total_latency_ms,
                "fused_top": [
                    {"id": c.candidate_id, "channel": c.channel, "rrf_score": round(s, 5)}
                    for c, s in fused[:10]
                ],
                "reranked_top": [
                    {"id": c.candidate_id, "type": c.record_type, "score": round(s, 5)}
                    for c, s in reranked_pairs[:10]
                ],
            }
        else:
            assembled["latency_ms"] = total_latency_ms

        return assembled
