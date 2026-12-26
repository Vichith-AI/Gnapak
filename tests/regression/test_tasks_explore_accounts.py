"""Long-running tasks, the knowledge explorer, account changes and per-account MCP isolation."""

import asyncio
import json
from contextlib import asynccontextmanager

import httpx
import pytest
from httpx import AsyncClient
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

import apps.api.routes.explore as explore_routes
from apps.workers.tasks import _run_document_ingestion
from backend.core.config import get_settings
from tests.integration.test_milestone4_5_6_mcp_memory_graph import _run_mcp_uvicorn
from tests.regression.test_audit_regressions import PASSWORD, Env, _no_queue  # noqa: F401


@asynccontextmanager
async def mcp_session(url: str, secret: str):
    async with httpx.AsyncClient(headers={"Authorization": f"Bearer {secret}"}) as http:
        async with streamable_http_client(url, http_client=http) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()

                async def call(name: str, **args):
                    result = await session.call_tool(name, args)
                    text = result.content[0].text
                    return result.is_error, text if result.is_error else json.loads(text)

                yield call


@pytest.mark.asyncio
async def test_task_is_resumed_by_a_later_session_and_accounts_stay_apart(api_client: AsyncClient):
    env = await Env(api_client).setup()
    mine = (await env.key(["read", "write", "mcp"])).json()["data"]["secret_key"]
    await env.upload(env.alpha, "plan.md", b"# Plan\nThe zeppelin migration moves billing to queues.")
    _, other_ws, other_h = await env.register("stranger@example.com")
    theirs = (
        await api_client.post(
            f"/v1/workspaces/{other_ws}/api-keys",
            headers=other_h,
            json={"name": "k", "scopes": ["read", "write", "mcp"]},
        )
    ).json()["data"]["secret_key"]

    async with _run_mcp_uvicorn() as url:
        async with mcp_session(url, mine) as call:
            _, projects = await call("list_projects")
            assert {p["name"] for p in projects["projects"]} == {"alpha", "beta"}
            _, task = await call(
                "create_task",
                project_id=env.alpha,
                title="Zeppelin migration",
                goal="Billing runs on queues",
                steps=["Add queue", "Move invoices", "Delete cron"],
            )
            ids = {"project_id": env.alpha, "task_id": task["id"]}
            await call("update_task", **ids, step_updates=[{"id": 1, "status": "done"}])
            await call("update_task", **ids, note="Use one queue per tenant", kind="decision")
            await call("update_task", **ids, note="Invoice schema unknown", kind="blocker")

        async with mcp_session(url, mine) as call:  # a fresh session, no shared memory
            _, brief = await call("resume_task", **ids)
            assert brief["next_step"]["title"] == "Move invoices"
            assert brief["decisions"][0]["content"] == "Use one queue per tenant"
            blocker = brief["open_blockers"][0]["id"]
            await call("update_task", **ids, resolve_blockers=[blocker])
            _, brief = await call("resume_task", **ids)
            assert brief["open_blockers"] == []

        async with mcp_session(url, theirs) as call:  # another account
            _, projects = await call("list_projects")
            assert projects["projects"] == []
            for name, args in (
                ("search_context", {"project_id": env.alpha, "query": "zeppelin"}),
                ("list_tasks", {"project_id": env.alpha}),
                ("resume_task", ids),
                ("update_task", {**ids, "note": "intruder"}),
            ):
                failed, message = await call(name, **args)
                assert failed, name
                assert "zeppelin" not in message.lower() and "queue per tenant" not in message

    stolen = await api_client.get(f"/v1/explore?project_id={env.alpha}", headers=other_h)
    assert stolen.status_code in (403, 404)


