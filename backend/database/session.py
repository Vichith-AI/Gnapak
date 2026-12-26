from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from backend.core.config import get_settings

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        settings = get_settings()
        url = (
            settings.test_database_url
            if settings.app_env == "test"
            else settings.database_url
        )
        _engine = create_async_engine(
            url,
            pool_pre_ping=True,
            pool_size=20,
            max_overflow=10,
        )
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(
            bind=get_engine(),
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )
    return _session_factory


def reset_engine() -> None:
    """Reset cached engine/session factory (useful in tests or env switches)."""
    global _engine, _session_factory
    _engine = None
    _session_factory = None


async def set_rls_workspace(session: AsyncSession, workspace_id: UUID) -> None:
    """Bind the current database transaction to a single workspace for PostgreSQL RLS."""
    await session.execute(
        text("SELECT set_config('app.rls_bypass', 'off', true), set_config('app.current_workspace_id', :wid, true)"),
        {"wid": str(workspace_id)},
    )


async def enable_rls_bypass(session: AsyncSession) -> None:
    """Explicitly enable RLS bypass for global auth/key-lookup transactions only."""
    await session.execute(text("SELECT set_config('app.rls_bypass', 'on', true)"))


@asynccontextmanager
async def tenant_session(workspace_id: UUID) -> AsyncIterator[AsyncSession]:
    """Async context manager yielding a transaction strictly scoped to one workspace."""
    factory = get_session_factory()
    async with factory() as session:
        async with session.begin():
            await set_rls_workspace(session, workspace_id)
            yield session


@asynccontextmanager
async def system_session(*, bypass_rls: bool = False) -> AsyncIterator[AsyncSession]:
    """Async context manager for auth/registration/global system transactions."""
    factory = get_session_factory()
    async with factory() as session:
        async with session.begin():
            if bypass_rls:
                await enable_rls_bypass(session)
            yield session
