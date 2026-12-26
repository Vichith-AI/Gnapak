"""OAuth sign-in: the full flow with the official MCP client, and the ways it must fail."""

import asyncio
import base64
import hashlib
import json
import secrets
from contextlib import asynccontextmanager
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest
import uvicorn
from httpx import AsyncClient
from mcp import ClientSession
from mcp.client.auth import OAuthClientProvider, TokenStorage
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.auth import OAuthClientMetadata

from apps.api.main import create_app
from apps.mcp.server import create_mcp_http_app
from backend.core.config import get_settings
from tests.integration.test_milestone4_5_6_mcp_memory_graph import _find_free_port
from tests.regression.test_audit_regressions import Env, _no_queue  # noqa: F401

CALLBACK = "https://chatgpt.example/connector/oauth/abc"
VERIFIER = secrets.token_urlsafe(48)
CHALLENGE = base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).rstrip(b"=").decode()


async def _register_client(c: AsyncClient, uris=(CALLBACK,)) -> str:
    resp = await c.post("/v1/oauth/register", json={"client_name": "ChatGPT", "redirect_uris": list(uris)})
    assert resp.status_code == 201, resp.text
    return resp.json()["client_id"]


def _decision(env: Env, client_id: str, **changes) -> dict:
    return {
        "approve": True,
        "client_id": client_id,
        "redirect_uri": CALLBACK,
        "state": "s1",
        "code_challenge": CHALLENGE,
        "code_challenge_method": "S256",
        "workspace_id": env.ws,
        "project_id": env.alpha,
        "allow_write": False,
    } | changes


async def _code(env: Env, client_id: str) -> str:
    resp = await env.c.post("/v1/oauth/authorize", headers=env.h, json=_decision(env, client_id))
    assert resp.status_code == 200, resp.text
    query = parse_qs(urlsplit(resp.json()["data"]["redirect_url"]).query)
    assert query["state"] == ["s1"]
    return query["code"][0]


def _exchange(client_id: str, code: str, **changes) -> dict:
    return {
        "grant_type": "authorization_code",
        "code": code,
        "client_id": client_id,
        "redirect_uri": CALLBACK,
        "code_verifier": VERIFIER,
    } | changes


@pytest.mark.asyncio
async def test_token_is_limited_to_the_approved_project_and_can_be_revoked(api_client: AsyncClient):
    env = await Env(api_client).setup()
    client_id = await _register_client(api_client)
    code = await _code(env, client_id)
    issued = (await api_client.post("/v1/oauth/token", data=_exchange(client_id, code))).json()
    assert issued["scope"] == "read mcp"
    bearer = {"Authorization": f"Bearer {issued['access_token']}", "X-Workspace-Id": env.ws}

    search = {"query": "anything"}
    assert (await api_client.post("/v1/search", headers=bearer, json=search | {"project_id": env.alpha})).status_code == 200
    assert (await api_client.post("/v1/search", headers=bearer, json=search | {"project_id": env.beta})).status_code == 403
    write = await api_client.post("/v1/memory", headers=bearer, json={"project_id": env.alpha, "content": "x y z"})
    assert write.status_code == 403  # read only was approved

    keys = (await api_client.get(f"/v1/workspaces/{env.ws}/api-keys", headers=env.h)).json()["data"]
    key = next(k for k in keys if k["name"] == "ChatGPT (sign-in)")
    await api_client.delete(f"/v1/workspaces/{env.ws}/api-keys/{key['id']}", headers=env.h)
    assert (await api_client.post("/v1/search", headers=bearer, json=search | {"project_id": env.alpha})).status_code == 401


@pytest.mark.asyncio
async def test_codes_cannot_be_replayed_or_stolen(api_client: AsyncClient):
    env = await Env(api_client).setup()
    client_id = await _register_client(api_client)

    async def refused(body: dict) -> str:
        resp = await api_client.post("/v1/oauth/token", data=body)
        assert resp.status_code == 400, resp.text
        return resp.json()["error"]

    code = await _code(env, client_id)
    assert await refused(_exchange(client_id, code, code_verifier="A" * 43)) == "invalid_grant"
    assert await refused(_exchange(client_id, code)) == "invalid_grant"  # spent by the failed attempt

    other = await _register_client(api_client, ["https://evil.example/cb"])
    assert await refused(_exchange(other, await _code(env, client_id))) == "invalid_grant"

    code = await _code(env, client_id)
    assert (await api_client.post("/v1/oauth/token", data=_exchange(client_id, code))).status_code == 200
    assert await refused(_exchange(client_id, code)) == "invalid_grant"


