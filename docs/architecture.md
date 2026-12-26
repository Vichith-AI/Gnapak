# Gnapak (Context Engine) — Architecture

## 1. Overview
Gnapak is a cloud-first, multi-tenant **persistent context infrastructure** for AI agents, coding assistants, and autonomous workflows. It separates **API/Protocol Gateways** (REST `/v1` and remote Streamable HTTP MCP), **Context Intelligence Services** (hybrid retrieval, temporal resolution, graph traversal, context assembly, memory validation/consolidation), **Storage** (PostgreSQL 18 + pgvector + FTS + RLS, Redis, S3/local blob store), and **Async Workers** (Dramatiq over Redis).

## 2. Core Principles
- **Model-Agnostic Providers**: Embeddings, reranking, LLM extraction, summarization, and storage live behind abstract provider interfaces in `backend/providers/`.
- **Source-Grounded Knowledge**: Every fact, decision, and graph edge links back via `knowledge_evidence` to immutable `document_versions` / `chunks` or `memory_events`.
- **Bitemporal Knowledge**: Facts and decisions carry `valid_from`/`valid_to` (valid time) and `transaction_at`/`superseded_at` (transaction time), plus an explicit lifecycle status (`proposed`, `accepted`, `verified`, `disputed`, `rejected`, `superseded`, `retracted`).
- **Four Memory Systems**:
  1. **Working Memory** (`Redis` TTL-scoped task state)
  2. **Episodic Memory** (`episodes`, `messages`, `memory_events`)
  3. **Semantic Memory** (`entities`, `facts`, `decisions`, `relationships`, `knowledge_evidence`)
  4. **Project State Memory** (immutable versioned `memory_snapshots` & `context_snapshots`)
- **Strict Boundary**: MCP (`apps/mcp`) and REST (`apps/api`) invoke the exact same application services (`backend/modules/*`). Ingestion workers (`apps/workers`) never block retrieval.
- **Tenant Isolation**: Every project-scoped table carries `workspace_id` and `project_id`, enforced both by service-layer authorization checks and PostgreSQL Row-Level Security (`app.current_workspace_id`) executed under the non-superuser `gnapak_app` role.

## 3. Repository Layout
- `apps/api`: FastAPI REST API (`/v1/...`, OpenAPI, health, metrics).
- `apps/mcp`: Official Python MCP SDK Streamable HTTP remote server (`/mcp`).
- `apps/workers`: Dramatiq workers (`ingestion`, `extraction`, `consolidation`) and periodic `scheduler`.
- `apps/web`: Next.js + React + TypeScript + Tailwind + shadcn-style developer dashboard.
- `backend/core`: Configuration, logging, OpenTelemetry tracing, exceptions, security primitives.
- `backend/database`: Async SQLAlchemy engine, RLS session context helper, base models, Alembic migrations.
- `backend/modules/*`: Domain services (`organizations`, `workspaces`, `projects`, `sources`, `ingestion`, `retrieval`, `memory`, `knowledge`, `snapshots`, `security`, `analytics`).
- `backend/providers/*`: Pluggable adapters (`embeddings`, `reranking`, `extraction`, `storage`).
- `sdk/python` & `sdk/typescript`: Official client SDKs calling the `/v1` REST API.
- `tests/`: Unit, integration, retrieval, security/RLS, and 100-question evaluation suites.
