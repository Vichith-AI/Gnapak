# Refinement plan

What is weak in Gnapak today, the proof, the fix, and the order. Written 2026-12-26 against `175c51f`.

This repository is public, so nothing here quotes a real record. Two question sets are used:

- **Private set**: 56 plain questions about a real project with 32 records, plus 6 questions it cannot answer. Only totals are written down.
- **Sample set**: an invented ferry-booking company in `tests/evaluation/recall`, 42 questions plus 6 without an answer. Anyone can rerun it with `python scripts/evaluate_recall.py`.

Half of each set is for tuning. The other half is only for checking that the tuning was not a trick.

## Scores

| Measure (asking for at most 1,500 tokens) | Private, before | Sample, before | Private, after | Sample, after |
|---|---|---|---|---|
| Right record first | 23% | 36% | | |
| Right record in the top 3 | 43% | 79% | | |
| Right record first, held-out half | 21% | 29% | | |
| Says "not known" when it is not | 0 of 6 | 0 of 6 | | |
| Median answer length, tokens | 5,876 | 3,792 | | |
| Longest answer, tokens | 8,002 | 6,285 | | |
| Tokens returned by saving every record | 63,914 | 3,163 | | |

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

See the bottom of this file and the task in Gnapak.

| Step | State |
|---|---|
| Audit, plan, question sets | Done |
| Search and stored records | Next |
