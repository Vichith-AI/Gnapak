"""Seed script creating a ready-to-use Vichith workspace, project, documents, and snapshot."""

import asyncio
import os
import secrets
from uuid import UUID

from backend.core.logging import configure_logging
from backend.database.session import reset_engine, tenant_session
from backend.modules.ingestion.service import create_document_from_bytes, process_document_version
from backend.modules.projects.service import create_project
from backend.modules.security.service import AuthPrincipal, create_workspace_api_key, register_user
from backend.modules.snapshots.service import build_project_snapshot
from tests.evaluation.vichith_corpus import VICHITH_DOCS


async def seed() -> None:
    configure_logging()
    password = os.environ.get("SEED_PASSWORD") or secrets.token_urlsafe(14)
    try:
        user, ws, token = await register_user(
            email="dev@vichith.ai",
            password=password,
            full_name="Vichith Developer",
            organization_name="Vichith Labs",
            workspace_name="Vichith Core",
        )
    except Exception as exc:
        print(f"Seed notice: {exc}")
        return

    principal = AuthPrincipal(kind="user", user_id=user.id, email=user.email, full_name=user.full_name)
    async with tenant_session(ws.id) as session:
        proj = await create_project(
            session,
            workspace_id=ws.id,
            principal=principal,
            name="Vichith",
            description="AI-native creative platform (Chithra, VSE, Drishti Flow, Motion Graphics)",
        )
        api_key, secret = await create_workspace_api_key(
            session,
            workspace_id=ws.id,
            principal=principal,
            name="Chithra Default Key",
            project_id=proj.id,
            scopes=["read", "write", "mcp"],
        )
        doc_jobs: list[tuple[UUID, UUID]] = []
        for fname, title, content in VICHITH_DOCS:
            _, ver, job, _ = await create_document_from_bytes(
                session,
                workspace_id=ws.id,
                project_id=proj.id,
                principal=principal,
                filename=fname,
                content=content,
                mime_type="text/markdown",
                title=title,
            )
            doc_jobs.append((ver.id, job.id))

    for ver_id, job_id in doc_jobs:
        async with tenant_session(ws.id) as session:
            await process_document_version(
                session,
                workspace_id=ws.id,
                document_version_id=ver_id,
                job_id=job_id,
            )

    async with tenant_session(ws.id) as session:
        snap = await build_project_snapshot(session, workspace_id=ws.id, project_id=proj.id)

    print("=== Gnapak Vichith Seed Complete ===")
    print(f"Login Email: dev@vichith.ai / Password: {password}")
    print(f"Workspace ID: {ws.id}")
    print(f"Project ID: {proj.id}")
    print(f"Snapshot Version: v{snap.version_number}")
    print(f"MCP API Key (save once): {secret}")
    reset_engine()


if __name__ == "__main__":
    asyncio.run(seed())
