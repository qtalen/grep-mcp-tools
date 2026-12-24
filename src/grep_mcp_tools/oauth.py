"""上游 HTTP/SSE 服务的 OAuth 自动登录（B14 / D-44）。

职责：
- 触发判定：``headers`` 不含 ``Authorization`` 的 HTTP/SSE 上游启用 OAuth；
- token 文件持久化（``<config 目录>/oauth_tokens/<服务名>.json``，含绝对过期时间）；
- 跨进程文件锁（登录与刷新互斥）；
- 非交互请求认证器 ``OAuthAuth``：只静默使用/续期 token，需要人工登录时抛
  ``OAuthLoginRequired``，绝不在请求流程内打开浏览器或动态登记；
- 交互登录：准备（发现/动态登记/回调监听/授权 URL）→ 取锁 → 打开浏览器 →
  等回调（180 秒窗口）→ 换 token → tokens 与 client_info 成对原子写盘；
- 后台登录协调器：启动后按 config 顺序排队弹浏览器、刷新轮触发、调用中挂起登录。

密钥边界：token 只落 token 文件；日志只写 stderr，绝不输出 token。
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
import os
import secrets
import sys
import tempfile
import time
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable
from urllib.parse import parse_qs, urlencode, urlparse, urljoin

import httpx2
from mcp.client.auth.exceptions import OAuthFlowError, OAuthTokenError
from mcp.client.auth.oauth2 import PKCEParameters, check_registration_usable
from mcp.client.auth.utils import (
    build_oauth_authorization_server_metadata_discovery_urls,
    build_protected_resource_metadata_discovery_urls,
    create_client_registration_request,
    credentials_match_issuer,
    extract_field_from_www_auth,
    extract_resource_metadata_from_www_auth,
    extract_scope_from_www_auth,
    get_client_metadata_scopes,
    handle_auth_metadata_response,
    handle_protected_resource_response,
    handle_registration_response,
    validate_authorization_response_iss,
    validate_metadata_issuer,
)
from mcp.shared.auth import (
    OAuthClientInformationFull,
    OAuthClientMetadata,
    OAuthMetadata,
    OAuthToken,
    ProtectedResourceMetadata,
)
from mcp.shared.auth_utils import check_resource_allowed, resource_url_from_server_url
from mcp.shared.inbound import MCP_PROTOCOL_VERSION_HEADER
from mcp_types import LATEST_PROTOCOL_VERSION

from grep_mcp_tools.config import Config, ServerEntry

__all__ = [
    "LOGIN_WAIT_SECONDS",
    "OAuthAuth",
    "OAuthLoginCoordinator",
    "OAuthLoginRequired",
    "OAuthTransientError",
    "TokenRecord",
    "build_oauth_auth",
    "complete_login",
    "is_oauth_login_required",
    "oauth_enabled",
    "oauth_login_required_for",
    "oauth_login_signal_for",
    "oauth_rejected_access_for",
    "prepare_login",
    "set_oauth_lock_wait",
    "read_token_record",
    "token_path",
    "token_dir",
    "lock_path",
    "write_token_record",
]

LOGIN_WAIT_SECONDS = 180

# SDK OAuth logger 在未配置 logging 时会把异常 traceback 打到 stderr；
# 本层自己输出一行原因，禁止 SDK logger 向 root 传播。
for _logger_name in ("mcp.client.auth", "mcp.client.auth.oauth2"):
    _lg = logging.getLogger(_logger_name)
    _lg.propagate = False
    if not _lg.handlers:
        _lg.addHandler(logging.NullHandler())


class OAuthLoginRequired(Exception):
    """需要人在浏览器完成登录（非交互路径立即抛出；不携带 token）。"""

    def __init__(self, message: str = "OAuth login required") -> None:
        super().__init__(message)


class OAuthTransientError(Exception):
    """令牌端点瞬时故障（5xx / 网络），保留 token 文件，等待下轮。"""


def is_oauth_login_required(exc: BaseException) -> bool:
    """在异常（含 ExceptionGroup）中寻找 OAuthLoginRequired 标记。"""
    pending: list[BaseException] = [exc]
    while pending:
        current = pending.pop()
        if isinstance(current, OAuthLoginRequired):
            return True
        if isinstance(current, BaseExceptionGroup):
            pending.extend(current.exceptions)
    return False


class _OAuthLoginLogFilter(logging.Filter):
    """丢弃 mcp.client.sse 对 OAuthLoginRequired 的 logger.exception 记录（其余保留）。"""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.exc_info and len(record.exc_info) > 1:
            exc = record.exc_info[1]
            if exc is not None and is_oauth_login_required(exc):
                return False
        return True


_SSE_LOGGER = logging.getLogger("mcp.client.sse")
if not any(isinstance(f, _OAuthLoginLogFilter) for f in _SSE_LOGGER.filters):
    _SSE_LOGGER.addFilter(_OAuthLoginLogFilter())


def oauth_enabled(entry: ServerEntry) -> bool:
    """HTTP/SSE 且 headers 不含 Authorization（键名大小写不敏感）→ 启用 OAuth。"""
    if entry.transport not in ("http", "sse"):
        return False
    return not any(str(key).lower() == "authorization" for key in entry.headers)


def token_dir(config_path: Path) -> Path:
    return Path(config_path).parent / "oauth_tokens"


def token_path(config_path: Path, server: str) -> Path:
    return token_dir(config_path) / f"{server}.json"


def lock_path(config_path: Path, server: str) -> Path:
    return token_dir(config_path) / f"{server}.lock"


def _is_loopback(url: str) -> bool:
    try:
        host = urlparse(url).hostname
    except ValueError:
        return False
    return bool(host) and host.lower() in {"127.0.0.1", "localhost", "::1"}


def _origin(url: str) -> str:
    parsed = urlparse(url)
    return f"{parsed.scheme}://{parsed.netloc}"


def _oauth_http_client(url: str) -> httpx2.AsyncClient:
    return httpx2.AsyncClient(
        timeout=httpx2.Timeout(15.0, read=15.0),
        trust_env=not _is_loopback(url),
        follow_redirects=False,
    )


def _log(server: str, message: str) -> None:
    print(f"grep-mcp-tools: {server}: {message}", file=sys.stderr)


# ---------- token 文件 ----------


@dataclass
class TokenRecord:
    tokens: OAuthToken
    client_info: OAuthClientInformationFull
    expires_at: float | None = None
    token_endpoint: str | None = None
    resource: str | None = None


def is_record_usable(record: TokenRecord | None, now: float | None = None) -> bool:
    if record is None or not record.tokens.access_token:
        return False
    if record.expires_at is None:
        return True
    return (time.time() if now is None else now) < record.expires_at


def read_token_record(path: Path) -> TokenRecord | None:
    """读取 token 文件；缺失、损坏、缺必需字段一律返回 None（按无 token）。"""
    path = Path(path)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(raw, dict):
        return None
    tokens_raw = raw.get("tokens")
    client_raw = raw.get("client_info")
    if not isinstance(tokens_raw, dict) or not isinstance(client_raw, dict):
        return None
    try:
        tokens = OAuthToken.model_validate(tokens_raw)
        client_info = OAuthClientInformationFull.model_validate(client_raw)
    except Exception:
        return None
    if not tokens.access_token or not client_info.client_id:
        return None
    expires_at = raw.get("expires_at")
    if expires_at is not None and not isinstance(expires_at, (int, float)):
        return None
    token_endpoint = raw.get("token_endpoint")
    resource = raw.get("resource")
    if token_endpoint is not None and not isinstance(token_endpoint, str):
        return None
    if resource is not None and not isinstance(resource, str):
        return None
    return TokenRecord(
        tokens=tokens,
        client_info=client_info,
        expires_at=float(expires_at) if isinstance(expires_at, (int, float)) else None,
        token_endpoint=token_endpoint,
        resource=resource,
    )


def write_token_record(path: Path, record: TokenRecord) -> None:
    """原子写 token 文件（tmp+rename，UTF-8）。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": 1,
        "tokens": record.tokens.model_dump(mode="json", exclude_none=True),
        "client_info": record.client_info.model_dump(mode="json", exclude_none=True),
        "expires_at": record.expires_at,
        "token_endpoint": record.token_endpoint,
        "resource": record.resource,
    }
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.stem}-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(tmp_name, path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


class FileTokenStorage:
    """SDK ``TokenStorage`` 协议适配（成对写入由 :meth:`write_pair` 负责）。"""

    def __init__(self, config_path: Path, server: str) -> None:
        self.path = token_path(config_path, server)
        self._client_info: OAuthClientInformationFull | None = None

    async def get_tokens(self) -> OAuthToken | None:
        record = read_token_record(self.path)
        if record is not None:
            self._client_info = record.client_info
            return record.tokens
        return None

    async def set_tokens(self, tokens: OAuthToken) -> None:
        client_info = self._client_info
        if client_info is None:
            record = read_token_record(self.path)
            client_info = record.client_info if record else None
        if client_info is None:
            return
        expires_at = (
            time.time() + tokens.expires_in if tokens.expires_in is not None else None
        )
        write_token_record(
            self.path,
            TokenRecord(
                tokens=tokens,
                client_info=client_info,
                expires_at=expires_at,
            ),
        )

    async def get_client_info(self) -> OAuthClientInformationFull | None:
        record = read_token_record(self.path)
        if record is not None:
            self._client_info = record.client_info
        return self._client_info

    async def set_client_info(self, client_info: OAuthClientInformationFull) -> None:
        # 准备阶段只留内存，不落盘（换 token 时与 tokens 成对写）
        self._client_info = client_info


def _apply_client_auth(
    data: dict[str, str], headers: dict[str, str], client_info: OAuthClientInformationFull
) -> None:
    method = client_info.token_endpoint_auth_method
    secret = client_info.client_secret
    if method == "client_secret_basic" and secret:
        raw = f"{client_info.client_id}:{secret}".encode()
        headers["Authorization"] = "Basic " + base64.b64encode(raw).decode()
    elif method == "client_secret_post" and secret:
        data["client_secret"] = secret


# ---------- 跨进程文件锁 ----------


class FileLock:
    """标准库文件锁：Windows ``msvcrt.locking`` / POSIX ``fcntl.flock``。"""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._fd: int | None = None
        self._locked = False

    def try_acquire(self) -> bool:
        if self._locked:
            return True
        if self._fd is None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600)
            try:
                if os.fstat(fd).st_size == 0:
                    os.write(fd, b"0")
            except OSError:
                os.close(fd)
                raise
            self._fd = fd
        fd = self._fd
        assert fd is not None
        try:
            if os.name == "nt":
                import msvcrt

                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self._locked = True
            return True
        except OSError:
            return False

    def release(self) -> None:
        fd = self._fd
        self._fd = None
        locked = self._locked
        self._locked = False
        if fd is None:
            return
        try:
            if locked:
                if os.name == "nt":
                    import msvcrt

                    os.lseek(fd, 0, os.SEEK_SET)
                    with contextlib.suppress(OSError):
                        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    with contextlib.suppress(OSError):
                        fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            with contextlib.suppress(OSError):
                os.close(fd)

    def __enter__(self) -> "FileLock":
        if not self.try_acquire():
            raise RuntimeError(f"lock busy: {self.path}")
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.release()


