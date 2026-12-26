from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import redis.asyncio as aioredis
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.config import get_settings
from backend.core.exceptions import (
    AuthenticationError,
    AuthorizationError,
    ConflictError,
    NotFoundError,
    RateLimitError,
    ValidationError,
)
from backend.core.security import (
    create_access_token,
    decode_access_token,
    generate_api_key,
    hash_api_key,
    hash_password,
    verify_password,
)
from backend.core.slug import slugify
from backend.database.models import (
    ApiKey,
    AuditLog,
    Membership,
    Organization,
    Project,
    User,
    Workspace,
)
from backend.database.session import system_session

ROLE_ORDER = {"viewer": 1, "member": 2, "admin": 3, "owner": 4}
API_KEY_SCOPES = {"read", "write", "mcp", "admin"}

_redis_client: aioredis.Redis | None = None


def get_redis() -> aioredis.Redis:
    global _redis_client
    if _redis_client is None:
        settings = get_settings()
        _redis_client = aioredis.from_url(settings.redis_url, decode_responses=True)
    return _redis_client


async def close_redis() -> None:
    global _redis_client
    if _redis_client is not None:
        await _redis_client.aclose()
        _redis_client = None


@dataclass(slots=True)
class AuthPrincipal:
    """Authenticated caller (either a human user via JWT or an agent via API key)."""

    kind: str  # "user" | "api_key"
    user_id: UUID | None = None
    email: str | None = None
    full_name: str | None = None
    api_key_id: UUID | None = None
    workspace_id: UUID | None = None
    project_id: UUID | None = None
    scopes: list[str] = field(default_factory=list)
    rate_limit_rpm: int = 240
    key_name: str | None = None

    @property
    def display_name(self) -> str:
        """A name people recognise: the person, or what they called the agent's key."""
        return (self.full_name or self.email or self.key_name or self.kind).strip()[:120]

    @property
    def actor_id(self) -> str:
        if self.kind == "user" and self.user_id:
            return str(self.user_id)
        if self.api_key_id:
            return str(self.api_key_id)
        return "anonymous"

    @property
    def can_review(self) -> bool:
        """Whether this caller may approve, verify or retire trusted knowledge."""
        return self.kind == "user" or "admin" in self.scopes or "*" in self.scopes

    def has_scope(self, required_scope: str) -> bool:
        if self.kind == "user":
            return True
        if "*" in self.scopes or "admin" in self.scopes:
            return True
        if required_scope in self.scopes:
            return True
        # read implies search/read scopes; write implies read
        if required_scope.endswith(":read") and "write" in self.scopes:
            return True
        if required_scope.endswith(":read") and "read" in self.scopes:
            return True
        if required_scope.endswith(":write") and "write" in self.scopes:
            return True
        return False


