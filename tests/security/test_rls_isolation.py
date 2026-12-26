from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from backend.database.models import Project
from backend.database.session import get_session_factory, tenant_session


@pytest.mark.asyncio
async def test_cross_tenant_rest_and_postgres_rls_isolation(api_client: AsyncClient):
    # Register Tenant A
    reg_a = await api_client.post(
        "/v1/auth/register",
        json={
            "email": "tenant_a@example.com",
            "password": "PasswordA!2026",
            "full_name": "Tenant A",
            "workspace_name": "Workspace A",
        },
    )
    token_a = reg_a.json()["data"]["access_token"]
    ws_a = UUID(reg_a.json()["data"]["default_workspace"]["id"])

    # Register Tenant B
    reg_b = await api_client.post(
        "/v1/auth/register",
        json={
            "email": "tenant_b@example.com",
            "password": "PasswordB!2026",
            "full_name": "Tenant B",
            "workspace_name": "Workspace B",
        },
    )
    token_b = reg_b.json()["data"]["access_token"]
    ws_b = UUID(reg_b.json()["data"]["default_workspace"]["id"])

    # Tenant A creates a project
    proj_a_resp = await api_client.post(
        "/v1/projects",
        headers={"Authorization": f"Bearer {token_a}", "X-Workspace-Id": str(ws_a)},
        json={"name": "Secret Project A", "description": "Confidential"},
    )
    assert proj_a_resp.status_code == 201
    proj_a_id = proj_a_resp.json()["data"]["id"]

    # Tenant B cannot read Tenant A's project even with Tenant A's workspace ID
    forbidden = await api_client.get(
        f"/v1/projects/{proj_a_id}",
        headers={"Authorization": f"Bearer {token_b}", "X-Workspace-Id": str(ws_a)},
    )
    assert forbidden.status_code == 403

    # Tenant B cannot find Tenant A's project inside Tenant B's workspace
    not_found = await api_client.get(
        f"/v1/projects/{proj_a_id}",
        headers={"Authorization": f"Bearer {token_b}", "X-Workspace-Id": str(ws_b)},
    )
    assert not_found.status_code == 404

    # Direct PostgreSQL RLS test (running as non-superuser gnapak_app):
    # 1) Query without setting app.current_workspace_id -> MUST return 0 rows!
    factory = get_session_factory()
    async with factory() as raw_session:
        async with raw_session.begin():
            rows_unscoped = (await raw_session.scalars(select(Project))).all()
            assert rows_unscoped == []

    # 2) Query inside tenant_session(ws_b) without a WHERE clause -> MUST return 0 rows from ws_a!
    async with tenant_session(ws_b) as session_b:
        rows_b = (await session_b.scalars(select(Project))).all()
        assert all(p.workspace_id == ws_b for p in rows_b)
        assert not any(str(p.id) == proj_a_id for p in rows_b)

    # 3) Query inside tenant_session(ws_a) -> returns Secret Project A
    async with tenant_session(ws_a) as session_a:
        rows_a = (await session_a.scalars(select(Project))).all()
        assert [str(p.id) for p in rows_a] == [proj_a_id]
