# Gnapak — Deployment Guide

## One Ubuntu server behind a Cloudflare Tunnel

Follow [lightsail-setup.md](lightsail-setup.md). Service files and the settings template are in
`infrastructure/deploy/`.

## Containerized Topology (`docker-compose.yml`)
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
