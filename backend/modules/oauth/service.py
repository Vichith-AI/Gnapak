"""Authorization-code flow with PKCE for MCP clients.

The access token handed to a client is an ordinary project-scoped API key, so
revocation, expiry, rate limits and tenant isolation behave exactly as for keys
created by hand.

Clients register themselves (RFC 7591). Registration is stateless: the client_id
is a signed record of the name and redirect URIs, so nothing has to be stored.
Anyone can register, which is why the consent page shows where the user will be
sent and nothing is issued without a signed-in admin approving it.
"""

import base64
import hashlib
import hmac
import json
import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import UUID

import jwt
from pydantic import AnyHttpUrl

from backend.core.config import get_settings
from backend.database.session import tenant_session
from backend.modules.security.service import (
    AuthPrincipal,
    authorize_project_in_session,
    authorize_workspace,
    create_workspace_api_key,
    get_redis,
)

CODE_TTL_SECONDS = 300
TOKEN_LIFETIME = timedelta(days=90)
_VERIFIER_RE = re.compile(r"^[A-Za-z0-9._~-]{43,128}$")
_CHALLENGE_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")
_LOOPBACK = {"localhost", "127.0.0.1", "::1"}


class OAuthError(Exception):
    def __init__(self, error: str, description: str) -> None:
        super().__init__(description)
        self.error = error
        self.description = description


def issuer() -> str:
    # Normalised the same way the MCP SDK writes it into its resource metadata
    return str(AnyHttpUrl(get_settings().api_base_url))


def server_metadata() -> dict[str, Any]:
    settings = get_settings()
    api = settings.api_base_url.rstrip("/")
    return {
        "issuer": issuer(),
        "authorization_endpoint": f"{settings.web_url.rstrip('/')}/oauth/authorize",
        "token_endpoint": f"{api}/v1/oauth/token",
        "registration_endpoint": f"{api}/v1/oauth/register",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none"],
        "scopes_supported": ["mcp", "read", "write"],
        "authorization_response_iss_parameter_supported": True,
    }


def _client_key() -> bytes:
    # Separate from the session-token key, so a client_id can never pass as a login
    return hmac.new(get_settings().jwt_secret_key.encode(), b"oauth-client", hashlib.sha256).digest()


def _valid_redirect_uri(uri: str) -> bool:
    if len(uri) > 500 or any(ord(c) <= 32 for c in uri) or "\\" in uri:
        return False
    parts = urlsplit(uri)
    if parts.fragment or parts.username or parts.password or not parts.hostname:
        return False
    return parts.scheme == "https" or (parts.scheme == "http" and parts.hostname in _LOOPBACK)


