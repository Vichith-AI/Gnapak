"""Search must stay quick and correct when one project, or the customer next door, is very large."""

import math
import random
import uuid
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import insert, text

import backend.modules.memory.service as memory_service
import backend.modules.retrieval.channels as channels
import backend.modules.retrieval.engine as engine
from backend.database.models import MemoryEvent
from backend.database.session import system_session, tenant_session
from backend.modules.retrieval.ranking import query_terms
from tests.regression.test_audit_regressions import Env, _no_queue  # noqa: F401


class MeaningProvider:
    """Stands in for a trained model: words about the same thing get the same direction."""

    provider_name, model_name, dimension = "test_meaning", "v1", 1024
    topics = ("feline cat kitten purr", "money invoice salary wages paid", "storm wind weather gale")

    def _vector(self, value: str) -> list[float]:
        out = [0.01] * 1024
        for n, topic in enumerate(self.topics):
            out[n] += sum(value.lower().count(w) for w in topic.split())
        size = math.sqrt(sum(x * x for x in out))
        return [x / size for x in out]

    async def embed_texts(self, values):
        return [self._vector(v) for v in values]

    async def embed_query(self, value):
        return self._vector(value)


@pytest.mark.asyncio
async def test_row_security_does_not_hide_the_word_index():
    """Without both of these, every search reads every record of every customer."""
    async with system_session() as session:
        safe = await session.scalar(
            text("SELECT proleakproof FROM pg_proc WHERE oid = 'ts_match_vq(tsvector, tsquery)'::regprocedure")
        )
        indexes = set(await session.scalars(text("SELECT indexname FROM pg_indexes WHERE indexdef LIKE '%USING gin%'")))
    assert safe
    for table in ("memory_events", "chunks", "facts", "decisions", "episodes", "agent_tasks", "task_entries"):
        assert f"ix_{table}_project_words" in indexes


@pytest.mark.asyncio
async def test_meaning_finds_other_words_even_next_to_a_huge_project(api_client: AsyncClient, monkeypatch):
    provider = MeaningProvider()
    for module in (memory_service, channels, engine):
        monkeypatch.setattr(module, "get_embedding_provider", lambda: provider)
    monkeypatch.setattr("backend.modules.ingestion.service.get_embedding_provider", lambda: provider)
    env = await Env(api_client).setup()
    crew = (await env.remember("Crews receive their wages on the first of the month.")).json()["data"]
    for n in range(6):
        await env.remember(f"Pier {n} was painted blue in spring.")

    # The customer next door has many records that are nearer to the question
    _, other, headers = await env.register("neighbour@example.com")
    project = (await api_client.post("/v1/projects", headers=headers, json={"name": "big"})).json()["data"]["id"]
    async with tenant_session(UUID(env.ws)) as session:
        model_id = (await session.get(MemoryEvent, UUID(crew["id"]))).embedding_model_id
    near = provider._vector("salary")
    rng = random.Random(1)
    async with system_session(bypass_rls=True) as session:
        await session.execute(
            insert(MemoryEvent),
            [
                {
                    "id": uuid.uuid4(), "workspace_id": UUID(other), "project_id": UUID(project), "title": "x",
                    "memory_type": "semantic", "operation": "record", "content": f"x {n}", "evidence": [],
                    "validation_status": "approved", "submitted_by": "x", "metadata_": {},
                    "embedding": [v + rng.random() * 1e-4 for v in near], "embedding_model_id": model_id,
                }
                for n in range(600)
            ],
        )

    async with tenant_session(UUID(env.ws)) as session:
        await session.execute(text("SET LOCAL enable_seqscan = off"))
        await session.execute(text("SET LOCAL enable_bitmapscan = off"))
        await session.execute(text("SET LOCAL enable_sort = off"))
        terms = await query_terms(session, project_id=UUID(env.alpha), query="salary")
        found = await channels.records(session, UUID(env.alpha), terms, near, history=False)
    assert crew["id"] in {i.id for i in found}

    data = (await env.search(env.alpha, "What day is my salary?")).json()["data"]
    assert data["ranked"][0] == crew["id"]  # not one word in common


@pytest.mark.asyncio
async def test_a_model_outage_does_not_lose_records_or_stop_search(api_client: AsyncClient, monkeypatch):
    class Down(MeaningProvider):
        async def embed_texts(self, values):
            raise RuntimeError("model is down")

        embed_query = embed_texts

    for module in (memory_service, channels, engine):
        monkeypatch.setattr(module, "get_embedding_provider", lambda: Down())
    env = await Env(api_client).setup()
    saved = await env.remember("The lighthouse lamp is changed every two years.")
    assert saved.status_code == 201
    data = (await env.search(env.alpha, "When is the lighthouse lamp changed?")).json()["data"]
    assert data["ranked"][0] == saved.json()["data"]["id"]
