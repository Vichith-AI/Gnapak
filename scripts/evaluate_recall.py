"""Score search on plain questions: is the right record first, and how long is the answer?

    python scripts/evaluate_recall.py --corpus corpus.json --questions questions.json

corpus.json:    [{"key": "...", "type": "semantic|decision|...", "content": "..."}]
questions.json: [{"q": "...", "expect": ["key"], "kw": "phrase|other phrase", "split": "tune|held|none"}]

A question with an empty "expect" has no answer in the corpus. The committed sample in
tests/evaluation/recall is invented. Real project records must never be committed: this
repository is public. Runs against the local test database only.
"""

import argparse
import asyncio
import json
import os
import sys
import time
import uuid
from pathlib import Path

os.environ["APP_ENV"] = "test"
os.environ.setdefault("EMBEDDING_PROVIDER", "hash_fallback")
os.environ.setdefault("RERANKER_PROVIDER", "lexical_fallback")
os.environ.setdefault("LLM_PROVIDER", "heuristic")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.database.session import dispose_engine, tenant_session  # noqa: E402
from backend.modules.ingestion.chunker import count_tokens  # noqa: E402
from backend.modules.memory.service import record_memory  # noqa: E402
from backend.modules.projects.service import create_project  # noqa: E402
from backend.modules.retrieval.engine import hybrid_search  # noqa: E402
from backend.modules.security.service import AuthPrincipal, close_redis, register_user  # noqa: E402


def served_items(data: dict) -> list[tuple[str, str]]:
    """(record id, text) in the order a reader meets them."""
    if "results" in data:
        return [(i["id"], json.dumps(i, ensure_ascii=False)) for i in data["results"]]
    ordered = (
        data["decisions"][:3] + data["facts"][:4] + data["excerpts"][:3] + data["session_memories"][:3]
    )
    return [((i.get("source") or {}).get("memory_event_id") or i["id"], i["content"]) for i in ordered]


async def load_corpus(corpus: list[dict]) -> tuple:
    user, workspace, _ = await register_user(
        email=f"eval-{uuid.uuid4().hex[:8]}@example.com", password=uuid.uuid4().hex, full_name="Eval"
    )
    principal = AuthPrincipal(kind="user", user_id=user.id, scopes=["*"])
    ids: dict[str, str] = {}
    write_tokens = 0
    async with tenant_session(workspace.id) as session:
        project = await create_project(
            session, workspace_id=workspace.id, principal=principal, name="eval"
        )
    for row in corpus:
        async with tenant_session(workspace.id) as session:
            saved = await record_memory(
                session, workspace_id=workspace.id, project_id=project.id, principal=principal,
                memory_type=row["type"], content=row["content"],
            )
        ids[saved["memory_event_id"]] = row["key"]
        write_tokens += count_tokens(json.dumps(saved, ensure_ascii=False))
    return workspace.id, project.id, principal, ids, write_tokens


async def evaluate(corpus: list[dict], questions: list[dict], max_tokens: int, verbose: bool) -> dict:
    workspace_id, project_id, principal, ids, write_tokens = await load_corpus(corpus)
    report = await ask(workspace_id, project_id, principal, ids, questions, max_tokens, verbose)
    return report | {"tokens_returned_by_saving_everything": write_tokens}


async def ask(workspace_id, project_id, principal, ids: dict[str, str], questions: list[dict],
              max_tokens: int, verbose: bool) -> dict:
    by_prefix = {k[:8]: v for k, v in ids.items()}
    rows = []
    for item in questions:
        started = time.perf_counter()
        async with tenant_session(workspace_id) as session:
            data = await hybrid_search(
                session, workspace_id=workspace_id, project_id=project_id, principal=principal,
                query=item["q"], temporal_mode="current", max_tokens=max_tokens, channel="mcp", include_debug=verbose,
            )
        elapsed = (time.perf_counter() - started) * 1000
        debug = data.pop("debug", {})
        keys: list[str] = []
        texts: dict[str, str] = {}
        for record_id, text in served_items(data):
            key = by_prefix.get(record_id[:8], record_id)
            texts[key] = texts.get(key, "") + " " + text
            if key not in keys:
                keys.append(key)
        rank = next((n for n, k in enumerate(keys, 1) if k in item["expect"]), None)
        phrases = [p.lower() for p in item["kw"].split("|") if p]
        first = texts.get(keys[0], "").replace("\\\\", "\\").lower() if keys else ""
        rows.append({
            "q": item["q"], "split": item["split"], "rank": rank, "first": keys[0] if keys else None,
            "answered": rank == 1 and any(p in first for p in phrases),
            "stages": debug.get("stage_latencies_ms", {}),
            "tokens": count_tokens(json.dumps(data, ensure_ascii=False, default=str)),
            "ms": elapsed, "match": data.get("match"),
        })
        # The held-out half is never shown, so nobody tunes against it
        if verbose and rank != 1 and item["split"] != "held":
            top = [(by_prefix.get(t["id"][:8], t["title"][:20]), t["score"], t["coverage"])
                   for t in debug.get("top", [])[:3]]
            print(f"  [{item['split']}] rank={rank} match={data.get('match')} {top} :: {item['q']}")

    def summary(part: list[dict]) -> dict:
        n = max(len(part), 1)
        return {
            "questions": len(part),
            "right_record_first": round(sum(r["rank"] == 1 for r in part) / n, 3),
            "in_top_3": round(sum(bool(r["rank"]) and r["rank"] <= 3 for r in part) / n, 3),
            "answer_in_first_item": round(sum(r["answered"] for r in part) / n, 3),
        }

    answerable = [r for r in rows if r["split"] != "none"]
    unanswerable = [r for r in rows if r["split"] == "none"]
    tokens = sorted(r["tokens"] for r in rows)
    if verbose:
        for name in rows[0]["stages"]:
            values = sorted(r["stages"][name] for r in rows)
            print(f"  stage {name:<22} median {values[len(values) // 2]:7.0f} ms, slowest {values[-1]:7.0f} ms")
    return {
        "all": summary(answerable),
        "tuning_half": summary([r for r in answerable if r["split"] == "tune"]),
        "held_out_half": summary([r for r in answerable if r["split"] == "held"]),
        "says_it_does_not_know": f"{sum(r['match'] == 'weak' for r in unanswerable)}/{len(unanswerable)}",
        "wrongly_says_it_does_not_know": f"{sum(r['match'] == 'weak' for r in answerable)}/{len(answerable)}",
        "answer_tokens_median": tokens[len(tokens) // 2],
        "answer_tokens_max": tokens[-1],
        "requested_max_tokens": max_tokens,
        "median_ms": round(sorted(r["ms"] for r in rows)[len(rows) // 2], 1),
        "slowest_ms": round(max(r["ms"] for r in rows), 1),
    }


async def main() -> None:
    sample = Path(__file__).resolve().parents[1] / "tests" / "evaluation" / "recall"
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--corpus", type=Path, default=sample / "corpus.json")
    parser.add_argument("--questions", type=Path, default=sample / "questions.json")
    parser.add_argument("--max-tokens", type=int, default=1500)
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()
    corpus = json.loads(args.corpus.read_text(encoding="utf-8"))
    questions = json.loads(args.questions.read_text(encoding="utf-8"))
    try:
        print(json.dumps(await evaluate(corpus, questions, args.max_tokens, args.verbose), indent=2))
    finally:
        await close_redis()
        await dispose_engine()


if __name__ == "__main__":
    asyncio.run(main())
