import os

os.environ["APP_ENV"] = "test"
os.environ["EMBEDDING_PROVIDER"] = "hash_fallback"
os.environ["RERANKER_PROVIDER"] = "lexical_fallback"
os.environ["LLM_PROVIDER"] = "heuristic"
os.environ["AUTH_IP_RATE_LIMIT_RPM"] = "100000"
os.environ["AUTH_ACCOUNT_RATE_LIMIT_RPM"] = "100000"

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from apps.api.main import create_app
from backend.core.config import get_settings
from backend.database.session import reset_engine, system_session
from backend.modules.security.service import close_redis


@pytest.fixture(scope="session", autouse=True)
def _configure_test_env():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest_asyncio.fixture(autouse=True)
async def clean_test_db():
    """Reset engines and clean all tables between tests for isolation."""
    reset_engine()
    async with system_session(bypass_rls=True) as session:
        await session.execute(
            text(
                """
                TRUNCATE TABLE
                    usage_records,
                    task_entries,
                    agent_tasks,
                    retrieval_logs,
                    audit_logs,
                    context_snapshots,
                    memory_snapshots,
                    knowledge_evidence,
                    relationships,
                    decisions,
                    facts,
                    entities,
                    memory_events,
                    messages,
                    episodes,
                    ingestion_jobs,
                    chunks,
                    document_versions,
                    documents,
                    sources,
                    mcp_connections,
                    api_keys,
                    projects,
                    memberships,
                    workspaces,
                    users,
                    organizations,
                    provider_configs,
                    embedding_models
                RESTART IDENTITY CASCADE;
                """
            )
        )
    yield
    await close_redis()
    reset_engine()


@pytest_asyncio.fixture
async def api_client() -> AsyncClient:
    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client