async def acquire_file_lock(
    path: Path,
    *,
    timeout: float | None = None,
    stop_event: asyncio.Event | None = None,
    poll: float = 0.05,
) -> FileLock | None:
    """非阻塞轮询取锁：不占线程、可取消、响应停止事件；超时返回 None。"""
    lock = FileLock(path)
    deadline = None if timeout is None else time.monotonic() + max(0.0, timeout)
    try:
        while True:
            if stop_event is not None and stop_event.is_set():
                lock.release()
                return None
            if lock.try_acquire():
                return lock
            if deadline is not None and time.monotonic() >= deadline:
                lock.release()
                return None
            await asyncio.sleep(poll)
    except asyncio.CancelledError:
        lock.release()
        raise


# ---------- 非交互请求认证器 ----------


_LATEST_AUTHS: dict[tuple[str, str], "OAuthAuth"] = {}


def _auth_key(config_path: Path, server: str) -> tuple[str, str]:
    return (str(Path(config_path).resolve()), server)


def oauth_login_required_for(config_path: Path, server: str) -> bool:
    """最近为该上游构造的认证器是否已判定需要人工登录。

    SDK 传输层会把认证器在请求流内抛出的异常折叠成连接关闭，因此调用/握手
    入口除匹配异常组外，还需要读取这个明确的认证器标记。
    """
    auth = _LATEST_AUTHS.get(_auth_key(config_path, server))
    return bool(auth is not None and auth.login_required)


