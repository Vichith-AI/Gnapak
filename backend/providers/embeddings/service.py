import asyncio
import hashlib
import json
import math
import re
import threading
from abc import ABC, abstractmethod
from functools import lru_cache
from typing import Any

import boto3
import httpx
from botocore.client import Config as BotoConfig

from backend.core.config import get_settings

_TOKEN_RE = re.compile(r"[a-z0-9_]+")


class EmbeddingProvider(ABC):
    """Model-agnostic embedding provider interface."""

    provider_name: str
    model_name: str
    dimension: int

    @abstractmethod
    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Generate normalized embeddings for a batch of document texts."""

    def _checked(self, vector: list[float]) -> list[float]:
        if len(vector) != self.dimension:
            raise ValueError(
                f"{self.model_name} returned {len(vector)} dimensions; the index expects {self.dimension}"
            )
        return vector

    async def embed_query(self, query: str) -> list[float]:
        """Generate embedding for a search query."""
        vectors = await self.embed_texts([query])
        return vectors[0]


class HashFallbackEmbeddingProvider(EmbeddingProvider):
    """Deterministic local n-gram feature-hashing embedder (1024-dim L2-normalized).

    Used in offline tests or environments without GPU/API model weights.
    Preserves real lexical and subword cosine similarity across queries and documents.
    """

    def __init__(self, dimension: int = 1024) -> None:
        self.provider_name = "hash_fallback"
        self.model_name = "gnapak-ngram-hash-v1"
        self.dimension = dimension

    def _embed_one(self, text: str) -> list[float]:
        vec = [0.0] * self.dimension
        tokens = _TOKEN_RE.findall(text.lower())
        if not tokens:
            vec[0] = 1.0
            return vec

        # Unigrams, bigrams, and character 3-grams for fuzzy subword overlap
        features: list[tuple[str, float]] = []
        for idx, tok in enumerate(tokens):
            features.append((f"w:{tok}", 1.5))
            if idx + 1 < len(tokens):
                features.append((f"bi:{tok}_{tokens[idx + 1]}", 1.2))
            if len(tok) >= 4:
                for i in range(len(tok) - 2):
                    features.append((f"c:{tok[i:i + 3]}", 0.4))

        for feat, weight in features:
            digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
            val = int.from_bytes(digest, "little")
            bucket = val % self.dimension
            sign = 1.0 if ((val >> 63) & 1) == 0 else -1.0
            vec[bucket] += sign * weight

        norm = math.sqrt(sum(x * x for x in vec))
        if norm > 0:
            vec = [x / norm for x in vec]
        return vec

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return [self._embed_one(t) for t in texts]


class SentenceTransformersEmbeddingProvider(EmbeddingProvider):
    """Local/GPU embedding provider using sentence-transformers (e.g. BAAI/bge-m3)."""

    def __init__(self, model_name: str = "BAAI/bge-m3", dimension: int = 1024, device: str = "auto") -> None:
        self.provider_name = "sentence_transformers"
        self.model_name = model_name
        self.dimension = dimension
        self.device = None if device == "auto" else device
        self._model = None
        self._load_lock = threading.Lock()

    def _get_model(self):
        with self._load_lock:
            if self._model is None:
                from sentence_transformers import SentenceTransformer

                self._model = SentenceTransformer(self.model_name, device=self.device)
        return self._model

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        def _encode() -> list[list[float]]:
            model = self._get_model()
            arr = model.encode(texts, normalize_embeddings=True, show_progress_bar=False)
            result: list[list[float]] = []
            for row in arr:
                result.append(self._checked([float(x) for x in row.tolist()]))
            return result

        return await asyncio.to_thread(_encode)


class OpenAICompatibleEmbeddingProvider(EmbeddingProvider):
    """Remote OpenAI-compatible /v1/embeddings provider."""

    def __init__(
        self,
        *,
        model_name: str,
        api_key: str,
        base_url: str = "https://api.openai.com/v1",
        dimension: int = 1024,
    ) -> None:
        self.provider_name = "openai_compatible"
        self.model_name = model_name
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.dimension = dimension

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(
                f"{self.base_url}/embeddings",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={"model": self.model_name, "input": texts, "dimensions": self.dimension},
            )
            resp.raise_for_status()
            data = resp.json()["data"]
            data.sort(key=lambda item: item["index"])
            vectors: list[list[float]] = []
            for item in data:
                vectors.append(self._checked([float(x) for x in item["embedding"]]))
            return vectors


class BedrockEmbeddingProvider(EmbeddingProvider):
    """Amazon Titan Text Embeddings V2 through Bedrock."""

    _MAX_CHARS = 50_000  # Titan V2 input limit
    _PARALLEL = 8

    def __init__(
        self,
        *,
        model_name: str,
        region: str,
        dimension: int = 1024,
        aws_access_key_id: str | None = None,
        aws_secret_access_key: str | None = None,
        client: Any = None,
    ) -> None:
        self.provider_name = "bedrock"
        self.model_name = model_name
        self.dimension = dimension
        self.client = client or boto3.client(
            "bedrock-runtime",
            region_name=region,
            aws_access_key_id=aws_access_key_id or None,
            aws_secret_access_key=aws_secret_access_key or None,
            config=BotoConfig(retries={"max_attempts": 8, "mode": "adaptive"}),
        )

    def _embed_one(self, text: str) -> list[float]:
        response = self.client.invoke_model(
            modelId=self.model_name,
            body=json.dumps(
                {"inputText": text[: self._MAX_CHARS], "dimensions": self.dimension, "normalize": True}
            ),
        )
        return self._checked(json.loads(response["body"].read())["embedding"])

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        # Titan takes one text per request
        gate = asyncio.Semaphore(self._PARALLEL)

        async def one(text: str) -> list[float]:
            async with gate:
                return await asyncio.to_thread(self._embed_one, text)

        return list(await asyncio.gather(*(one(t) for t in texts)))


@lru_cache(maxsize=4)
def get_embedding_provider(
    provider_override: str | None = None,
    model_override: str | None = None,
) -> EmbeddingProvider:
    settings = get_settings()
    provider = provider_override or settings.embedding_provider
    model = model_override or settings.embedding_model_name

    if provider == "hash_fallback":
        return HashFallbackEmbeddingProvider(dimension=settings.embedding_dimension)
    if provider == "bedrock":
        return BedrockEmbeddingProvider(
            model_name=model,
            region=settings.bedrock_region,
            dimension=settings.embedding_dimension,
            aws_access_key_id=settings.aws_access_key_id,
            aws_secret_access_key=settings.aws_secret_access_key,
        )
    if provider == "openai_compatible":
        if not settings.llm_api_key:
            raise RuntimeError("EMBEDDING_PROVIDER=openai_compatible needs LLM_API_KEY")
        return OpenAICompatibleEmbeddingProvider(
            model_name=model,
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url or "https://api.openai.com/v1",
            dimension=settings.embedding_dimension,
        )
    if provider == "sentence_transformers":
        return SentenceTransformersEmbeddingProvider(
            model_name=model,
            dimension=settings.embedding_dimension,
            device=settings.embedding_device,
        )
    return HashFallbackEmbeddingProvider(dimension=settings.embedding_dimension)