@pytest.mark.asyncio
async def test_explorer_finds_related_records_and_edits_replace_stale_ones(
    api_client: AsyncClient, monkeypatch
):
    queued = []
    monkeypatch.setattr(explore_routes, "enqueue_document_ingestion", lambda *a: queued.append(a))
    env = await Env(api_client).setup()
    await env.upload(env.alpha, "stack.md", b"# Stack\nThe ledger service stores records in MySQL.")
    await env.remember("The ledger service is deployed on a single VM.")

    async def explore(q: str, **params):
        resp = await api_client.get(
            "/v1/explore", headers=env.h, params={"project_id": env.alpha, "q": q, **params}
        )
        assert resp.status_code == 200, resp.text
        return resp.json()["data"]

    found = await explore("ledger service")
    assert {"fact", "document", "memory"} <= {i["type"] for i in found["items"]}
    assert [i["score"] for i in found["items"]] == sorted((i["score"] for i in found["items"]), reverse=True)

    stale = next(i for i in found["items"] if i["type"] == "fact" and "MySQL" in i["content"])
    edited = await api_client.patch(
        f"/v1/memory/{stale['id']}",
        headers=env.h,
        json={"operation": "supersede", "replacement_content": "The ledger service stores records in PostgreSQL."},
    )
    assert edited.status_code == 200
    current = " ".join(i["content"] for i in (await explore("ledger", types="fact"))["items"])
    assert "PostgreSQL" in current and "MySQL" not in current
    again = await api_client.patch(
        f"/v1/memory/{stale['id']}",
        headers=env.h,
        json={"operation": "supersede", "replacement_content": "Forked history."},
    )
    assert again.status_code == 409
    chain = await api_client.get(f"/v1/explore/fact/{stale['id']}/history", headers=env.h)
    assert len(chain.json()["data"]["versions"]) == 2

    note = next(i for i in found["items"] if i["type"] == "memory")
    await api_client.patch(
        f"/v1/memory/{note['id']}",
        headers=env.h,
        json={"operation": "supersede", "replacement_content": "The ledger service runs on two VMs."},
    )
    notes = [i["content"] for i in (await explore("ledger", types="memory"))["items"]]
    assert "The ledger service runs on two VMs." in notes
    assert "The ledger service is deployed on a single VM." not in notes

    doc = next(i for i in found["items"] if i["type"] == "document")
    source = await api_client.get(f"/v1/documents/{doc['id']}/source", headers=env.h)
    assert "MySQL" in source.json()["data"]["content"]
    saved = await api_client.put(
        f"/v1/documents/{doc['id']}/content",
        headers=env.h,
        json={"content": "# Stack\nThe ledger service stores records in PostgreSQL."},
    )
    assert saved.status_code == 202
    await _run_document_ingestion(*queued[0])
    passages = [i["content"] for i in (await explore("ledger", types="document"))["items"]]
    assert passages and all("MySQL" not in p for p in passages)

    assert (await explore("100% _nothing_"))["total"] == 0


@pytest.mark.asyncio
async def test_password_change_and_closed_signup(api_client: AsyncClient, monkeypatch):
    env = await Env(api_client).setup()
    await asyncio.sleep(1.1)  # token timestamps have one-second resolution
    wrong = await api_client.post(
        "/v1/auth/password",
        headers=env.h,
        json={"current_password": "nope", "new_password": "a-new-password-1"},
    )
    assert wrong.status_code == 403
    changed = await api_client.post(
        "/v1/auth/password",
        headers=env.h,
        json={"current_password": PASSWORD, "new_password": "a-new-password-1"},
    )
    assert changed.status_code == 200
    assert (await api_client.get("/v1/auth/me", headers=env.h)).status_code == 401
    fresh = {"Authorization": f"Bearer {changed.json()['data']['access_token']}"}
    assert (await api_client.get("/v1/auth/me", headers=fresh)).status_code == 200

    monkeypatch.setattr(get_settings(), "allow_registration", False)
    closed = await api_client.post(
        "/v1/auth/register",
        json={"email": "late@example.com", "password": PASSWORD, "full_name": "L"},
    )
    assert closed.status_code == 403