def oauth_login_signal_for(config_path: Path, server: str) -> asyncio.Event | None:
    """最近认证器的“需要人工登录”事件（SSE 的 post_writer 会吞掉认证异常）。"""
    auth = _LATEST_AUTHS.get(_auth_key(config_path, server))
    return auth.login_signal if auth is not None else None


def oauth_rejected_access_for(config_path: Path, server: str) -> str | None:
    """最近认证器被上游拒绝的 access token（用于登录时判断盘上 token 是否就是被拒那个）。"""
    auth = _LATEST_AUTHS.get(_auth_key(config_path, server))
    return auth.rejected_access_token if auth is not None else None


def set_oauth_lock_wait(config_path: Path, server: str, timeout: float) -> None:
    """调用路径把静默续期/401 恢复的等锁上界收进本次调用的登录窗口。"""
    auth = _LATEST_AUTHS.get(_auth_key(config_path, server))
    if auth is not None:
        auth.lock_wait_timeout = max(0.0, float(timeout))


class OAuthAuth(httpx2.Auth):
    """httpx2 Auth：静默使用/续期 token；需要人工登录时抛 ``OAuthLoginRequired``。"""

    requires_response_body = True

    def __init__(
        self,
        server_url: str,
        config_path: Path,
        server: str,
        *,
        stop_event: asyncio.Event | None = None,
    ) -> None:
        self.server_url = server_url
        self.server = server
        self.config_path = Path(config_path)
        self.path = token_path(self.config_path, server)
        self.lock_path = lock_path(self.config_path, server)
        self.stop_event = stop_event
        self.login_required = False
        self.rejected_access_token: str | None = None
        self.login_signal = asyncio.Event()
        self.lock_wait_timeout: float = float(LOGIN_WAIT_SECONDS)
        self._record: TokenRecord | None = None
        self._loaded = False
        _LATEST_AUTHS[_auth_key(self.config_path, server)] = self

    def _mark_login_required(self, rejected_access: str | None = None) -> None:
        self.login_required = True
        self.rejected_access_token = rejected_access
        self.login_signal.set()

    def _mark_ok(self) -> None:
        self.login_required = False
        self.login_signal.clear()

    def _load(self) -> None:
        if not self._loaded:
            self._record = read_token_record(self.path)
            self._loaded = True

    def _add_auth(self, request: httpx2.Request) -> None:
        if self._record is not None and self._record.tokens.access_token:
            request.headers["Authorization"] = f"Bearer {self._record.tokens.access_token}"

    @staticmethod
    def _is_challenge(response: httpx2.Response) -> bool:
        if response.status_code == 401:
            return True
        return (
            response.status_code == 403
            and extract_field_from_www_auth(response, "error") == "insufficient_scope"
        )

    def _clear_tokens(self) -> None:
        self._record = None
        with contextlib.suppress(OSError):
            self.path.unlink()

    async def _refresh_under_lock(self, *, require_new_access: str | None) -> TokenRecord | None:
        lock = await acquire_file_lock(
            self.lock_path,
            timeout=self.lock_wait_timeout,
            stop_event=self.stop_event,
        )
        if lock is None:
            return None
        try:
            fresh = read_token_record(self.path)
            if is_record_usable(fresh):
                if require_new_access is None or fresh.tokens.access_token != require_new_access:
                    self._record = fresh
                    return fresh
            candidate = fresh if fresh is not None else self._record
            self._record = candidate
            if candidate is None:
                return None
            if not candidate.tokens.refresh_token or not candidate.client_info:
                return None
            new_record = await refresh_token_record(candidate, server_url=self.server_url)
            if new_record is None:
                # 4xx：令牌确定失效，清空文件避免反复撞旧 refresh_token
                self._clear_tokens()
                return None
            write_token_record(self.path, new_record)
            self._record = new_record
            return new_record
        finally:
            lock.release()

    async def _ensure_token(self) -> None:
        self._load()
        if is_record_usable(self._record):
            if (
                self.rejected_access_token is not None
                and self._record is not None
                and self._record.tokens.access_token != self.rejected_access_token
            ):
                self.rejected_access_token = None
            self._mark_ok()
            return
        if self._record is None:
            # 没有 token：先照常发请求（上游可能不需要认证）；收到挑战再判需登录。
            self._mark_ok()
            return
        rejected = self._record.tokens.access_token
        refreshed = await self._refresh_under_lock(require_new_access=None)
        if refreshed is None:
            self._mark_login_required(rejected)
            raise OAuthLoginRequired()
        self.rejected_access_token = None
        self._mark_ok()

    async def _recover_challenge(self) -> bool:
        self._load()
        old_access = self._record.tokens.access_token if self._record else None
        try:
            recovered = await self._refresh_under_lock(require_new_access=old_access)
        except OAuthTransientError:
            raise
        if recovered is None:
            self._mark_login_required(old_access)
            return False
        self.rejected_access_token = None
        self._mark_ok()
        return True

    async def async_auth_flow(self, request: httpx2.Request):
        await self._ensure_token()
        self._add_auth(request)
        response = yield request
        if self._is_challenge(response):
            if not await self._recover_challenge():
                raise OAuthLoginRequired()
            self._add_auth(request)
            response = yield request
            if self._is_challenge(response):
                current = self._record.tokens.access_token if self._record else None
                self._mark_login_required(current)
                raise OAuthLoginRequired()


