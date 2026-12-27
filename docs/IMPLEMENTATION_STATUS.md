# Gnapak (Context Engine) — Implementation Status

> Historical milestone log below. Current refinement verification is recorded here first.

## Refinement verification, 2026-12-26

- Whole-record retrieval, bounded replies, explicit weak matches, source drill-down, current
  project briefs, task scope/refs/workers/handover, and bulk review are implemented.
- Console rebuilt around Home, Knowledge, Review, Tasks, Ask, Map and Settings. File-derived
  facts/decisions now reach Review; the reader polls ingestion; Sessions exposes saved records.
- Full suite after local release rehearsal: 67 passed (baseline 52 plus refinement and migration/health regressions), one PyMuPDF warning.
- Production build: 16 static pages; web and TypeScript SDK type checks passed; npm production audit: zero vulnerabilities.
- Sample/private retrieval and the 30,000-record scale run repeated with fallback providers;
  exact totals and remaining verification limits are in [REFINEMENT_PLAN.md](REFINEMENT_PLAN.md).
- Graph matching and layout are rebuilt: current source evidence, canonical aliases, lifecycle
  checks, literal grounding for model links, readable desktop diagram and phone evidence list.
  Local Vichith copy: 13 source-backed links; marked AWS S3/Vercel Hobby cases verified.
- API/MCP/separate worker/production console integration, queue/reconnection recovery and local
  backup/restore passed. Fresh migration index collisions and degraded-health HTTP status fixed.
  See [LOCAL_DEPLOYMENT_VALIDATION.md](LOCAL_DEPLOYMENT_VALIDATION.md) for scope and evidence.
- Real models are not benchmarked; graph extraction remains conservative. Docker image builds
  and actual-server infrastructure checks remain. This branch is for review, not a deployment.
  See [BRIEF.md](BRIEF.md) for supported behavior and limits.

## Original milestones (historical)

## Environment Audit
- **Repository initial state**: Empty directory (`d:\Gnapak`), initialized Git repository.
- **Host OS**: Windows 11 with Python 3.13.12, Node.js v24.11.1, npm 11.6.2, NVIDIA GeForce RTX 3050 6GB GPU (`torch` 2.6.0+cu124).
- **Local Services (WSL Ubuntu 26.04 LTS)**:
  - PostgreSQL 18.7 with `pgvector` 0.8.1 (`gnapak` and `gnapak_test` databases; `gnapak_admin` migration role + `gnapak_app` `NOBYPASSRLS` runtime role).
  - Redis 8.0.5 on `127.0.0.1:6379`.
- **Virtualenv**: `d:\Gnapak\.venv` created with `--system-site-packages` plus SQLAlchemy 2, Alembic, asyncpg, psycopg, pgvector, mcp 2.x, redis, dramatiq, boto3, trafilatura, tree-sitter, PyJWT, argon2-cffi, structlog.

## Milestone Tracker
- [x] **Milestone 1 — Foundation**: Config, core security (Argon2id, JWT, HMAC-SHA256 API keys), SQLAlchemy 2 models, Alembic `0001_initial_schema` migration, PostgreSQL RLS (`FORCE ROW LEVEL SECURITY` on all 21 tenant tables), organizations/workspaces/projects/RBAC, REST `/v1` foundation.
- [x] **Milestone 2 — Document Ingestion**: Local & S3 storage providers with presigned upload URLs, Dramatiq Redis worker (`ingestion` queue), structure-preserving parsers (PDF via PyMuPDF, Markdown, DOCX, HTML via Trafilatura, JSON/CSV, Code AST via Tree-sitter for Python/JS/TS), hierarchical chunking (`summary`, `parent`, `child`, `code_symbol`, `table`), SHA-256 deduplication & selective re-embedding, FTS `TSVECTOR` + `pgvector` HNSW indexing.
- [x] **Milestone 3 — Hybrid Retrieval**: Deterministic query planner, parallel `asyncio.gather` channels (`dense`, `sparse`, `temporal`, `graph`, `episodic`, `snapshot`), Reciprocal Rank Fusion (RRF), pluggable rerankers (`CrossEncoder` `BAAI/bge-reranker-v2-m3`, `Jina`, `lexical_fallback`), context assembler (`compact`, `standard`, `detailed`, `evidence_only`), OpenTelemetry spans, `RetrievalLog` & `UsageRecord`.
- [x] **Milestone 4 — MCP Server**: Official `mcp` 2.x `MCPServer` Streamable HTTP server (`/mcp`) with `GnapakTokenVerifier`, `TransportSecuritySettings` (Origin & Host validation), all tools (15 now), 6 resources, and 4 prompts; read-only credential enforcement.
- [x] **Milestone 5 — Persistent Memory**: Redis working memory, episodic sessions & ordered messages, idempotent memory write pipeline with conflict detection, auditable lifecycle transitions (`verify`, `approve`, `reject`, `supersede`, `retract`), and stale-context reporting.
- [x] **Milestone 6 — Knowledge Intelligence**: Entity resolution & deduplication, recursive SQL CTE knowledge graph traversal, bitemporal facts/decisions (`valid_from`, `valid_to`, `transaction_at`, `superseded_by_id`), on-demand consolidation (`POST /v1/memory/consolidate`), immutable versioned `memory_snapshots`.
- [x] **Milestone 7 — Product Completion**: Next.js 15 + React 19 + Tailwind + React Query developer console (all 9 views built with zero errors), Python & TypeScript SDKs + `ChithraContextSession`, Vichith seed script & 8-document corpus, 100-question evaluation benchmark, RLS & security tests, and architecture/API/MCP/deployment docs.

## Verification
See [BRIEF.md](BRIEF.md) for what has and has not been verified.
