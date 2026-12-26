import io
from uuid import UUID

import fitz
import pytest
from docx import Document as DocxBuilder
from httpx import AsyncClient
from sqlalchemy import select

from apps.workers.tasks import _run_document_ingestion
from backend.database.models import Chunk, Decision, Entity, Fact, KnowledgeEvidence
from backend.database.session import tenant_session


async def _bootstrap_project(api_client: AsyncClient) -> tuple[dict[str, str], UUID, UUID]:
    reg = await api_client.post(
        "/v1/auth/register",
        json={
            "email": "ingest@vichith.ai",
            "password": "IngestPassword!2026",
            "full_name": "Ingest Tester",
            "workspace_name": "Vichith Ingestion",
        },
    )
    data = reg.json()["data"]
    token = data["access_token"]
    ws_id = UUID(data["default_workspace"]["id"])
    headers = {"Authorization": f"Bearer {token}", "X-Workspace-Id": str(ws_id)}

    proj = await api_client.post(
        "/v1/projects",
        headers=headers,
        json={"name": "Vichith", "description": "Platform docs"},
    )
    proj_id = UUID(proj.json()["data"]["id"])
    return headers, ws_id, proj_id


@pytest.mark.asyncio
async def test_markdown_ingestion_hierarchy_dedup_and_extraction(api_client: AsyncClient):
    headers, ws_id, proj_id = await _bootstrap_project(api_client)

    md_content = b"""# Vichith AI Backend Architecture

Vichith uses FastAPI and PostgreSQL with pgvector for persistent context.
Chithra connects to VSE for scene simulation.

## Decisions

Decision: We decided to adopt BGE-M3 for multilingual dense embeddings because it supports 1024 dimensions and long context.

## Component Matrix

| Component | Stack | Role |
| --- | --- | --- |
| Chithra | Python | Creative agent |
| VSE | C++ / Python | Simulation engine |
"""

    # 1. Upload Markdown -> HTTP 202
    up = await api_client.post(
        "/v1/documents/upload",
        headers=headers,
        data={"project_id": str(proj_id), "title": "Vichith Architecture"},
        files={"file": ("architecture.md", md_content, "text/markdown")},
    )
    assert up.status_code == 202, up.text
    up_data = up.json()["data"]
    doc_id = up_data["document"]["id"]
    ver_id = UUID(up_data["version"]["id"])
    job_id = UUID(up_data["job"]["id"])
    assert up_data["deduplicated"] is False

    # 2. Execute ingestion worker logic
    await _run_document_ingestion(ws_id, ver_id, job_id)

    # 3. Verify status endpoint
    st = await api_client.get(f"/v1/documents/{doc_id}/status", headers=headers)
    assert st.status_code == 200
    st_data = st.json()["data"]
    assert st_data["status"] == "completed"
    assert st_data["progress_pct"] == 100
    assert st_data["stats"]["chunks_total"] >= 4

    # 4. Verify hierarchical chunks (summary, parent, child, table)
    ch_resp = await api_client.get(f"/v1/documents/{doc_id}/chunks", headers=headers)
    assert ch_resp.status_code == 200
    chunks = ch_resp.json()["data"]
    levels = {c["chunk_level"] for c in chunks}
    assert {"summary", "parent", "child", "table"}.issubset(levels)

    # 5. Verify extracted entities, facts, decisions, and provenance in DB
    async with tenant_session(ws_id) as session:
        entities = (await session.scalars(select(Entity).where(Entity.project_id == proj_id))).all()
        facts = (await session.scalars(select(Fact).where(Fact.project_id == proj_id))).all()
        decisions = (await session.scalars(select(Decision).where(Decision.project_id == proj_id))).all()
        evidences = (
            await session.scalars(select(KnowledgeEvidence).where(KnowledgeEvidence.project_id == proj_id))
        ).all()
        assert len(entities) >= 2
        assert len(facts) >= 1
        assert len(decisions) >= 1
        assert decisions[0].status == "proposed"
        assert len(evidences) >= 2
        assert all(ev.chunk_id is not None for ev in evidences)

    # 6. Incremental deduplication: re-uploading exact same file skips reprocessing
    up_dup = await api_client.post(
        "/v1/documents/upload",
        headers=headers,
        data={"project_id": str(proj_id)},
        files={"file": ("architecture.md", md_content, "text/markdown")},
    )
    assert up_dup.status_code == 202
    assert up_dup.json()["data"]["deduplicated"] is True