def build_oauth_auth(entry: ServerEntry, config_path: Path) -> OAuthAuth | None:
    if not oauth_enabled(entry):
        return None
    if not entry.url:
        return None
    return OAuthAuth(entry.url, config_path, entry.name)


async def refresh_token_record(record: TokenRecord, *, server_url: str) -> TokenRecord | None:
    """静默续期。返回新记录；4xx 返回 None（调用方清 token）；5xx/网络抛 OAuthTransientError。"""
    token_endpoint = record.token_endpoint or urljoin(_origin(server_url) + "/", "/token")
    data: dict[str, str] = {
        "grant_type": "refresh_token",
        "refresh_token": record.tokens.refresh_token or "",
        "client_id": record.client_info.client_id,
    }
    if record.resource:
        data["resource"] = record.resource
    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "Accept": "application/json",
    }
    _apply_client_auth(data, headers, record.client_info)
    try:
        async with _oauth_http_client(token_endpoint) as client:
            response = await client.post(token_endpoint, data=data, headers=headers)
    except httpx2.HTTPError as exc:
        raise OAuthTransientError(f"token refresh failed: {type(exc).__name__}") from exc
    if 400 <= response.status_code < 500:
        return None
    if response.status_code != 200:
        raise OAuthTransientError(f"token refresh failed: HTTP {response.status_code}")
    try:
        token_response = OAuthToken.model_validate_json(response.content)
    except Exception as exc:
        raise OAuthTransientError("token refresh returned invalid JSON") from exc
    prior = record.tokens
    if token_response.scope is None:
        token_response.scope = prior.scope
    if token_response.refresh_token is None:
        token_response.refresh_token = prior.refresh_token
    expires_at = (
        time.time() + token_response.expires_in
        if token_response.expires_in is not None
        else None
    )
    return TokenRecord(
        tokens=token_response,
        client_info=record.client_info,
        expires_at=expires_at,
        token_endpoint=record.token_endpoint,
        resource=record.resource,
    )


# ---------- 回调监听与交互登录 ----------


class CallbackListener:
    """本地回环回调监听：``127.0.0.1:<临时端口>/oauth/callback``。"""

    PATH = "/oauth/callback"

    def __init__(self) -> None:
        self._server: asyncio.AbstractServer | None = None
        self.port: int = 0
        self._future: asyncio.Future[dict[str, list[str]]] | None = None

    @property
    def redirect_uri(self) -> str:
        return f"http://127.0.0.1:{self.port}{self.PATH}"

    async def start(self) -> "CallbackListener":
        loop = asyncio.get_running_loop()
        self._future = loop.create_future()
        self._server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        sockets = self._server.sockets or []
        if not sockets:
            raise OAuthFlowError("failed to bind local OAuth callback listener")
        self.port = sockets[0].getsockname()[1]
        return self

    async def _respond(
        self, writer: asyncio.StreamWriter, status: str, body: str
    ) -> None:
        payload = body.encode("utf-8")
        head = (
            f"HTTP/1.1 {status}\r\n"
            "Content-Type: text/html; charset=utf-8\r\n"
            f"Content-Length: {len(payload)}\r\n"
            "Connection: close\r\n\r\n"
        ).encode("ascii")
        with contextlib.suppress(Exception):
            writer.write(head + payload)
            await writer.drain()

    async def _handle(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        try:
            try:
                raw = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=5.0)
            except Exception:
                await self._respond(writer, "400 Bad Request", "bad request")
                return
            request_line = raw.split(b"\r\n", 1)[0].decode("latin-1", errors="replace")
            parts = request_line.split()
            if len(parts) < 2:
                await self._respond(writer, "400 Bad Request", "bad request")
                return
            target = parts[1]
            parsed = urlparse(target)
            if parsed.path != self.PATH:
                await self._respond(writer, "404 Not Found", "not found")
                return
            params = parse_qs(parsed.query, keep_blank_values=True)
            if self._future is not None and not self._future.done():
                self._future.set_result(params)
                await self._respond(
                    writer,
                    "200 OK",
                    "<html><body>OAuth login received. You can close this window.</body></html>",
                )
            else:
                await self._respond(writer, "200 OK", "already received")
        finally:
            with contextlib.suppress(Exception):
                writer.close()
                await writer.wait_closed()

    async def wait_params(self) -> dict[str, list[str]]:
        if self._future is None:
            raise OAuthFlowError("callback listener not started")
        return await asyncio.shield(self._future)

    async def close(self) -> None:
        server = self._server
        self._server = None
        if server is not None:
            server.close()
            with contextlib.suppress(Exception):
                await server.wait_closed()
        if self._future is not None and not self._future.done():
            self._future.cancel()


@dataclass
class PreparedLogin:
    server_name: str
    server_url: str
    config_path: Path
    redirect_uri: str
    authorization_url: str
    listener: CallbackListener
    client_metadata: OAuthClientMetadata
    client_info: OAuthClientInformationFull
    code_verifier: str
    state: str
    oauth_metadata: OAuthMetadata
    resource: str | None
    token_endpoint: str

    @property
    def lock_path(self) -> Path:
        return lock_path(self.config_path, self.server_name)