def register_client(*, redirect_uris: list[str], client_name: str | None) -> dict[str, Any]:
    if not isinstance(redirect_uris, list) or not 1 <= len(redirect_uris) <= 5:
        raise OAuthError("invalid_redirect_uri", "Provide between 1 and 5 redirect URIs")
    if not all(isinstance(u, str) and _valid_redirect_uri(u) for u in redirect_uris):
        raise OAuthError("invalid_redirect_uri", "Redirect URIs must use https, or http on localhost")
    name = (str(client_name or "").strip() or "MCP client")[:80]
    client_id = jwt.encode({"n": name, "r": redirect_uris}, _client_key(), algorithm="HS256")
    return {
        "client_id": client_id,
        "client_name": name,
        "redirect_uris": redirect_uris,
        "grant_types": ["authorization_code"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
    }


def resolve_client(client_id: str, redirect_uri: str) -> str:
    """Return the client's name if it registered exactly this redirect URI."""
    try:
        claims = jwt.decode(client_id, _client_key(), algorithms=["HS256"])
    except jwt.PyJWTError as exc:
        raise OAuthError("invalid_client", "Unknown client") from exc
    if redirect_uri not in claims.get("r", []):
        raise OAuthError("invalid_request", "That redirect URI was not registered by this client")
    return claims["n"]


def _with_query(uri: str, extra: dict[str, str]) -> str:
    parts = urlsplit(uri)
    query = parse_qsl(parts.query, keep_blank_values=True) + list(extra.items())
    return urlunsplit(parts._replace(query=urlencode(query)))


def denial_redirect(*, client_id: str, redirect_uri: str, state: str | None) -> str:
    resolve_client(client_id, redirect_uri)
    extra = {"error": "access_denied", "iss": issuer()}
    if state:
        extra["state"] = state
    return _with_query(redirect_uri, extra)


async def approve(
    principal: AuthPrincipal,
    *,
    client_id: str,
    redirect_uri: str,
    code_challenge: str,
    code_challenge_method: str,
    state: str | None,
    workspace_id: UUID,
    project_id: UUID,
    allow_write: bool,
) -> str:
    """Record the signed-in user's consent and return the URL to send them back to."""
    name = resolve_client(client_id, redirect_uri)
    if code_challenge_method != "S256" or not _CHALLENGE_RE.match(code_challenge):
        raise OAuthError("invalid_request", "PKCE with S256 is required")
    if principal.kind != "user":
        raise OAuthError("access_denied", "Sign in to approve an application")
    # The same bar as creating a key by hand
    await authorize_workspace(principal, workspace_id, min_role="admin")
    async with tenant_session(workspace_id) as session:
        await authorize_project_in_session(session, principal, workspace_id, project_id)

    code = secrets.token_urlsafe(32)
    await get_redis().set(
        _code_key(code),
        json.dumps(
            {
                "client_id": client_id,
                "client_name": name,
                "redirect_uri": redirect_uri,
                "code_challenge": code_challenge,
                "user_id": str(principal.user_id),
                "email": principal.email,
                "workspace_id": str(workspace_id),
                "project_id": str(project_id),
                "scopes": ["read", "write", "mcp"] if allow_write else ["read", "mcp"],
            }
        ),
        ex=CODE_TTL_SECONDS,
    )
    extra = {"code": code, "iss": issuer()}
    if state:
        extra["state"] = state
    return _with_query(redirect_uri, extra)


def _code_key(code: str) -> str:
    return "oauth:code:" + hashlib.sha256(code.encode()).hexdigest()


async def exchange_code(*, code: str, client_id: str, redirect_uri: str, code_verifier: str) -> dict[str, Any]:
    # GETDEL: a code works once, including when the other checks fail
    raw = await get_redis().getdel(_code_key(code))
    if raw is None:
        raise OAuthError("invalid_grant", "The code is unknown, expired or already used")
    grant = json.loads(raw)
    if grant["client_id"] != client_id or grant["redirect_uri"] != redirect_uri:
        raise OAuthError("invalid_grant", "The code was issued to a different client")
    if not _VERIFIER_RE.match(code_verifier):
        raise OAuthError("invalid_grant", "Bad PKCE verifier")
    digest = hashlib.sha256(code_verifier.encode()).digest()
    if not hmac.compare_digest(base64.urlsafe_b64encode(digest).rstrip(b"=").decode(), grant["code_challenge"]):
        raise OAuthError("invalid_grant", "PKCE verification failed")

    principal = AuthPrincipal(kind="user", user_id=UUID(grant["user_id"]), email=grant["email"])
    workspace_id = UUID(grant["workspace_id"])
    await authorize_workspace(principal, workspace_id, min_role="admin")
    async with tenant_session(workspace_id) as session:
        _, secret = await create_workspace_api_key(
            session,
            workspace_id=workspace_id,
            principal=principal,
            name=f"{grant['client_name']} (sign-in)",
            scopes=grant["scopes"],
            project_id=UUID(grant["project_id"]),
            expires_at=datetime.now(UTC) + TOKEN_LIFETIME,
        )
    return {
        "access_token": secret,
        "token_type": "Bearer",
        "expires_in": int(TOKEN_LIFETIME.total_seconds()),
        "scope": " ".join(grant["scopes"]),
    }
