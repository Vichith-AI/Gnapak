from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from apps.workers.tasks import _run_document_ingestion
from backend.database.models import RetrievalLog
from backend.database.session import tenant_session


@pytest.mark.asyncio
async def test_hybrid_search_multi_channel_citations_and_modes(api_client: AsyncClient):
    reg = await api_client.post(
        "/v1/auth/register",
        json={
            "email": "search@vichith.ai",
            "password": "SearchPassword!2026",
            "full_name": "Search Engineer",
            "workspace_name": "Vichith Search",
        },
    )
    data = reg.json()["data"]
    headers = {
        "Authorization": f"Bearer {data['access_token']}",
        "X-Workspace-Id": data["default_workspace"]["id"],
    }
    ws_id = UUID(data["default_workspace"]["id"])

    proj = await api_client.post(
        "/v1/projects",
        headers=headers,
        json={"name": "Vichith", "description": "Creative AI platform"},
    )
    proj_id = proj.json()["data"]["id"]

    # Upload 2 distinct documents
    doc1 = b"""# Vichith Simulation Engine (VSE)

VSE uses CUDA physics kernels and PyTorch tensor pipelines to simulate rigid-body motion and camera dynamics.
Chithra connects to VSE over gRPC for deterministic frame rendering.

## Decisions

Decision: VSE adopts deterministic seed scheduling to guarantee reproducible video renders across worker nodes.
"""
    doc2 = b"""# Drishti Flow Image Model

Drishti Flow is Vichith's proprietary diffusion transformer model deployed on AWS GPU clusters.
It uses BGE-M3 prompt conditioning and generates 4K keyframes for the motion graphics engine.
"""

    for fname, content in [("vse_arch.md", doc1), ("drishti_flow.md", doc2)]:
        up = await api_client.post(
            "/v1/documents/upload",
            headers=headers,
            data={"project_id": proj_id},
            files={"file": (fname, content, "text/markdown")},
        )
        assert up.status_code == 202
        u = up.json()["data"]
        await _run_document_ingestion(ws_id, UUID(u["version"]["id"]), UUID(u["job"]["id"]))

    # 1. Standard hybrid search with debug trace
    res = await api_client.post(
        "/v1/search",
        headers=headers,
        json={
            "project_id": proj_id,
            "query": "What decisions were made about VSE and how does Chithra connect to VSE?",
            "max_tokens": 3500,
            "output_mode": "standard",
            "include_sources": True,
            "include_debug": True,
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()["data"]
    assert body["intent"] == "decision_lookup"
    assert len(body["citations"]) >= 1
    assert any("vse_arch.md" == c.get("filename") for c in body["citations"] if c.get("filename"))
    assert body["debug"]["candidate_counts"]["dense"] >= 1
    assert body["debug"]["candidate_counts"]["sparse"] >= 1
    assert body["debug"]["candidate_counts"]["temporal"] >= 1
    assert body["debug"]["candidate_counts"]["graph"] >= 1
    assert body["tokens_used"] <= 3500

    # 2. Evidence-only mode
    ev_res = await api_client.post(
        "/v1/search",
        headers=headers,
        json={
            "project_id": proj_id,
            "query": "Drishti Flow AWS GPU clusters",
            "output_mode": "evidence_only",
            "max_tokens": 2000,
        },
    )
    assert ev_res.status_code == 200
    ev_body = ev_res.json()["data"]
    assert ev_body["output_mode"] == "evidence_only"
    assert len(ev_body["citations"]) >= 1

    # 3. Verify retrieval logs persisted in PostgreSQL
    async with tenant_session(ws_id) as session:
        logs = (await session.scalars(select(RetrievalLog))).all()
        assert len(logs) == 2
        assert logs[0].total_latency_ms >= 0.0
