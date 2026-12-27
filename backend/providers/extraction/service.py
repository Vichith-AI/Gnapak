import json
import re
from abc import ABC, abstractmethod
from functools import lru_cache
from typing import Any

import httpx
from pydantic import BaseModel, Field

from backend.core.config import get_settings
from backend.providers.extraction.relationships import canonical_name, denied_links, explicit_links


class ExtractedEntity(BaseModel):
    name: str
    entity_type: str = "component"
    aliases: list[str] = Field(default_factory=list)
    summary: str = ""


class ExtractedFact(BaseModel):
    topic: str = "general"
    statement: str
    fact_type: str = "technical"
    subject_entity: str | None = None
    confidence: float = 0.75
    excerpt: str = ""


class ExtractedDecision(BaseModel):
    title: str
    topic: str = "architecture"
    summary: str
    rationale: str = ""
    alternatives: list[str] = Field(default_factory=list)
    consequences: list[str] = Field(default_factory=list)
    excerpt: str = ""


class ExtractedRelationship(BaseModel):
    source_entity: str
    target_entity: str
    relation_type: str = "USES"
    description: str = ""
    confidence: float = 0.75


class ExtractionBundle(BaseModel):
    entities: list[ExtractedEntity] = Field(default_factory=list)
    facts: list[ExtractedFact] = Field(default_factory=list)
    decisions: list[ExtractedDecision] = Field(default_factory=list)
    relationships: list[ExtractedRelationship] = Field(default_factory=list)
    denied_relationships: list[ExtractedRelationship] = Field(default_factory=list)


def ground_relationships(bundle: ExtractionBundle, text: str) -> ExtractionBundle:
    """Graph edges use literal current clauses even when facts come from a model.

    Model-proposed links cannot become evidence for themselves. Preserve the model's
    facts/decisions and entity descriptions, but derive links and denials from source text.
    """
    entities = {canonical_name(e.name).casefold(): e.model_copy(update={"name": canonical_name(e.name)}) for e in bundle.entities}
    positive, negative = [], []
    for output, links in ((positive, explicit_links(text)), (negative, denied_links(text))):
        for link in links:
            for name in (link.source, link.target):
                entities.setdefault(name.casefold(), ExtractedEntity(name=name))
            output.append(ExtractedRelationship(source_entity=link.source, target_entity=link.target,
                          relation_type=link.relation, description=link.excerpt, confidence=0.78))
    return bundle.model_copy(update={"entities": list(entities.values()), "relationships": positive, "denied_relationships": negative})


class ExtractionProvider(ABC):
    """Model-agnostic knowledge extraction and summarization provider."""

    provider_name: str
    model_name: str

    @abstractmethod
    async def extract_knowledge(self, text: str, *, context_hint: str = "") -> ExtractionBundle:
        """Extract structured entities, facts, decisions, and relationships from text."""

    @abstractmethod
    async def summarize(self, text: str, *, max_sentences: int = 3) -> str:
        """Produce a concise factual summary of the input text."""


_DECISION_PAT = re.compile(
    r"(?:^|\n)(?:#+\s*)?(?:Decision|ADR[-\s]*\d*|We decided to|Chosen approach|Architecture Decision)\s*[:\-–]?\s*(.+)",
    re.IGNORECASE,
)
_TECH_ENTITY_PAT = re.compile(
    r"\b(PostgreSQL|pgvector|Redis|FastAPI|Next\.js|Docker|AWS S3|S3|Cloudflare|"
    r"BGE-M3|Jina|Docling|Tree-sitter|MCP|Chithra|Vichith|VSE|Drishti Flow|"
    r"Dramatiq|Celery|OpenTelemetry|SQLAlchemy|Alembic|PyTorch|Python|TypeScript)\b"
)

