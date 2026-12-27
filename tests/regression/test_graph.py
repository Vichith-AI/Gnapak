"""Current, source-backed links and unambiguous entity matching."""

from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from backend.database.models import Entity, KnowledgeEvidence, MemoryEvent, Relationship
from backend.modules.knowledge.rebuild import rebuild_graph
from backend.database.session import tenant_session
from backend.providers.extraction.service import ExtractedEntity, ExtractedRelationship, HeuristicExtractionProvider
from tests.regression.test_audit_regressions import Env, _no_queue  # noqa: F401


@pytest.mark.asyncio
async def test_graph_extracts_current_clauses_without_turning_history_into_links():
    text = (
        "The older note is out of date where it says Harbour runs on Vercel Hobby; "
        "Harbour now runs on AWS Lightsail.\n"
        "Harbour media files are stored on AWS S3 behind CloudFront; the old R2 bucket is no longer used.\n"
        "Harbour uses PostgreSQL and Redis for bookings.\n"
        "Harbour depends on Next.js.\n"
        "Harbour does not use Docker.\n"
        "If Harbour uses Kafka, add a worker.\n"
        "Does Harbour use MySQL?\n"
        "Example: Harbour uses Celery.\n"
        "Harbour uses Supabase for sign-in, Stripe for payments and OpenRouter for models.\n"
        "Harbour's GPU machine runs PyTorch and Docker.\n"
        "The booking team in Oslo uses Kafka.\n"
        "Harbour uses Redis and depends on AWS S3.\n"
        "Harbour uses S3, never Docker.\n"
    )
    bundle = await HeuristicExtractionProvider().extract_knowledge(text)
    triples = {(r.source_entity, r.relation_type, r.target_entity) for r in bundle.relationships}
    assert ("Harbour", "USES", "AWS S3") in triples
    assert ("Harbour", "USES", "AWS Lightsail") in triples
    assert ("Harbour", "USES", "PostgreSQL") in triples
    assert ("Harbour", "USES", "Redis") in triples
    assert ("Harbour", "DEPENDS_ON", "Next.js") in triples
    assert ("Harbour", "USES", "Stripe") in triples and ("Harbour", "USES", "OpenRouter") in triples
    assert ("Harbour", "USES", "PyTorch") in triples
    assert not any(t in {"Vercel Hobby", "Kafka", "MySQL", "Celery", "R2"} for _, _, t in triples)
    assert all(r.description in text for r in bundle.relationships)
    assert not any(r.source_entity == "Oslo" for r in bundle.relationships)
    assert any(r.target_entity == "Docker" for r in bundle.denied_relationships)
    assert not any(r.target_entity == "AWS S3" for r in bundle.denied_relationships)
    assert not any(r.source_entity == "Redis" for r in bundle.relationships)


@pytest.mark.asyncio
async def test_graph_merges_service_aliases_and_carries_record_sources(api_client: AsyncClient):
    env = await Env(api_client).setup()
    first = (await env.remember("Harbour uses S3 for ticket files.")).json()["data"]
    await env.remember("Harbour depends on AWS S3 for archives.")
    graph = (await api_client.get(f"/v1/projects/{env.alpha}/entities", headers=env.h)).json()["data"]
    s3 = [n for n in graph["nodes"] if n["name"] in {"S3", "AWS S3"}]
    assert len(s3) == 1 and s3[0]["name"] == "AWS S3"
    assert graph["edges"] and all(e["sources"] for e in graph["edges"])
    assert first["id"] in {s["id"] for e in graph["edges"] for s in e["sources"]}
    alias = await api_client.get(f"/v1/projects/{env.alpha}/entities/S3", headers=env.h)
    assert alias.json()["data"]["entity"]["id"] == s3[0]["id"]


