import asyncio
import json
import socket
from contextlib import asynccontextmanager
from uuid import UUID

import httpx
import pytest
import uvicorn
from httpx import AsyncClient
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from apps.mcp.server import create_mcp_http_app
from apps.workers.tasks import _run_document_ingestion


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@asynccontextmanager
async def _run_mcp_uvicorn():
    port = _find_free_port()
    mcp_app = create_mcp_http_app()
    config = uvicorn.Config(mcp_app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve())
    # Wait until listening
    for _ in range(50):
        if server.started:
            break
        await asyncio.sleep(0.05)
    try:
        yield f"http://127.0.0.1:{port}/mcp"
    finally:
        server.should_exit = True
        await task


@pytest.mark.asyncio
async def test_full_end_to_end_mcp_memory_temporal_graph_workflow(api_client: AsyncClient):
    # 1. Register user, create workspace, create Vichith project
    reg = await api_client.post(
        "/v1/auth/register",
        json={
            "email": "founder@vichith.ai",
            "password": "FounderPassword!2026",
            "full_name": "Vichith Founder",
            "workspace_name": "Vichith Prod",
        },
    )
    assert reg.status_code == 201
    reg_data = reg.json()["data"]
    ws_id = UUID(reg_data["default_workspace"]["id"])
    user_headers = {
        "Authorization": f"Bearer {reg_data['access_token']}",
        "X-Workspace-Id": str(ws_id),
    }

    proj = await api_client.post(
        "/v1/projects",
        headers=user_headers,
        json={"name": "Vichith", "description": "AI-native creative platform"},
    )
    proj_id = proj.json()["data"]["id"]

    # 2. Upload architecture document & ingest
    doc_bytes = b"""# Vichith Platform Architecture

Chithra uses VSE for deterministic 3D motion graphics rendering.
VSE uses PyTorch and CUDA kernels on AWS GPU workers.
Drishti Flow connects to Chithra for image synthesis.

## Architectural Decisions

Decision: Chithra connects to Context Engine via Streamable HTTP MCP rather than local stdio so remote agents share memory.
"""
    up = await api_client.post(
        "/v1/documents/upload",
        headers=user_headers,
        data={"project_id": proj_id, "title": "Vichith Architecture"},
        files={"file": ("vichith_arch.md", doc_bytes, "text/markdown")},
    )
    assert up.status_code == 202
    u_data = up.json()["data"]
    await _run_document_ingestion(ws_id, UUID(u_data["version"]["id"]), UUID(u_data["job"]["id"]))

    # 3. Create RW agent API key & Read-only agent API key
    rw_key_resp = await api_client.post(
        f"/v1/workspaces/{ws_id}/api-keys",
        headers=user_headers,
        json={"name": "Claude Code RW", "scopes": ["read", "write", "mcp"], "project_id": proj_id},
    )
    rw_key = rw_key_resp.json()["data"]["secret_key"]

    ro_key_resp = await api_client.post(
        f"/v1/workspaces/{ws_id}/api-keys",
        headers=user_headers,
        json={"name": "Auditor RO", "scopes": ["read", "mcp"], "project_id": proj_id},
    )
    ro_key = ro_key_resp.json()["data"]["secret_key"]

    # 4. Run real Streamable HTTP MCP server
    async with _run_mcp_uvicorn() as mcp_url:
        # 4a. Reject malicious Origin header
        async with httpx.AsyncClient() as raw_http:
            evil = await raw_http.post(
                mcp_url,
                headers={
                    "Authorization": f"Bearer {rw_key}",
                    "Origin": "https://evil-attacker.example.com",
                    "Content-Type": "application/json",
                },
                json={"jsonrpc": "2.0", "id": 1, "method": "initialize"},
            )
            assert evil.status_code in {400, 403, 421}

        # 4b. Unauthenticated request rejected with 401
        async with httpx.AsyncClient() as raw_http:
            unauth = await raw_http.post(
                mcp_url,
                headers={"Content-Type": "application/json"},
                json={"jsonrpc": "2.0", "id": 1, "method": "initialize"},
            )
            assert unauth.status_code == 401

        # 4c. Agent 1 (Claude Code) connects over official Streamable HTTP MCP client
        async with httpx.AsyncClient(headers={"Authorization": f"Bearer {rw_key}"}) as http_rw:
            async with streamable_http_client(mcp_url, http_client=http_rw) as (read_s, write_s):
                async with ClientSession(read_s, write_s) as session:
                    await session.initialize()

                    tools_res = await session.list_tools()
                    tool_names = {t.name for t in tools_res.tools}
                    expected_tools = {
                        "search_context",
                        "get_project_context",
                        "get_entity_context",
                        "get_decisions",
                        "get_related_context",
                        "get_source_content",
                        "get_session_history",
                        "record_memory",
                        "update_memory",
                        "report_stale_context",
                    }
                    assert expected_tools.issubset(tool_names)

                    prompts_res = await session.list_prompts()
                    assert {p.name for p in prompts_res.prompts} >= {
                        "initialize_project_session",
                        "continue_previous_work",
                        "review_architecture_change",
                        "save_session_learnings",
                    }

                    # Call get_project_context
                    ctx_res = await session.call_tool(
                        "get_project_context",
                        {"project_id": proj_id, "focus": "VSE rendering"},
                    )
                    assert not ctx_res.is_error
                    ctx_json = json.loads(ctx_res.content[0].text)
                    assert "Vichith" in ctx_json["project"]["name"]
                    assert ctx_json["focus"]["match"] in {"strong", "partial", "weak"}

                    # Call search_context
                    search_res = await session.call_tool(
                        "search_context",
                        {"project_id": proj_id, "query": "How does Chithra render motion graphics?"},
                    )
                    assert not search_res.is_error
                    search_json = json.loads(search_res.content[0].text)
                    assert len(search_json["results"]) >= 1

                    # Call get_entity_context & get_related_context
                    ent_res = await session.call_tool(
                        "get_entity_context", {"project_id": proj_id, "entity": "Chithra"}
                    )
                    assert not ent_res.is_error
                    rel_res = await session.call_tool(
                        "get_related_context", {"project_id": proj_id, "entity": "Chithra", "depth": 2}
                    )
                    assert not rel_res.is_error
                    rel_json = json.loads(rel_res.content[0].text)
                    assert len(rel_json["links"]) >= 1

                    # Call get_source_content
                    src_id = next(r.get("file_id", r["id"]) for r in search_json["results"] if r.get("file"))
                    src_res = await session.call_tool(
                        "get_source_content", {"source_id": src_id, "section": "Decisions"}
                    )
                    assert not src_res.is_error
                    assert "Streamable HTTP MCP" in json.loads(src_res.content[0].text)["content"]

                    # Record episodic & semantic memory with idempotency_key
                    rec1 = await session.call_tool(
                        "record_memory",
                        {
                            "project_id": proj_id,
                            "session_id": "claude-session-001",
                            "memory_type": "semantic",
                            "content": "Chithra audio pipeline currently runs at 48kHz PCM with WebRTC streaming.",
                            "metadata": {
                                "agent_name": "claude-code",
                                "session_summary": "Implemented VSE audio bridge.",
                                "unfinished_tasks": ["Add Opus bitrate fallback for low-bandwidth clients"],
                            },
                            "idempotency_key": "idem-claude-001",
                        },
                    )
                    assert not rec1.is_error
                    rec1_json = json.loads(rec1.content[0].text)
                    assert rec1_json["deduplicated"] is False
                    created_fact_id = rec1_json["id"]

                    # Duplicate idempotency key returns deduplicated=True
                    rec_dup = await session.call_tool(
                        "record_memory",
                        {
                            "project_id": proj_id,
                            "session_id": "claude-session-001",
                            "memory_type": "semantic",
                            "content": "Chithra audio pipeline currently runs at 48kHz PCM with WebRTC streaming.",
                            "idempotency_key": "idem-claude-001",
                        },
                    )
                    assert json.loads(rec_dup.content[0].text)["deduplicated"] is True

                    # Supersede the fact bitemporally
                    sup = await session.call_tool(
                        "update_memory",
                        {
                            "memory_id": created_fact_id,
                            "operation": "supersede",
                            "replacement_content": "Chithra audio pipeline upgraded to 48kHz Opus + PCM fallback.",
                            "reason": "Bandwidth optimization PR #42",
                        },
                    )
                    assert not sup.is_error
                    sup_json = json.loads(sup.content[0].text)
                    assert sup_json["status"] == "superseded"
                    new_fact_id = sup_json["replacement_id"]

                    # Report stale context on another record or the new fact
                    stale = await session.call_tool(
                        "report_stale_context",
                        {
                            "memory_id": new_fact_id,
                            "issue_type": "incomplete",
                            "explanation": "Needs verification on Safari WebRTC codecs",
                        },
                    )
                    assert not stale.is_error
                    assert json.loads(stale.content[0].text)["status"] == "disputed"

                    # Read MCP resource
                    res_snap = await session.read_resource(f"context://projects/{proj_id}/snapshot")
                    assert "Vichith" in res_snap.contents[0].text

                    # Get MCP prompt
                    prompt_res = await session.get_prompt(
                        "initialize_project_session", {"project_id": proj_id, "task_goal": "Audio upgrade"}
                    )
                    assert "get_project_context" in prompt_res.messages[0].content.text

        # 4d. Fresh Agent 2 session retrieves Agent 1's work & historical supersession
        async with httpx.AsyncClient(headers={"Authorization": f"Bearer {ro_key}"}) as http_ro:
            async with streamable_http_client(mcp_url, http_client=http_ro) as (read_s, write_s):
                async with ClientSession(read_s, write_s) as session2:
                    await session2.initialize()

                    hist_res = await session2.call_tool(
                        "get_session_history", {"project_id": proj_id}
                    )
                    hist_json = json.loads(hist_res.content[0].text)
                    assert len(hist_json) >= 1
                    assert "Add Opus bitrate fallback" in hist_json["sessions"][0]["unfinished_tasks"][0]

                    # Temporal search shows both current and superseded history
                    t_search = await session2.call_tool(
                        "search_context",
                        {
                            "project_id": proj_id,
                            "query": "What changed in Chithra audio pipeline?",
                            "temporal_mode": "current_with_history",
                        },
                    )
                    t_json = json.loads(t_search.content[0].text)
                    assert any("PCM with WebRTC" in json.dumps(r) for r in t_json["results"])

                    # Read-only key is blocked from calling record_memory
                    denied = await session2.call_tool(
                        "record_memory",
                        {
                            "project_id": proj_id,
                            "memory_type": "semantic",
                            "content": "Unauthorized write attempt",
                        },
                    )
                    assert denied.is_error is True

    # 5. Consolidate project memory and verify snapshot v2 via REST API
    cons = await api_client.post(f"/v1/memory/consolidate?project_id={proj_id}", headers=user_headers)
    assert cons.status_code == 200
    assert cons.json()["data"]["snapshot_version"] >= 2

    # 6. Verify MCP connection & analytics logged real data
    conns = await api_client.get("/v1/mcp/connections", headers=user_headers)
    assert conns.status_code == 200
    assert len(conns.json()["data"]["connections"]) >= 1

    usage = await api_client.get("/v1/usage", headers=user_headers)
    assert usage.status_code == 200
    assert usage.json()["data"]["retrieval"]["total_queries"] >= 2
