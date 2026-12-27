# Refinement plan

What is weak in Gnapak today, the proof, the fix, and the order. Written 2026-12-26 against `175c51f`.

Current review: [draft PR #1](https://github.com/Vichith-AI/Gnapak/pull/1), branch
`refine/knowledge-and-handover`. Local release checks: 67 tests pass, production build and web
TypeScript checks pass, npm production audit is clean. See the final continuation section
for current evidence and limits; earlier handoff sections are historical. Nothing deployed.

This repository is public, so nothing here quotes a real record. Two question sets are used:

- **Private set**: 56 plain questions about a real project with 32 records, plus 6 questions it cannot answer. Only totals are written down.
- **Sample set**: an invented ferry-booking company in `tests/evaluation/recall`, 42 questions plus 6 without an answer. Anyone can rerun it with `python scripts/evaluate_recall.py`.

Half of each set is for tuning. The other half is only for checking that the tuning was not a trick.

## Scores

| Measure (asking for at most 1,500 tokens) | Private, before | Sample, before | Private, after | Sample, after |
|---|---|---|---|---|
| Right record first | 23% | 36% | 77% | 90% |
| Right record in the top 3 | 43% | 79% | 84% | 98% |
| Right record first, held-out half | 21% | 29% | 71% | 95% |
| Says "not known" when it is not | 0 of 6 | 0 of 6 | 6 of 6 | 6 of 6 |
| Wrongly says "not known" | 0 of 56 | 0 of 42 | 2 of 56 | 3 of 42 |
| Median answer length, tokens | 5,876 | 3,792 | 614 | 141 |
| Longest answer, tokens | 8,002 | 6,285 | 1,319 | 859 |
| Tokens returned by saving every record | 63,914 | 3,163 | 4,076 | 2,232 |
| Median time to answer | 60 ms | 48 ms | 142 ms | 98 ms |

## Order of work

1. Search and stored records. Nothing else matters if the right record is not first.
2. Short answers and errors that say what to do.
3. The project brief and task handover.
4. Speed with thousands of records.
5. Very large context: tens of thousands of records, measured. Then open-source tools and similar products
   (added by the founder on 2026-12-26): a tool goes in only if its licence allows commercial use and it
   beats what is there on the question sets above.
6. The console: new layout, reading, bulk review.
7. Projects, keys, connecting an agent, first run.
8. Security check, tests, docs, deploy steps.

## What is weak, and the fix

### Writing knowledge
| Weak | Proof | Fix |
|---|---|---|
| Records are cut into single sentences | 32 records became 209 "facts"; headings and questions are among them | The record stays whole and is what search returns. A record with one statement makes one fact |
| Decisions lose their title, reason and date | Titles are the first 180 characters, the reason is always the same filler sentence, `valid_from` is the save time | Read title, reason ("Why:", "because", "The reason is") and date from the text |
| False conflicts | Any two sentences that share enough words are "in conflict" | Flag only the same subject with a different value, or the same words with the opposite meaning |
| The save answer is huge | One save returns up to thousands of tokens | Return the id, title, status and real conflicts |

### Finding knowledge
| Weak | Proof | Fix |
|---|---|---|
| Records have no index | `memory_events`, `facts` and `decisions` have no vector or text index and are matched with `ILIKE`, newest first | A weighted text index and an embedding on each record (migration `0003`) |
| Common words win | "the project's own name" counts as much as a rare word | Weight words by how rare they are in the project |
| Status beats relevance | Items are sorted by approval before relevance | Relevance leads; approval and age only break ties |
| Never says "I do not know" | 0 of 12 | Report match strength; say when nothing fits |
| Tasks cannot be found by search | There is no task channel | Search tasks too |

### Answers to agents
| Weak | Proof | Fix |
|---|---|---|
| Too long | Asking for 1,500 tokens returns a median of 5,876 | Count the whole reply; best record in full, the next as passages, the rest as titles |
| The same text up to five times | It appears as answer, fact, decision, memory and citation | One ranked list |
| Errors say nothing | Every failure is "Error executing tool" | Each error says what was wrong and what to do |
| `report_stale_context` refuses the id that `record_memory` returns | It only knows fact and decision ids | Accept any record id, long or short |
| `get_source_content` returns raw bytes for PDF files | It decodes the stored file | Return the parsed text; open records in full |

### Project context and tasks
| Weak | Proof | Fix |
|---|---|---|
| `get_project_context` lists the last eight sentences saved | It never reads tasks | A real brief: what this is, rules, work in progress, decisions, open issues, a table of contents |
| No scope, files or branch on a task | They have to be typed into the goal | Separate fields |
| Nobody can see who is working | `created_by` is an internal id | The agent's name and last activity; a warning when two agents meet; "stale" after three days |
| Decisions are not linked to work | No link | `task_id` when saving |

### Trust
| Weak | Proof | Fix |
|---|---|---|
| A write key can undo a person's approval in two calls | Report a verified record as stale, then reject it: the reviewer check only looks at the current status | Remember that it was trusted and keep asking for a reviewer |
| A write key's replacement text is stored as approved | Replacing a pending record stamps the new one approved | It starts as pending |
| An old Next.js version with known critical holes | `npm audit` | Update within version 15 |

### The console, looked at page by page at 1440 and 375 pixels
| Page | Weak | Fix |
|---|---|---|
| All | When the sign-in expires, every number silently becomes 0 | Go back to the sign-in page and say why |
| Navigation | 12 pages; Explore, Knowledge, Memory and Playground overlap | Home, Knowledge, Review, Tasks, Map, Ask, and one Settings group |
| Home | A slogan and eight counters | The project brief: what to do next, who is working, what waits for review |
| Explore | Sentence fragments with five buttons each | Whole records in a list, with a reading pane |
| Memory | One-by-one buttons; 25,248 pixels tall on a phone; first 100 only | A review inbox with select-all, approve and reject |
| Knowledge | "Enqueued asynchronously via Redis/Dramatiq", "hierarchical chunks" | Files inside Knowledge, in plain words |
| Tasks | The create form is always on top; no scope, owner or age | A list first, with who, when, next step and stale marks |
| Graph | 12 loose dots and 2 lines, one of them wrong | Only real links; click through to the records |
| Projects | A machine snapshot in monospaced text | Name, description, counts, open |
| Workspaces | "Tenant isolation boundaries", "RBAC" | People and roles in plain words |
| Connect | Permissions typed by hand as `read,write,mcp`; the key is not put into the command | Choose read, or read and write; copy a finished command |
| Analytics | Little to read and no failed questions | Questions asked, and the ones with no answer |
| Account | Points to a page that no longer exists | Plain text and a link |

### Scale
| Weak | Proof | Fix |
|---|---|---|
| Every save loads every active fact | `record_memory` reads the whole table | Compare with a few likely candidates |
| Lists have no pages | Fixed limits of 50 to 200 | Paged lists |
| Not measured | No test beyond a few dozen records | A test with thousands of records and a time limit |

## Where the work stands

Handover written 2026-12-26. Everything is on the branch `refine/knowledge-and-handover`, on one computer only:
not pushed, no pull request, nothing deployed, no live database changed.

### The goal

An agent that has never seen a project asks plain questions and gets the right record first, in a short answer.
It can take over another agent's task without help. A person can find, read, check and approve knowledge easily
in the console. All tests pass, the docs match, and the founder has this plan, the scores before and after, what
is still weak, and the deploy steps.

The "after" scores and the full test run (52 passed) are from this branch at `06ffb26`. Both use the built-in word
search and test vectors, not a real meaning model.

### Built

| Part | State | Commits |
|---|---|---|
| Search by whole record, says when it does not know | Built, tested | `1d351f7` |
| Whole records, titles, dates, reasons, no false conflicts, short answers, clear tool errors | Built, tested | `fae764f` |
| Project brief, task scope, refs, worker, stale warning, handover, bulk review in the API | Built, tested | `fae764f` |
| Two holes closed: a write key could get round approval by flagging, or by replacing | Built, tested | `fae764f` |
| Search in very large projects, migration `0003` | Built; its downgrade was not run in the final form | `a787b08` |
| Next.js 15.5.31 | Built; production build passes, `npm audit` is clean | `6744c34` |
| Files held by a worker that died return to the queue | Seen working by hand, no automatic test | `fa98a36` |
| Written titles survive a correction; Python and TypeScript clients cover briefs, review and tasks | Tested, except that the TypeScript client is only type-checked | `8ee8038` |
| Console redesign: Home, Knowledge, Review, Tasks, Ask, Map, Settings | Built, see below | `06ffb26` |

Large test, 30,000 invented records, words only: right record first 81%, in the top 3 86%, says "not known" 4 of 6.
Median search 440 ms before the index work and 174 ms after. Saving a record 1,078 ms before, 200 to 242 ms after.
Search by meaning found all of the true ten nearest at 1,500, 6,000 and 12,000 vectors.

### Checked in the browser

Every page except Account at 1440 pixels; Home, Knowledge, Review, Connect an agent and the menu at 375 pixels.
Flows: make a project, report, correct, approve four at once, make a key, tick a step, add a note, quick search,
expired sign-in, upload and read a file.

### Not checked at the previous handover (see latest verification below)

- Tasks, Ask, Map, People, Usage, Account, file reader and dialogs at 375 pixels.
- Adding a person, changing a role, renaming, editing and deleting a project, revoking a key, changing the password.
- Editing and deleting a file, the title field in "Correct", making a task, the Sessions tab with content.
- What a viewer (read only) sees; the sign-in page for agents (`/oauth/authorize`) with the new styles.
- Keyboard use and contrast. There are no automatic console tests.

### Still to build at the previous handover (see latest verification below)

1. The project brief takes about 0.6 s with 30,000 records; it is the slowest page.
2. A sentence taken from a file is stored as waiting for review, but the Review page lists saved records only
   (`review_queue` in `backend/modules/library/service.py`). List it there, or stop calling it waiting.
3. The conflict check misses "stored as X, never as Y" against "stored as Y, never as X".
4. Older records show no author.
5. Write up the comparison with similar products and the check of open-source tools. So far no new search engine
   is needed. A small embedding model with a commercial licence is the likeliest gain; trying one needs the
   founder's yes to the download.
6. A last security check of everything touched, from outside the account and with each kind of key.
7. Docs still describe the old state: `mcp.md`, `api.md`, `architecture.md`, `database.md`, `deployment.md`,
   `BRIEF.md`, `IMPLEMENTATION_STATUS.md`, `README.md`.
8. Later, at the founder's word: rebuild the map. Its links are weak and some are wrong. The founder's two test
   cases are in the Gnapak task.

### Deploy steps, for the founder to run once the work is reviewed

1. Back up the database.
2. Run migration `0003` as a database superuser. It adds the `btree_gin` extension and marks one built-in text
   search function as safe; without superuser rights it only warns, and search stays slow in large projects.
3. Deploy the API, MCP server, worker and console together.
4. Run `python infrastructure/scripts/backfill_records.py --dry-run`, then without `--dry-run`. It fills missing
   titles and vectors and uses the embedding provider set in the environment, which may be a paid one.
5. Ask three plain questions on the Ask page and approve one record on the Review page.

### Handoff — baseline check, 2026-12-26

- Resumed the clean local branch at `cec0057`; read the plan and private handover. No product code was changed.
- Ran the console production build again: Next.js compiled, type-checked and generated all 16 static pages.
- The Python test run initially could not download the tokenizer. Reusing the existing Windows tokenizer cache
  (`TIKTOKEN_CACHE_DIR` pointing to the normal user's `Temp/data-gym-cache`) resolved that error.
- Confirmed that the configured development and test databases are local and separate, and Redis is local.
  The second test run stopped at the first database setup with Windows connection error 121. The previous
  52-pass result is historical, not newly confirmed.
- Both the API and built console started, but loopback requests could not reach them from the execution environment.
  PostgreSQL and Redis were likewise unreachable. WSL calls return `Wsl/E_ACCESSDENIED`.
- No Gnapak MCP connector was available, so the live task could not be resumed, ticked or given a handoff note.
  Nothing was changed in the live project or database, deployed, or pushed.
- The sandbox also denied creation of `.git/index.lock`, so this handoff addition is an uncommitted change
  in `docs/REFINEMENT_PLAN.md`; no other tracked files changed.
- Resume at step 1: make the existing local WSL PostgreSQL and Redis services and loopback networking accessible,
  rerun the full suite, and verify the local app. Only then begin the unchecked console flows. All remaining
  implementation, security, documentation, score and pull-request work above is still pending.

### Access recheck — 2026-12-26

- The founder confirmed both WSL services are running and reachable from ordinary Windows. The agent's shell
  still timed out connecting to `127.0.0.1:5432` and `127.0.0.1:6379` (three seconds each).
- `wsl -d Ubuntu -- true` still returned `Wsl/E_ACCESSDENIED`. `git add -- docs/REFINEMENT_PLAN.md` still failed
  to create `.git/index.lock` with permission denied. No commit was made, and the full test run remains blocked.
- The Gnapak MCP connector is now available. Resumed the existing task (10/18 steps done) and left a handoff note.
  No step was marked done and no live knowledge records were modified.

### Full-access continuation — 2026-12-26

Access is restored. TCP connections to `127.0.0.1:5432` and `:6379` worked; `wsl -d Ubuntu -- true`
exited successfully. The waiting handoff was committed as `5c433f8`. The baseline suite matched
the expected **52 passed**, one PyMuPDF deprecation warning, in 144.33 seconds.

Completed since that handover:

- `c16276d`: Review includes independent file-extracted facts and decisions, source reading,
  stale-report flags, filters, database pagination and matching brief counts. Statements belonging
  to a saved record are not listed twice. The regression failed before the change and passed after.
- Contradictions now catch “stored as X, never as Y” against the reversal or an affirmative Y.
  Tests also cover agreement and unrelated subjects. This remains a wording rule.
- The brief fetches trusted and pending records separately using date order and combines two
  counts. With 30,000 invented records it took 439 ms, versus 668 ms immediately before the change.
  Search and save still work at scale; this is a local run, not a concurrent load test.
- File readers poll while queued/processing. Before the fix a completed ingestion left the open
  reader on “Reading”; after the fix it showed Ready and the edited content. File editing saved
  version 2. Ingestion was invoked directly for that local test, without a background worker.
- Sessions now use the API's `episode_id` as their React key and expose the saved records with
  status and links. Before this change only the session heading appeared and React reported a key warning.
- A security regression covers anonymous/viewer access, read-only keys, a project-bound admin
  key and revocation. The prior 53-pass full run includes the file-review regression; the final
  run also includes this additional authorization test.
- Migration 0003 downgraded to 0002 and upgraded to head successfully on the separate local
  test database. No development or live migration was run. The downgrade leaves the database-wide
  text-match function flag and shared extensions in place; deployment notes now explain this.
- Updated the brief, README, API/MCP, architecture, database, status and deployment docs.
  [SEARCH_COMPARISON.md](SEARCH_COMPARISON.md) records upstream licence/feature checks and
  why no new engine or model was adopted. No model was downloaded and no paid service was used.

Browser checks used an isolated local account and invented ferry-booking project, never the
local copy of real records. At 375 pixels: Tasks (create, read, tick, note), Ask (task answer),
People, Usage, Account, Review (including approving a file statement), file reader/editor,
dialogs and agent consent. Also checked project rename/description, record title-only correction
and replacement history, populated Sessions with saved text, adding a person and changing their
role. A viewer could read Review and Tasks but had no approval/new-task/note controls and disabled
step buttons. Dialog initial focus and Escape dismissal worked. The delete-project confirmation
was inspected, without submitting it. Password change, final deletion and revocation behavior
are covered by API tests rather than final browser submissions. Map was checked only in its empty
state on the phone; populated graph correctness remains deferred. Broad keyboard and screen-reader
audits and automatic console tests are still missing.

Reconfirmed scores, same questions and 1,500-token budget:

| Measure | Private rerun | Sample rerun | Sample + 30,000 records |
|---|---|---|---|
| Right record first | 76.8% | 90.5% | 81.0% |
| Top three | 83.9% | 97.6% | 90.5% |
| First, held-out half | 71.4% | 95.2% | 85.7% |
| Correct unknowns | 6/6 | 6/6 | 4/6 |
| False unknowns | 2/56 | 3/42 | 3/42 |
| Median / maximum answer tokens | 609 / 1,314 | 138 / 856 | 143 / 986 |
| Median search | 157 ms | 118 ms | 200 ms |
| Tokens returned by saving the set | 4,102 | 2,220 | — |

All use fallback word matching and test vectors, not a real meaning model. The sample/private
held-out sets were not edited. Only aggregate private results are recorded here. Small timing
differences from earlier runs are normal; they are not a production performance guarantee.

Remaining limits: real-model evaluation needs a separately approved download/provider; graph
rebuild is deferred; older records can lack an author; review UI shows one batch of 50 (the API
is paged); there is no automated console suite or independent penetration test. The brief still
takes about 0.44 s at 30,000 records. Conflicts and extraction can still duplicate or miss statements.
The full Docker/deployment procedure has not been exercised. Do not describe this as production
readiness or a measured win over another memory product.

Final verification in this continuation: **54 passed**, one PyMuPDF warning, in 146.60 seconds;
console production build passed (16 static pages); web and TypeScript SDK type checks passed;
`npm audit --omit=dev` reported zero vulnerabilities. Ruff is not installed in this virtualenv.
The production console also changed from Reading to Ready with version 3's updated text after
ingestion, without navigation, reload or development hot reload. Account was checked at 1440 pixels.
The application security review and its limits are in [SECURITY_REVIEW.md](SECURITY_REVIEW.md).

Review handover: branch pushed and draft [PR #1](https://github.com/Vichith-AI/Gnapak/pull/1)
opened for the founder. Main and live data are unchanged. The remaining graph step is explicitly
for later; no model experiment or deployment should start without separate authorization.

### Step 18 completed — graph matching and layout, 2026-12-26

The founder explicitly authorized this previously deferred step. The two marked cases are
now verified on the existing local development copy: the Vichith → AWS S3 connection is
present, and Vichith → Vercel Hobby is absent. Rebuilding 32 local records produces 13
source-backed links, versus two stored links before this continuation. Source content,
titles, statuses and dates were compared before/after and stayed unchanged. No private
record text or exact private evaluation questions were added to the repository.

Matching changes:

- Scope historical and negative wording to clauses. “Out of date where it says…” does not
  create a link; a historical aside after a semicolon no longer hides a valid storage clause.
  Parse explicit storage/hosting wording, conjunctions and purpose lists, retaining the
  named subject rather than linking a previous object or location by mistake.
- Canonicalize common service aliases, including S3 / AWS S3 and Postgres / PostgreSQL.
  Exact names/aliases take priority. Ambiguous partial names now return 409 with an action
  to take instead of silently choosing the shortest name.
- Require current supporting evidence, and suppress explicitly denied links. Retiring one
  source keeps a link only if another valid source still supports it. Records, current file
  passages, entity detail, traversal, search links and snapshot dependencies share the rule.
  Model-generated relationships also pass through literal source-clause grounding.
- Keep connected endpoints before filling a bounded graph with mentions. Return source ids,
  titles and excerpts on each edge, plus a truncation signal. Bound returned source evidence.
- Add an explicit preview/apply repair script for legacy derived graphs; reads never repair
  data. Repair preserves source records and rejected links, redirects duplicate aliases in
  derived references, and invalidates cached snapshots. Deployment instructions explain it.

Layout changes:

- Replace animated floating dots with stable directional entity cards, named connections
  and an entity picker. Focus on one neighbourhood; large neighbourhoods are bounded in the
  diagram and remain fully listed underneath, within the API graph limit.
- Every listed connection shows the source excerpt and opens the record/file in Knowledge.
  Unlinked names are clearly separated as mentions, not invented dependencies.
- Default to the evidence list on phones, with Diagram available. Keep horizontal scrolling
  inside the entity picker/diagram. Desktop and phone filters, selection, source links and
  keyboard selection were exercised in the running production build.

Verification: **64 passed**, one existing PyMuPDF deprecation warning, in 142.22 seconds.
Ten graph tests cover current/history/negative clauses, aliases, source lifecycle and
independent support, legacy repair/dry run/repeatability, missing evidence, ambiguous names,
file updates/deletion, scope isolation, endpoint limits, and invented model links. The first
five regressions and the invented-link regression were observed failing before their fixes.
The production build generated all 16 pages, and web TypeScript checking passed. Browsers
were checked at 1440×1000 and 375×812 with invented Harbour data; production phone page width
stayed within the viewport, and no browser warnings/errors were observed. The Vichith-specific
cases were checked by API/service against the local copy, without displaying its private text.

Step 18 is complete for review in PR #1. No deployment, live graph repair, live approval or
main-branch push occurred. For existing deployed projects, an approved graph rebuild is needed
to recover missing legacy links. Extraction remains conservative: it can miss paraphrases,
lowercase unknown names and implicit relationships. A cited statement is not proof of truth;
conflicting sources are withheld rather than resolved by guessing. These limits remain visible.

### Local deployment validation completed — 2026-12-27

The founder authorized a local release rehearsal after step 18, without deployment or live
data changes. API, MCP, the separate Redis/Dramatiq worker and a production-built console ran
together through a local stand-in for the documented single-domain tunnel. All data was
invented, in a newly created database with separate limited owner/runtime roles, a dedicated
Redis process and isolated local blob storage. Existing private-copy and live data were untouched.

Fresh installation exposed a real migration failure: 0003 reused two index names from 0001.
The composite indexes now have distinct names and downgrade preserves the originals. A new
fresh-install/downgrade/upgrade regression passes. Health probes now return 503 on dependency
failure rather than 200. The console Dockerfile uses a locked production build/start and a
non-root runtime; public URLs are build arguments and Compose waits for API health. Docker
is not installed here, so image builds remain unverified.

Combined-stack checks passed: actual queued uploads/presigned upload; file replacement and
graph lifecycle; authenticated MCP write, three searches and source reading; read-only and
trusted-knowledge restrictions; human approval and key revocation; brief and connection list.
Browser login and file editing reached Ready/version 3 without reload. The phone reader was
checked at 375×812, with no page overflow or browser errors/warnings. A stopped worker left an
upload queued, then completed it after restart. An actual isolated-database outage returned
503 and recovered to 200. Runtime privileges and unscoped RLS reads were checked.

A local `pg_dump`/`pg_restore` rehearsal reproduced all 30 table counts and saved-record hashes;
copied blob hashes matched. A separate restored API served login, projects and file content
using the runtime role. **67 tests passed**, one existing PyMuPDF warning, in 145.89 seconds;
the production build generated all 16 pages and web typechecking passed.

Evidence, repeatable proxy/smoke commands and release boundaries are in
[LOCAL_DEPLOYMENT_VALIDATION.md](LOCAL_DEPLOYMENT_VALIDATION.md). Actual-server TLS/tunnel,
service sandbox/limits, S3/IAM, provider settings and production load remain environment-specific
checks. No model was downloaded, no paid provider called, no live state changed and no deployment
or main push occurred. Earlier statements that the integrated deployment was not exercised are
historical; the native local rehearsal above supersedes them, not the untested cloud/Docker limits.
