"""假 OAuth 授权服务器（单元测试用，Starlette + uvicorn 进程内）。

只实现本批所需的 OAuth 端点：PRM 元数据、AS 元数据、动态登记、授权页（302 回回调）、
令牌端点（授权码 + PKCE 与 refresh 轮换）；不涉及 MCP 业务（端到端夹具另带 MCP 端点）。
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import secrets
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlencode

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, RedirectResponse
from starlette.routing import Route

from tests.shared.proc import free_port, wait_port_accepts


@dataclass
class FakeOAuthServer:
    port: int = 0
    server: uvicorn.Server | None = None
    task: asyncio.Task | None = None
    app: Any = None
    mcp: Any = None

    register_requests: list[dict] = field(default_factory=list)
    token_requests: list[dict] = field(default_factory=list)
    authorize_requests: list[dict] = field(default_factory=list)
    clients: dict[str, dict] = field(default_factory=dict)
    codes: dict[str, dict] = field(default_factory=dict)
    access_tokens: set[str] = field(default_factory=set)
    refresh_tokens: dict[str, dict] = field(default_factory=dict)
    revoked_access_tokens: set[str] = field(default_factory=set)

    reject_registration: bool = False
    reject_registration_auth_method: str | None = None
    refresh_override_status: int | None = None
    prm_status: int = 200
    as_metadata_status: int = 200
    code_exchange_status: int | None = None
    authorize_deny: bool = False
    token_expires_in: int = 3600
    rotate_refresh_tokens: bool = True
    static_token: str = "static-e2e"
    protect_mcp: bool = True
    mcp_force_status: int | None = None

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def mcp_url(self) -> str:
        return f"{self.base_url}/mcp"

    def sse_url(self) -> str:
        return f"{self.base_url}/sse"

    def _prm(self, request: Request) -> JSONResponse:
        if self.prm_status != 200:
            return JSONResponse({"error": "unavailable"}, status_code=self.prm_status)
        return JSONResponse(
            {
                "resource": self.mcp_url(),
                "authorization_servers": [self.base_url],
                "scopes_supported": ["mcp:tools"],
                "bearer_methods_supported": ["header"],
            }
        )

    def _prm_sse(self, request: Request) -> JSONResponse:
        if self.prm_status != 200:
            return JSONResponse({"error": "unavailable"}, status_code=self.prm_status)
        return JSONResponse(
            {
                "resource": self.sse_url(),
                "authorization_servers": [self.base_url],
                "scopes_supported": ["mcp:tools"],
                "bearer_methods_supported": ["header"],
            }
        )

    def _as_metadata(self, request: Request) -> JSONResponse:
        if self.as_metadata_status != 200:
            return JSONResponse({"error": "unavailable"}, status_code=self.as_metadata_status)
        return JSONResponse(
            {
                "issuer": self.base_url,
                "authorization_endpoint": f"{self.base_url}/authorize",
                "token_endpoint": f"{self.base_url}/token",
                "registration_endpoint": f"{self.base_url}/register",
                "response_types_supported": ["code"],
                "grant_types_supported": ["authorization_code", "refresh_token"],
                "code_challenge_methods_supported": ["S256"],
                "token_endpoint_auth_methods_supported": ["none", "private_key_jwt"],
                "scopes_supported": ["mcp:tools", "offline_access"],
            }
        )

    async def _register(self, request: Request) -> JSONResponse:
        body = await request.json()
        self.register_requests.append(body)
        if self.reject_registration:
            return JSONResponse({"error": "invalid_client_metadata"}, status_code=400)
        method = body.get("token_endpoint_auth_method")
        if self.reject_registration_auth_method is not None and method == self.reject_registration_auth_method:
            return JSONResponse({"error": "invalid_client_metadata"}, status_code=400)
        client_id = f"client-{secrets.token_hex(4)}"
        record = {
            "client_id": client_id,
            "redirect_uris": body.get("redirect_uris", []),
            "token_endpoint_auth_method": method or "none",
            "grant_types": body.get("grant_types", ["authorization_code", "refresh_token"]),
            "scope": body.get("scope"),
        }
        self.clients[client_id] = record
        return JSONResponse(
            {
                "client_id": client_id,
                "redirect_uris": record["redirect_uris"],
                "token_endpoint_auth_method": record["token_endpoint_auth_method"],
                "grant_types": record["grant_types"],
                "token_endpoint": f"{self.base_url}/token",
                "grant_types": record["grant_types"],
            },
            status_code=201,
        )

    async def _authorize(self, request: Request) -> RedirectResponse | JSONResponse:
        params = {k: v[-1] for k, v in parse_qs(request.url.query).items()}
        self.authorize_requests.append(params)
        client_id = params.get("client_id")
        redirect_uri = params.get("redirect_uri")
        state = params.get("state")
        challenge = params.get("code_challenge")
        if params.get("response_type") != "code" or not client_id or not redirect_uri or not state:
            return JSONResponse({"error": "invalid_request"}, status_code=400)
        if self.authorize_deny:
            query = urlencode({"error": "access_denied", "state": state})
            return RedirectResponse(f"{redirect_uri}?{query}", status_code=302)
        if params.get("code_challenge_method") != "S256" or not challenge:
            return JSONResponse({"error": "invalid_request"}, status_code=400)
        client = self.clients.get(client_id)
        if client is None or redirect_uri not in client.get("redirect_uris", []):
            return JSONResponse({"error": "invalid_client"}, status_code=400)
        code = f"code-{secrets.token_urlsafe(8)}"
        self.codes[code] = {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "code_challenge": challenge,
            "scope": params.get("scope") or client.get("scope"),
            "resource": params.get("resource"),
        }
        query = urlencode({"code": code, "state": state})
        return RedirectResponse(f"{redirect_uri}?{query}", status_code=302)

    def issue_tokens_for(self, client_id: str, scope: str | None = "mcp:tools") -> dict:
        return self._issue_tokens(client_id, scope)

    def _issue_tokens(self, client_id: str, scope: str | None) -> dict:
        access = f"access-{secrets.token_urlsafe(12)}"
        refresh = f"refresh-{secrets.token_urlsafe(12)}"
        self.access_tokens.add(access)
        self.refresh_tokens[refresh] = {"client_id": client_id, "scope": scope}
        return {
            "access_token": access,
            "token_type": "Bearer",
            "expires_in": self.token_expires_in,
            "refresh_token": refresh,
            "scope": scope,
        }

    def _pkce_ok(self, verifier: str | None, challenge: str | None) -> bool:
        if not verifier or not challenge:
            return False
        digest = hashlib.sha256(verifier.encode()).digest()
        computed = base64.urlsafe_b64encode(digest).decode().rstrip("=")
        return secrets.compare_digest(computed, challenge)

    async def _token(self, request: Request) -> JSONResponse:
        body = (await request.body()).decode("utf-8", errors="replace")
        form = {k: v[-1] for k, v in parse_qs(body, keep_blank_values=True).items()}
        self.token_requests.append(dict(form))
        grant_type = form.get("grant_type")
        if grant_type == "authorization_code":
            if self.code_exchange_status is not None:
                return JSONResponse({"error": "invalid_grant"}, status_code=self.code_exchange_status)
            code = form.get("code")
            record = self.codes.pop(code or "", None)
            if record is None:
                return JSONResponse({"error": "invalid_grant"}, status_code=400)
            if record["client_id"] != form.get("client_id") or record["redirect_uri"] != form.get("redirect_uri"):
                return JSONResponse({"error": "invalid_grant"}, status_code=400)
            if not self._pkce_ok(form.get("code_verifier"), record["code_challenge"]):
                return JSONResponse({"error": "invalid_grant"}, status_code=400)
            return JSONResponse(self._issue_tokens(record["client_id"], record["scope"]))
        if grant_type == "refresh_token":
            if self.refresh_override_status is not None:
                return JSONResponse({"error": "invalid_grant"}, status_code=self.refresh_override_status)
            refresh = form.get("refresh_token")
            record = self.refresh_tokens.get(refresh or "")
            if record is None:
                return JSONResponse({"error": "invalid_grant"}, status_code=400)
            if record["client_id"] != form.get("client_id"):
                return JSONResponse({"error": "invalid_grant"}, status_code=400)
            if self.rotate_refresh_tokens:
                self.refresh_tokens.pop(refresh, None)
            tokens = self._issue_tokens(record["client_id"], record.get("scope"))
            if not self.rotate_refresh_tokens:
                # 保留旧 refresh token 同时返回新 token 字段（简化）
                tokens["refresh_token"] = refresh
            return JSONResponse(tokens)
        return JSONResponse({"error": "unsupported_grant_type"}, status_code=400)

    async def _control_state(self, request: Request) -> JSONResponse:
        return JSONResponse(
            {
                "register_count": len(self.register_requests),
                "authorize_count": len(self.authorize_requests),
                "token_requests": self.token_requests,
                "refresh_count": len(
                    [r for r in self.token_requests if r.get("grant_type") == "refresh_token"]
                ),
                "code_exchange_count": len(
                    [r for r in self.token_requests if r.get("grant_type") == "authorization_code"]
                ),
                "clients": sorted(self.clients),
                "refresh_tokens": sorted(self.refresh_tokens),
            }
        )

    async def _control_revoke_access(self, request: Request) -> JSONResponse:
        body = await request.json()
        if body.get("all"):
            self.revoked_access_tokens.update(self.access_tokens)
        token = body.get("token")
        if token:
            self.revoked_access_tokens.add(token)
        return JSONResponse({"ok": True, "revoked": len(self.revoked_access_tokens)})

    async def _control_refresh_status(self, request: Request) -> JSONResponse:
        body = await request.json()
        self.refresh_override_status = body.get("status")
        return JSONResponse({"ok": True, "status": self.refresh_override_status})

    async def _mcp(self, request: Request) -> JSONResponse:
        if self.mcp_force_status is not None:
            return JSONResponse({"error": "forced"}, status_code=self.mcp_force_status)
        auth = request.headers.get("authorization", "")
        token = auth[7:] if auth.lower().startswith("bearer ") else ""
        if not token or token not in self.access_tokens or token in self.revoked_access_tokens:
            return JSONResponse(
                {"error": "unauthorized"},
                status_code=401,
                headers={
                    "WWW-Authenticate": (
                        'Bearer resource_metadata='
                        f'"{self.base_url}/.well-known/oauth-protected-resource/mcp"'
                    )
                },
            )
        return JSONResponse({"ok": True})

    def _build_oauth_app(self) -> Starlette:
        routes = [
            Route("/.well-known/oauth-protected-resource", self._prm),
            Route("/.well-known/oauth-protected-resource/mcp", self._prm),
            Route("/.well-known/oauth-protected-resource/mcp/", self._prm),
            Route("/.well-known/oauth-protected-resource/sse", self._prm_sse),
            Route("/.well-known/oauth-protected-resource/sse/", self._prm_sse),
            Route("/.well-known/oauth-authorization-server", self._as_metadata),
            Route("/register", self._register, methods=["POST"]),
            Route("/authorize", self._authorize),
            Route("/token", self._token, methods=["POST"]),
            Route("/mcp", self._mcp, methods=["GET", "POST", "DELETE"]),
            Route("/_control/state", self._control_state),
            Route("/_control/revoke_access", self._control_revoke_access, methods=["POST"]),
            Route("/_control/refresh_status", self._control_refresh_status, methods=["POST"]),
        ]
        return Starlette(routes=routes)

    def _build_app(self) -> Any:
        oauth_app = self._build_oauth_app()
        if self.mcp is None:
            return oauth_app
        mcp_app = self.mcp.streamable_http_app(
            streamable_http_path="/mcp", stateless_http=True
        )
        mcp_asgi = mcp_app.routes[0].app
        sse_app = self.mcp.sse_app(sse_path="/sse", message_path="/messages/")
        sse_asgi = sse_app.router

        def bearer(scope) -> str:
            auth = ""
            for key, value in scope.get("headers", []):
                if key.lower() == b"authorization":
                    auth = value.decode("latin-1")
                    break
            return auth[7:] if auth.lower().startswith("bearer ") else ""

        async def combined(scope, receive, send):
            if scope["type"] == "lifespan":
                await mcp_app(scope, receive, send)
                return
            path = scope.get("path", "")
            if path == "/static/mcp" or path.startswith("/static/mcp/"):
                auth = ""
                for key, value in scope.get("headers", []):
                    if key.lower() == b"authorization":
                        auth = value.decode("latin-1")
                        break
                if auth != "Bearer " + self.static_token:
                    resp = JSONResponse({"error": "unauthorized"}, status_code=401)
                    await resp(scope, receive, send)
                    return
                await mcp_asgi(scope, receive, send)
                return
            if path == "/sse" or path.startswith("/messages/"):
                token = bearer(scope)
                if (
                    not token
                    or token not in self.access_tokens
                    or token in self.revoked_access_tokens
                ):
                    resp = JSONResponse(
                        {"error": "unauthorized"},
                        status_code=401,
                        headers={
                            "WWW-Authenticate": (
                                "Bearer resource_metadata="
                                f'"{self.base_url}/.well-known/oauth-protected-resource/sse"'
                            )
                        },
                    )
                    await resp(scope, receive, send)
                    return
                await sse_asgi(scope, receive, send)
                return
            if path == "/mcp" or path.startswith("/mcp/"):
                if not self.protect_mcp:
                    await mcp_asgi(scope, receive, send)
                    return
                if self.mcp_force_status is not None:
                    resp = JSONResponse(
                        {"error": "forced"}, status_code=self.mcp_force_status
                    )
                    await resp(scope, receive, send)
                    return
                token = bearer(scope)
                if (
                    not token
                    or token not in self.access_tokens
                    or token in self.revoked_access_tokens
                ):
                    resp = JSONResponse(
                        {"error": "unauthorized"},
                        status_code=401,
                        headers={
                            "WWW-Authenticate": (
                                "Bearer resource_metadata="
                                f'"{self.base_url}/.well-known/oauth-protected-resource/mcp"'
                            )
                        },
                    )
                    await resp(scope, receive, send)
                    return
                await mcp_asgi(scope, receive, send)
                return
            await oauth_app(scope, receive, send)

        return combined

    async def start(self) -> "FakeOAuthServer":
        if self.server is not None and self.server.started:
            return self
        # 交给内核分配空闲端口（port=0），避免 free_port 选中 TIME_WAIT 端口导致绑定失败。
        self.app = self._build_app()
        config = uvicorn.Config(
            self.app, host="127.0.0.1", port=self.port, log_level="error", access_log=False
        )
        self.server = uvicorn.Server(config)
        self.task = asyncio.create_task(self.server.serve())
        while not self.server.started:
            if self.task.done():
                await self.task
            await asyncio.sleep(0.02)
        if not self.port:
            self.port = self.server.servers[0].sockets[0].getsockname()[1]
        return self

    async def stop(self) -> None:
        if self.server is not None:
            self.server.should_exit = True
        if self.task is not None:
            try:
                await asyncio.wait_for(self.task, timeout=5)
            except BaseException:
                self.task.cancel()
                with contextlib.suppress(BaseException):
                    await self.task
        self.task = None
        self.server = None

    async def __aenter__(self) -> "FakeOAuthServer":
        return await self.start()

    async def __aexit__(self, *exc_info: object) -> None:
        await self.stop()
