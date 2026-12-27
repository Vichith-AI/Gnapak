from contextlib import asynccontextmanager

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_health_endpoint(api_client: AsyncClient):
    resp = await api_client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"
    assert body["redis"] == "ok"


@pytest.mark.parametrize("dependency", ["database", "redis"])
async def test_health_refuses_readiness_when_dependency_is_down(api_client, monkeypatch, dependency):
    from apps.api.routes import health

    if dependency == "database":
        @asynccontextmanager
        async def unavailable(**kwargs):
            raise ConnectionError("database unavailable")
            yield

        monkeypatch.setattr(health, "system_session", unavailable)
    else:
        class UnavailableRedis:
            async def ping(self):
                raise ConnectionError("redis unavailable")

        monkeypatch.setattr(health, "get_redis", lambda: UnavailableRedis())

    response = await api_client.get("/health")
    assert response.status_code == 503
    assert response.json()["status"] == "degraded"
    assert response.json()[dependency] == "error"


@pytest.mark.asyncio
async def test_register_login_workspace_project_and_apikey_flow(api_client: AsyncClient):
    # 1. Register user
    reg = await api_client.post(
        "/v1/auth/register",
        json={
            "email": "architect@vichith.ai",
            "password": "StrongPassword!2026",
            "full_name": "Principal Architect",
            "organization_name": "Vichith Labs",
            "workspace_name": "Vichith Core",
        },
    )
    assert reg.status_code == 201, reg.text
    reg_data = reg.json()["data"]
    token = reg_data["access_token"]
    default_ws = reg_data["default_workspace"]
    assert default_ws["name"] == "Vichith Core"
    assert default_ws["role"] == "owner"

    headers = {"Authorization": f"Bearer {token}"}

    # 2. Login with same credentials
    login = await api_client.post(
        "/v1/auth/login",
        json={"email": "architect@vichith.ai", "password": "StrongPassword!2026"},
    )
    assert login.status_code == 200
    assert login.json()["data"]["user"]["email"] == "architect@vichith.ai"

    # 3. Create additional workspace
    ws2 = await api_client.post(
        "/v1/workspaces",
        headers=headers,
        json={"name": "R&D Sandbox"},
    )
    assert ws2.status_code == 201
    ws2_id = ws2.json()["data"]["id"]

    # 4. List workspaces
    ws_list = await api_client.get("/v1/workspaces", headers=headers)
    assert ws_list.status_code == 200
    assert len(ws_list.json()["data"]) == 2

    # 5. Create project inside Vichith Core workspace
    proj_resp = await api_client.post(
        "/v1/projects",
        headers={**headers, "X-Workspace-Id": default_ws["id"]},
        json={
            "name": "Vichith",
            "description": "AI-native creative platform context store",
        },
    )
    assert proj_resp.status_code == 201, proj_resp.text
    project = proj_resp.json()["data"]
    assert project["name"] == "Vichith"
    assert project["slug"] == "vichith"

    # 6. Create API key scoped to Vichith project
    key_resp = await api_client.post(
        f"/v1/workspaces/{default_ws['id']}/api-keys",
        headers=headers,
        json={
            "name": "Claude Code Agent",
            "scopes": ["read", "write", "mcp"],
            "project_id": project["id"],
        },
    )
    assert key_resp.status_code == 201, key_resp.text
    key_data = key_resp.json()["data"]
    secret_key = key_data["secret_key"]
    assert secret_key.startswith("ctx_live_")

    # 7. Listing API keys must NEVER expose secret_key or key_hash
    list_keys = await api_client.get(
        f"/v1/workspaces/{default_ws['id']}/api-keys",
        headers=headers,
    )
    assert list_keys.status_code == 200
    listed = list_keys.json()["data"][0]
    assert "secret_key" not in listed
    assert "key_hash" not in listed

    # 8. Authenticate with API key to access project
    me_key = await api_client.get("/v1/auth/me", headers={"X-API-Key": secret_key})
    assert me_key.status_code == 200
    assert me_key.json()["data"]["kind"] == "api_key"

    proj_get = await api_client.get(
        f"/v1/projects/{project['id']}",
        headers={"Authorization": f"Bearer {secret_key}"},
    )
    assert proj_get.status_code == 200
    assert proj_get.json()["data"]["id"] == project["id"]

    # 9. Revoke API key -> subsequent access fails with 401
    rev = await api_client.delete(
        f"/v1/workspaces/{default_ws['id']}/api-keys/{key_data['id']}",
        headers=headers,
    )
    assert rev.status_code == 200
    assert rev.json()["data"]["revoked_at"] is not None

    denied = await api_client.get("/v1/auth/me", headers={"X-API-Key": secret_key})
    assert denied.status_code == 401

    # Clean up unused variable warning
    assert ws2_id