class HeuristicExtractionProvider(ExtractionProvider):
    """Deterministic schema-constrained extractor using linguistic & structural rules.

    Produces grounded entities, facts, decisions, and relationships with exact excerpts
    when external LLM credentials are not configured.
    """

    def __init__(self) -> None:
        self.provider_name = "heuristic"
        self.model_name = "gnapak-heuristic-extractor-v1"

    async def extract_knowledge(self, text: str, *, context_hint: str = "") -> ExtractionBundle:
        entities_map: dict[str, ExtractedEntity] = {}
        facts: list[ExtractedFact] = []
        decisions: list[ExtractedDecision] = []
        relationships: list[ExtractedRelationship] = []

        # 1. Detect known & capitalized component entities
        for m in _TECH_ENTITY_PAT.finditer(text):
            name = m.group(1).strip()
            key = name.lower()
            if key not in entities_map:
                etype = (
                    "model"
                    if name in {"BGE-M3", "Drishti Flow"}
                    else "framework"
                    if name in {"FastAPI", "Next.js", "SQLAlchemy", "PyTorch"}
                    else "service"
                )
                entities_map[key] = ExtractedEntity(name=name, entity_type=etype)

        # 2. Detect explicit relationships
        denied: list[ExtractedRelationship] = []
        for link, output in [*[(l, relationships) for l in explicit_links(text)], *[(l, denied) for l in denied_links(text)]]:
            src, tgt = link.source, link.target
            for n in (src, tgt):
                if n.lower() not in entities_map:
                    entities_map[n.lower()] = ExtractedEntity(name=n, entity_type="component")
            output.append(
                ExtractedRelationship(
                    source_entity=src,
                    target_entity=tgt,
                    relation_type=link.relation,
                    description=link.excerpt,
                    confidence=0.78,
                )
            )

        # 3. Detect explicit architectural decisions
        for m in _DECISION_PAT.finditer(text):
            line = m.group(1).strip()
            if len(line) < 12:
                continue
            decisions.append(
                ExtractedDecision(
                    title=line[:180],
                    topic=context_hint or "architecture",
                    summary=line,
                    rationale="",
                    excerpt=m.group(0).strip()[:400],
                )
            )

        # 4. Extract concise factual sentences (limit to highest-signal sentences)
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if len(s.strip()) > 30]
        for sent in sentences[:60]:
            if sent.startswith("#"):
                continue
            lower = sent.lower()
            fact_type = (
                "issue"
                if any(w in lower for w in ("bug", "issue", "problem", "broken", "fail", "blocker"))
                else "task"
                if any(w in lower for w in ("todo", "unfinished", "pending", "next step"))
                else "technical"
            )
            subject = None
            for ent_name in entities_map:
                if ent_name in lower:
                    subject = entities_map[ent_name].name
                    break
            facts.append(
                ExtractedFact(
                    topic=context_hint or "general",
                    statement=sent[:600],
                    fact_type=fact_type,
                    subject_entity=subject,
                    confidence=0.72,
                    excerpt=sent[:400],
                )
            )

        return ExtractionBundle(
            entities=list({canonical_name(e.name).casefold(): e.model_copy(update={"name": canonical_name(e.name)}) for e in entities_map.values()}.values()),
            facts=facts,
            decisions=decisions,
            relationships=relationships,
            denied_relationships=denied,
        )

    async def summarize(self, text: str, *, max_sentences: int = 3) -> str:
        lines = [
            ln.strip()
            for ln in re.split(r"(?<=[.!?])\s+|\n+", text)
            if len(ln.strip()) > 25 and not ln.strip().startswith("```")
        ]
        if not lines:
            return text[:300].strip()
        return " ".join(lines[:max_sentences])[:800]


class OpenAICompatibleExtractionProvider(ExtractionProvider):
    """Schema-constrained JSON extraction using any OpenAI-compatible chat endpoint."""

    def __init__(self, *, model_name: str, api_key: str, base_url: str) -> None:
        self.provider_name = "openai_compatible"
        self.model_name = model_name
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")

    async def extract_knowledge(self, text: str, *, context_hint: str = "") -> ExtractionBundle:
        system_prompt = (
            "Extract strictly source-grounded entities, facts, decisions, and relationships "
            "from the text. Never invent facts not stated in the text. Return valid JSON matching "
            "keys: entities, facts, decisions, relationships, following this JSON schema:\n"
            + json.dumps(ExtractionBundle.model_json_schema())
        )
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(
                f"{self.base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={
                    "model": self.model_name,
                    "response_format": {"type": "json_object"},
                    "temperature": 0.0,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": f"Context: {context_hint}\n\n{text[:8000]}"},
                    ],
                },
            )
            resp.raise_for_status()
            raw = resp.json()["choices"][0]["message"]["content"]
            parsed: dict[str, Any] = json.loads(raw)
            return ExtractionBundle.model_validate(parsed)

    async def summarize(self, text: str, *, max_sentences: int = 3) -> str:
        async with httpx.AsyncClient(timeout=45.0) as client:
            resp = await client.post(
                f"{self.base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={
                    "model": self.model_name,
                    "temperature": 0.1,
                    "messages": [
                        {
                            "role": "system",
                            "content": f"Summarize factually in at most {max_sentences} sentences.",
                        },
                        {"role": "user", "content": text[:8000]},
                    ],
                },
            )
            resp.raise_for_status()
            return resp.json()["choices"][0]["message"]["content"].strip()


@lru_cache(maxsize=4)
def get_extraction_provider(provider_override: str | None = None) -> ExtractionProvider:
    settings = get_settings()
    provider = provider_override or settings.llm_provider
    if provider == "openai_compatible":
        if not (settings.llm_api_key and settings.llm_model_name):
            raise RuntimeError("LLM_PROVIDER=openai_compatible needs LLM_API_KEY and LLM_MODEL_NAME")
        return OpenAICompatibleExtractionProvider(
            model_name=settings.llm_model_name,
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url or "https://api.openai.com/v1",
        )
    return HeuristicExtractionProvider()