@pytest.mark.asyncio
async def test_python_treesitter_pdf_docx_and_presigned_ingestion(api_client: AsyncClient):
    headers, ws_id, proj_id = await _bootstrap_project(api_client)

    # 1. Python source code via Tree-sitter AST
    py_code = b'''"""VSE Renderer Module."""

class SceneRenderer:
    def render_frame(self, frame_idx: int) -> bytes:
        return b"frame"

def build_pipeline():
    return SceneRenderer()
'''
    up_py = await api_client.post(
        "/v1/documents/upload",
        headers=headers,
        data={"project_id": str(proj_id)},
        files={"file": ("renderer.py", py_code, "text/x-python")},
    )
    assert up_py.status_code == 202
    py_data = up_py.json()["data"]
    await _run_document_ingestion(ws_id, UUID(py_data["version"]["id"]), UUID(py_data["job"]["id"]))

    async with tenant_session(ws_id) as session:
        py_chunks = (
            await session.scalars(
                select(Chunk).where(
                    Chunk.document_version_id == UUID(py_data["version"]["id"]),
                    Chunk.chunk_level == "code_symbol",
                )
            )
        ).all()
        symbols = {c.metadata_.get("symbol_name") for c in py_chunks}
        assert "SceneRenderer" in symbols
        assert "build_pipeline" in symbols

    # 2. PDF document
    pdf_doc = fitz.open()
    page = pdf_doc.new_page()
    page.insert_text((72, 72), "Drishti Flow Model Spec", fontsize=18)
    page.insert_text((72, 110), "Drishti Flow generates high-resolution creative images on AWS GPU nodes.", fontsize=11)
    pdf_bytes = pdf_doc.tobytes()
    pdf_doc.close()

    up_pdf = await api_client.post(
        "/v1/documents/upload",
        headers=headers,
        data={"project_id": str(proj_id)},
        files={"file": ("drishti_spec.pdf", pdf_bytes, "application/pdf")},
    )
    assert up_pdf.status_code == 202
    pdf_data = up_pdf.json()["data"]
    await _run_document_ingestion(ws_id, UUID(pdf_data["version"]["id"]), UUID(pdf_data["job"]["id"]))

    # 3. DOCX document via presigned upload flow
    docx = DocxBuilder()
    docx.add_heading("Chithra Agent Guide", level=1)
    docx.add_paragraph("Chithra connects to Context Engine over Streamable HTTP MCP.")
    buf = io.BytesIO()
    docx.save(buf)
    docx_bytes = buf.getvalue()

    presign = await api_client.post(
        "/v1/documents/presign",
        headers=headers,
        json={
            "project_id": str(proj_id),
            "filename": "chithra_guide.docx",
            "mime_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "size_bytes": len(docx_bytes),
        },
    )
    assert presign.status_code == 201
    p_data = presign.json()["data"]
    storage_key = p_data["upload"]["storage_key"]

    put_resp = await api_client.put(
        f"/v1/documents/local-upload/{storage_key}",
        headers=headers,
        content=docx_bytes,
    )
    assert put_resp.status_code == 200

    proc = await api_client.post(
        f"/v1/documents/{p_data['document_id']}/process",
        headers=headers,
    )
    assert proc.status_code == 202
    proc_job = proc.json()["data"]
    await _run_document_ingestion(ws_id, UUID(proc_job["document_version_id"]), UUID(proc_job["id"]))

    st = await api_client.get(f"/v1/documents/{p_data['document_id']}/status", headers=headers)
    assert st.json()["data"]["status"] == "completed"
