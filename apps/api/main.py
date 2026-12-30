import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from apps.api.routes import auth, awareness, documents, explore, health, knowledge, library, memory, oauth, operations, projects, search, workspaces
from apps.api.schemas import ErrorDetail, ErrorEnvelope
from backend.core.config import get_settings
from backend.core.exceptions import GnapakError
from backend.core.logging import configure_logging
from backend.core.telemetry import init_telemetry
from backend.modules.security.service import close_redis


@asynccontextmanager
async def lifespan(_: FastAPI):
    configure_logging()
    init_telemetry("gnapak-api")
    yield
    await close_redis()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Gnapak Context Engine API",
        version="0.1.0",
        description="Persistent, source-grounded, temporally aware context infrastructure for AI agents.",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def request_id_middleware(request: Request, call_next):
        req_id = request.headers.get("X-Request-Id") or f"req_{uuid.uuid4().hex[:16]}"
        request.state.request_id = req_id
        response = await call_next(request)
        response.headers["X-Request-Id"] = req_id
        return response

    @app.exception_handler(GnapakError)
    async def gnapak_error_handler(request: Request, exc: GnapakError):
        req_id = getattr(request.state, "request_id", None)
        body = ErrorEnvelope(
            error=ErrorDetail(
                code=exc.code,
                message=exc.message,
                details=exc.details,
                request_id=req_id,
            )
        )
        return JSONResponse(status_code=exc.status_code, content=body.model_dump())

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(workspaces.router)
    app.include_router(projects.router)
    app.include_router(documents.router)
    app.include_router(search.router)
    app.include_router(memory.router)
    app.include_router(knowledge.router)
    app.include_router(operations.router)
    app.include_router(library.router)
    app.include_router(explore.router)
    app.include_router(oauth.router)
    app.include_router(awareness.router)

    return app


app = create_app()
