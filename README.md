# Gnapak — Context Engine

**Persistent, source-grounded, temporally aware context infrastructure for AI agents.**

Gnapak provides shared, queryable, continuously evolving knowledge and memory across AI agent sessions via **Remote MCP (Streamable HTTP)**, **Versioned REST API (`/v1`)**, **Python & TypeScript SDKs**, and a **Developer Web Console**.

Keep whole records, ask plain questions, and resume unfinished work with a project brief,
scope, checklist and handover. The console puts reading and bulk review next to the same
records agents use. [Measured scores and remaining limits](docs/REFINEMENT_PLAN.md) are
available; current tests use fallback models, so real semantic quality remains unmeasured.

## Quick Start (Local Development)

Install Python 3.12+, Node.js and the Python environment (`pip install -e ".[dev]"`).
Set `EMBEDDING_PROVIDER=hash_fallback` and `RERANKER_PROVIDER=lexical_fallback` for a local
trial without downloading models. Use separate development/test database URLs: tests erase
the test database. Run test processes sequentially.

1. Copy `.env.example` to `.env` and configure secrets/providers.
2. Ensure PostgreSQL (with `pgvector`) and Redis are running (either via `docker compose up -d postgres redis` or local WSL services).
3. Run database migrations:
   ```bash
   alembic upgrade head
   ```
4. Start the REST API, MCP Server, Workers, and Web UI:
   ```bash
   uvicorn apps.api.main:app --host 127.0.0.1 --port 8000 --reload
   uvicorn apps.mcp.server:app --host 127.0.0.1 --port 8001 --reload
   python -m apps.workers.run --queues ingestion
   npm --prefix apps/web ci
   npm --prefix apps/web run dev
   ```

## Documentation
- [How it works, what it needs, and whether it helps](docs/BRIEF.md)
- [Architecture](docs/architecture.md)
- [Database Schema](docs/database.md)
- [Implementation Status](docs/IMPLEMENTATION_STATUS.md)

- [MCP workflow and tools](docs/mcp.md)
- [API reference](docs/api.md)
- [Deployment and migration 0003](docs/deployment.md)
- [Search tools and product comparison](docs/SEARCH_COMPARISON.md)
