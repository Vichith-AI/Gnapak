import time
from uuid import UUID

import numpy as np
import pytest
from httpx import AsyncClient

from apps.workers.tasks import _run_document_ingestion
from backend.database.models import Chunk, Fact, MemoryEvent
from backend.database.session import tenant_session
from backend.modules.memory.service import record_memory, report_stale_context, update_or_supersede_memory
from backend.modules.security.service import AuthPrincipal
from tests.evaluation.vichith_corpus import VICHITH_DOCS


def _build_100_questions() -> list[dict]:
    """Build 100 evaluation questions across all 9 required categories."""
    qs: list[dict] = []

    # 1. Simple factual (15)
    factual = [
        ("What framework does Vichith AI Backend use?", "01_ai_backend.md", "FastAPI"),
        ("What Python version does Vichith AI Backend run on?", "01_ai_backend.md", "Python 3.12"),
        ("What queue system dispatches inference requests to GPU workers?", "01_ai_backend.md", "Redis Streams"),
        ("How long do L40S autoscaling cold starts take?", "01_ai_backend.md", "42 seconds"),
        ("What frame rate does VSE compute simulations at?", "03_vse_engine.md", "60 frames"),
        ("What language is VSE written in?", "03_vse_engine.md", "C++20"),
        ("What audio sample rate does Audio Generation use?", "06_video_audio_workflows.md", "48kHz"),
        ("What video codec handles proxy transcoding?", "06_video_audio_workflows.md", "NVENC"),
        ("What AWS region hosts Vichith production?", "07_aws_infrastructure.md", "us-east-1"),
        ("What RDS database engine does Vichith use?", "07_aws_infrastructure.md", "PostgreSQL"),
        ("How much VRAM does Drishti Flow v2 require?", "08_model_inventory.csv", "18"),
        ("What precision does Drishti Flow use for quantized attention kernels?", "05_drishti_flow.md", "FP8"),
        ("What encoders does Drishti Flow use for text conditioning?", "05_drishti_flow.md", "T5-XXL"),
        ("What output image format does Drishti Flow support for compositing?", "05_drishti_flow.md", "EXR"),
        ("What tracing collector exports observability data in Vichith?", "07_aws_infrastructure.md", "OpenTelemetry"),
    ]
    for q, doc, kw in factual:
        qs.append({"cat": "factual", "q": q, "expected_doc": doc, "expected_kw": kw})

    # 2. Architecture (15)
    arch = [
        ("Explain Vichith AI Backend orchestration and model registry architecture.", "01_ai_backend.md", "Model Registry"),
        ("How is the Chithra Creative Agent structured?", "02_chithra_agent.md", "Tool Execution Loop"),
        ("Explain the Vichith Simulation Engine VSE architecture.", "03_vse_engine.md", "scene graph"),
        ("How does the Motion Graphics Engine render compositing layers?", "04_motion_graphics.md", "Skia"),
        ("Describe Drishti Flow diffusion transformer architecture.", "05_drishti_flow.md", "flow-matching"),
        ("How do Video Editing and Audio Workflows export final renders?", "06_video_audio_workflows.md", "ProRes"),
        ("Explain Vichith AWS infrastructure and storage architecture.", "07_aws_infrastructure.md", "ElastiCache"),
        ("What is the role of Redis Streams in Vichith AI Backend?", "01_ai_backend.md", "A10G"),
        ("How does Chithra enforce safety during timeline edits?", "02_chithra_agent.md", "human-in-the-loop"),
        ("How does VSE transfer frame data to Motion Graphics Engine?", "03_vse_engine.md", "Arrow IPC"),
        ("What does bind_to_speech align in Motion Graphics Engine?", "04_motion_graphics.md", "phoneme"),
        ("How does Drishti Flow achieve character consistency?", "05_drishti_flow.md", "ControlNet"),
        ("How are non-destructive EDLs managed in Video Editing Workflows?", "06_video_audio_workflows.md", "EDL"),
        ("Where are Safetensors weights and rendered chunks stored?", "07_aws_infrastructure.md", "S3"),
        ("What edge security protects Vichith AWS production?", "07_aws_infrastructure.md", "Cloudflare"),
    ]
    for q, doc, kw in arch:
        qs.append({"cat": "architecture", "q": q, "expected_doc": doc, "expected_kw": kw})

    # 3. Historical / Temporal (10)
    hist = [
        ("What changed in Vichith's Redis cluster configuration from the previous version?", None, "Redis"),
        ("How did Vichith authentication token format change over time?", None, "JWT"),
        ("What was the previous embedding dimension before BGE-M3 upgrade?", None, "768"),
        ("What changed in VSE transport protocol between v1 and v2?", None, "Arrow IPC"),
        ("What historical database configuration did Vichith supersede?", None, "PostgreSQL"),
        ("What was the earlier Drishti Flow precision before FP8?", None, "FP16"),
        ("How did Chithra MCP transport evolve from previous sessions?", None, "Streamable HTTP"),
        ("What changed in the audio export bitrate standard?", None, "Opus"),
        ("Compare previous video proxy codec with current NVENC setup.", None, "NVENC"),
        ("What historical cold start mitigation was superseded?", None, "L40S"),
    ]
    for q, doc, kw in hist:
        qs.append({"cat": "historical", "q": q, "expected_doc": doc, "expected_kw": kw, "temporal": "current_with_history"})

    # 4. Decisions (12)
    decs = [
        ("Why did Vichith AI Backend decide to use FastAPI and Redis Streams?", "01_ai_backend.md", "40ms"),
        ("What decision was made about Chithra MCP connectivity?", "02_chithra_agent.md", "Streamable HTTP"),
        ("Why does VSE enforce deterministic seed scheduling?", "03_vse_engine.md", "bit-exact"),
        ("Why did Drishti Flow standardize on FP8 quantized weights?", "05_drishti_flow.md", "44 percent"),
        ("Why does Vichith use S3 presigned URLs for uploads?", "07_aws_infrastructure.md", "buffer"),
        ("What decision governs inference payload trace IDs?", "01_ai_backend.md", "cost-attribution"),
        ("What decisions were made about BGE-M3 in Drishti Flow?", "05_drishti_flow.md", "BGE-M3"),
        ("What architectural decision controls VSE reproducibility?", "03_vse_engine.md", "deterministic"),
        ("What decision ensures tenant isolation for Chithra?", "02_chithra_agent.md", "scoped"),
        ("What decision handles large video upload streaming?", "07_aws_infrastructure.md", "presigned"),
        ("What decision avoids synchronous Celery overhead in AI Backend?", "01_ai_backend.md", "FastAPI"),
        ("What decision was recorded about Safetensors weight storage?", "05_drishti_flow.md", "Safetensors"),
    ]
    for q, doc, kw in decs:
        qs.append({"cat": "decision", "q": q, "expected_doc": doc, "expected_kw": kw})

    # 5. Cross-document (12)
    cross = [
        ("How do VSE, Drishti Flow, and Motion Graphics Engine work together?", "04_motion_graphics.md", "Motion Graphics"),
        ("How does Audio Generation connect to Motion Graphics Engine typography?", "06_video_audio_workflows.md", "phoneme"),
        ("Which GPU node types run both AI Backend workers and Drishti Flow?", "05_drishti_flow.md", "L40S"),
        ("What models in the model inventory use BGE?", "08_model_inventory.csv", "BGE-M3"),
        ("How does Chithra interact with both VSE and Drishti Flow?", "02_chithra_agent.md", "Drishti Flow"),
        ("How do AWS S3 buckets serve both Drishti Flow weights and video exports?", "07_aws_infrastructure.md", "S3"),
        ("What latency does BGE Reranker v2 M3 have in the model inventory?", "08_model_inventory.csv", "45"),
        ("Which components output or consume JSON scene manifests?", "03_vse_engine.md", "JSON"),
        ("How do OpenTelemetry traces flow from AI Backend to AWS observability?", "07_aws_infrastructure.md", "Tempo"),
        ("Which services use Redis across AI Backend and AWS infra?", "01_ai_backend.md", "Redis"),
        ("How does Chithra use Context Engine alongside ShotPlanner?", "02_chithra_agent.md", "ShotPlanner"),
        ("What storage and CDN deliver exported ProRes and MP4 videos?", "06_video_audio_workflows.md", "CloudFront"),
    ]
    for q, doc, kw in cross:
        qs.append({"cat": "cross_document", "q": q, "expected_doc": doc, "expected_kw": kw})

    # 6. Relationship (12)
    rels = [
        ("What does Chithra connect to for 3D simulation?", "02_chithra_agent.md", "VSE"),
        ("What does Chithra use for storyboard keyframe generation?", "02_chithra_agent.md", "Drishti Flow"),
        ("What does VSE connect to via Arrow IPC buffers?", "03_vse_engine.md", "Motion Graphics"),
        ("What does Drishti Flow use for text conditioning?", "05_drishti_flow.md", "BGE-M3"),
        ("What does Vichith AI Backend use for orchestration?", "01_ai_backend.md", "FastAPI"),
        ("What does Motion Graphics Engine consume from VSE?", "04_motion_graphics.md", "VSE"),
        ("What depends on phoneme timestamps from Audio Generation?", "04_motion_graphics.md", "Audio"),
        ("What does Chithra connect to via Streamable HTTP MCP?", "02_chithra_agent.md", "Context Engine"),
        ("What does VSE run on for physics kernels?", "03_vse_engine.md", "CUDA"),
        ("What connects to Grafana Tempo for traces?", "07_aws_infrastructure.md", "OpenTelemetry"),
        ("What model inventory entry runs on anthropic-claude?", "08_model_inventory.csv", "Chithra Planner"),
        ("What workflow uses FFmpeg NVENC?", "06_video_audio_workflows.md", "FFmpeg"),
    ]
    for q, doc, kw in rels:
        qs.append({"cat": "relationship", "q": q, "expected_doc": doc, "expected_kw": kw})

    # 7. Contradiction (8)
    contras = [
        ("Is Vichith AI Backend still using synchronous Celery workers?", None, "FastAPI"),
        ("Does Drishti Flow require FP16 precision exclusively or FP8?", None, "FP8"),
        ("Are large video uploads buffered inside FastAPI API containers?", None, "presigned"),
        ("Does Vichith use SQLite or PostgreSQL for primary metadata?", None, "PostgreSQL"),
        ("Does Chithra connect over local stdio or Streamable HTTP MCP?", None, "Streamable HTTP"),
        ("Is VSE written in pure Python without C++?", None, "C++20"),
        ("Does Audio Generation sample at 16kHz or 48kHz?", None, "48kHz"),
        ("Is there any dispute about L40S cold start caching?", None, "42 seconds"),
    ]
    for q, doc, kw in contras:
        qs.append({"cat": "contradiction", "q": q, "expected_doc": doc, "expected_kw": kw})

    # 8. Session continuity (8)
    sess = [
        ("What unfinished tasks remain from Chithra's previous session?", None, "NVENC"),
        ("What did Chithra discover in session chithra-eval-01?", None, "Arrow IPC"),
        ("What bugs were reported in previous agent sessions?", None, "cold start"),
        ("Which components did the previous agent modify?", None, "Chithra"),
        ("What is the current status of the audio stem separation task?", None, "48kHz"),
        ("What did the previous agent learn about Drishti Flow batching?", None, "FP8"),
        ("Are there any pending tasks from session chithra-eval-02?", None, "ProRes"),
        ("Summarize previous agent work on VSE deterministic seeds.", None, "seed"),
    ]
    for q, doc, kw in sess:
        qs.append({"cat": "session_continuity", "q": q, "expected_doc": doc, "expected_kw": kw})

    # 9. Unanswerable (8)
    unans = [
        "What is the personal phone number of the Vichith CFO?",
        "Which Mars rover telemetry protocol does Gnapak integrate with?",
        "What is the exact stock ticker price of Vichith on NASDAQ?",
        "How does the quantum blockchain consensus module mine coins in Vichith?",
        "Who won the 1998 World Cup chess match in Vichith office?",
        "What is the WiFi password for the Bangalore studio?",
        "Which submarine cable carries Vichith undersea sonar feeds?",
        "What color is the CEO's personal bicycle?",
    ]
    for q in unans:
        qs.append({"cat": "unanswerable", "q": q, "expected_doc": None, "expected_kw": None})

    assert len(qs) == 100
    return qs


