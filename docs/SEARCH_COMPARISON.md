# Search stack and memory products

Checked against upstream repositories and model cards on 2026-12-26. This is a fit review,
not a comparative benchmark. No external engine, agent runtime or model was installed.
Published vendor scores use different datasets and settings and cannot establish which
system wins on Gnapak's questions.

## Stack decision

Keep PostgreSQL FTS + pgvector, Redis and the existing provider interfaces. The local
30,000-record test still finds the right record first on 81% of questions at about 200 ms
median, with short replies. Fixing query/index use already improved the original search
and save times. A separate search service adds deployment and consistency work without a
measured gain. The remaining wording misses make a real embedding comparison the next
useful experiment, subject to approval for the download and disk capacity.

| Candidate | Upstream evidence | Fit and decision |
|---|---|---|
| [pg_textsearch](https://github.com/timescale/pg_textsearch) | PostgreSQL licence; BM25, weighted fields, top-k search; PostgreSQL 17–19 | Candidate if word ranking becomes the measured bottleneck. Not adopted; Gnapak-specific gain and RLS behavior have not been tested. |
| [ParadeDB pg_search](https://github.com/paradedb/paradedb) | Community AGPL-3.0; separate commercial Enterprise offering | Not adopted. Additional licence obligations and operating changes need review; no demonstrated gain here. AGPL is not a blanket ban on commercial use. |
| [Qwen3-Embedding-0.6B](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B) | Model card lists Apache-2.0 | Candidate for an approved meaning-search experiment. Check dimensions, query instructions and model/version isolation before indexing. No quality claim until both question sets are rerun. |
| [BGE-M3](https://huggingface.co/BAAI/bge-m3) | Model card lists MIT | Already supported by the local embedding provider; a second candidate. Real model quality, memory use and latency remain unmeasured here. |

Licence labels are a screening record, not legal advice or a complete dependency review.
Pin a release and review its actual licence/notices, bundled models and dependencies before
adoption. The next experiment should record first/top-three recall, correct/false unknowns,
token size, median/tail latency, write latency and resource use on the same tuning/held-out
split, then repeat at scale. Adopt only a measured improvement; preserve the fallback path.

## Similar products

| Product | What the upstream project provides | Implication for Gnapak |
|---|---|---|
| [Mem0](https://github.com/mem0ai/mem0) | Apache-2.0 memory layer, SDK/API integration and provider choices | A relevant memory-layer comparator. Gnapak's current testable focus is project handover with scope, refs, workers and human review. We have not established that Mem0 lacks equivalent features or that Gnapak retrieves better. |
| [Letta Code](https://github.com/letta-ai/letta-code) | Apache-2.0 stateful agent harness with persistent memory and agent configuration | It owns more of the agent runtime. Gnapak serves shared context to existing clients. Evaluate the integration boundary before considering a runtime replacement. The older Letta server repo directs active work to Letta Code. |
| [Graphiti](https://github.com/getzep/graphiti) | Apache-2.0 temporal context graphs, provenance, hybrid search and graph database drivers | A relevant reference for the future graph improvements. It introduces a graph backend and extraction/runtime choices; it has not been benchmarked on our graph cases. |
| [Cognee](https://github.com/topoteretes/cognee) | Apache-2.0 core; ingestion of documents/code/conversations into reusable knowledge graphs | Relevant for ingestion and graph evaluation. The earlier handover's broad “open core” label is insufficient: check the exact component, not a blanket label. No replacement is justified by our current measurements. |

Human approval, source history and task handover are the product requirements we can
verify locally. Competitors' documentation does not prove an absence of these features.
The current gaps to close are real-model quality, graph/entity correctness, independent
security review and automated console coverage. No competitor performance claim is made.
