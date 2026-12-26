from typing import Any

from backend.core.telemetry import traced_span
from backend.modules.ingestion.chunker import count_tokens
from backend.modules.retrieval.channels import RetrievedCandidate
from backend.modules.retrieval.planner import QueryPlan


def assemble_context(
    *,
    query: str,
    plan: QueryPlan,
    ranked_items: list[tuple[RetrievedCandidate, float]],
    max_tokens: int = 4000,
    output_mode: str = "standard",
    include_sources: bool = True,
) -> dict[str, Any]:
    """Assemble deduplicated, temporally ordered, source-grounded context within token budget."""
    with traced_span("retrieval.assemble", {"output_mode": output_mode, "max_tokens": max_tokens}):
        seen_texts: set[str] = set()
        facts_out: list[dict[str, Any]] = []
        decisions_out: list[dict[str, Any]] = []
        historical_out: list[dict[str, Any]] = []
        excerpts_out: list[dict[str, Any]] = []
        relations_out: list[dict[str, Any]] = []
        episodes_out: list[dict[str, Any]] = []
        contradictions: list[str] = []
        citations: list[dict[str, Any]] = []
        seen_citations: set[str] = set()

        # Priority sort: verified/accepted before proposed, higher rerank score first
        status_weight = {"verified": 3, "accepted": 2, "approved": 2, "consolidated": 2, "disputed": 1, "proposed": 1, "pending": 1}
        ordered = sorted(
            ranked_items,
            key=lambda pair: (status_weight.get(pair[0].status, 0), pair[1]),
            reverse=True,
        )

        tokens_used = 0
        # Reserve budget sensibly
        for cand, score in ordered:
            # Skip explicitly rejected or retracted records
            if cand.status in {"rejected", "retracted"}:
                continue

            norm_key = cand.text.strip()[:200].lower()
            if norm_key in seen_texts:
                continue

            item_tokens = count_tokens(cand.text)
            if tokens_used + item_tokens > max_tokens and (facts_out or excerpts_out or decisions_out):
                if output_mode == "compact":
                    break
                continue

            seen_texts.add(norm_key)
            tokens_used += item_tokens

            if cand.source_ref and include_sources:
                cit_key = str(
                    cand.source_ref.get("chunk_id")
                    or cand.source_ref.get("memory_event_id")
                    or cand.record_id
                )
                if cit_key not in seen_citations:
                    seen_citations.add(cit_key)
                    citations.append(cand.source_ref)

            if conts := cand.metadata.get("contradictions"):
                for c in conts:
                    if c not in contradictions:
                        contradictions.append(c)

            entry = {
                "id": cand.record_id,
                "type": cand.record_type,
                "score": round(score, 4),
                "status": cand.status,
                "content": cand.text if output_mode != "compact" else cand.text[:450],
                "metadata": cand.metadata if output_mode == "detailed" else {},
            }
            if include_sources and cand.source_ref:
                entry["source"] = cand.source_ref

            is_historical = cand.status == "superseded" or cand.metadata.get("valid_to") is not None
            if is_historical:
                historical_out.append(entry)
            elif cand.record_type == "fact":
                facts_out.append(entry)
            elif cand.record_type == "decision":
                decisions_out.append(entry)
            elif cand.record_type == "relationship":
                relations_out.append(entry)
            elif cand.record_type in {"episode", "memory_event"}:
                episodes_out.append(entry)
            else:
                excerpts_out.append(entry)

        missing_info: list[str] = []
        if not (facts_out or decisions_out or excerpts_out or episodes_out):
            missing_info.append("No relevant verified documents or memories matched the query in this project.")

        # Build structured readable answer summary grounded strictly in retrieved evidence
        summary_lines: list[str] = []
        if output_mode != "evidence_only":
            if decisions_out:
                summary_lines.append("Key Decisions:")
                for d in decisions_out[:3]:
                    summary_lines.append(f"- {d['content'][:280]}")
            if facts_out:
                summary_lines.append("Verified / Extracted Facts:")
                for f in facts_out[:4]:
                    summary_lines.append(f"- {f['content'][:280]}")
            if excerpts_out:
                summary_lines.append("Relevant Source Excerpts:")
                for ex in excerpts_out[:3]:
                    fname = (ex.get("source") or {}).get("filename", "document")
                    summary_lines.append(f"- [{fname}] {ex['content'][:280]}")
            if episodes_out:
                summary_lines.append("Recent Session Memories:")
                for ep in episodes_out[:3]:
                    summary_lines.append(f"- {ep['content'][:240]}")

        answer_text = "\n".join(summary_lines) if summary_lines else (
            "No matching context found." if missing_info else "Evidence returned."
        )

        return {
            "query": query,
            "intent": plan.intent,
            "temporal_mode": plan.temporal_mode,
            "output_mode": output_mode,
            "answer": answer_text,
            "tokens_used": tokens_used,
            "facts": facts_out,
            "decisions": decisions_out,
            "excerpts": excerpts_out,
            "relationships": relations_out,
            "session_memories": episodes_out,
            "historical_context": historical_out,
            "contradictions": contradictions,
            "missing_information": missing_info,
            "citations": citations if include_sources else [],
        }