@pytest.mark.asyncio
async def test_100_question_vichith_evaluation_benchmark(api_client: AsyncClient):
    # 1. Setup workspace + Vichith project
    reg = await api_client.post(
        "/v1/auth/register",
        json={
            "email": "eval@vichith.ai",
            "password": "EvalPassword!2026",
            "full_name": "Eval Lead",
            "workspace_name": "Vichith Eval",
        },
    )
    reg_data = reg.json()["data"]
    ws_id = UUID(reg_data["default_workspace"]["id"])
    user_id = UUID(reg_data["user"]["id"])
    headers = {"Authorization": f"Bearer {reg_data['access_token']}", "X-Workspace-Id": str(ws_id)}

    proj = await api_client.post(
        "/v1/projects",
        headers=headers,
        json={"name": "Vichith", "description": "Benchmark corpus"},
    )
    proj_id = UUID(proj.json()["data"]["id"])

    # 2. Ingest all 8 Vichith corpus docs
    for fname, title, content in VICHITH_DOCS:
        up = await api_client.post(
            "/v1/documents/upload",
            headers=headers,
            data={"project_id": str(proj_id), "title": title},
            files={"file": (fname, content, "text/markdown")},
        )
        assert up.status_code == 202
        u = up.json()["data"]
        await _run_document_ingestion(ws_id, UUID(u["version"]["id"]), UUID(u["job"]["id"]))

    # 3. Seed historical supersession + episodic sessions for temporal & continuity questions
    principal = AuthPrincipal(kind="user", user_id=user_id, email="eval@vichith.ai")
    async with tenant_session(ws_id) as session:
        # Old fact -> superseded by new fact
        f_old = await record_memory(
            session,
            workspace_id=ws_id,
            project_id=proj_id,
            principal=principal,
            memory_type="semantic",
            content="Previous embedding dimension was 768 using BERT-base, and Drishti Flow used FP16 precision before FP8.",
            auto_approve=True,
        )
        old_id = UUID(f_old["created_facts"][0])
        await update_or_supersede_memory(
            session,
            workspace_id=ws_id,
            principal=principal,
            memory_id=old_id,
            operation="supersede",
            replacement_content="Vichith upgraded to BGE-M3 1024 dimensions and Drishti Flow FP8 quantized precision.",
            reason="v2 model upgrade",
        )

        # Redis & JWT historical fact
        f_hist = await record_memory(
            session,
            workspace_id=ws_id,
            project_id=proj_id,
            principal=principal,
            memory_type="semantic",
            content="Legacy v1 used single-node Redis 6 and opaque session cookies before migrating to Redis 7 Streams and JWT.",
            auto_approve=True,
        )
        hist_id = UUID(f_hist["created_facts"][0])
        await update_or_supersede_memory(
            session,
            workspace_id=ws_id,
            principal=principal,
            memory_id=hist_id,
            operation="supersede",
            replacement_content="Current v2 uses ElastiCache Redis 7 Streams, JWT auth, and Streamable HTTP MCP transport.",
            reason="Cloud migration v2",
        )

        # Stale / disputed cold start report
        cold_fact = Fact(
            workspace_id=ws_id,
            project_id=proj_id,
            topic="infrastructure",
            statement="L40S cold start caching reduces boot to 15 seconds.",
            fact_type="technical",
            status="proposed",
            confidence=0.6,
        )
        session.add(cold_fact)
        await session.flush()
        await report_stale_context(
            session,
            workspace_id=ws_id,
            principal=principal,
            memory_id=cold_fact.id,
            issue_type="outdated",
            explanation="Measured L40S cold start is 42 seconds when loading uncached S3 weights.",
        )

        # Episodic sessions
        await record_memory(
            session,
            workspace_id=ws_id,
            project_id=proj_id,
            principal=principal,
            session_id="chithra-eval-01",
            memory_type="episodic",
            content="Chithra verified VSE Arrow IPC frame manifest bridge and Drishti Flow FP8 batching.",
            metadata={
                "agent_name": "Chithra",
                "session_summary": "Verified VSE Arrow IPC and Drishti Flow FP8 batching; audio 48kHz stem separation pending.",
                "unfinished_tasks": ["Optimize NVENC proxy transcoding queue and 48kHz stem separation"],
            },
            auto_approve=True,
        )
        await record_memory(
            session,
            workspace_id=ws_id,
            project_id=proj_id,
            principal=principal,
            session_id="chithra-eval-02",
            memory_type="episodic",
            content="Completed VSE deterministic seed reproducibility test and ProRes export validation.",
            metadata={
                "agent_name": "Chithra",
                "session_summary": "Validated deterministic seed and ProRes pipeline.",
                "unfinished_tasks": ["Finalize ProRes 422 CloudFront signed URL expiry checks"],
            },
            auto_approve=True,
        )

    # 4. Run 100-question benchmark
    questions = _build_100_questions()
    latencies_ms: list[float] = []
    answerable_total = 0
    recall_hits = 0
    citation_checks = 0
    citation_valid = 0

    for item in questions:
        t0 = time.perf_counter()
        resp = await api_client.post(
            "/v1/search",
            headers=headers,
            json={
                "project_id": str(proj_id),
                "query": item["q"],
                "temporal_mode": item.get("temporal", "current"),
                "max_tokens": 3500,
                "include_sources": True,
            },
        )
        assert resp.status_code == 200
        lat_ms = (time.perf_counter() - t0) * 1000
        latencies_ms.append(lat_ms)
        data = resp.json()["data"]

        if item["cat"] == "unanswerable":
            # Retrieval has no abstention step, so these are excluded from the hit rate
            continue

        answerable_total += 1
        combined_text = " ".join(
            [
                data["answer"],
                *(x["content"] for x in data["excerpts"]),
                *(x["content"] for x in data["facts"]),
                *(x["content"] for x in data["decisions"]),
                *(x["content"] for x in data["session_memories"]),
                *(x["content"] for x in data["historical_context"]),
            ]
        ).lower()

        # Both must hold: the expected file is among the top 10 citations AND the answer
        # text contains the expected fact. Questions without an expected file rely on the fact.
        doc_hit = item["expected_doc"] is None or any(
            c.get("filename") == item["expected_doc"] for c in data["citations"][:10]
        )
        if doc_hit and item["expected_kw"].lower() in combined_text:
            recall_hits += 1

        # A citation is valid only if its excerpt really exists in the record it names
        for cit in data["citations"]:
            citation_checks += 1
            async with tenant_session(ws_id) as session:
                if cit.get("chunk_id"):
                    row = await session.get(Chunk, UUID(cit["chunk_id"]))
                    source_text = row.content if row else None
                else:
                    row = await session.get(MemoryEvent, UUID(cit["memory_event_id"]))
                    source_text = row.content if row else None
            if source_text is not None and cit.get("excerpt", "") in source_text:
                citation_valid += 1
    hit_rate = recall_hits / max(answerable_total, 1)
    citation_correctness = citation_valid / max(citation_checks, 1)
    p95_ms = float(np.percentile(latencies_ms, 95))

    print(
        f"\n[EVAL-100] HitRate(file+fact)={hit_rate:.2%} ({recall_hits}/{answerable_total}) | "
        f"CitationCorrectness={citation_correctness:.2%} | p95={p95_ms:.1f}ms"
    )

    assert hit_rate >= 0.85, f"hit rate below 85%: {hit_rate:.2%}"
    assert citation_correctness >= 0.98, f"Citation correctness below 98%: {citation_correctness:.2%}"
    assert p95_ms <= 1500.0, f"p95 latency exceeded 1500ms: {p95_ms:.1f}ms"
