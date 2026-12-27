# Gnapak — Deployment Guide

## Refinement release: founder-operated steps

The integrated local rehearsal passed: API, MCP, the separate worker and a production console,
including queued ingestion, permissions, interruption recovery and backup/restore. See
[LOCAL_DEPLOYMENT_VALIDATION.md](LOCAL_DEPLOYMENT_VALIDATION.md) for evidence and repeat commands.
This was native processes with WSL services; Docker images and actual cloud infrastructure
were not tested. Deployment, live migrations and model downloads
require the founder's approval. Do not use test commands against a live database.

1. Back up the database and blob store; confirm the backup can be restored. Record the
   previous application revision and provider settings.
2. Review migration `0003_records_and_handover` with the database operator. It requires
   `btree_gin` and attempts a database-wide `LEAKPROOF` flag on the built-in text-match
   function so FTS indexes work through RLS. Run with appropriate migration rights. If the
   function change is refused, search stays correct but may be slow. Its downgrade leaves
   the function flag and shared extensions in place; it is not a complete operational rollback.
3. Apply `alembic upgrade head` during a coordinated release; deploy API, MCP, worker and
   console from the same revision. Use the runtime role for services, never the migration role.
4. Run `python infrastructure/scripts/backfill_records.py --dry-run`. Check the intended
   embedding provider, cost and dimension before running without `--dry-run`. The current
   vector columns are 1024-dimensional. Do not mix incompatible model vectors.
5. Check health, login, project brief, three ordinary questions, source reading, a file upload
   through the worker and approval of a disposable test record. Confirm a read-only key
   cannot write and an ordinary write key cannot approve or alter trusted knowledge.
6. Check logs and ingestion jobs. For application rollback, stop the new services and restore
   the prior revision/configuration with a schema-compatible plan. Restore backups if schema
   rollback would discard new records; do not improvise a destructive downgrade on live data.

Use `APP_ENV=production`, unique secrets, TLS, explicit origins and production storage.
The application rejects development secrets in production. Configure public URLs for the
actual deployment; example domains below are placeholders. Never publish `.env` or keys.
`GET /health` returns 200 only when database and Redis checks pass, otherwise 503; probes
must check the HTTP status (for example `curl -fsS`).

### Existing graph data

This release requires source-backed edges. Legacy edges without usable evidence are withheld
until repaired; fixing the extractor alone does not fill an older project's missing links.
After backing up and obtaining approval for the target database, preview one project:

```bash
python infrastructure/scripts/rebuild_graph.py --project-id <project-uuid>
python infrastructure/scripts/rebuild_graph.py --project-id <project-uuid> --apply
```

The first command is a dry run. `--apply` runs a transaction under the project's write lock,
rebuilds source evidence from current records/file passages, retires unsupported generated
links, redirects duplicate service aliases (including derived fact subjects and link endpoints),
and invalidates the cached project snapshot. It preserves source text/status/approvals and
rejected links, and makes no model/API calls. Old alias ids remain readable. Run it again to
refresh the same projection; no schema migration is needed for the graph changes.
Confirm the configured development/test/production URL before either command. This session
ran it only on a local development copy. No live graph was repaired or deployed.

## One Ubuntu server behind a Cloudflare Tunnel

Follow [lightsail-setup.md](lightsail-setup.md). Service files and the settings template are in
`infrastructure/deploy/`.

## Containerized Topology (`docker-compose.yml`)

Compose's database passwords and published ports are local-development defaults, not a
production configuration. The console image now runs a production build. Set its public URLs
as **build arguments** through `NEXT_PUBLIC_API_URL` and `NEXT_PUBLIC_MCP_URL` before building;
changing only runtime environment variables does not change browser JavaScript. For the
single-domain route use an empty API URL and that domain's `/mcp` URL. Rebuild when they change.
Docker was unavailable during this rehearsal; validate image builds/startup before choosing
this topology for a release.

Services:
- `postgres` (`pgvector/pgvector:pg17`) + `infrastructure/docker/postgres-init.sql`
- `redis` (`redis:7-alpine`)
- `api` (FastAPI on `:8000`)
- `mcp-server` (Streamable HTTP MCP on `:8001`)
- `migrate` (one-shot `alembic upgrade head`, runs before the services below)
- `ingestion-worker` (Dramatiq)
- `web` (Next.js dashboard on `:3000`)

## Cloud Production Notes (AWS + Cloudflare)
1. **Database**: Amazon RDS PostgreSQL 17+ with `pgvector` extension enabled; separate migration credentials (`gnapak_admin`) and `NOBYPASSRLS` runtime role (`gnapak_app`).
2. **Storage**: Set `STORAGE_BACKEND=s3`, `S3_BUCKET_NAME`, `S3_REGION`, and IAM role/credentials for presigned PUT/GET URLs.
3. **Edge & DNS**: Route `api.contextengine.com` and `app.contextengine.com` behind Cloudflare TLS/WAF; add your public MCP origin/host to `ALLOWED_ORIGINS` and `MCP_PUBLIC_URL`.
4. **Migrations**: Run `alembic upgrade head` before rolling new `api` / `worker` containers.
5. **Embeddings & Reranking**: Configure `EMBEDDING_PROVIDER=sentence_transformers` (`BAAI/bge-m3`) or `openai_compatible`, and `RERANKER_PROVIDER=cross_encoder` (`BAAI/bge-reranker-v2-m3`) or `jina`.
