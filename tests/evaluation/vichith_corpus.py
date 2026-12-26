"""Realistic multi-document Vichith platform corpus for validation and evaluation."""

VICHITH_DOCS: list[tuple[str, str, bytes]] = [
    (
        "01_ai_backend.md",
        "Vichith AI Backend Architecture",
        b"""# Vichith AI Backend Architecture

The Vichith AI Backend is built with Python 3.12, FastAPI, Pydantic v2, and asynchronous worker queues on AWS ECS Fargate.
Vichith AI Backend orchestrates model routing across image, video, audio, and motion graphics pipelines.
The Model Registry tracks model versions, latency budgets, GPU VRAM profiles, and regional fallback endpoints.
Inference requests are dispatched over Redis Streams to dedicated A10G and L40S GPU inference workers.

## Decisions

Decision: Vichith AI Backend uses FastAPI with async SQLAlchemy 2 and Redis Streams rather than synchronous Celery workers to achieve sub-40ms orchestration overhead.
Decision: All model inference payloads include deterministic request trace IDs and cost-attribution metadata.

## Known Bottlenecks

Issue: Cold starts on L40S autoscaling groups take 42 seconds when loading uncached diffusion checkpoints from S3.
""",
    ),
    (
        "02_chithra_agent.md",
        "Chithra Agent Architecture",
        b"""# Chithra Creative Agent

Chithra is Vichith's autonomous multi-modal creative director agent.
Chithra connects to VSE for 3D scene simulation and motion planning.
Chithra uses Drishti Flow for storyboard keyframe generation and ShotPlanner for shot sequencing.
Chithra stores persistent cross-session architectural discoveries and unfinished tasks in Gnapak Context Engine via Streamable HTTP MCP.
Chithra maintains a structured Tool Execution Loop with bounded budget checks and human-in-the-loop checkpoints for timeline edits.

## Decisions

Decision: Chithra operates over Streamable HTTP MCP with scoped project API keys so multiple creative agents share persistent project state without leaking tenant data.
""",
    ),
    (
        "03_vse_engine.md",
        "Vichith Simulation Engine (VSE)",
        b"""# Vichith Simulation Engine (VSE)

VSE is Vichith's deterministic physics and camera simulation engine written in C++20 with PyTorch CUDA bindings.
VSE computes rigid-body collisions, cloth dynamics, particle emitters, and procedural camera splines at 60 frames per second.
VSE connects to the Motion Graphics Engine via shared Arrow IPC buffers and gRPC frame manifests.
Every VSE simulation run accepts a 64-bit deterministic seed and outputs an immutable scene graph JSON manifest.

## Decisions

Decision: VSE enforces deterministic seed scheduling across distributed GPU workers so identical prompts reproduce bit-exact camera trajectories.
""",
    ),
    (
        "04_motion_graphics.md",
        "Motion Graphics Engine",
        b"""# Motion Graphics Engine

The Motion Graphics Engine renders vector typography, kinetic HUD overlays, shader transitions, and 2.5D compositing layers.
It consumes scene manifests from VSE and keyframe textures from Drishti Flow.
The Motion Graphics Engine compiles declarative scene programs into GPU-accelerated WebGL2 and headless Chromium/Skia frames.
Frame binding aligns kinetic typography beat markers with speech phoneme timestamps produced by the Audio Generation pipeline.
""",
    ),
    (
        "05_drishti_flow.md",
        "Drishti Flow Image Model",
        b"""# Drishti Flow Image Model

Drishti Flow is Vichith's proprietary flow-matching diffusion transformer image model.
Drishti Flow runs on 24GB VRAM NVIDIA A10G and L40S nodes using FP8 quantized attention kernels and torch.compile.
Drishti Flow supports reference-guided character consistency, spatial ControlNet depth conditioning, and 16-bit EXR output for compositing.
Text conditioning uses BGE-M3 and T5-XXL dual encoders for multilingual creative prompts.

## Decisions

Decision: Drishti Flow standardized on FP8 quantized weights with Safetensors storage on S3 to cut GPU VRAM usage by 44 percent.
""",
    ),
    (
        "06_video_audio_workflows.md",
        "Video Editing and Audio Workflows",
        b"""# Video Editing and Audio Workflows

The Video Editing Workflow manages multi-track timelines, proxy transcoding via FFmpeg NVENC, and non-destructive EDL versioning.
Audio Generation combines neural speech synthesis, stem separation, and spatial Foley mixing at 48kHz stereo PCM.
Speech outputs emit word-level and phoneme-level timing JSON consumed by Motion Graphics Engine bind_to_speech routines.
Export workers mux final H.265 MP4 and ProRes 422 deliverables directly to AWS S3 with CloudFront signed URLs.
""",
    ),
    (
        "07_aws_infrastructure.md",
        "AWS Infrastructure & Rendering Pipelines",
        b"""# AWS Infrastructure and Rendering Pipelines

Vichith production runs in AWS us-east-1 across isolated VPC subnets with CloudFront and Cloudflare WAF at the edge.
Primary metadata lives in Amazon RDS PostgreSQL 17 with Read Replicas, while ephemeral job queues run on ElastiCache Redis 7.
Media assets, Safetensors weights, and rendered video chunks reside in versioned AWS S3 buckets with lifecycle archival rules.
Observability uses OpenTelemetry collectors exporting traces to Grafana Tempo and metrics to Prometheus.

## Decisions

Decision: Vichith stores all raw media uploads and rendered artifacts in S3 with presigned PUT/GET URLs so API containers never buffer large video payloads in memory.
""",
    ),
    (
        "08_model_inventory.csv",
        "Vichith Model Inventory",
        b"""model_name,modality,provider,vram_gb,latency_ms,status
Drishti Flow v2,image,internal-gpu,18,1400,production
VSE Physics Kernel,simulation,internal-cpp,6,16,production
BGE-M3,embedding,internal-gpu,4,18,production
BGE Reranker v2 M3,reranking,internal-gpu,3,45,production
Chithra Planner LLM,reasoning,anthropic-claude,0,850,production
Vichith Audio TTS,audio,internal-gpu,8,320,production
""",
    ),
]
