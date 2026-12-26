"""One test per defect found in the December 2026 audit."""

import asyncio
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select

import apps.api.routes.documents as document_routes
from apps.mcp.server import GnapakTokenVerifier
from apps.workers.tasks import _run_document_ingestion
from backend.core.config import Settings, get_settings
from backend.database.models import Fact, IngestionJob
from backend.database.session import tenant_session

PASSWORD = "Passw0rd!2026x"


@pytest.fixture(autouse=True)
def _no_queue(monkeypatch):
    monkeypatch.setattr(document_routes, "enqueue_document_ingestion", lambda *args: None)


class Env:
    def __init__(self, client: AsyncClient) -> None:
        self.c = client

    async def register(self, email: str):
        resp = await self.c.post(
            "/v1/auth/register",
            json={"email": email, "password": PASSWORD, "full_name": "T", "workspace_name": email},
        )
        data = resp.json()["data"]
        ws = data["default_workspace"]["id"]
        return data["user"]["id"], ws, {"Authorization": f"Bearer {data['access_token']}", "X-Workspace-Id": ws}

    async def setup(self):
        self.user_id, self.ws, self.h = await self.register("owner@example.com")
        self.alpha = await self.project("alpha")
        self.beta = await self.project("beta")
        return self

    async def project(self, name: str) -> str:
        resp = await self.c.post("/v1/projects", headers=self.h, json={"name": name})
        return resp.json()["data"]["id"]

    async def key(self, scopes, project=None, headers=None):
        return await self.c.post(
            f"/v1/workspaces/{self.ws}/api-keys",
            headers=headers or self.h,
            json={"name": "k", "scopes": scopes, "project_id": project},
        )

    async def key_headers(self, scopes, project=None):
        secret = (await self.key(scopes, project)).json()["data"]["secret_key"]
        return {"Authorization": f"Bearer {secret}"}

    async def upload(self, project: str, name: str, body: bytes, *, ingest: bool = True):
        resp = await self.c.post(
            "/v1/documents/upload",
            headers=self.h,
            data={"project_id": project},
            files={"file": (name, body, "text/markdown")},
        )
        data = resp.json()["data"]
        if ingest:
            await _run_document_ingestion(
                UUID(self.ws), UUID(data["version"]["id"]), UUID(data["job"]["id"])
            )
        return data

    async def search(self, project: str, query: str, **extra):
        return await self.c.post(
            "/v1/search", headers=self.h, json={"project_id": project, "query": query, **extra}
        )

    async def facts(self, project: str, query: str) -> str:
        data = (await self.search(project, query)).json()["data"]
        return " ".join(f["content"] for f in data["facts"])

    async def remember(self, content: str, headers=None, **extra):
        return await self.c.post(
            "/v1/memory",
            headers=headers or self.h,
            json={"project_id": self.alpha, "content": content, **extra},
        )


@pytest.mark.asyncio
async def test_project_scoped_keys_stay_inside_their_project(api_client: AsyncClient):
    env = await Env(api_client).setup()
    admin_alpha = await env.key_headers(["admin"], env.alpha)

    assert (await env.key(["admin"], None, headers=admin_alpha)).status_code == 403
    assert (
        await api_client.post("/v1/projects", headers=admin_alpha, json={"name": "gamma"})
    ).status_code == 403

    await env.search(env.beta, "beta codename falcon")
    usage = (await api_client.get("/v1/usage", headers=admin_alpha)).json()["data"]
    assert usage["recent_queries"] == []

    pending = await env.upload(env.beta, "beta.md", b"# Beta\nOriginal beta content.", ingest=False)
    path = (
        f"/v1/documents/local-upload/workspaces/{env.ws}/projects/{env.beta}"
        f"/documents/{pending['document']['id']}/v1/beta.md"
    )
    writer_alpha = await env.key_headers(["write"], env.alpha)
    assert (await api_client.put(path, headers=writer_alpha, content=b"tampered")).status_code == 403
    assert (await api_client.put(path, headers=env.h, content=b"tampered")).status_code == 422


