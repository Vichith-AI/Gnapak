# Gnapak — Database Schema & Migrations Plan

## 1. Engine & Extensions
- **PostgreSQL 17/18** with `pgvector` and `pgcrypto`.
- **Two Database Roles**:
  - `gnapak_admin`: Superuser/owner used exclusively for Alembic schema migrations.
  - `gnapak_app`: Application runtime role (`NOSUPERUSER`, `NOBYPASSRLS`) ensuring Row-Level Security policies are strictly enforced on all tenant-scoped tables.
- **RLS Session Variables**: Tenant transactions set `app.current_workspace_id` and `app.rls_bypass=off`; explicit authentication/lookup transactions may set `app.rls_bypass=on`. This guards missing filters, not SQL injection: the runtime role can set these variables itself.

## 2. Tables by Domain

### Tenant Management
- `organizations`: `id (UUID PK)`, `name`, `slug (unique)`, `created_at`, `updated_at`.
- `users`: `id (UUID PK)`, `email (unique)`, `password_hash`, `full_name`, `is_active`, `created_at`, `updated_at`.
- `workspaces`: `id (UUID PK)`, `organization_id (FK)`, `name`, `slug`, `settings (JSONB)`, `created_at`, `updated_at`, `deleted_at`.
- `memberships`: `id (UUID PK)`, `user_id (FK)`, `workspace_id (FK)`, `role` (`owner|admin|member|viewer`), `created_at`.
- `projects`: `id (UUID PK)`, `workspace_id (FK)`, `name`, `slug`, `description`, `settings (JSONB)`, `created_at`, `updated_at`, `deleted_at`.
- `api_keys`: `id (UUID PK)`, `workspace_id (FK)`, `project_id (FK nullable)`, `created_by (FK)`, `name`, `key_prefix`, `key_hash (unique)`, `scopes (JSONB)`, `rate_limit_rpm`, `last_used_at`, `expires_at`, `revoked_at`, `created_at`.
- `mcp_connections`: `id (UUID PK)`, `workspace_id (FK)`, `project_id (FK nullable)`, `api_key_id (FK)`, `client_name`, `client_version`, `transport`, `status`, `last_seen_at`, `metadata (JSONB)`, `created_at`.

### Document Management
- `sources`: `id (UUID PK)`, `workspace_id (FK)`, `project_id (FK)`, `name`, `source_type` (`upload|git|url|api`), `uri`, `metadata (JSONB)`, `created_at`.
- `documents`: `id (UUID PK)`, `workspace_id (FK)`, `project_id (FK)`, `source_id (FK nullable)`, `title`, `filename`, `mime_type`, `current_version_id (UUID nullable)`, `status`, `metadata (JSONB)`, `created_at`, `updated_at`, `deleted_at`.
- `document_versions`: `id (UUID PK)`, `workspace_id (FK)`, `project_id (FK)`, `document_id (FK)`, `version_number`, `content_checksum (SHA-256)`, `storage_key`, `processed_storage_key`, `size_bytes`, `page_count`, `summary`, `parse_status`, `metadata (JSONB)`, `created_at`.
- `chunks`: `id (UUID PK)`, `workspace_id (FK)`, `project_id (FK)`, `document_id (FK)`, `document_version_id (FK)`, `parent_chunk_id (FK self nullable)`, `chunk_level` (`summary|parent|child|code_symbol|table`), `chunk_index`, `content`, `token_count`, `heading_path (JSONB)`, `page_number`, `start_offset`, `end_offset`, `embedding_model_id (FK nullable)`, `embedding (Vector)`, `search_tsv (TSVECTOR generated/indexed)`, `metadata (JSONB)`, `created_at`.
- `ingestion_jobs`: `id (UUID PK)`, `workspace_id (FK)`, `project_id (FK)`, `document_id (FK)`, `document_version_id (FK)`, `status` (`queued|parsing|chunking|embedding|extracting|indexing|completed|failed`), `stage`, `progress_pct`, `error_message`, `stats (JSONB)`, `started_at`, `completed_at`, `created_at`.

### Knowledge & Graph Management (Bitemporal + Provenance)
- `entities`: `id (UUID PK)`, `workspace_id (FK)`, `project_id (FK)`, `entity_type`, `canonical_name`, `normalized_name`, `aliases (JSONB)`, `summary`, `attributes (JSONB)`, `confidence`, `status`, `created_at`, `updated_at`.
- `facts`: `id (UUID PK)`, `workspace_id (FK)`, `project_id (FK)`, `subject_entity_id (FK nullable)`, `topic`, `statement`, `fact_type`, `status` (`proposed|accepted|verified|disputed|rejected|superseded|retracted`), `confidence`, `valid_from`, `valid_to`, `transaction_at`, `superseded_by_id (FK self nullable)`, `metadata (JSONB)`, `created_at`, `updated_at`.
- `decisions`: `id (UUID PK)`, `workspace_id (FK)`, `project_id (FK)`, `title`, `topic`, `summary`, `rationale`, `alternatives (JSONB)`, `consequences (JSONB)`, `status` (`proposed|accepted|verified|disputed|rejected|superseded|retracted`), `decided_by`, `valid_from`, `valid_to`, `transaction_at`, `superseded_by_id (FK self nullable)`, `metadata (JSONB)`, `created_at`, `updated_at`.
- `relationships`: `id (UUID PK)`, `workspace_id (FK)`, `project_id (FK)`, `source_entity_id (FK)`, `target_entity_id (FK)`, `relation_type`, `description`, `confidence`, `status`, `valid_from`, `valid_to`, `transaction_at`, `superseded_by_id (FK self nullable)`, `metadata (JSONB)`, `created_at`.
- `knowledge_evidence`: `id (UUID PK)`, `workspace_id (FK)`, `project_id (FK)`, `knowledge_type` (`fact|decision|relationship|entity`), `knowledge_id (UUID)`, `chunk_id (FK nullable)`, `memory_event_id (FK nullable)`, `evidence_type` (`document_excerpt|agent_observation|manual_approval|code_reference`), `stance` (`supporting|contradicting`), `excerpt`, `confidence`, `created_at`.

