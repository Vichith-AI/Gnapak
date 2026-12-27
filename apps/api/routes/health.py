from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text

from backend.database.session import system_session
from backend.modules.security.service import get_redis

router = APIRouter(tags=["health"])


@router.get("/health")
async def health_check() -> JSONResponse:
    db_ok = "error"
    redis_ok = "error"
    try:
        async with system_session(bypass_rls=True) as session:
            val = await session.scalar(text("SELECT 1"))
            if val == 1:
                db_ok = "ok"
    except Exception:
        db_ok = "error"

    try:
        pong = await get_redis().ping()
        if pong:
            redis_ok = "ok"
    except Exception:
        redis_ok = "error"

    status = "ok" if db_ok == "ok" and redis_ok == "ok" else "degraded"
    return JSONResponse(
        {"status": status, "database": db_ok, "redis": redis_ok},
        status_code=200 if status == "ok" else 503,
    )
