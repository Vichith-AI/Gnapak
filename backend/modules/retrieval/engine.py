import asyncio
import time
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.telemetry import traced_span
from backend.database.models import RetrievalLog, UsageRecord
from backend.database.session import tenant_session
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

        # 3. Parallel channel execution (separate short-lived RLS-scoped sessions)
        async def _run_dense() -> list[RetrievedCandidate]:
            if query_vec is None:
                return []
            t_c = time.perf_counter()
            async with tenant_session(workspace_id) as s:
                res = await retrieve_dense_chunks(
                    s,
                    workspace_id=workspace_id,
                    project_id=project_id,
                    query_vector=query_vec,
                    limit=20,
                    filters=filters,
                )
            stage_latencies_ms["dense"] = round((time.perf_counter() - t_c) * 1000, 2)
            return res

        async def _run_sparse() -> list[RetrievedCandidate]:
            if "sparse" not in plan.retrieval_channels:
                return []
            t_c = time.perf_counter()
            async with tenant_session(workspace_id) as s:
                res = await retrieve_sparse_chunks(
                    s,
                    workspace_id=workspace_id,
                    project_id=project_id,
                    query=query,
                    topics=plan.topics,
                    limit=20,
                    filters=filters,
                )
            stage_latencies_ms["sparse"] = round((time.perf_counter() - t_c) * 1000, 2)
            return res

        async def _run_temporal() -> list[RetrievedCandidate]:
            if "temporal" not in plan.retrieval_channels:
                return []
            t_c = time.perf_counter()
            async with tenant_session(workspace_id) as s:
                res = await retrieve_temporal_knowledge(
                    s,
                    workspace_id=workspace_id,
                    project_id=project_id,
                    topics=plan.topics,
                    temporal_mode=plan.temporal_mode,
                    limit=15,
                )
            stage_latencies_ms["temporal"] = round((time.perf_counter() - t_c) * 1000, 2)
            return res

        async def _run_graph() -> list[RetrievedCandidate]:
            if "graph" not in plan.retrieval_channels:
                return []
            t_c = time.perf_counter()
            async with tenant_session(workspace_id) as s:
                res = await retrieve_graph_context(
                    s,
                    workspace_id=workspace_id,
                    project_id=project_id,
                    topics=plan.topics,
                    depth=2,
                    limit=15,
                )
            stage_latencies_ms["graph"] = round((time.perf_counter() - t_c) * 1000, 2)
            return res

        async def _run_episodic() -> list[RetrievedCandidate]:
            if "episodic" not in plan.retrieval_channels:
                return []
            t_c = time.perf_counter()
            async with tenant_session(workspace_id) as s:
                res = await retrieve_episodic_memories(
                    s,
                    workspace_id=workspace_id,
                    project_id=project_id,
                    topics=plan.topics,
                    limit=10,
                )
            stage_latencies_ms["episodic"] = round((time.perf_counter() - t_c) * 1000, 2)
            return res

        async def _run_snapshot() -> list[RetrievedCandidate]:
            if "snapshot" not in plan.retrieval_channels:
                return []
            t_c = time.perf_counter()
            async with tenant_session(workspace_id) as s:
                res = await retrieve_project_snapshot(
                    s,
                    workspace_id=workspace_id,
                    project_id=project_id,
                )
            stage_latencies_ms["snapshot"] = round((time.perf_counter() - t_c) * 1000, 2)
            return res

        channel_results = await asyncio.gather(
            _run_dense(),
            _run_sparse(),
            _run_temporal(),
            _run_graph(),
            _run_episodic(),
            _run_snapshot(),
        )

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
                    RerankCandidate(id=c.candidate_id, text=c.text, initial_score=rrf_score)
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
