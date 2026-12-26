"""Turn ranked records into a reply that fits its budget."""

import json
from typing import Any

from backend.modules.ingestion.chunker import count_tokens
from backend.modules.retrieval.ranking import Item

_WEAK_NOTE = (
    "Nothing saved in this project clearly answers this. Anything listed is only the closest text, "
    "so do not present it as the answer. If you find it out, save it with record_memory."
)
_PARTIAL_NOTE = "Only part of the question is covered. Check the text before relying on it."


def _cost(value: Any) -> int:
    return count_tokens(json.dumps(value, ensure_ascii=False))


def passages(item: Item, budget: int) -> str:
    """The best passage and its neighbours, as many as fit."""
    parts = item.passages or [item.text]
    first = last = min(item.best, len(parts) - 1)
    if count_tokens(parts[first]) > budget:
        words = parts[first].split()
        return " ".join(words[: max(12, int(budget * 0.7))]) + " …"
    used = count_tokens(parts[first])
    while True:
        after = count_tokens(parts[last + 1]) if last + 1 < len(parts) else None
        before = count_tokens(parts[first - 1]) if first > 0 else None
        if after is not None and used + after <= budget:
            last, used = last + 1, used + after
        elif before is not None and used + before <= budget:
            first, used = first - 1, used + before
        else:
            break
    joiner = "\n" if "\n" in item.text else " "
    return ("… " if first else "") + joiner.join(parts[first : last + 1]) + (" …" if last + 1 < len(parts) else "")


def present(item: Item, body: str) -> dict[str, Any]:
    out: dict[str, Any] = {"id": item.id[:8], "type": item.kind, "title": item.title}
    if item.kind != "document":
        out["status"] = item.status
    if item.at:
        out["date"] = item.at.date().isoformat()
    if item.kind == "document" and item.source:
        out["file"] = item.source.get("filename")
        out["id"] = item.source["document_id"][:8]
    elif item.source and item.source.get("document_id"):
        out["file"], out["file_id"] = item.source.get("filename"), item.source["document_id"][:8]
    out["text"] = body
    if fixes := item.extra.get("corrections"):
        out["corrections"] = [
            f"“{c['said'][:160]}” is now: {c['now'][:200]}" for c in fixes[:3]
        ]
    if warnings := item.extra.get("warnings"):
        out["warnings"] = warnings
    return out


def _distinct(ranked: list[Item]) -> list[Item]:
    """Drop a fact whose words are already in a passage above it."""
    kept: list[Item] = []
    seen: list[str] = []
    for item in ranked:
        words = " ".join(item.text.split()).lower()
        if any(words in s or s in words for s in seen):
            continue
        seen.append(words)
        kept.append(item)
    return kept


def agent_reply(query: str, ranked: list[Item], match: str, max_tokens: int) -> dict[str, Any]:
    """One ranked list: the best record in full, the next as passages, the rest as titles."""
    reply: dict[str, Any] = {"match": match}
    if match != "strong":
        reply["note"] = _WEAK_NOTE if match == "weak" else _PARTIAL_NOTE
    reply["results"] = []
    ranked = _distinct(ranked)
    if match == "weak":
        near = [i for i in ranked[:2] if i.coverage >= 0.25]
        reply["results"] = [present(i, passages(i, 90)) for i in near]
        return reply
    if not ranked:
        return reply

    limit = max_tokens - 60
    used = _cost(reply)
    top = ranked[0].score
    shown = 0
    for place, item in enumerate(ranked[:8]):
        if place and item.score < top * 0.55:
            break
        room = int(limit * 0.5) if place == 0 else min(160, int(limit * 0.18))
        head = _cost(present(item, ""))
        full = count_tokens(item.text)
        body = item.text if full <= room - head else passages(item, max(30, room - head))
        entry = present(item, body)
        cost = _cost(entry)
        if place and used + cost > limit * 0.88:
            break
        reply["results"].append(entry)
        used += cost
        shown = place + 1
    more = []
    for item in ranked[shown:]:
        line = f"{item.id[:8]} {item.title}"
        cost = count_tokens(line) + 4
        if item.score < top * 0.4 or len(more) == 6 or used + cost > limit:
            break
        more.append(line)
        used += cost
    if more:
        reply["more"] = more
    return reply


def grouped_reply(
    query: str, ranked: list[Item], match: str, max_tokens: int, *,
    links: list[dict[str, Any]], include_sources: bool, output_mode: str,
) -> dict[str, Any]:
    """The REST shape: the same ranking, sorted into groups for programs that read them."""
    groups: dict[str, list[dict[str, Any]]] = {
        "facts": [], "decisions": [], "excerpts": [], "session_memories": [], "historical_context": [],
    }
    citations: list[dict[str, Any]] = []
    cited: set[str] = set()
    contradictions: list[str] = []
    order: list[dict[str, Any]] = []
    used = 0
    for item in ranked:
        cost = count_tokens(item.text)
        body = item.text
        if used + cost > max_tokens:
            left = max_tokens - used
            if left < 60 or output_mode == "compact":
                continue
            body = passages(item, min(left, 200))
            cost = count_tokens(body)
            if used + cost > max_tokens:
                continue
        used += cost
        entry: dict[str, Any] = {
            "id": item.id,
            "type": item.extra.get("record_type", item.kind),
            "kind": item.kind,
            "title": item.title,
            "score": round(item.score, 4),
            "status": item.status,
            "date": item.at.date().isoformat() if item.at else None,
            "content": body,
            "highlight": item.passages[item.best] if item.passages else body,
        }
        for c in item.extra.get("corrections", []):
            contradictions.append(f"{c['said']} (now: {c['now']})")
        contradictions += item.extra.get("warnings", [])
        if include_sources and item.source:
            entry["source"] = item.source
            key = str(item.source.get("chunk_id") or item.source.get("memory_event_id") or item.id)
            if key not in cited:
                cited.add(key)
                citations.append(item.source)
        order.append(entry)
        kind = item.extra.get("record_type")
        if item.retired:
            groups["historical_context"].append(entry)
        elif kind == "chunk":
            groups["excerpts"].append(entry)
        elif item.kind == "decision":
            groups["decisions"].append(entry)
        elif kind in {"episode", "task"} or item.kind == "session note":
            groups["session_memories"].append(entry)
        else:
            groups["facts"].append(entry)

    lines = [f"- {e['title']}: {e['highlight'][:320]}" for e in order[:4]] if match != "weak" else []
    return {
        "query": query,
        "output_mode": output_mode,
        "match": match,
        "answer": "\n".join(lines) or "Nothing saved in this project clearly answers this.",
        "tokens_used": used,
        **groups,
        "ranked": [e["id"] for e in order],
        "relationships": links,
        "contradictions": list(dict.fromkeys(contradictions)),
        "missing_information": [] if match != "weak" else [_WEAK_NOTE],
        "citations": citations,
    }
