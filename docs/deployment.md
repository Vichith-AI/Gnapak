# Gnapak — Deployment Guide

## One Ubuntu server behind a Cloudflare Tunnel

Web, API and MCP share one hostname (`gnapak.vichith.in` below). Nothing listens publicly; the
tunnel is the only way in. Files live in `infrastructure/deploy/`. These steps have **not** been run
on a real server yet.

### 1. Tunnel routes

Routes match top to bottom, so the path routes go **above** the existing catch-all for the hostname.

| Order | Hostname | Path | Service |
|---|---|---|---|
| 1 | gnapak.vichith.in | `^/v1(/.*)?$` | `http://127.0.0.1:8000` |
| 2 | gnapak.vichith.in | `^/health$` | `http://127.0.0.1:8000` |
| 3 | gnapak.vichith.in | `^/(mcp\|\.well-known)(/.*)?$` | `http://127.0.0.1:8001` |
| 4 | gnapak.vichith.in | (empty) | `http://127.0.0.1:3001` |

`127.0.0.1` means the machine running the tunnel connector. To host Gnapak on a different server,
give that server its own tunnel and move the hostname to it.

### 2. Server

```bash
sudo apt update
sudo apt install -y postgresql postgresql-common redis-server python3-venv python3-dev build-essential git
sudo apt install -y postgresql-$(ls /usr/lib/postgresql | sort -n | tail -1)-pgvector
sudo useradd --system --create-home --home-dir /opt/gnapak --shell /usr/sbin/nologin gnapak
sudo -u gnapak git clone https://github.com/Vichith-AI/Gnapak.git /opt/gnapak/src
sudo cp -a /opt/gnapak/src/. /opt/gnapak/ && sudo rm -rf /opt/gnapak/src
```

Node 20 or later is needed for the web console.

Create the database. Run `openssl rand -hex 24` twice and use the results as the two passwords:

```bash
sudo -u postgres psql <<'SQL'
CREATE ROLE gnapak_admin LOGIN PASSWORD 'ADMIN_PASSWORD';
CREATE ROLE gnapak_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD 'APP_PASSWORD';
CREATE DATABASE gnapak OWNER gnapak_admin;
\c gnapak
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;
GRANT USAGE ON SCHEMA public TO gnapak_app;
ALTER DEFAULT PRIVILEGES FOR ROLE gnapak_admin IN SCHEMA public GRANT ALL ON TABLES TO gnapak_app;
ALTER DEFAULT PRIVILEGES FOR ROLE gnapak_admin IN SCHEMA public GRANT ALL ON SEQUENCES TO gnapak_app;
SQL
```

### 3. Application

```bash
sudo install -m 600 infrastructure/deploy/gnapak.env.example /etc/gnapak.env
sudoedit /etc/gnapak.env
sudo -u gnapak python3 -m venv .venv
sudo -u gnapak .venv/bin/pip install .
sudo bash -c 'set -a; . /etc/gnapak.env; .venv/bin/alembic upgrade head'
cd apps/web
sudo -u gnapak npm ci
sudo -u gnapak env NEXT_PUBLIC_API_URL= NEXT_PUBLIC_MCP_URL=https://gnapak.vichith.in/mcp npm run build
cd ../..
sudo cp infrastructure/deploy/*.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now gnapak-api gnapak-mcp gnapak-worker gnapak-web
curl https://gnapak.vichith.in/health
```

Run these from `/opt/gnapak`. Python 3.12 or later is required (Ubuntu 24.04 or newer).

### 4. Accounts

Sign up in the browser, then set `ALLOW_REGISTRATION=false` and restart `gnapak-api`. Add later
users with:

```bash
sudo bash -c 'set -a; . /etc/gnapak.env; .venv/bin/python -m infrastructure.scripts.create_account person@example.com "Full Name"'
```

### 5. Backups

The database is the memory itself. Schedule a daily `pg_dump` to S3:

```bash
sudo -u postgres pg_dump -Fc gnapak | aws s3 cp - s3://YOUR_BUCKET/backups/gnapak-$(date +%F).dump
```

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
