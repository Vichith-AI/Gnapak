# Local deployment validation — 2026-12-27

The release rehearsal passed with API, authenticated Streamable HTTP MCP, the separate
Dramatiq ingestion worker and a production-built console running together. This was a
native-process run on Windows with PostgreSQL and Redis in WSL Ubuntu, not a live deployment.
The local-only proxy reproduced the documented single-domain tunnel path routing.

The database and migration/runtime roles were newly created for this rehearsal. The runtime
role had no superuser, create-database, create-role, schema-create or RLS-bypass privilege.
Redis ran separately on port 6387 with persistence disabled. Blob storage was an isolated
local directory. Production settings used generated secrets, registration disabled, explicit
local origins, heuristic extraction, hash embeddings and lexical reranking. No cloud/model
requests were made, and no existing development, private-copy or live records were repaired.

## Results

| Check | Result |
|---|---|
| Fresh database, migration 0001 → 0003 using a non-superuser owner | Passed after correcting the duplicate index names below |
| Fresh-install regression, downgrade to 0002, upgrade to head | Passed; original single-column indexes survive |
| API health, login, brief, source reading and closed registration | Passed over real HTTP |
| Three file uploads through Redis and the independent worker | Completed; no direct ingestion-function calls |
| Local presigned upload and processing | Completed using the configured public origin |
| File version 2 and graph lifecycle | Replacement's R2 edge visible; previous version's S3 edge withheld |
| Official MCP client over the same-origin proxy | Initialize, tool listing, write, three questions and source opening passed |
| Permissions | Read-only MCP write denied; ordinary writer cannot approve or retract approved knowledge; human approval and key revocation passed |
| Production console | Login, worker-produced files, file edit → Ready/version 3 without reload, and MCP connection list checked |
| Phone console at 375×812 | Updated file readable, navigation works; page width 366px, no browser errors/warnings |
| Worker stopped/restarted | Upload stayed queued while stopped and completed after restart |
| Actual isolated-database outage | Health returned HTTP 503 with database error, then HTTP 200 after access was restored |
| Runtime database role | Unscoped project query returned no tenant rows; elevated privileges absent |
| Backup/restore | `pg_dump`/`pg_restore` reproduced all 30 table counts and saved-record hashes; copied blob hashes match; separate restored API served login/projects/file text with runtime role |
| Full regression suite | **67 passed**, one existing PyMuPDF warning, 145.89 seconds |
| Console build and TypeScript | Production build generated all 16 pages; web typecheck passed |

## Issues corrected

- Migration 0003 attempted to create composite indexes with names already created by 0001
  (`ix_memory_events_project_id` and `ix_chunks_project_id`). A truly fresh install failed.
  The composite indexes now use `project_record` names, and downgrade preserves the originals.
  The new regression runs the entire migration chain on a disposable local database.
- `/health` returned HTTP 200 even when its database or Redis check failed. It now returns
  HTTP 503 when degraded, so health probes can refuse readiness. Both dependency failures
  are covered by regressions; a real local database interruption also verified recovery.
- The console container started `next dev`. Its Dockerfile now installs from the lockfile,
  builds once with explicit public URL build arguments and starts the production console as
  a non-root user. TypeScript remains installed because `next.config.ts` needs it at startup.
  Compose waits for API health before starting the console. Image builds were **not run**:
  Docker is not installed on this machine. Native production build/start was exercised.
- Build contexts exclude local environment files, generated output, caches and logs.

## Repeat the combined-stack smoke check

Use only a disposable local database/storage and separate Redis instance. Do not point these
checks at live data through a localhost tunnel. The smoke script creates invented projects,
files, records and scoped keys, approves one test record, and revokes a test key; it leaves
the invented data available for inspection.

1. Provision the disposable database, extensions and limited roles as in the deployment
   guide, then migrate it to head. Use unique secrets and `APP_ENV=production`, `DEBUG=false`,
   `ALLOW_REGISTRATION=false`, `STORAGE_BACKEND=local`, `EMBEDDING_PROVIDER=hash_fallback`,
   `RERANKER_PROVIDER=lexical_fallback`, `LLM_PROVIDER=heuristic`. Set an isolated storage path
   and Redis URL. Runtime processes get only runtime credentials.
2. Use `WEB_URL=http://localhost:3111`, `API_BASE_URL=http://localhost:3111`,
   `MCP_PUBLIC_URL=http://localhost:3111/mcp`, and `ALLOWED_ORIGINS='["http://localhost:3111"]'`.
   Leave `CLIENT_IP_HEADER` unset. Create a disposable account with the account script.
3. Start the API on 8110, MCP on 8111, and the worker with
   `python -m apps.workers.run --queues ingestion --threads 2`. Build the console with
   `NEXT_PUBLIC_API_URL=` and `NEXT_PUBLIC_MCP_URL=http://localhost:3111/mcp`, then start
   it with `npm run start -- -H 127.0.0.1 -p 3110`.
4. Start `python infrastructure/scripts/local_validation_proxy.py`. This helper binds only
   loopback and forwards the documented paths; it is not a production proxy.
5. Set `STACK_VALIDATION_PASSWORD` to the disposable account password, then run:

   ```bash
   python infrastructure/scripts/smoke_stack.py --email local-stack@example.com
   ```

The script refuses non-loopback origins, checks the running services over HTTP/MCP and polls
worker jobs for completion. It never invokes ingestion directly. Restore checks and process
interruptions above were separate operator rehearsals against only the new local resources.

## Release boundary

Local application integration has passed. Actual-server validation still must confirm TLS,
tunnel routes, service sandbox/limits, backups, S3/IAM/CORS and the chosen model/provider
credentials and dimension. Docker images were not built. Real model quality, production load
and an independent security audit remain unverified. These are not claims that cloud resources
were tested or that heuristic extraction is always correct.

Migration 0003 still attempts the database-wide text-match LEAKPROOF flag. A limited owner can
complete migration without setting it; search remains correct but may be slower. Review the
flag with the database operator rather than giving runtime services elevated credentials.
See [deployment.md](deployment.md) for the release/rollback and approved legacy repair steps.
No deployment, live migration/repair, live account change, paid service or model download occurred.
