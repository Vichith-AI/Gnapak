"""Does retrieval help an agent? Index this repository and compare with keyword ranking.

Needs a running API and ingestion worker:
    python scripts/benchmark_repo.py --base-url http://127.0.0.1:8000
Question set and baseline are deliberately small and visible so they can be challenged.
"""

import argparse
import math
import re
import secrets
import statistics
import time
from collections import Counter
from pathlib import Path

import httpx
import tiktoken

ROOT = Path(__file__).resolve().parent.parent
SOURCES = ["apps", "backend", "docs", "infrastructure", "sdk"]
EXTENSIONS = {".py", ".ts", ".tsx", ".md", ".sql", ".yml"}
SKIP = {"node_modules", ".next", "dist", "__pycache__"}

# (question phrased the way an agent would ask it, file that answers it)
QUESTIONS = [
    ("How are user passwords hashed?", "backend/core/security.py"),
    ("Where is request throttling per minute implemented?", "backend/modules/security/service.py"),
    ("How is one tenant prevented from reading another tenant's rows in the database?", "backend/migrations/versions/0001_initial_schema.py"),
    ("How are ranked lists from different retrieval channels merged?", "backend/modules/retrieval/engine.py"),
    ("How does the system decide whether a question is about past history?", "backend/modules/retrieval/planner.py"),
    ("How is the result trimmed to fit the token budget?", "backend/modules/retrieval/assembler.py"),
    ("How are documents split into pieces before embedding?", "backend/modules/ingestion/chunker.py"),
    ("How are PDF and Word files turned into text?", "backend/modules/ingestion/parsers.py"),
    ("What happens to old facts when a document is replaced?", "backend/modules/ingestion/service.py"),
    ("How does an agent's new memory get checked for contradictions?", "backend/modules/memory/service.py"),
    ("How is the cached project overview rebuilt?", "backend/modules/snapshots/service.py"),
    ("How are graph neighbours of an entity walked?", "backend/modules/knowledge/service.py"),
    ("Where are uploaded files written and how are path escapes blocked?", "backend/providers/storage/service.py"),
    ("Which tools can a remote agent call over the protocol server?", "apps/mcp/server.py"),
    ("What runs in the background after a file is uploaded?", "apps/workers/tasks.py"),
    ("Who is allowed to grant the owner role?", "backend/modules/workspaces/service.py"),
    ("How are vectors produced when no model is available?", "backend/providers/embeddings/service.py"),
    ("How are candidate results re-scored before being returned?", "backend/providers/reranking/service.py"),
    ("How are decisions and relationships pulled out of text?", "backend/providers/extraction/service.py"),
    ("Which containers make up a deployment?", "docker-compose.yml"),
]


def corpus() -> dict[str, str]:
    paths = [ROOT / "docker-compose.yml"]
    for top in SOURCES:
        paths += [p for p in (ROOT / top).rglob("*") if p.suffix in EXTENSIONS]
    files = {}
    for path in paths:
        relative = path.relative_to(ROOT)
        # The brief reports these results, so it must not be part of the corpus
        if SKIP & set(relative.parts) or path.name == "BRIEF.md":
            continue
        text = path.read_text(encoding="utf-8")
        if len(text.strip()) > 80:
            files[relative.as_posix()] = text
    return files


def words(text: str) -> list[str]:
    return re.findall(r"[a-z]{3,}", text.lower())


def keyword_rank(files: dict[str, str], query: str) -> list[str]:
    """TF-IDF over whole files: roughly what a careful grep gets you."""
    counts = {name: Counter(words(text)) for name, text in files.items()}
    terms = set(words(query))
    idf = {t: math.log((1 + len(files)) / (1 + sum(t in c for c in counts.values()))) for t in terms}
    score = {n: sum(math.log1p(c[t]) * idf[t] for t in terms) for n, c in counts.items()}
    return sorted(files, key=lambda n: score[n], reverse=True)


def distinct(names: list[str]) -> list[str]:
    return list(dict.fromkeys(n for n in names if n))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    files = corpus()
    encoder = tiktoken.get_encoding("cl100k_base")
    size = {n: len(encoder.encode(t, disallowed_special=())) for n, t in files.items()}

    with httpx.Client(base_url=args.base_url, timeout=60) as client:
        account = client.post(
            "/v1/auth/register",
            json={
                "email": f"bench-{secrets.token_hex(4)}@example.com",
                "password": secrets.token_urlsafe(16),
                "full_name": "Benchmark",
            },
        )
        account.raise_for_status()
        data = account.json()["data"]
        client.headers.update(
            {"Authorization": f"Bearer {data['access_token']}", "X-Workspace-Id": data["default_workspace"]["id"]}
        )
        project = client.post("/v1/projects", json={"name": "self"}).json()["data"]["id"]

        started = time.perf_counter()
        pending = []
        for name, text in files.items():
            resp = client.post(
                "/v1/documents/upload",
                data={"project_id": project},
                files={"file": (name, text.encode(), "text/plain")},
            )
            resp.raise_for_status()
            pending.append(resp.json()["data"]["document"]["id"])
        failed = []
        while pending:
            if time.perf_counter() - started > 900:
                raise SystemExit(f"{len(pending)} documents still not processed; is the worker running?")
            time.sleep(1)
            for doc_id in list(pending):
                job = client.get(f"/v1/documents/{doc_id}/status").json().get("data")
                if job and job["status"] in ("completed", "failed"):
                    pending.remove(doc_id)
                    if job["status"] == "failed":
                        failed.append(job["error_message"])
        print(f"files={len(files)} tokens={sum(size.values())} indexed_in={time.perf_counter() - started:.0f}s failed={len(failed)}")
        for error in failed[:3]:
            print("  ", error[:200])

        ranks: dict[str, list[int | None]] = {"engine": [], "keyword": []}
        returned, latency = [], []
        for question, expected in QUESTIONS:
            t0 = time.perf_counter()
            result = client.post(
                "/v1/search", json={"project_id": project, "query": question, "max_tokens": 4000}
            ).json()["data"]
            latency.append((time.perf_counter() - t0) * 1000)
            returned.append(result["tokens_used"])
            engine = distinct([c.get("filename") for c in result["citations"]])
            for label, order in (("engine", engine), ("keyword", keyword_rank(files, question))):
                ranks[label].append(order.index(expected) + 1 if expected in order else None)

    for label, found in ranks.items():
        at = {k: sum(r is not None and r <= k for r in found) for k in (1, 3, 5, 10)}
        print(f"{label:8s} " + "  ".join(f"top{k}={v}/{len(found)}" for k, v in at.items()))
    print(f"context returned per question: median {statistics.median(returned):.0f} tokens")
    print(f"the expected files themselves: median {statistics.median(size[e] for _, e in QUESTIONS):.0f} tokens")
    print(f"search latency: median {statistics.median(latency):.0f} ms")


if __name__ == "__main__":
    main()