async def _discover_prm(
    client: httpx2.AsyncClient, server_url: str
) -> tuple[ProtectedResourceMetadata, str | None]:
    www_auth_url: str | None = None
    www_auth_scope: str | None = None
    try:
        probe = await client.post(
            server_url,
            json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            headers={"Accept": "application/json, text/event-stream"},
        )
        if probe.status_code in (401, 403):
            www_auth_url = extract_resource_metadata_from_www_auth(probe)
            www_auth_scope = extract_scope_from_www_auth(probe)
    except httpx2.HTTPError:
        pass
    candidates = build_protected_resource_metadata_discovery_urls(www_auth_url, server_url)
    prm: ProtectedResourceMetadata | None = None
    failed_status: int | None = None
    for url in candidates:
        response = await client.get(
            url, headers={MCP_PROTOCOL_VERSION_HEADER: LATEST_PROTOCOL_VERSION}
        )
        if response.status_code == 200:
            candidate = await handle_protected_resource_response(response)
            if candidate is not None:
                prm = candidate
                break
        elif response.status_code >= 500 or response.status_code == 429:
            failed_status = response.status_code
    if prm is None:
        if failed_status is not None:
            raise OAuthFlowError(
                f"protected resource metadata request failed: HTTP {failed_status}"
            )
        raise OAuthFlowError("protected resource metadata not found")
    requested = resource_url_from_server_url(server_url)
    if prm.resource and not check_resource_allowed(
        requested_resource=requested, configured_resource=str(prm.resource)
    ):
        raise OAuthFlowError(
            f"protected resource {prm.resource} does not match expected {requested}"
        )
    return prm, www_auth_scope


async def _discover_metadata(
    client: httpx2.AsyncClient, prm: ProtectedResourceMetadata, server_url: str
) -> OAuthMetadata:
    as_url = str(prm.authorization_servers[0])
    candidates = build_oauth_authorization_server_metadata_discovery_urls(as_url, server_url)
    for url in candidates:
        response = await client.get(
            url, headers={MCP_PROTOCOL_VERSION_HEADER: LATEST_PROTOCOL_VERSION}
        )
        ok, candidate = await handle_auth_metadata_response(response)
        if not ok:
            raise OAuthFlowError(
                f"authorization server metadata request failed: HTTP {response.status_code}"
            )
        if candidate is not None:
            validate_metadata_issuer(candidate, as_url)
            return candidate
    raise OAuthFlowError("authorization server metadata not found")


async def prepare_login(
    *,
    server_name: str,
    server_url: str,
    config_path: Path,
) -> PreparedLogin:
    """准备阶段（锁外）：绑定回调 → 发现元数据 → 登记（必要时）→ 生成授权 URL。"""
    listener = await CallbackListener().start()
    try:
        async with _oauth_http_client(server_url) as client:
            prm, www_auth_scope = await _discover_prm(client, server_url)
            asm = await _discover_metadata(client, prm, server_url)
            scope = get_client_metadata_scopes(
                www_auth_scope,
                prm,
                asm,
                ["authorization_code", "refresh_token"],
            )
            redirect_uri = listener.redirect_uri
            as_url = str(prm.authorization_servers[0])
            existing = read_token_record(token_path(config_path, server_name))
            client_info: OAuthClientInformationFull | None = None
            if existing is not None:
                candidate = existing.client_info
                redirects = [str(u) for u in (candidate.redirect_uris or [])]
                if redirect_uri in redirects and credentials_match_issuer(candidate, as_url, None):
                    client_info = candidate
            client_metadata = OAuthClientMetadata(
                redirect_uris=[redirect_uri],
                token_endpoint_auth_method="none",
                grant_types=["authorization_code", "refresh_token"],
                scope=scope,
                client_name="grep-mcp-tools",
            )
            if client_info is None:
                registration_request = create_client_registration_request(
                    asm, client_metadata, _origin(server_url)
                )
                registration_response = await client.send(registration_request)
                client_info = await handle_registration_response(registration_response)
                check_registration_usable(client_info)
                client_info.issuer = as_url
            token_endpoint = str(asm.token_endpoint)
            requested = resource_url_from_server_url(server_url)
            resource = (
                str(prm.resource)
                if prm.resource
                and check_resource_allowed(
                    requested_resource=requested, configured_resource=str(prm.resource)
                )
                else requested
            )
            pkce = PKCEParameters.generate()
            state = secrets.token_urlsafe(32)
            params: dict[str, str] = {
                "response_type": "code",
                "client_id": client_info.client_id,
                "redirect_uri": redirect_uri,
                "state": state,
                "code_challenge": pkce.code_challenge,
                "code_challenge_method": "S256",
                "resource": resource,
            }
            if scope:
                params["scope"] = scope
                if "offline_access" in scope.split():
                    params["prompt"] = "consent"
            authorization_url = f"{asm.authorization_endpoint}?{urlencode(params)}"
            return PreparedLogin(
                server_name=server_name,
                server_url=server_url,
                config_path=Path(config_path),
                redirect_uri=redirect_uri,
                authorization_url=authorization_url,
                listener=listener,
                client_metadata=client_metadata,
                client_info=client_info,
                code_verifier=pkce.code_verifier,
                state=state,
                oauth_metadata=asm,
                resource=resource,
                token_endpoint=token_endpoint,
            )
    except BaseException:
        await listener.close()
        raise


async def _exchange_code(prepared: PreparedLogin, code: str) -> OAuthToken:
    data: dict[str, str] = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": prepared.redirect_uri,
        "client_id": prepared.client_info.client_id,
        "code_verifier": prepared.code_verifier,
    }
    if prepared.resource:
        data["resource"] = prepared.resource
    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "Accept": "application/json",
    }
    _apply_client_auth(data, headers, prepared.client_info)
    async with _oauth_http_client(prepared.token_endpoint) as client:
        try:
            response = await client.post(prepared.token_endpoint, data=data, headers=headers)
        except httpx2.HTTPError as exc:
            raise OAuthTokenError(f"token exchange failed: {type(exc).__name__}") from exc
    if response.status_code not in (200, 201):
        raise OAuthTokenError(f"token exchange failed: HTTP {response.status_code}")
    try:
        token = OAuthToken.model_validate_json(response.content)
    except Exception as exc:
        raise OAuthTokenError("token exchange returned invalid JSON") from exc
    if token.scope is None:
        token.scope = prepared.client_metadata.scope
    return token


