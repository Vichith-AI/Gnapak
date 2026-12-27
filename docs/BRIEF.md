# Gnapak in brief

Gnapak is shared project memory for AI agents and people. Records, files, decisions and
unfinished tasks survive a session. A new agent reads the project brief, resumes the task,
asks questions, and leaves progress and a handover for the next one.

## What it does

- Keeps a saved record whole, with a title, source evidence, status and optional task link.
- Searches records, files and tasks using PostgreSQL text search and optional embeddings.
  Relevance comes first. A weak match says there is no clear answer.
- Returns short layered answers: the best record, then passages, then titles to open by id.
- Gives each project a brief with rules, active work, decisions, issues and a contents list.
- Tracks task scope, files/branches/commits, worker activity, steps, blockers and handover.
- Lets people read whole records and files, correct text and bulk approve or reject knowledge.
  File-extracted statements appear in Review too. Agents' writes remain pending until reviewed.
- Exposes 15 MCP tools, REST, Python and TypeScript clients, and the console.

The console has Home, Knowledge (Records, Files, Sessions), Review, Tasks, Ask, Map and
Settings (Projects, Agents, People, Usage, Account). Old page addresses redirect.
Only people with write permission or admin keys can approve knowledge. A stale report does
not let an ordinary write key change a trusted record. Approval is a human review signal,
not a guarantee that the text is true.

## Run locally

Use Python 3.12+, PostgreSQL with pgvector and Redis. Configure `.env` from `.env.example`;
keep development and test databases separate. Never point the test URLs at data you need:
the test fixture truncates its database. Run tests sequentially.

```bash
pip install -e ".[dev]"
alembic upgrade head
uvicorn apps.api.main:app --host 127.0.0.1 --port 8000
uvicorn apps.mcp.server:app --host 127.0.0.1 --port 8001
python -m apps.workers.run --queues ingestion
npm --prefix apps/web ci
npm --prefix apps/web run dev
```

Use `EMBEDDING_PROVIDER=hash_fallback` and `RERANKER_PROVIDER=lexical_fallback` for a small
local trial without model downloads or paid calls. These match words, not meaning. Real
local models require the `local-models` extra and separate disk/RAM capacity. Hosted models
can incur charges. Uploads need a running worker; the console polls files while they are read.

Create a key under Settings > Agents and copy the completed connection command. Server
instructions tell agents to use context and tracked tasks, but clients still have to follow
them. Read [mcp.md](mcp.md) and [api.md](api.md) for the workflow and fields.

## Evidence and limits

The refinement baseline was newly checked at 52 passing tests. The graph continuation adds
source/lifecycle, alias, repair and model-grounding regressions; current verification is in the plan. The question sets are separate from that suite. At a requested
1,500 tokens, the rerun on this branch found the correct record first on 90.5% of 42 invented
questions and 76.8% of 56 private questions. Held-out halves scored 95.2% and 71.4%.
Both sets correctly reported no clear answer on all six unanswerable questions. There were
three false unknowns in the sample and two in the private set. Median reply sizes were
138 and 609 tokens. Private records and exact questions are never committed.

With 30,000 additional invented records: 81% first, 90.5% top three, 4/6 correct unknowns,
median search about 200 ms. The project brief improved from 668 to 439 ms in this session.
These are local measurements using word matching and test vectors, not production model
quality or a concurrency benchmark. The private set is small; no claim of superiority over
another product is supported. The old repository file-search benchmark is historical and
has not been rerun after this refinement. See [REFINEMENT_PLAN.md](REFINEMENT_PLAN.md) for
before/after numbers, browser coverage and remaining gaps, and
[SEARCH_COMPARISON.md](SEARCH_COMPARISON.md) for tool/product research.

```bash
python -m pytest -q
python scripts/evaluate_recall.py
python scripts/evaluate_scale.py --records 30000
npm --prefix apps/web run build
```

Known limits: real embedding/reranking/LLM quality remains unmeasured; conflict checks are
wording rules; graph matching uses conservative explicit-clause rules and can miss paraphrases. There is no full
as-of-date reconstruction, email verification, password reset or per-account usage quota.
Older records may have no recorded author. RLS protects against missing filters, not a
compromised application role. Tests cover authorization but are not an independent security
assessment. There is no automated console suite. The integrated native local release rehearsal,
queue recovery and backup/restore passed; see [LOCAL_DEPLOYMENT_VALIDATION.md](LOCAL_DEPLOYMENT_VALIDATION.md).
Docker image builds and actual-server infrastructure remain unverified. Nothing has been deployed.

Before deployment, back up the database, review migration 0003's superuser/planner changes,
backfill titles/vectors with the intended provider, rebuild older graph projections, deploy all
processes together, and run
the checks in [deployment.md](deployment.md). The founder controls deployment and live data.