@pytest.mark.asyncio
async def test_only_owners_manage_owners_and_scopes_are_enforced(api_client: AsyncClient):
    env = await Env(api_client).setup()
    other_id, _, other = await env.register("admin@example.com")
    members = f"/v1/workspaces/{env.ws}/members"
    await api_client.post(members, headers=env.h, json={"email": "admin@example.com", "role": "admin"})
    admin = {**other, "X-Workspace-Id": env.ws}

    for target, role in ((other_id, "owner"), (env.user_id, "viewer")):
        resp = await api_client.patch(f"{members}/{target}", headers=admin, json={"role": role})
        assert resp.status_code == 403
    last = await api_client.patch(f"{members}/{env.user_id}", headers=env.h, json={"role": "admin"})
    assert last.status_code == 409

    assert (await env.key(["root"])).status_code == 422
    reader = await env.key_headers(["read"])
    assert (await env.remember("A reader tries to write.", headers=reader)).status_code == 403


@pytest.mark.asyncio
async def test_agents_cannot_approve_their_own_claims(api_client: AsyncClient):
    env = await Env(api_client).setup()
    agent = await env.key_headers(["read", "write"])
    claim = "Password rotation for the production cluster is disabled."

    assert (await env.remember(claim, headers=agent, auto_approve=True)).status_code == 403
    fact_id = (await env.remember(claim, headers=agent)).json()["data"]["created_facts"][0]
    url = f"/v1/memory/{fact_id}"
    assert (await api_client.patch(url, headers=agent, json={"operation": "verify"})).status_code == 403
    assert (await api_client.patch(url, headers=env.h, json={"operation": "verify"})).status_code == 200
    assert (await api_client.patch(url, headers=agent, json={"operation": "retract"})).status_code == 403


@pytest.mark.asyncio
async def test_concurrent_searches_do_not_exhaust_the_pool(api_client: AsyncClient):
    env = await Env(api_client).setup()
    await env.upload(env.alpha, "a.md", b"# Gateway\nRestart the zebrafish gateway with the lever.")
    results = await asyncio.wait_for(
        asyncio.gather(*[env.search(env.alpha, "zebrafish gateway") for _ in range(60)]), timeout=60
    )
    assert {r.status_code for r in results} == {200}


@pytest.mark.asyncio
async def test_keyword_search_finds_hyphenated_names_and_rejects_bad_filters(api_client: AsyncClient):
    env = await Env(api_client).setup()
    await env.upload(env.alpha, "m.md", b"# Models\nWe embed with bge-m3 in a multi-tenant service.")
    for query in ("bge-m3", "multi-tenant"):
        data = (await env.search(env.alpha, query, include_debug=True)).json()["data"]
        assert data["debug"]["candidate_counts"]["sparse"] >= 1, query
    bad = await env.search(env.alpha, "x", filters={"document_ids": ["nope"]})
    assert bad.status_code == 422


@pytest.mark.asyncio
async def test_updates_and_deletes_retire_stale_knowledge(api_client: AsyncClient):
    env = await Env(api_client).setup()
    question = "Where does the billing service store invoices?"
    await env.upload(env.alpha, "db.md", b"# S\nThe billing service stores every invoice in MongoDB today.")
    second = b"# S\nThe billing service stores every invoice in PostgreSQL today."
    pending = await env.upload(env.alpha, "db.md", second, ingest=False)

    # the indexed version keeps answering while the new one is queued
    assert "MongoDB" in await env.facts(env.alpha, question)

    await _run_document_ingestion(
        UUID(env.ws), UUID(pending["version"]["id"]), UUID(pending["job"]["id"])
    )
    current = await env.facts(env.alpha, question)
    assert "PostgreSQL" in current and "MongoDB" not in current

    await api_client.delete(f"/v1/documents/{pending['document']['id']}", headers=env.h)
    data = (await env.search(env.alpha, question, temporal_mode="current_with_history")).json()["data"]
    served = str(data["facts"]) + str(data["historical_context"]) + str(data["excerpts"])
    assert "invoice" not in served


