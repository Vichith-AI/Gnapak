# Gnapak (Context Engine) — Implementation Status

> Living engineering log maintained per Milestone.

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
- [x] **Milestone 4 — MCP Server**: Official `mcp` 2.x `MCPServer` Streamable HTTP server (`/mcp`) with `GnapakTokenVerifier`, `TransportSecuritySettings` (Origin & Host validation), all 10 tools, 6 resources, and 4 prompts; read-only credential enforcement.
- [x] **Milestone 5 — Persistent Memory**: Redis working memory, episodic sessions & ordered messages, idempotent memory write pipeline with conflict detection, auditable lifecycle transitions (`verify`, `approve`, `reject`, `supersede`, `retract`), and stale-context reporting.
- [x] **Milestone 6 — Knowledge Intelligence**: Entity resolution & deduplication, recursive SQL CTE knowledge graph traversal, bitemporal facts/decisions (`valid_from`, `valid_to`, `transaction_at`, `superseded_by_id`), consolidation worker actor, immutable versioned `memory_snapshots`.
- [x] **Milestone 7 — Product Completion**: Next.js 15 + React 19 + Tailwind + React Query developer console (all 9 views built with zero errors), Python & TypeScript SDKs + `ChithraContextSession`, Vichith seed script & 8-document corpus, 100-question evaluation benchmark, RLS & security tests, and architecture/API/MCP/deployment docs.

## Latest Verification Results
- **Full Pytest Suite** (`pytest -v -s`): **11 passed in 34.28s**
  - `tests/unit/test_parsers_and_chunker.py`: 2 passed
  - `tests/integration/test_milestone1_foundation.py`: 2 passed
  - `tests/integration/test_milestone2_ingestion.py`: 2 passed
  - `tests/retrieval/test_milestone3_hybrid_search.py`: 1 passed
  - `tests/integration/test_milestone4_5_6_mcp_memory_graph.py`: 1 passed (real Streamable HTTP MCP over uvicorn)
  - `tests/integration/test_sdk_and_chithra.py`: 1 passed
  - `tests/security/test_rls_isolation.py`: 1 passed (direct non-superuser `gnapak_app` RLS check + REST isolation)
  - `tests/evaluation/test_eval_100.py`: 1 passed — **Recall@10 = 100.00% (92/92)**, **CitationCorrectness = 100.00%**, **p95 latency = 124.5ms** (using `hash_fallback` embedder and `lexical_fallback` reranker in test mode).
- **TypeScript SDK (`sdk/typescript`)**: `npm run build` (`tsc`) passed with 0 errors.
- **Next.js Web Console (`apps/web`)**: `npm run build` passed with 0 errors across all 9 routes.

## Known Notes / Operational Caveats
- Default `.env` sets `EMBEDDING_PROVIDER=sentence_transformers` (`BAAI/bge-m3`) and `RERANKER_PROVIDER=cross_encoder` (`BAAI/bge-reranker-v2-m3`); first run with those providers downloads HuggingFace weights (~2–4 GB). Set `EMBEDDING_PROVIDER=hash_fallback` and `RERANKER_PROVIDER=lexical_fallback` for instant offline/low-memory runs.
- `tests/` run with `APP_ENV=test` against `gnapak_test` using deterministic `hash_fallback` embeddings and `lexical_fallback` reranking; benchmarking `BAAI/bge-m3` vs `BAAI/bge-reranker-v2-m3` on GPU is supported directly by setting those env vars.
