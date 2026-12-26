from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.exceptions import AuthorizationError, ConflictError, NotFoundError
from backend.core.slug import slugify
from backend.database.models import Project
from backend.modules.security.service import (
    AuthPrincipal,
    authorize_project_in_session,
    record_audit_log,
)
from backend.modules.snapshots.service import invalidate_snapshot


async def list_projects(
    session: AsyncSession,
    workspace_id: UUID,
    *,
    principal: AuthPrincipal,
) -> list[Project]:
    stmt = select(Project).where(
        Project.workspace_id == workspace_id,
        Project.deleted_at.is_(None),
    )
    if principal.kind == "api_key" and principal.project_id is not None:
        stmt = stmt.where(Project.id == principal.project_id)
    stmt = stmt.order_by(Project.created_at.desc())
    result = await session.scalars(stmt)
    return list(result)


async def create_project(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    principal: AuthPrincipal,
    name: str,
    description: str = "",
    settings: dict[str, Any] | None = None,
) -> Project:
    if principal.kind == "api_key" and principal.project_id is not None:
        raise AuthorizationError("Project-scoped API keys cannot create projects")
    base_slug = slugify(name)
    existing = await session.scalar(
        select(Project).where(
            Project.workspace_id == workspace_id,
            Project.slug == base_slug,
            Project.deleted_at.is_(None),
        )
    )
    if existing is not None:
        raise ConflictError(f"A project with slug '{base_slug}' already exists in this workspace")

    project = Project(
        workspace_id=workspace_id,
        name=name.strip(),
        slug=base_slug,
        description=description.strip(),
        settings=settings or {},
    )
    session.add(project)
    await session.flush()

    await record_audit_log(
        session,
        principal=principal,
        action="project.create",
        resource_type="project",
        resource_id=str(project.id),
        workspace_id=workspace_id,
        project_id=project.id,
        details={"name": project.name, "slug": project.slug},
    )
    return project


async def get_project(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    project_id: UUID,
    principal: AuthPrincipal,
) -> Project:
    return await authorize_project_in_session(session, principal, workspace_id, project_id)


async def update_project(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    project_id: UUID,
    principal: AuthPrincipal,
    name: str | None = None,
    description: str | None = None,
    settings: dict[str, Any] | None = None,
) -> Project:
    project = await authorize_project_in_session(session, principal, workspace_id, project_id)
    if name is not None:
        project.name = name.strip()
    if description is not None:
        project.description = description.strip()
    if settings is not None:
        project.settings = settings
    project.updated_at = datetime.now(UTC)
    await session.flush()
    await invalidate_snapshot(session, project_id)
    return project


async def soft_delete_project(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    project_id: UUID,
    principal: AuthPrincipal,
) -> Project:
    project = await authorize_project_in_session(session, principal, workspace_id, project_id)
    project.deleted_at = datetime.now(UTC)
    await session.flush()
    await record_audit_log(
        session,
        principal=principal,
        action="project.delete",
        resource_type="project",
        resource_id=str(project.id),
        workspace_id=workspace_id,
        project_id=project.id,
    )
    return project
