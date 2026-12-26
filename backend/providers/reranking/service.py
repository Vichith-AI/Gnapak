import re
import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass
from functools import lru_cache

import httpx

from backend.core.config import get_settings

_WORD_RE = re.compile(r"[a-z0-9_]+")
_STOPWORDS = frozenset(
    "a an and are be before being by do does for from how in is it of on or the this to "
    "what when where which who why with".split()
)


@dataclass(slots=True)
class RerankCandidate:
    id: str
    text: str
    initial_score: float = 0.0


@dataclass(slots=True)
class RerankResult:
    id: str
    score: float


class RerankerProvider(ABC):
    """Model-agnostic reranking provider interface."""

    provider_name: str
    model_name: str

    @abstractmethod
    async def rerank(
        self, query: str, candidates: list[RerankCandidate], top_k: int = 20
    ) -> list[RerankResult]:
        """Score and reorder candidates for relevance to query."""


class LexicalFallbackRerankerProvider(RerankerProvider):
    """Fast deterministic cross-signal reranker using phrase match + token coverage + initial score."""

    def __init__(self) -> None:
        self.provider_name = "lexical_fallback"
        self.model_name = "gnapak-lexical-reranker-v1"

    async def rerank(
        self, query: str, candidates: list[RerankCandidate], top_k: int = 20
    ) -> list[RerankResult]:
        q_lower = query.lower().strip()
        q_tokens = set(_WORD_RE.findall(q_lower)) - _STOPWORDS
        results: list[RerankResult] = []
        for cand in candidates:
            t_lower = cand.text.lower()
            t_tokens = set(_WORD_RE.findall(t_lower))
            overlap = len(q_tokens & t_tokens) / max(len(q_tokens), 1)
            phrase_bonus = 0.35 if q_lower and q_lower in t_lower else 0.0
            # Combine RRF initial score (normalized ~0..1) with lexical precision
            score = 0.55 * overlap + phrase_bonus + 0.45 * min(cand.initial_score * 10.0, 1.0)
            results.append(RerankResult(id=cand.id, score=round(score, 6)))

        results.sort(key=lambda r: r.score, reverse=True)
        return results[:top_k]


class CrossEncoderRerankerProvider(RerankerProvider):
    """Local CrossEncoder reranker (e.g. BAAI/bge-reranker-v2-m3)."""

    def __init__(self, model_name: str = "BAAI/bge-reranker-v2-m3") -> None:
        self.provider_name = "cross_encoder"
        self.model_name = model_name
        self._model = None
        self._load_lock = threading.Lock()

    def _get_model(self):
        with self._load_lock:
            if self._model is None:
                from sentence_transformers import CrossEncoder

                self._model = CrossEncoder(self.model_name)
        return self._model

    async def rerank(
        self, query: str, candidates: list[RerankCandidate], top_k: int = 20
    ) -> list[RerankResult]:
        import asyncio

        if not candidates:
            return []

        def _score() -> list[RerankResult]:
            model = self._get_model()
            pairs = [(query, c.text[:2000]) for c in candidates]
            scores = model.predict(pairs)
            out = [
                RerankResult(id=c.id, score=float(s))
                for c, s in zip(candidates, scores, strict=True)
            ]
            out.sort(key=lambda r: r.score, reverse=True)
            return out[:top_k]

        return await asyncio.to_thread(_score)


class JinaRerankerProvider(RerankerProvider):
    """Jina Reranker API v1 provider."""

    def __init__(self, api_key: str, model_name: str = "jina-reranker-v2-base-multilingual") -> None:
        self.provider_name = "jina"
        self.model_name = model_name
        self.api_key = api_key

    async def rerank(
        self, query: str, candidates: list[RerankCandidate], top_k: int = 20
    ) -> list[RerankResult]:
        if not candidates:
            return []
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                "https://api.jina.ai/v1/rerank",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={
                    "model": self.model_name,
                    "query": query,
                    "documents": [c.text[:4000] for c in candidates],
                    "top_n": min(top_k, len(candidates)),
                },
            )
            resp.raise_for_status()
            rows = resp.json().get("results", [])
            return [
                RerankResult(
                    id=candidates[row["index"]].id,
                    score=float(row["relevance_score"]),
                )
                for row in rows
            ]


@lru_cache(maxsize=4)
def get_reranker_provider(provider_override: str | None = None) -> RerankerProvider:
    settings = get_settings()
    provider = provider_override or settings.reranker_provider
    if provider == "jina":
        if not settings.jina_api_key:
            raise RuntimeError("RERANKER_PROVIDER=jina needs JINA_API_KEY")
        return JinaRerankerProvider(api_key=settings.jina_api_key)
    if provider == "cross_encoder":
        return CrossEncoderRerankerProvider(model_name=settings.reranker_model_name)
    return LexicalFallbackRerankerProvider()
