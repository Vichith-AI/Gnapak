# Gnapak in brief

Gnapak is a shared memory service for AI agents. You give it documents, code and notes from agent
sessions; any agent can then ask it questions and write back what it learned.

## How it works

```
 documents, code ──► API ──► Redis queue ──► worker: parse → chunk → embed → extract
                                                       │
 agent memory ──► API / MCP ───────────────────────────┤
                                                       ▼
                         PostgreSQL + pgvector: chunks, facts, decisions,
                         graph, sessions, project snapshot, audit log
                                                       │
 agent question ──► plan → 6 searches → merge → rerank → trim to token budget ──► answer + sources
```

**Writing knowledge**

- A document is split into sections and chunks. Each chunk gets a vector and a keyword index.
- Facts, decisions and relationships are pulled from the text. With the default rule-based extractor
  this works on prose only; source code is searchable but produces no facts.
- Uploading a new version keeps the old one searchable until the new one is indexed, then retires
  statements the new version no longer makes. Deleting a document withdraws them.
- Agents record memories as *proposed*. Only a person, or an admin key, can approve or verify them,
  or change something already approved.
- A statement that looks like it contradicts another is flagged. This is a word-overlap rule, not
  reasoning, so expect both misses and false alarms.

**Reading knowledge**

- Six searches run: meaning (vectors), keywords, facts and decisions over time, graph neighbours,
  past sessions and, for some questions, the project snapshot.
- Results are merged, re-scored and cut to the token budget, with a source for each item.

**Long tasks:** an agent creates a task with a goal and steps, logs progress, decisions and blockers
as it works, and a later session calls `resume_task` to get the next step and what led there.

**Explore:** the console searches facts, decisions, documents, notes, sessions and tasks together,
ranked, with linked entities. You can edit, verify, mark stale or remove what is wrong. Correcting a
fact does not rewrite the document it came from; edit the document too.

**Ways in:** MCP over HTTP (15 tools such as `search_context` and `resume_task`), a REST API,
Python and TypeScript clients, and a web console.

**Access:** each account gets its own workspace, and an agent sees only what its API key's workspace
holds. Keys can be limited to one project and to read, write or admin.

## What it needs

| Need | Detail |
|---|---|
| Python 3.12+ | tested on 3.13 |
| PostgreSQL with `pgvector` | tested on 18.7; needs the `gnapak_admin` and `gnapak_app` roles (`infrastructure/docker/postgres-init.sql`) |
| Redis | queue and rate limits; tested on 8.0 |
| Ingestion worker | without it, uploads stay `queued` |
| Node.js | web console only; tested on 24 |
| Embedding and reranking models | default `BAAI/bge-m3` and `BAAI/bge-reranker-v2-m3`, several GB downloaded on first use; a GPU helps. Or an OpenAI-compatible API, or Jina for reranking |
| An LLM (optional) | `LLM_PROVIDER=openai_compatible` for better fact extraction than the rules |

### Run it locally

```bash
cp .env.example .env
pip install -e ".[dev,local-models]"
alembic upgrade head
uvicorn apps.api.main:app --port 8000
uvicorn apps.mcp.server:app --port 8001
python -m apps.workers.run --queues ingestion
cd apps/web && npm install && npm run dev
```

To try it without downloading models, set `EMBEDDING_PROVIDER=hash_fallback` and
`RERANKER_PROVIDER=lexical_fallback`. These match words, not meaning.

`docker compose up` runs the same stack, including migrations. **It has not been tested**: Docker was
not available where this was built.

### Connect an agent

Create an API key in the console (MCP page), then, for Claude Code:

```bash
claude mcp add --transport http gnapak http://localhost:8001/mcp --header "Authorization: Bearer ctx_live_..."
```

Then tell the agent, in its instructions file, to search Gnapak at the start of a task and record
decisions and unfinished work at the end. It will not do this reliably unprompted.

### Before real users

Set `APP_ENV=production` (it refuses the development secrets and database passwords), put TLS in
front, use S3 storage, and set `ALLOWED_ORIGINS` and `MCP_PUBLIC_URL`.

## Will it help agents retrieve context?

**For memory across sessions and agents: yes, in function.** Decisions, unfinished tasks and earlier
findings survive the session and another agent can read them. An automated test does this with
separate MCP sessions. Whether real agents then make better decisions has not been measured.

**For finding things in a codebase the agent can already read: no, not as tested.** This repository
was indexed through the real API and worker, then asked 20 questions:

| Correct file ranked in | top 1 | top 3 | top 5 | top 10 |
|---|---|---|---|---|
| Gnapak | 5/20 | 11/20 | 11/20 | 12/20 |
| Plain keyword ranking | 8/20 | 13/20 | 15/20 | 17/20 |

An earlier run on 83 files (before the task and explorer code) had the two level at 14/20 in the top
five. With 92 files Gnapak fell behind. Reproduce with `python scripts/benchmark_repo.py`.

Read these numbers with care:

- They use the word-matching stand-ins, **not the real models**. Meaning-based search is the main
  reason to expect better than keyword ranking, and it has not been tried.
- The questions were written by the same author as the fixes, and ranking was improved after a first
  run (11/20 in the top 5).
- Answers averaged close to the 4,000-token budget, while the file that held the answer was typically
  about 1,700 tokens. Ask for less with `max_tokens`.
- Retrieval never says "I don't know": an unanswerable question still returns the closest material.

The separate 100-question test on 8 small documents finds the right file and fact 89 times out of 92.
That corpus is small enough for an agent to read whole, so it guards against regressions and does not
show usefulness.

**Verdict:** worth using as shared project memory. Use grep for code search until Gnapak has been
measured with real embeddings.

## Server size

Measured on Windows after indexing 92 files, with the stand-in models: API 132 MB, MCP server
100 MB, worker 241 MB, web 92 MB, Redis 15 MB, PostgreSQL about 200 MB or less. Allow about 1 GB
with headroom; Linux figures will differ. With hosted embeddings this fits beside another app on an
8 GB server. Local BGE models need several GB more. Setup steps are in [deployment.md](deployment.md).

## Known gaps

- Real embedding, reranking and LLM providers are untested.
- No "what was true on date X" query; history is shown, not reconstructed.
- Graph entities from a deleted document remain, without their relationships.
- Row-level security guards against a missing filter, not against SQL injection or a compromised
  server: the application role can switch the bypass on itself.
- Memory and document writes in one project wait for each other, which will be slow with an LLM
  extractor.
- No email verification, password reset, token refresh or per-account usage limits.
- No CI pipeline. The server setup in `deployment.md` has not been run on a real server.