@pytest.mark.asyncio
async def test_graph_retires_record_links_and_keeps_independent_support(api_client: AsyncClient):
    env = await Env(api_client).setup()
    first = (await env.remember("Harbour uses Redis for jobs.")).json()["data"]
    second = (await env.remember("Harbour uses Redis for messages.")).json()["data"]
    url = f"/v1/projects/{env.alpha}/entities"
    assert (await api_client.get(url, headers=env.h)).json()["data"]["edges"]
    snapshot = f"/v1/projects/{env.alpha}/snapshot"
    assert (await api_client.get(snapshot, headers=env.h)).json()["data"]["dependencies"]
    for saved in (first, second):
        await api_client.patch(f"/v1/memory/{saved['id']}", headers=env.h, json={"operation": "reject"})
        edges = (await api_client.get(url, headers=env.h)).json()["data"]["edges"]
        assert bool(edges) == (saved is first)
    related = (await api_client.get(f"/v1/projects/{env.alpha}/entities/Harbour/related", headers=env.h)).json()["data"]
    assert not related["edges"]
    assert not (await api_client.get(snapshot, headers=env.h)).json()["data"]["dependencies"]


@pytest.mark.asyncio
async def test_graph_does_not_serve_legacy_links_without_support(api_client: AsyncClient):
    env = await Env(api_client).setup()
    await env.remember("Harbour uses Redis for jobs.")
    async with tenant_session(UUID(env.ws)) as session:
        for evidence in await session.scalars(select(KnowledgeEvidence).where(KnowledgeEvidence.knowledge_type == "relationship")):
            await session.delete(evidence)
    graph = (await api_client.get(f"/v1/projects/{env.alpha}/entities", headers=env.h)).json()["data"]
    assert not graph["edges"]


@pytest.mark.asyncio
async def test_entity_lookup_refuses_ambiguous_partial_names(api_client: AsyncClient):
    env = await Env(api_client).setup()
    await env.remember("Harbour uses Billing API. Harbour uses Booking API.")
    response = await api_client.get(f"/v1/projects/{env.alpha}/entities/API", headers=env.h)
    assert response.status_code == 409
    exact = await api_client.get(f"/v1/projects/{env.alpha}/entities/Billing API", headers=env.h)
    assert exact.status_code == 200 and exact.json()["data"]["entity"]["canonical_name"] == "Billing API"


@pytest.mark.asyncio
async def test_explicit_denials_suppress_links_until_the_conflict_is_retired(api_client: AsyncClient):
    env = await Env(api_client).setup()
    await env.remember("Harbour uses Redis for jobs.")
    denial = (await env.remember("Harbour no longer uses Redis for jobs.")).json()["data"]
    url = f"/v1/projects/{env.alpha}/entities"
    assert not (await api_client.get(url, headers=env.h)).json()["data"]["edges"]
    await api_client.patch(f"/v1/memory/{denial['id']}", headers=env.h, json={"operation": "reject"})
    assert (await api_client.get(url, headers=env.h)).json()["data"]["edges"]


@pytest.mark.asyncio
async def test_graph_rebuild_is_previewable_repeatable_and_preserves_source_records(api_client: AsyncClient):
    env = await Env(api_client).setup()
    content = (
        "The old note is out of date where it says Harbour runs on Vercel Hobby; "
        "Harbour now runs on AWS Lightsail.\n"
        "Harbour media files are stored on AWS S3; the old store is no longer used."
    )
    saved = (await env.remember(content)).json()["data"]
    async with tenant_session(UUID(env.ws)) as session:
        original = await session.get(MemoryEvent, UUID(saved["id"]))
        before = (original.content, original.validation_status, original.created_at)
        # Simulate an older extractor: no source evidence and an erroneous edge.
        for e in await session.scalars(select(KnowledgeEvidence).where(KnowledgeEvidence.knowledge_type == "relationship")):
            await session.delete(e)
        source = await session.scalar(select(Entity).where(Entity.canonical_name == "Harbour"))
        target = Entity(workspace_id=UUID(env.ws), project_id=UUID(env.alpha), canonical_name="Vercel Hobby",
                        normalized_name="vercel hobby", entity_type="service")
        session.add(target)
        await session.flush()
        bad = Relationship(workspace_id=UUID(env.ws), project_id=UUID(env.alpha), source_entity_id=source.id,
                           target_entity_id=target.id, relation_type="USES", description="Old interpretation",
                           status="proposed", metadata_={"memory_event_id": saved["id"]})
        session.add(bad)
        await session.flush()
        kwargs = {"workspace_id": UUID(env.ws), "project_id": UUID(env.alpha)}
        dry = await rebuild_graph(session, **kwargs)
        assert not dry["apply"] and bad.valid_to is None
        report = await rebuild_graph(session, **kwargs, apply=True)
        assert report["retired"] == 1 and bad.valid_to is not None
        await rebuild_graph(session, **kwargs, apply=True)
        await session.refresh(original)
        assert (original.content, original.validation_status, original.created_at) == before
    graph = (await api_client.get(f"/v1/projects/{env.alpha}/entities", headers=env.h)).json()["data"]
    names = {n["id"]: n["name"] for n in graph["nodes"]}
    assert {names[e["target_id"]] for e in graph["edges"]} == {"AWS S3", "AWS Lightsail"}
    assert len(graph["edges"]) == 2 and all(e["sources"] for e in graph["edges"])


