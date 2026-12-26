# Gnapak — Context Engine

**Persistent, source-grounded, temporally aware context infrastructure for AI agents.**

Gnapak provides shared, queryable, continuously evolving knowledge and memory across AI agent sessions via **Remote MCP (Streamable HTTP)**, **Versioned REST API (`/v1`)**, **Python & TypeScript SDKs**, and a **Developer Web Console**.

## Quick Start (Local Development)

1. Copy `.env.example` to `.env` and configure secrets/providers.
2. Ensure PostgreSQL (with `pgvector`) and Redis are running (either via `docker compose up -d postgres redis` or local WSL services).
3. Run database migrations:
   ```bash
   alembic upgrade head
   ```
4. Start the REST API, MCP Server, Workers, and Web UI:
   ```bash
   uvicorn apps.api.main:app --host 0.0.0.0 --port 8000 --reload
   uvicorn apps.mcp.server:app --host 0.0.0.0 --port 8001 --reload
   python -m apps.workers.run --queues ingestion
   ```

## Documentation
- [How it works, what it needs, and whether it helps](docs/BRIEF.md)
- [Architecture](docs/architecture.md)
- [Database Schema](docs/database.md)
- [Implementation Status](docs/IMPLEMENTATION_STATUS.md)
