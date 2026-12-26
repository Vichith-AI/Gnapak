import re
from dataclasses import dataclass, field


@dataclass(slots=True)
class QueryPlan:
    intent: str
    topics: list[str]
    temporal_mode: str  # current | current_with_history | historical
    retrieval_channels: list[str] = field(default_factory=list)
    require_sources: bool = True

    def to_dict(self) -> dict:
        return {
            "intent": self.intent,
            "topics": self.topics,
            "temporal_mode": self.temporal_mode,
            "retrieval_channels": self.retrieval_channels,
            "require_sources": self.require_sources,
        }


_STOPWORDS = {
    "what", "is", "the", "are", "how", "does", "do", "why", "was", "were",
    "in", "on", "of", "for", "to", "and", "or", "a", "an", "this", "that",
    "explain", "describe", "tell", "me", "about", "current", "previous",
    "between", "from", "with", "which", "who", "when", "where", "show",
}


def build_query_plan(
    query: str,
    *,
    temporal_mode_override: str | None = None,
    channels_override: list[str] | None = None,
) -> QueryPlan:
    """Deterministic fast query planner extracting intent, topics, temporal mode, and channels."""
    q_lower = query.lower()

    # Determine temporal mode
    if temporal_mode_override:
        temporal_mode = temporal_mode_override
    elif any(
        kw in q_lower
        for kw in ("changed", "previous", "history", "historical", "used to", "superseded", "evolution", "before", "replaced")
    ):
        temporal_mode = "current_with_history"
    else:
        temporal_mode = "current"

    # Determine intent
    if any(kw in q_lower for kw in ("decision", "decided", "adr", "why did we", "rationale", "choose", "chosen")):
        intent = "decision_lookup"
    elif any(kw in q_lower for kw in ("changed", "difference", "compare", "previous version", "evolution")):
        intent = "architecture_comparison"
    elif any(kw in q_lower for kw in ("session", "previous agent", "unfinished", "last work", "todo", "discover")):
        intent = "session_continuity"
    elif any(kw in q_lower for kw in ("depend", "connect", "relationship", "uses", "calls", "architecture")):
        intent = "architecture_and_graph"
    elif any(kw in q_lower for kw in ("bug", "issue", "problem", "error", "broken", "fail")):
        intent = "troubleshooting"
    else:
        intent = "factual_qa"

    # Extract significant topic tokens (preserving capitalized phrases first)
    phrases = re.findall(r"\b[A-Z][A-Za-z0-9_.\-]+(?:\s+[A-Z][A-Za-z0-9_.\-]+){0,2}\b", query)
    words = [
        w
        for w in re.findall(r"[a-zA-Z0-9_.\-]{2,}", query)
        if w.lower() not in _STOPWORDS
    ]
    topics: list[str] = []
    seen: set[str] = set()
    for item in [*phrases, *words]:
        key = item.lower()
        if key not in seen and key not in _STOPWORDS:
            seen.add(key)
            topics.append(item)
        if len(topics) >= 10:
            break

    if channels_override:
        channels = channels_override
    else:
        channels = ["dense", "sparse", "temporal", "graph", "episodic"]
        if intent in {"architecture_comparison", "architecture_and_graph", "session_continuity"}:
            channels.append("snapshot")

    return QueryPlan(
        intent=intent,
        topics=topics,
        temporal_mode=temporal_mode,
        retrieval_channels=channels,
        require_sources=True,
    )