@pytest.mark.asyncio
async def test_approval_is_refused_when_it_should_be(api_client: AsyncClient):
    env = await Env(api_client).setup()
    client_id = await _register_client(api_client)
    _, stranger_ws, stranger = await env.register("stranger@example.com")

    async def post(headers, **changes):
        return await api_client.post("/v1/oauth/authorize", headers=headers, json=_decision(env, client_id, **changes))

    assert (await post({})).status_code == 401
    assert (await post(stranger)).status_code == 403  # not their workspace
    # Their own workspace with someone else's project
    assert (await post(stranger, workspace_id=stranger_ws)).status_code == 404
    api_key = await env.key_headers(["read", "write", "admin"])
    assert (await post(api_key)).status_code == 400  # a key may not approve on a person's behalf
    assert (await post(env.h, redirect_uri="https://evil.example/cb")).status_code == 400
    assert (await post(env.h, code_challenge_method="plain")).status_code == 400

    denied = (await post(env.h, approve=False)).json()["data"]["redirect_url"]
    assert "error=access_denied" in denied and "code=" not in denied

    for bad in ["http://evil.example/cb", "javascript:alert(1)", "https://a.example/cb#x", "https://u@a.example/cb"]:
        resp = await api_client.post("/v1/oauth/register", json={"redirect_uris": [bad]})
        assert resp.status_code == 400, bad


class _Memory(TokenStorage):
    tokens = None
    client = None

    async def get_tokens(self):
        return self.tokens

    async def set_tokens(self, tokens):
        self.tokens = tokens

    async def get_client_info(self):
        return self.client

    async def set_client_info(self, client_info):
        self.client = client_info


@asynccontextmanager
async def _serve(app, port: int):
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    task = asyncio.create_task(server.serve())
    for _ in range(100):
        if server.started:
            break
        await asyncio.sleep(0.05)
    try:
        yield
    finally:
        server.should_exit = True
        await task


@pytest.mark.asyncio
async def test_official_mcp_client_signs_in_by_itself(api_client: AsyncClient, monkeypatch):
    """Discovery, registration, PKCE and token use are all driven by the MCP library."""
    env = await Env(api_client).setup()
    api_port, mcp_port = _find_free_port(), _find_free_port()
    monkeypatch.setenv("API_BASE_URL", f"http://127.0.0.1:{api_port}")
    monkeypatch.setenv("MCP_PUBLIC_URL", f"http://127.0.0.1:{mcp_port}/mcp")
    get_settings.cache_clear()
    returned: dict = {}

    async def open_browser(url: str) -> None:
        query = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        assert urlsplit(url).path == "/oauth/authorize"
        resp = await api_client.post(
            "/v1/oauth/authorize",
            headers=env.h,
            json={
                "approve": True,
                "client_id": query["client_id"],
                "redirect_uri": query["redirect_uri"],
                "state": query["state"],
                "code_challenge": query["code_challenge"],
                "code_challenge_method": query["code_challenge_method"],
                "workspace_id": env.ws,
                "project_id": env.alpha,
                "allow_write": True,
            },
        )
        assert resp.status_code == 200, resp.text
        back = parse_qs(urlsplit(resp.json()["data"]["redirect_url"]).query)
        returned.update({k: v[0] for k, v in back.items()})

    async def callback():
        try:
            from mcp.client.auth import AuthorizationCodeResult
        except ImportError:
            return returned["code"], returned.get("state")
        return AuthorizationCodeResult(code=returned["code"], state=returned.get("state"), iss=returned.get("iss"))

    auth = OAuthClientProvider(
        server_url=f"http://127.0.0.1:{mcp_port}/mcp",
        client_metadata=OAuthClientMetadata(client_name="Test client", redirect_uris=[CALLBACK]),
        storage=_Memory(),
        redirect_handler=open_browser,
        callback_handler=callback,
    )
    try:
        async with _serve(create_app(), api_port), _serve(create_mcp_http_app(), mcp_port):
            async with httpx2.AsyncClient(auth=auth, timeout=30) as http:
                async with streamable_http_client(f"http://127.0.0.1:{mcp_port}/mcp", http_client=http) as (r, w):
                    async with ClientSession(r, w) as session:
                        await session.initialize()
                        result = await session.call_tool("list_projects", {})
                        names = [p["name"] for p in json.loads(result.content[0].text)["projects"]]
    finally:
        get_settings.cache_clear()
    assert names == ["alpha"]  # only the approved project