async def check_rate_limit(key: str, limit_rpm: int) -> None:
    """Fixed-window per-minute rate limiter backed by Redis."""
    if limit_rpm <= 0:
        return
    try:
        r = get_redis()
        bucket = int(datetime.now(UTC).timestamp() // 60)
        redis_key = f"rl:{key}:{bucket}"
        count = await r.incr(redis_key)
        if count == 1:
            await r.expire(redis_key, 70)
        if count > limit_rpm:
            raise RateLimitError(
                f"Rate limit of {limit_rpm} requests/minute exceeded",
                details={"limit_rpm": limit_rpm},
            )
    except RateLimitError:
        raise
    except Exception:
        # Fail-open only if Redis is momentarily unavailable, never swallow RateLimitError
        return


async def record_audit_log(
    session: AsyncSession,
    *,
    principal: AuthPrincipal | None,
    action: str,
    resource_type: str,
    resource_id: str,
    workspace_id: UUID | None = None,
    project_id: UUID | None = None,
    request_id: str | None = None,
    details: dict[str, Any] | None = None,
) -> AuditLog:
    entry = AuditLog(
        workspace_id=workspace_id,
        project_id=project_id,
        actor_type=principal.kind if principal else "system",
        actor_id=principal.actor_id if principal else "system",
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        request_id=request_id,
        details=details or {},
    )
    session.add(entry)
    await session.flush()
    return entry


async def register_user(
    *,
    email: str,
    password: str,
    full_name: str,
    organization_name: str | None = None,
    workspace_name: str | None = None,
) -> tuple[User, Workspace, str]:
    """Register a user and bootstrap their initial organization and workspace."""
    normalized_email = email.strip().lower()
    async with system_session(bypass_rls=True) as session:
        existing = await session.scalar(select(User).where(User.email == normalized_email))
        if existing is not None:
            raise ConflictError("An account with this email already exists")

        user = User(
            email=normalized_email,
            password_hash=hash_password(password),
            full_name=full_name.strip(),
            is_active=True,
        )
        session.add(user)
        await session.flush()

        org_title = (organization_name or f"{full_name.strip()}'s Organization").strip()
        org_slug = f"{slugify(org_title)}-{str(user.id)[:8]}"
        org = Organization(name=org_title, slug=org_slug)
        session.add(org)
        await session.flush()

        ws_title = (workspace_name or "Default Workspace").strip()
        ws = Workspace(
            organization_id=org.id,
            name=ws_title,
            slug=slugify(ws_title) or "default",
            settings={},
        )
        session.add(ws)
        await session.flush()

        membership = Membership(
            user_id=user.id,
            workspace_id=ws.id,
            role="owner",
        )
        session.add(membership)
        await session.flush()

        token = create_access_token(user_id=user.id, email=user.email)
        return user, ws, token


async def authenticate_user(*, email: str, password: str) -> tuple[User, str]:
    """Authenticate email/password and return user + JWT access token."""
    normalized_email = email.strip().lower()
    async with system_session(bypass_rls=True) as session:
        user = await session.scalar(select(User).where(User.email == normalized_email))
        if user is None or not verify_password(password, user.password_hash):
            raise AuthenticationError("Invalid email or password")
        if not user.is_active:
            raise AuthenticationError("Account is disabled")
        token = create_access_token(user_id=user.id, email=user.email)
        return user, token


async def change_password(user_id: UUID, *, current: str, new: str) -> str:
    """Change a password, ending every other signed-in session."""
    async with system_session(bypass_rls=True) as session:
        user = await session.get(User, user_id)
        if user is None or not verify_password(current, user.password_hash):
            raise AuthorizationError("Current password is incorrect")
        user.password_hash = hash_password(new)
        user.password_changed_at = datetime.now(UTC)
        return create_access_token(user_id=user.id, email=user.email)


async def resolve_bearer_credential(token: str) -> AuthPrincipal:
    """Resolve either an API key (`ctx_...`) or a JWT access token."""
    if token.startswith("ctx_"):
        return await resolve_api_key(token)

    payload = decode_access_token(token)
    user_id = UUID(payload["sub"])
    async with system_session(bypass_rls=True) as session:
        user = await session.scalar(select(User).where(User.id == user_id))
        if user is None or not user.is_active:
            raise AuthenticationError("User not found or inactive")
        changed = user.password_changed_at
        if changed is not None and payload.get("iat", 0) < int(changed.timestamp()):
            raise AuthenticationError("Password changed; sign in again")
        return AuthPrincipal(
            kind="user",
            user_id=user.id,
            email=user.email,
            full_name=user.full_name,
            scopes=["*"],
            rate_limit_rpm=600,
        )


async def resolve_api_key(plaintext_key: str) -> AuthPrincipal:
    """Validate an API key against its HMAC-SHA256 hash and return scoped principal."""
    key_hash = hash_api_key(plaintext_key)
    now = datetime.now(UTC)
    async with system_session(bypass_rls=True) as session:
        api_key = await session.scalar(select(ApiKey).where(ApiKey.key_hash == key_hash))
        if api_key is None:
            raise AuthenticationError("Invalid API key")
        if api_key.revoked_at is not None:
            raise AuthenticationError("API key has been revoked")
        if api_key.expires_at is not None and api_key.expires_at <= now:
            raise AuthenticationError("API key has expired")

        await session.execute(
            update(ApiKey).where(ApiKey.id == api_key.id).values(last_used_at=now)
        )
        return AuthPrincipal(
            kind="api_key",
            api_key_id=api_key.id,
            workspace_id=api_key.workspace_id,
            project_id=api_key.project_id,
            scopes=list(api_key.scopes or []),
            rate_limit_rpm=api_key.rate_limit_rpm,
            key_name=api_key.name,
        )


async def authorize_workspace(
    principal: AuthPrincipal,
    workspace_id: UUID,
    *,
    min_role: str = "viewer",
    required_scope: str | None = None,
    workspace_wide: bool = False,
) -> str:
    """Authorize principal access to a workspace and return effective role.

    ``workspace_wide`` marks operations that reach beyond a single project (keys,
    members, settings), which project-bound API keys must never perform.
    """
    if principal.kind == "api_key":
        if principal.workspace_id != workspace_id:
            raise AuthorizationError("API key is not authorized for this workspace")
        if required_scope and not principal.has_scope(required_scope):
            raise AuthorizationError(f"API key lacks required scope '{required_scope}'")
        if workspace_wide and principal.project_id is not None:
            raise AuthorizationError("Project-scoped API keys cannot manage the workspace")
        if principal.has_scope("admin"):
            role = "admin"
        elif principal.has_scope("write"):
            role = "member"
        else:
            role = "viewer"
        if ROLE_ORDER[role] < ROLE_ORDER.get(min_role, 1):
            raise AuthorizationError(f"API key lacks the '{min_role}' permission level")
        return role

    async with system_session(bypass_rls=True) as session:
        ws = await session.scalar(
            select(Workspace).where(Workspace.id == workspace_id, Workspace.deleted_at.is_(None))
        )
        if ws is None:
            raise NotFoundError("Workspace not found")
        membership = await session.scalar(
            select(Membership).where(
                Membership.user_id == principal.user_id,
                Membership.workspace_id == workspace_id,
            )
        )
        if membership is None:
            raise AuthorizationError("Not a member of this workspace")
        if ROLE_ORDER.get(membership.role, 0) < ROLE_ORDER.get(min_role, 1):
            raise AuthorizationError(f"Requires '{min_role}' role in workspace")
        return membership.role


async def authorize_project_in_session(
    session: AsyncSession,
    principal: AuthPrincipal,
    workspace_id: UUID,
    project_id: UUID,
    *,
    required_scope: str | None = None,
) -> Project:
    """Verify project belongs to authorized workspace and API key project binding (if any)."""
    if principal.kind == "api_key":
        if principal.project_id is not None and principal.project_id != project_id:
            raise AuthorizationError("API key is scoped to a different project")
        if required_scope and not principal.has_scope(required_scope):
            raise AuthorizationError(f"API key lacks required scope '{required_scope}'")

    project = await session.scalar(
        select(Project).where(
            Project.id == project_id,
            Project.workspace_id == workspace_id,
            Project.deleted_at.is_(None),
        )
    )
    if project is None:
        raise NotFoundError("Project not found in workspace")
    return project


async def create_workspace_api_key(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    principal: AuthPrincipal,
    name: str,
    scopes: list[str] | None = None,
    project_id: UUID | None = None,
    rate_limit_rpm: int = 240,
    expires_at: datetime | None = None,
) -> tuple[ApiKey, str]:
    """Create a scoped API key; returns (model, plaintext_once)."""
    if project_id is not None:
        await authorize_project_in_session(session, principal, workspace_id, project_id)

    effective_scopes = scopes or ["read", "write", "mcp"]
    if unknown := sorted(set(effective_scopes) - API_KEY_SCOPES):
        raise ValidationError(f"Unknown API key scopes: {', '.join(unknown)}")
    plaintext, key_prefix, key_hash = generate_api_key()
    key = ApiKey(
        workspace_id=workspace_id,
        project_id=project_id,
        created_by=principal.user_id,
        name=name.strip(),
        key_prefix=key_prefix,
        key_hash=key_hash,
        scopes=effective_scopes,
        rate_limit_rpm=rate_limit_rpm,
        expires_at=expires_at,
    )
    session.add(key)
    await session.flush()
    await record_audit_log(
        session,
        principal=principal,
        action="api_key.create",
        resource_type="api_key",
        resource_id=str(key.id),
        workspace_id=workspace_id,
        project_id=project_id,
        details={"name": key.name, "scopes": effective_scopes},
    )
    return key, plaintext


async def list_workspace_api_keys(session: AsyncSession, workspace_id: UUID) -> list[ApiKey]:
    result = await session.scalars(
        select(ApiKey)
        .where(ApiKey.workspace_id == workspace_id)
        .order_by(ApiKey.created_at.desc())
    )
    return list(result)


async def revoke_workspace_api_key(
    session: AsyncSession,
    *,
    workspace_id: UUID,
    key_id: UUID,
    principal: AuthPrincipal,
) -> ApiKey:
    key = await session.scalar(
        select(ApiKey).where(ApiKey.id == key_id, ApiKey.workspace_id == workspace_id)
    )
    if key is None:
        raise NotFoundError("API key not found")
    key.revoked_at = datetime.now(UTC)
    await session.flush()
    await record_audit_log(
        session,
        principal=principal,
        action="api_key.revoke",
        resource_type="api_key",
        resource_id=str(key.id),
        workspace_id=workspace_id,
    )
    return key