def default_open_browser(url: str) -> bool:
    try:
        return bool(webbrowser.open(url))
    except Exception:
        return False


async def complete_login(
    prepared: PreparedLogin,
    *,
    config_path: Path | None = None,
    open_browser: Callable[[str], Any] | None = None,
    stop_event: asyncio.Event | None = None,
    timeout: float | None = None,
    wait_seconds: float | None = None,
    rejected_access_token: str | None = None,
) -> bool:
    """轮到后的登录动作：取锁（窗口起算）→ 重读/静默续期 → 开浏览器 → 等回调 → 换 token。

    ``timeout`` 给定时为剩余窗口秒数（invoke 走调用总窗口）；否则用完整 180 秒窗口。
    成功写 token 文件返回 True；失败/超时返回 False（日志一行 stderr，不含 token）。
    """
    config_path = Path(config_path) if config_path is not None else prepared.config_path
    server = prepared.server_name
    loop = asyncio.get_running_loop()
    window = float(wait_seconds) if wait_seconds is not None else float(LOGIN_WAIT_SECONDS)
    if timeout is not None:
        window = min(window, max(0.0, float(timeout)))
    deadline = loop.time() + window
    lock: FileLock | None = None
    try:
        lock = await acquire_file_lock(
            prepared.lock_path, timeout=max(0.0, deadline - loop.time()), stop_event=stop_event
        )
        if lock is None:
            _log(server, "OAuth login timed out waiting for login lock")
            return False
        path = token_path(config_path, server)
        existing = read_token_record(path)
        if (
            is_record_usable(existing)
            and (
                rejected_access_token is None
                or existing is None
                or existing.tokens.access_token != rejected_access_token
            )
        ):
            _log(server, "OAuth token already available")
            return True
        if (
            existing is not None
            and not is_record_usable(existing)
            and existing.tokens.refresh_token
            and existing.client_info
        ):
            try:
                refreshed = await refresh_token_record(existing, server_url=prepared.server_url)
            except OAuthTransientError as exc:
                _log(server, str(exc))
                return False
            if refreshed is None:
                with contextlib.suppress(OSError):
                    path.unlink()
            else:
                write_token_record(path, refreshed)
                _log(server, "OAuth token refreshed silently")
                return True
        if stop_event is not None and stop_event.is_set():
            return False
        if open_browser is not None:
            try:
                opened = open_browser(prepared.authorization_url)
            except Exception:
                opened = False
            if not opened:
                _log(
                    server,
                    f"could not open browser; complete login at: {prepared.authorization_url}",
                )
        remaining = deadline - loop.time()
        if remaining <= 0:
            _log(server, f"OAuth login timed out after {int(window)}s")
            return False
        if stop_event is None:
            try:
                params = await asyncio.wait_for(
                    prepared.listener.wait_params(), timeout=remaining
                )
            except TimeoutError:
                _log(server, f"OAuth login timed out after {int(window)}s")
                return False
        else:
            waiter = asyncio.create_task(prepared.listener.wait_params())
            stopper = asyncio.create_task(stop_event.wait())
            try:
                done, pending = await asyncio.wait(
                    {waiter, stopper},
                    timeout=remaining,
                    return_when=asyncio.FIRST_COMPLETED,
                )
            finally:
                for task in (waiter, stopper):
                    if not task.done():
                        task.cancel()
                for task in (waiter, stopper):
                    with contextlib.suppress(BaseException):
                        await task
            if waiter not in done:
                if stop_event.is_set():
                    return False
                _log(server, f"OAuth login timed out after {int(window)}s")
                return False
            params = waiter.result()
        error = (params.get("error") or [None])[-1]
        if error:
            description = (params.get("error_description") or [""])[-1]
            _log(server, f"OAuth login failed: {error} {description}".strip())
            return False
        state = (params.get("state") or [None])[-1]
        if (
            state is None
            or not isinstance(state, str)
            or not state.isascii()
            or not secrets.compare_digest(state, prepared.state)
        ):
            _log(server, "OAuth callback rejected: state mismatch")
            return False
        code = (params.get("code") or [None])[-1]
        if not code:
            _log(server, "OAuth callback rejected: missing code")
            return False
        iss = (params.get("iss") or [None])[-1]
        try:
            validate_authorization_response_iss(iss, prepared.oauth_metadata)
        except OAuthFlowError as exc:
            _log(server, f"OAuth callback rejected: {exc}")
            return False
        token = await _exchange_code(prepared, code)
        expires_at = time.time() + token.expires_in if token.expires_in is not None else None
        write_token_record(
            path,
            TokenRecord(
                tokens=token,
                client_info=prepared.client_info,
                expires_at=expires_at,
                token_endpoint=prepared.token_endpoint,
                resource=prepared.resource,
            ),
        )
        _log(server, "OAuth login succeeded")
        return True
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        _log(server, f"OAuth login failed: {type(exc).__name__}: {exc}")
        return False
    finally:
        if lock is not None:
            lock.release()
        await prepared.listener.close()


# ---------- 后台登录协调器 ----------


