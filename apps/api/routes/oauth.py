"""OAuth endpoints used by MCP clients, and by the consent page."""

from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from apps.api.deps import get_current_principal
from backend.core.config import get_settings
from backend.modules.oauth import service as oauth
from backend.modules.security.service import AuthPrincipal, check_rate_limit

router = APIRouter(tags=["oauth"])

_NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}


async def _throttle(request: Request) -> None:
    settings = get_settings()
    ip = request.client.host if request.client else "unknown"
    if settings.client_ip_header:
        ip = request.headers.get(settings.client_ip_header, ip)[:64]
    await check_rate_limit(f"oauth:ip:{ip}", settings.auth_ip_rate_limit_rpm)


def _error(exc: oauth.OAuthError) -> JSONResponse:
    return JSONResponse(
        {"error": exc.error, "error_description": exc.description}, status_code=400, headers=_NO_STORE
    )


@router.get("/.well-known/oauth-authorization-server")
async def metadata() -> JSONResponse:
    return JSONResponse(oauth.server_metadata(), headers={"Access-Control-Allow-Origin": "*"})


@router.post("/v1/oauth/register")
async def register(request: Request) -> JSONResponse:
    await _throttle(request)
    try:
        body = await request.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        return _error(oauth.OAuthError("invalid_client_metadata", "Send a JSON object"))
    try:
        client = oauth.register_client(
            redirect_uris=body.get("redirect_uris"), client_name=body.get("client_name")
        )
    except oauth.OAuthError as exc:
        return _error(exc)
    return JSONResponse(client, status_code=201, headers=_NO_STORE)


@router.post("/v1/oauth/token")
async def token(request: Request) -> JSONResponse:
    await _throttle(request)
    form = await request.form()
    if form.get("grant_type") != "authorization_code":
        return _error(oauth.OAuthError("unsupported_grant_type", "Use authorization_code"))
    try:
        issued = await oauth.exchange_code(
            code=str(form.get("code", "")),
            client_id=str(form.get("client_id", "")),
            redirect_uri=str(form.get("redirect_uri", "")),
            code_verifier=str(form.get("code_verifier", "")),
        )
    except oauth.OAuthError as exc:
        return _error(exc)
    return JSONResponse(issued, headers=_NO_STORE)


class ClientRef(BaseModel):
    client_id: str = Field(max_length=4000)
    redirect_uri: str = Field(max_length=500)
    state: str | None = Field(default=None, max_length=2000)


class Decision(ClientRef):
    approve: bool
    code_challenge: str = Field(default="", max_length=128)
    code_challenge_method: str = Field(default="", max_length=10)
    workspace_id: UUID | None = None
    project_id: UUID | None = None
    allow_write: bool = False


@router.post("/v1/oauth/client")
async def describe_client(payload: ClientRef) -> JSONResponse:
    """What the consent page shows: the name the client gave and where it sends the user."""
    try:
        name = oauth.resolve_client(payload.client_id, payload.redirect_uri)
    except oauth.OAuthError as exc:
        return _error(exc)
    return JSONResponse({"data": {"client_name": name}})


@router.post("/v1/oauth/authorize")
async def decide(payload: Decision, principal: AuthPrincipal = Depends(get_current_principal)) -> JSONResponse:
    try:
        if not payload.approve:
            url = oauth.denial_redirect(
                client_id=payload.client_id, redirect_uri=payload.redirect_uri, state=payload.state
            )
        elif payload.workspace_id is None or payload.project_id is None:
            raise oauth.OAuthError("invalid_request", "Choose a project")
        else:
            url = await oauth.approve(
                principal,
                client_id=payload.client_id,
                redirect_uri=payload.redirect_uri,
                code_challenge=payload.code_challenge,
                code_challenge_method=payload.code_challenge_method,
                state=payload.state,
                workspace_id=payload.workspace_id,
                project_id=payload.project_id,
                allow_write=payload.allow_write,
            )
    except oauth.OAuthError as exc:
        return _error(exc)
    return JSONResponse({"data": {"redirect_url": url}}, headers=_NO_STORE)
