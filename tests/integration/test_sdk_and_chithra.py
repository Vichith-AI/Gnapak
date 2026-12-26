import sys
from pathlib import Path
from uuid import UUID

import pytest
from httpx import ASGITransport, AsyncClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "sdk" / "python"))

from apps.api.main import create_app
from apps.workers.tasks import _run_document_ingestion
from context_engine import ChithraContextSession, ContextClient


@pytest.mark.asyncio
async def test_python_sdk_and_chithra_session_integration(api_client: AsyncClient):
    reg = await api_client.post(
        "/v1/auth/register",
        json={
            "email": "chithra_sdk@vichith.ai",
            "password": "SdkPassword!2026",
            "full_name": "SDK User",
            "workspace_name": "Vichith SDK",
        },
    )
    reg_data = reg.json()["data"]
    ws_id = UUID(reg_data["default_workspace"]["id"])
    headers = {"Authorization": f"Bearer {reg_data['access_token']}", "X-Workspace-Id": str(ws_id)}

    proj = await api_client.post(
        "/v1/projects",
        headers=headers,
        json={"name": "Vichith", "description": "SDK validation"},
    )
    proj_id = proj.json()["data"]["id"]

    up = await api_client.post(
        "/v1/documents/upload",
        headers=headers,
        data={"project_id": proj_id},
        files={"file": ("vse.md", b"# VSE\n\nVSE renders 60fps deterministic physics.", "text/markdown")},
    )
    u = up.json()["data"]
    await _run_document_ingestion(ws_id, UUID(u["version"]["id"]), UUID(u["job"]["id"]))

    key_resp = await api_client.post(
        f"/v1/workspaces/{ws_id}/api-keys",
        headers=headers,
        json={"name": "Chithra SDK Key", "scopes": ["read", "write", "mcp"], "project_id": proj_id},
    )
    secret = key_resp.json()["data"]["secret_key"]

    app = create_app()
    async with ContextClient(
        api_key=secret,
        workspace_id=str(ws_id),
        transport=ASGITransport(app=app),
    ) as client:
        res = await client.search(project_id=proj_id, query="What fps does VSE render?", max_tokens=2000)
        assert "60fps" in res.answer or any("60fps" in e["content"] for e in res.excerpts)

        chithra = ChithraContextSession(client, project_id=proj_id, session_id="chithra-sdk-01")
        init_ctx = await chithra.initialize(focus="VSE")
        assert "Vichith" in init_ctx["overview"]

        fin = await chithra.finalize(
            summary="Added VSE frame checksum verification.",
            files_modified=["vse/checksum.py"],
            findings=["VSE outputs SHA-256 frame hashes per rendered batch."],
            decisions_made=["Use BLAKE3 for frame manifest hashing."],
            unfinished_work=["Wire BLAKE3 checks into CI"],
        )
        assert fin["submitted_count"] == 3