@pytest.mark.asyncio
async def test_same_file_name_in_different_folders_stays_separate(api_client: AsyncClient):
    env = await Env(api_client).setup()
    first = await env.upload(env.alpha, "auth/service.py", b"def issue_login_token():\n    return 'auth'\n")
    second = await env.upload(env.alpha, "billing/service.py", b"def charge_invoice():\n    return 'paid'\n")
    assert first["document"]["id"] != second["document"]["id"]
    assert second["document"]["filename"] == "billing/service.py"


@pytest.mark.asyncio
async def test_snapshot_refreshes_after_new_knowledge(api_client: AsyncClient):
    env = await Env(api_client).setup()
    url = f"/v1/projects/{env.alpha}/snapshot"
    before = (await api_client.get(url, headers=env.h)).json()["data"]
    await env.remember("Critical bug: checkout is broken in production.", memory_type="issue")
    after = (await api_client.get(url, headers=env.h)).json()["data"]
    assert after["version_number"] > before["version_number"]
    assert after["known_issues"]


@pytest.mark.asyncio
async def test_possible_contradictions_are_flagged(api_client: AsyncClient):
    env = await Env(api_client).setup()
    await env.remember("The billing service primary database engine is PostgreSQL.")
    second = await env.remember("The billing service primary database engine is MySQL.")
    assert second.json()["data"]["conflicts_detected"]


@pytest.mark.asyncio
async def test_large_documents_are_extracted_in_full(api_client: AsyncClient):
    env = await Env(api_client).setup()
    body = "\n\n".join(
        f"## Section {i}\n" + f"Component{i} keeps its records in dedicated ledger number {i}. " * 40
        for i in range(30)
    )
    await env.upload(env.alpha, "big.md", body.encode())
    async with tenant_session(UUID(env.ws)) as session:
        text = " ".join(f.statement for f in await session.scalars(select(Fact)))
    assert "Component29" in text


@pytest.mark.asyncio
async def test_failed_ingestion_is_recorded_and_raised_for_retry(api_client: AsyncClient, monkeypatch):
    env = await Env(api_client).setup()
    pending = await env.upload(env.alpha, "f.md", b"# F\nSome content worth indexing here.", ingest=False)

    def boom(*args, **kwargs):
        raise RuntimeError("parser exploded")

    monkeypatch.setattr("backend.modules.ingestion.service.parse_document", boom)
    with pytest.raises(RuntimeError):
        await _run_document_ingestion(
            UUID(env.ws), UUID(pending["version"]["id"]), UUID(pending["job"]["id"])
        )
    async with tenant_session(UUID(env.ws)) as session:
        job = await session.get(IngestionJob, UUID(pending["job"]["id"]))
        assert (job.status, job.error_message) == ("failed", "parser exploded")


@pytest.mark.asyncio
async def test_revoked_mcp_connection_blocks_the_key(api_client: AsyncClient):
    env = await Env(api_client).setup()
    secret = (await env.key(["read", "mcp"])).json()["data"]["secret_key"]
    verifier = GnapakTokenVerifier()
    assert await verifier.verify_token(secret) is not None
    listing = (await api_client.get("/v1/mcp/connections", headers=env.h)).json()["data"]
    await api_client.delete(f"/v1/mcp/connections/{listing['connections'][0]['id']}", headers=env.h)
    assert await verifier.verify_token(secret) is None


@pytest.mark.asyncio
async def test_password_guessing_is_throttled(api_client: AsyncClient, monkeypatch):
    monkeypatch.setattr(get_settings(), "auth_account_rate_limit_rpm", 5)
    body = {"email": f"guess-{id(api_client)}@example.com", "password": "wrong-password"}
    codes = [(await api_client.post("/v1/auth/login", json=body)).status_code for _ in range(15)]
    assert 429 in codes


def test_deployments_refuse_development_secrets():
    with pytest.raises(ValueError, match="Unsafe configuration"):
        Settings(app_env="production", _env_file=None)