@pytest.mark.asyncio
async def test_file_link_lifecycle_and_graph_authorization(api_client: AsyncClient):
    env = await Env(api_client).setup()
    uploaded = await env.upload(env.alpha, "architecture.md", b"# Harbour\nHarbour uses Redis for jobs.\n")
    url = f"/v1/projects/{env.alpha}/entities"
    graph = (await api_client.get(url, headers=env.h)).json()["data"]
    assert graph["edges"][0]["sources"][0]["type"] == "file"
    await env.upload(env.alpha, "architecture.md", b"# Harbour\nHarbour uses PostgreSQL for jobs.\n")
    graph = (await api_client.get(url, headers=env.h)).json()["data"]
    names = {n["id"]: n["name"] for n in graph["nodes"]}
    assert {names[e["target_id"]] for e in graph["edges"]} == {"PostgreSQL"}
    scoped = await env.key_headers(["read"], project=env.beta)
    assert (await api_client.get(url, headers=scoped)).status_code == 403
    _, _, outsider = await env.register("outside@example.com")
    assert (await api_client.get(url, headers=outsider)).status_code in (403, 404)
    await api_client.delete(f"/v1/documents/{uploaded['document']['id']}", headers=env.h)
    assert not (await api_client.get(url, headers=env.h)).json()["data"]["edges"]


@pytest.mark.asyncio
async def test_graph_keeps_connected_endpoints_when_mentions_exceed_the_limit(api_client: AsyncClient):
    env = await Env(api_client).setup()
    await env.remember("Harbour uses Redis for jobs.")
    async with tenant_session(UUID(env.ws)) as session:
        session.add_all([Entity(workspace_id=UUID(env.ws), project_id=UUID(env.alpha), canonical_name=f"Mention {i}",
                               normalized_name=f"mention {i}", entity_type="component") for i in range(130)])
    graph = (await api_client.get(f"/v1/projects/{env.alpha}/entities", headers=env.h)).json()["data"]
    assert graph["truncated"] and len(graph["nodes"]) == 120
    assert len(graph["edges"]) == 1
    names = {n["id"]: n["name"] for n in graph["nodes"]}
    assert {names[graph["edges"][0][k]] for k in ("source_id", "target_id")} == {"Harbour", "Redis"}


@pytest.mark.asyncio
async def test_model_generated_links_must_match_an_explicit_source_clause(api_client: AsyncClient, monkeypatch):
    import backend.modules.memory.service as memory

    class Invents(HeuristicExtractionProvider):
        async def extract_knowledge(self, text, *, context_hint=""):
            bundle = await super().extract_knowledge(text, context_hint=context_hint)
            bundle.entities.append(ExtractedEntity(name="Vercel Hobby"))
            bundle.relationships.append(ExtractedRelationship(source_entity="Harbour", target_entity="Vercel Hobby",
                                                             description=text, relation_type="USES"))
            return bundle
    monkeypatch.setattr(memory, "get_extraction_provider", lambda: Invents())
    env = await Env(api_client).setup()
    await env.remember("Harbour uses AWS S3 for ticket files.")
    graph = (await api_client.get(f"/v1/projects/{env.alpha}/entities", headers=env.h)).json()["data"]
    names = {n["id"]: n["name"] for n in graph["nodes"]}
    assert {names[e["target_id"]] for e in graph["edges"]} == {"AWS S3"}