class OAuthLoginCoordinator:
    """后台登录任务协调：启动排队、刷新轮触发、调用中挂起登录。

    - 失败一次后本进程内不再自动弹（``_failed``），成功清除允许再触发；
    - 同一上游同一时刻只有一个登录任务；
    - 启动队列：并行准备、一次列出全部链接、按 config 顺序一次只自动打开一个浏览器；
    - 调用触发（``immediate=True``）：不受启动队列阻塞，窗口含准备+等锁+等回调。
    """

    def __init__(
        self,
        config: Config,
        *,
        on_success: Callable[[str], Awaitable[Any]] | None = None,
        open_browser: Callable[[str], Any] | None = None,
        wait_seconds: float | None = None,
    ) -> None:
        self.config = config
        self.on_success = on_success
        self.open_browser = open_browser or default_open_browser
        self._wait_override = wait_seconds
        self._stop = asyncio.Event()
        self._failed: set[str] = set()
        self._active: dict[str, asyncio.Task[bool]] = {}
        self._open_gate = asyncio.Lock()
        self._startup_pending: set[str] = set()
        self._startup_task: asyncio.Task[None] | None = None
        self._prepared_urls: dict[str, str] = {}
        self._closed = False

    @property
    def window_seconds(self) -> float:
        return float(
            self._wait_override
            if self._wait_override is not None
            else LOGIN_WAIT_SECONDS
        )

    def _entry(self, server: str) -> ServerEntry | None:
        return self.config.servers.get(server)

    def _is_failed(self, server: str) -> bool:
        return server in self._failed

    def _cleanup_task(self, server: str, task: asyncio.Task[bool]) -> None:
        if self._active.get(server) is task:
            self._active.pop(server, None)

    async def _complete_coordinated(
        self,
        prepared: PreparedLogin,
        *,
        open_browser: Callable[[str], Any] | None,
        timeout: float | None = None,
        wait_seconds: float | None = None,
        rejected_access_token: str | None = None,
    ) -> bool:
        """自动打开浏览器：后台队列经门串行、轮到后起算窗口；调用触发立即打开不取门。"""
        if open_browser is None:
            return await complete_login(
                prepared,
                config_path=self.config.config_path,
                open_browser=None,
                stop_event=self._stop,
                timeout=timeout,
                wait_seconds=wait_seconds,
                rejected_access_token=rejected_access_token,
            )
        if timeout is not None:
            # 调用触发（immediate）：不受启动/刷新队列阻塞，窗口由调用方给定（含准备）。
            return await complete_login(
                prepared,
                config_path=self.config.config_path,
                open_browser=open_browser,
                stop_event=self._stop,
                timeout=timeout,
                wait_seconds=wait_seconds,
                rejected_access_token=rejected_access_token,
            )
        # 后台队列：排队等门不计入窗口；拿到门后才起算完整 180 秒。
        await self._open_gate.acquire()
        try:
            return await complete_login(
                prepared,
                config_path=self.config.config_path,
                open_browser=open_browser,
                stop_event=self._stop,
                timeout=None,
                wait_seconds=wait_seconds,
                rejected_access_token=rejected_access_token,
            )
        finally:
            self._open_gate.release()

    def _spawn_server_task(
        self,
        server: str,
        *,
        turn: asyncio.Event | None,
        immediate: bool,
        window_budget: float | None = None,
    ) -> asyncio.Task[bool]:
        entry = self._entry(server)
        if entry is None or not entry.url:
            raise ValueError(f"unknown OAuth server: {server}")

        async def runner() -> bool:
            prepared: PreparedLogin | None = None
            try:
                if immediate:
                    loop = asyncio.get_running_loop()
                    budget = (
                        self.window_seconds
                        if window_budget is None
                        else max(0.0, float(window_budget))
                    )
                    deadline = loop.time() + budget
                else:
                    deadline = None
                prepared = await prepare_login(
                    server_name=server,
                    server_url=entry.url or "",
                    config_path=self.config.config_path,
                )
                self._prepared_urls[server] = prepared.authorization_url
                _log(server, f"OAuth login required: {prepared.authorization_url}")
                manual_callback = False
                if immediate:
                    assert deadline is not None
                    remaining = max(0.0, deadline - asyncio.get_running_loop().time())
                    rejected_access = oauth_rejected_access_for(
                        self.config.config_path, server
                    )
                    ok = await self._complete_coordinated(
                        prepared,
                        open_browser=self.open_browser,
                        timeout=remaining,
                        rejected_access_token=rejected_access,
                    )
                else:
                    assert turn is not None
                    wait_tasks = [
                        asyncio.create_task(turn.wait()),
                        asyncio.create_task(prepared.listener.wait_params()),
                    ]
                    done, pending = await asyncio.wait(
                        wait_tasks, return_when=asyncio.FIRST_COMPLETED
                    )
                    for p in pending:
                        p.cancel()
                        with contextlib.suppress(BaseException):
                            await p
                    if not turn.is_set() and any(
                        t in done and not t.cancelled() for t in wait_tasks
                    ):
                        # 用户先点了链接并完成回调：不再弹浏览器，直接取锁换 token
                        manual_callback = True
                    rejected_access = oauth_rejected_access_for(
                        self.config.config_path, server
                    )
                    if manual_callback:
                        ok = await self._complete_coordinated(
                            prepared,
                            open_browser=None,
                            wait_seconds=self.window_seconds,
                            rejected_access_token=rejected_access,
                        )
                    else:
                        ok = await self._complete_coordinated(
                            prepared,
                            open_browser=self.open_browser,
                            wait_seconds=self.window_seconds,
                            rejected_access_token=rejected_access,
                        )
                if ok:
                    self._failed.discard(server)
                    if self.on_success is not None:
                        try:
                            await self.on_success(server)
                        except Exception as exc:
                            _log(server, f"post-login reconnect failed: {type(exc).__name__}: {exc}")
                    return True
                self._failed.add(server)
                await prepared.listener.close()
                return False
            except asyncio.CancelledError:
                if prepared is not None:
                    await prepared.listener.close()
                raise
            except Exception as exc:
                _log(server, f"OAuth login failed: {type(exc).__name__}: {exc}")
                self._failed.add(server)
                if prepared is not None:
                    await prepared.listener.close()
                return False

        task = asyncio.create_task(runner())
        self._active[server] = task
        task.add_done_callback(lambda t, s=server: self._cleanup_task(s, t))
        return task

    def request_login(
        self,
        server: str,
        *,
        immediate: bool = True,
        window_budget: float | None = None,
    ) -> asyncio.Task[bool] | None:
        """刷新轮/调用触发登录；失败过或已关闭时返回 None（不自动重弹）。"""
        if self._closed or self._is_failed(server):
            return None
        existing = self._active.get(server)
        if existing is not None and not existing.done():
            return existing
        if server in self._startup_pending:
            return None
        return self._spawn_server_task(
            server, turn=None, immediate=True, window_budget=window_budget
        )

    def enqueue_startup(self, servers: list[str]) -> None:
        """启动完成后：并行准备全部待登录上游，列出全部链接，按 config 顺序逐个弹。"""
        pending = [
            name
            for name in servers
            if not self._closed
            and not self._is_failed(name)
            and name not in self._active
            and name not in self._startup_pending
        ]
        if not pending:
            return
        self._startup_pending.update(pending)
        if self._startup_task is not None and not self._startup_task.done():
            # 合并进现有启动队列较复杂；按顺序补建独立队列（仍受失败集合约束）
            pass

        async def startup_runner() -> None:
            entry_map = {name: self._entry(name) for name in pending}
            tasks: dict[str, asyncio.Task[bool]] = {}
            # 预先准备（锁外）——用独立准备阶段收集链接；任务在轮到前只等 turn
            prepared_map: dict[str, PreparedLogin] = {}
            prep_failures: dict[str, Exception] = {}

            async def prepare_one(name: str) -> None:
                entry = entry_map.get(name)
                if entry is None or not entry.url:
                    prep_failures[name] = ValueError("missing url")
                    return
                try:
                    prepared = await prepare_login(
                        server_name=name,
                        server_url=entry.url,
                        config_path=self.config.config_path,
                    )
                    prepared_map[name] = prepared
                    self._prepared_urls[name] = prepared.authorization_url
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    prep_failures[name] = exc

            await asyncio.gather(*(prepare_one(name) for name in pending))
            plan = [name for name in pending if name in prepared_map]
            for name in pending:
                if name in prep_failures:
                    exc = prep_failures[name]
                    _log(name, f"OAuth login failed: {type(exc).__name__}: {exc}")
                    self._failed.add(name)
                    self._startup_pending.discard(name)
            for name in plan:
                _log(name, f"OAuth login required: {prepared_map[name].authorization_url}")
            turns: dict[str, asyncio.Event] = {name: asyncio.Event() for name in plan}

            # 每个上游一个任务：等 turn 或被提前回调；串行设 turn 并等其结束
            async def run_one(name: str) -> bool:
                turn = turns[name]
                prepared = prepared_map[name]
                manual = False
                try:
                    wait_tasks = [
                        asyncio.create_task(turn.wait()),
                        asyncio.create_task(prepared.listener.wait_params()),
                    ]
                    done, pending_tasks = await asyncio.wait(
                        wait_tasks, return_when=asyncio.FIRST_COMPLETED
                    )
                    for p in pending_tasks:
                        p.cancel()
                        with contextlib.suppress(BaseException):
                            await p
                    if not turn.is_set() and any(
                        t in done and not t.cancelled() for t in wait_tasks
                    ):
                        manual = True
                    rejected_access = oauth_rejected_access_for(
                        self.config.config_path, name
                    )
                    if manual:
                        ok = await self._complete_coordinated(
                            prepared,
                            open_browser=None,
                            wait_seconds=self.window_seconds,
                            rejected_access_token=rejected_access,
                        )
                    else:
                        ok = await self._complete_coordinated(
                            prepared,
                            open_browser=self.open_browser,
                            wait_seconds=self.window_seconds,
                            rejected_access_token=rejected_access,
                        )
                    if ok:
                        self._failed.discard(name)
                        if self.on_success is not None:
                            try:
                                await self.on_success(name)
                            except Exception as exc:
                                _log(name, f"post-login reconnect failed: {type(exc).__name__}: {exc}")
                        self._active.pop(name, None)
                        return True
                    self._failed.add(name)
                    self._active.pop(name, None)
                    await prepared.listener.close()
                    return False
                except asyncio.CancelledError:
                    await prepared.listener.close()
                    raise
                except Exception as exc:
                    _log(name, f"OAuth login failed: {type(exc).__name__}: {exc}")
                    self._failed.add(name)
                    self._active.pop(name, None)
                    await prepared.listener.close()
                    return False
                finally:
                    self._startup_pending.discard(name)

            tasks = {name: asyncio.create_task(run_one(name)) for name in plan}
            self._active.update(tasks)
            try:
                for name in plan:
                    task = tasks[name]
                    if task.done():
                        continue
                    turns[name].set()
                    await task
            finally:
                for name, task in tasks.items():
                    if not task.done():
                        task.cancel()
                for name, task in tasks.items():
                    with contextlib.suppress(BaseException):
                        await task
                # 关闭未完成/预准备失败任务的监听
                for name, prepared in list(prepared_map.items()):
                    if name not in tasks or tasks[name].done():
                        with contextlib.suppress(Exception):
                            await prepared.listener.close()
                self._startup_pending.difference_update(pending)

        self._startup_task = asyncio.create_task(startup_runner())

    async def close(self) -> None:
        """退出清理：停止等待/等锁、取消全部任务、关闭监听、释放锁。"""
        self._closed = True
        self._stop.set()
        tasks: list[asyncio.Task] = []
        if self._startup_task is not None and not self._startup_task.done():
            tasks.append(self._startup_task)
        tasks.extend(t for t in self._active.values() if not t.done())
        for task in tasks:
            task.cancel()
        for task in tasks:
            with contextlib.suppress(BaseException):
                await task
        self._active.clear()
