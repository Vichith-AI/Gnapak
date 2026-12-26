from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from backend.core.exceptions import (
    AuthorizationError,
    ConflictError,
    NotFoundError,
    ValidationError,
)
from backend.core.slug import slugify
from backend.database.models import Membership, Organization, User, Workspace
from backend.database.session import system_session
from backend.modules.security.service import AuthPrincipal, authorize_workspace


async def list_user_workspaces(principal: AuthPrincipal) -> list[tuple[Workspace, str]]:
    """List workspaces accessible to the caller along with their role."""
    async with system_session(bypass_rls=True) as session:
        if principal.kind == "api_key":
            ws = await session.scalar(
                select(Workspace).where(
                    Workspace.id == principal.workspace_id,
                    Workspace.deleted_at.is_(None),
                )
            )
            return [(ws, "member")] if ws else []

        rows = await session.execute(
            select(Workspace, Membership.role)
            .join(Membership, Membership.workspace_id == Workspace.id)
            .where(
                Membership.user_id == principal.user_id,
                Workspace.deleted_at.is_(None),
            )
            .order_by(Workspace.created_at.asc())
        )
        return [(row[0], row[1]) for row in rows.all()]


async def create_workspace(
    principal: AuthPrincipal,
    *,
    name: str,
    organization_id: UUID | None = None,
    settings: dict[str, Any] | None = None,
) -> tuple[Workspace, str]:
    """Create a workspace for an authenticated user."""
    if principal.kind != "user" or not principal.user_id:
        raise ValidationError("Only user accounts can create workspaces")

    async with system_session(bypass_rls=True) as session:
        org_id = organization_id
        if org_id is None:
            # Reuse user's existing organization if present, otherwise create one
            existing_org = await session.scalar(
                select(Organization)
                .join(Workspace, Workspace.organization_id == Organization.id)
                .join(Membership, Membership.workspace_id == Workspace.id)
                .where(Membership.user_id == principal.user_id)
                .limit(1)
            )
            if existing_org is not None:
                org_id = existing_org.id
            else:
                org = Organization(
                    name=f"{principal.full_name or 'Workspace'} Org",
                    slug=f"org-{str(principal.user_id)[:8]}",
                )
                session.add(org)
                await session.flush()
                org_id = org.id

        base_slug = slugify(name)
        candidate_slug = base_slug
        suffix = 1
        while await session.scalar(
            select(Workspace).where(
                Workspace.organization_id == org_id,
                Workspace.slug == candidate_slug,
            )
        ):
            suffix += 1
            candidate_slug = f"{base_slug}-{suffix}"

        ws = Workspace(
            organization_id=org_id,
            name=name.strip(),
            slug=candidate_slug,
            settings=settings or {},
        )
        session.add(ws)
        await session.flush()

        membership = Membership(
            user_id=principal.user_id,
            workspace_id=ws.id,
            role="owner",
        )
        session.add(membership)
        await session.flush()
        return ws, "owner"


async def update_workspace(
    principal: AuthPrincipal,
    workspace_id: UUID,
    *,
    name: str | None = None,
    settings: dict[str, Any] | None = None,
) -> Workspace:
    await authorize_workspace(
        principal, workspace_id, min_role="admin", required_scope="admin", workspace_wide=True
    )
    async with system_session(bypass_rls=True) as session:
        ws = await session.scalar(
            select(Workspace).where(Workspace.id == workspace_id, Workspace.deleted_at.is_(None))
        )
        if ws is None:
            raise NotFoundError("Workspace not found")
        if name is not None:
            ws.name = name.strip()
        if settings is not None:
            ws.settings = settings
        ws.updated_at = datetime.now(UTC)
        await session.flush()
        return ws


async def list_workspace_members(
    principal: AuthPrincipal,
    workspace_id: UUID,
) -> list[tuple[Membership, User]]:
    await authorize_workspace(
        principal, workspace_id, min_role="viewer", required_scope="read", workspace_wide=True
    )
    async with system_session(bypass_rls=True) as session:
        rows = await session.execute(
            select(Membership, User)
            .join(User, User.id == Membership.user_id)
            .where(Membership.workspace_id == workspace_id)
            .order_by(Membership.created_at.asc())
        )
        return [(row[0], row[1]) for row in rows.all()]


async def add_workspace_member(
    principal: AuthPrincipal,
    workspace_id: UUID,
    *,
    email: str,
    role: str = "member",
) -> tuple[Membership, User]:
    if role not in {"owner", "admin", "member", "viewer"}:
        raise ValidationError("Role must be one of owner, admin, member, viewer")
    actor_role = await authorize_workspace(
        principal, workspace_id, min_role="admin", required_scope="admin", workspace_wide=True
    )
    if role == "owner" and actor_role != "owner":
        raise AuthorizationError("Only an owner can grant the owner role")

    async with system_session(bypass_rls=True) as session:
        user = await session.scalar(select(User).where(User.email == email.strip().lower()))
        if user is None:
            raise NotFoundError(f"User '{email}' not found")
        existing = await session.scalar(
            select(Membership).where(
                Membership.workspace_id == workspace_id,
                Membership.user_id == user.id,
            )
        )
        if existing is not None:
            raise ConflictError("User is already a member of this workspace")
        membership = Membership(
            workspace_id=workspace_id,
            user_id=user.id,
            role=role,
        )
        session.add(membership)
        await session.flush()
        return membership, user


async def update_workspace_member_role(
    principal: AuthPrincipal,
    workspace_id: UUID,
    member_user_id: UUID,
    *,
    role: str,
) -> Membership:
    if role not in {"owner", "admin", "member", "viewer"}:
        raise ValidationError("Role must be one of owner, admin, member, viewer")
    actor_role = await authorize_workspace(
        principal, workspace_id, min_role="admin", required_scope="admin", workspace_wide=True
    )
    async with system_session(bypass_rls=True) as session:
        # Serialise role changes so two concurrent demotions cannot remove every owner
        await session.scalar(select(Workspace).where(Workspace.id == workspace_id).with_for_update())
        membership = await session.scalar(
            select(Membership).where(
                Membership.workspace_id == workspace_id,
                Membership.user_id == member_user_id,
            )
        )
        if membership is None:
            raise NotFoundError("Membership not found")
        if "owner" in (role, membership.role) and actor_role != "owner":
            raise AuthorizationError("Only an owner can grant or change the owner role")
        if membership.role == "owner" and role != "owner":
            owners = await session.scalar(
                select(func.count())
                .select_from(Membership)
                .where(Membership.workspace_id == workspace_id, Membership.role == "owner")
            )
            if owners <= 1:
                raise ConflictError("A workspace must keep at least one owner")
        membership.role = role
        await session.flush()
        return membership