### Episodic & State Memory
- `episodes`: `id (UUID PK)`, `workspace_id (FK)`, `project_id (FK)`, `session_key`, `agent_name`, `title`, `goal`, `summary`, `status` (`active|completed|abandoned`), `unfinished_tasks (JSONB)`, `started_at`, `ended_at`, `metadata (JSONB)`.
- `messages`: `id (UUID PK)`, `workspace_id (FK)`, `project_id (FK)`, `episode_id (FK)`, `seq_num`, `role`, `content`, `tool_calls (JSONB)`, `metadata (JSONB)`, `created_at`.
- `memory_events`: `id (UUID PK)`, `workspace_id (FK)`, `project_id (FK)`, `episode_id (FK nullable)`, `memory_type` (`episodic|semantic|decision|issue|task`), `operation` (`record|update|supersede|retract|stale_report`), `content`, `evidence (JSONB)`, `validation_status` (`pending|approved|rejected|consolidated`), `idempotency_key`, `submitted_by`, `metadata (JSONB)`, `created_at`.
- `memory_snapshots`: `id (UUID PK)`, `workspace_id (FK)`, `project_id (FK)`, `version_number`, `overview`, `architecture_summary`, `tech_stack (JSONB)`, `key_decisions (JSONB)`, `current_status`, `known_issues (JSONB)`, `active_work (JSONB)`, `dependencies (JSONB)`, `source_refs (JSONB)`, `is_current`, `created_at`.
- `context_snapshots`: `id (UUID PK)`, `workspace_id (FK)`, `project_id (FK)`, `memory_snapshot_id (FK nullable)`, `query_hash`, `assembled_payload (JSONB)`, `token_count`, `invalidated_at`, `created_at`.

### Operational Infrastructure
- `embedding_models`: `id (UUID PK)`, `provider`, `model_name`, `version`, `dimension`, `preprocessing_config (JSONB)`, `is_default`, `created_at`.
- `provider_configs`: `id (UUID PK)`, `workspace_id (FK nullable)`, `capability` (`embedding|reranking|extraction|summarization`), `provider_name`, `model_name`, `config (JSONB)`, `is_active`, `created_at`.
- `audit_logs`: `id (UUID PK)`, `workspace_id (FK nullable)`, `project_id (FK nullable)`, `actor_type` (`user|api_key|system`), `actor_id`, `action`, `resource_type`, `resource_id`, `request_id`, `details (JSONB)`, `created_at`.
- `retrieval_logs`: `id (UUID PK)`, `workspace_id (FK)`, `project_id (FK)`, `request_id`, `channel` (`rest|mcp|playground`), `query`, `query_plan (JSONB)`, `candidate_counts (JSONB)`, `stage_latencies_ms (JSONB)`, `total_latency_ms`, `tokens_returned`, `cited_chunk_ids (JSONB)`, `success`, `created_at`.
- `usage_records`: `id (UUID PK)`, `workspace_id (FK)`, `project_id (FK nullable)`, `metric_type`, `quantity`, `unit`, `estimated_cost_usd`, `metadata (JSONB)`, `recorded_at`.

## 3. Migrations Strategy
- Single authoritative Alembic migration history in `backend/migrations/`.
- `0001_initial_schema.py`: Creates all core tables, `vector` extension, GIN FTS indexes, HNSW vector index on `chunks.embedding`, composite tenant indexes, and PostgreSQL RLS policies (`ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY`).
- `0002_tasks`: Adds tracked tasks and entries.
- `0003_records_and_handover`: Adds memory title, task/model refs and 1024-dimensional vectors;
  task scope, refs, worker identity/activity and note author. Adds generated weighted text
  indexes to records, facts, decisions, episodes, tasks and entries, paired with project ids.
  Facts and decisions expose a generated `memory_event_id` from metadata to avoid duplicate
  retrieval and review of statements belonging to a whole record. Adds date/id/checksum and
  evidence indexes used by large projects.

Migration 0003 installs `btree_gin` and attempts to mark PostgreSQL's built-in text match
function `LEAKPROOF` so the planner can use FTS indexes through RLS. This is a database-wide
planner change and requires a superuser; a permissions warning leaves correctness intact
but may leave search slow. Review it with the database operator before deployment. Downgrade
does not reset that function flag or remove shared extensions. Use a disposable database to
test downgrade/upgrade; keep backups before deploying. Backfill old titles/vectors separately
with `infrastructure/scripts/backfill_records.py`, beginning with `--dry-run`.
