import threading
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

# Per thread: worker threads each run their own event loop and cannot share asyncpg pools
_local = threading.local()


def get_engine() -> AsyncEngine:
    engine: AsyncEngine | None = getattr(_local, "engine", None)
    if engine is None:
        settings = get_settings()
        url = (
            settings.test_database_url
            if settings.app_env == "test"
            else settings.database_url
        )
        engine = _local.engine = create_async_engine(
            url,
            pool_pre_ping=True,
            pool_size=20,
            max_overflow=10,
        )
    return engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    factory = getattr(_local, "factory", None)
    if factory is None:
        factory = _local.factory = async_sessionmaker(
            bind=get_engine(),
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )
    return factory


def reset_engine() -> None:
    """Reset cached engine/session factory (useful in tests or env switches)."""
    _local.engine = None
    _local.factory = None


async def dispose_engine() -> None:
    """Close this thread's pooled connections, then forget the engine."""
    if engine := getattr(_local, "engine", None):
        await engine.dispose()
    reset_engine()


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
