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
- `apps/workers`: Dramatiq workers for the `ingestion` queue.
- `apps/web`: Next.js + React + TypeScript + Tailwind console: Home, Knowledge, Review, Tasks, Ask, Map and Settings.
- `backend/core`: Configuration, logging, OpenTelemetry tracing, exceptions, security primitives.
- `backend/database`: Async SQLAlchemy engine, RLS session context helper, base models, Alembic migrations.
- `backend/modules/*`: Domain services (`organizations`, `workspaces`, `projects`, `sources`, `ingestion`, `retrieval`, `memory`, `knowledge`, `snapshots`, `security`, `analytics`).
- `backend/providers/*`: Pluggable adapters (`embeddings`, `reranking`, `extraction`, `storage`).
- `sdk/python` & `sdk/typescript`: Official client SDKs calling the `/v1` REST API.
- `tests/`: Unit, integration, retrieval, security/RLS, and 100-question evaluation suites.

## Whole records and handover (migration 0003)

Saved memory stays whole in `memory_events`, with its own title, weighted text index and
optional 1024-dimensional embedding. Parsing preserves decision dates and reasons. Search
combines record, file, fact/decision, graph, session and task candidates, ranks relevance
before trust tie-breaks, and returns one list. Project-local word rarity helps ordinary
questions; weak matches are explicit. Responses are layered to fit a token budget.

`backend/modules/briefing` builds a current brief from records and tasks. Approved and
pending records are fetched separately in date order to use the existing index. The brief
is assembled on demand; older immutable snapshots remain available separately.
`library` supplies paged record browsing, source reading and a review queue covering both
saved records and independent extracted statements. Review changes flow through the same
memory service as MCP, including the trusted-record protection after a stale report.

Task scope, refs, worker and activity are stored explicitly. Progress and handover notes
live in `task_entries`; durable findings may link back through `memory_events.task_id`.
The server tells agents to start with context/tasks and leave progress and a handover.
This helps continuity but cannot force an arbitrary client to follow those instructions.

## Current graph projection

Graph edges come from explicit current clauses, including named storage/hosting and listed
dependencies. The same literal-clause guard applies when a model extracts the other knowledge;
a model-supplied relationship is not evidence for itself. Historical/conditional/example text
does not establish a current edge. Explicit denials are stored as contradicting evidence.
Common service aliases (such as S3 / AWS S3) share a canonical entity; ambiguous partial entity
lookups fail with an instruction to give a full name or id.

`knowledge/graph.py` shares the current-evidence predicate across project maps, entity detail,
traversal, search links and snapshot dependencies. A live supporting record or current indexed
file passage is required. Retired/disputed sources and explicit active denials suppress the link;
an independent valid source can preserve a link after another source is retired.
The map returns bounded nodes/edges with source excerpts and keeps endpoints together before
filling the remaining space with mentions. Its diagram focuses on one entity; a readable list
and source links are available at every width and are the phone default.

`knowledge/rebuild.py` repairs older derived links and common aliases from existing records and
current file passages. It is an explicit operator action, with a dry run, not a side effect of
reading the graph. No new schema, model download or external service is required. See the
deployment guide for approval, backup and rebuild steps.
