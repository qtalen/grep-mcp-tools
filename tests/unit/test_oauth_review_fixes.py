"""B14 第 4 轮审核第一层问题的回归测试（先红后绿）。"""

from __future__ import annotations

import asyncio
import contextlib
import time
from pathlib import Path

import httpx2
import pytest
from mcp.server import MCPServer
from mcp.types import CallToolResult

from grep_mcp_tools import oauth
from grep_mcp_tools.config import Config, ServerEntry, Settings
from grep_mcp_tools.health import HealthRegistry
from grep_mcp_tools.index import close_all, handshake_all
from grep_mcp_tools.server import ProxyServer
from tests.unit._oauth_server import FakeOAuthServer


def build_mcp() -> MCPServer:
    m = MCPServer("fake-review")

    @m.tool()
    def echo(text: str) -> str:
        """Echo text back."""
        return f"echo:{text}"

    return m


def make_config(tmp_path: Path, servers: dict[str, ServerEntry]) -> Config:
    return Config(
        servers=servers,
        settings=Settings(handshake_timeout=10, index_dir=str(tmp_path / "idx")),
        config_path=tmp_path / "config.json",
    )


def simulate_callback_later(url: str, delay: float = 0.0) -> asyncio.Task:
    async def run() -> None:
        if delay:
            await asyncio.sleep(delay)
        async with httpx2.AsyncClient(follow_redirects=False) as c:
            r = await c.get(url)
            assert r.status_code == 302, r.text
            cb = await c.get(r.headers["location"])
            assert cb.status_code == 200

    return asyncio.create_task(run())


def text_of(result: CallToolResult) -> str:
    return "".join(
        block.text for block in result.content if hasattr(block, "text")
    )


async def login_server(config: Config, name: str, server_url: str) -> None:
    prepared = await oauth.prepare_login(
        server_name=name, server_url=server_url, config_path=config.config_path
    )
    callbacks = [simulate_callback_later(prepared.authorization_url, 0)]
    ok = await oauth.complete_login(
        prepared,
        config_path=config.config_path,
        open_browser=lambda url: True,
        wait_seconds=3,
    )
    for task in callbacks:
        await task
    assert ok is True


async def test_public_http_upstream_without_authorization_header_stays_live(
    tmp_path: Path,
) -> None:
    """问题 1：无 token、上游不需要认证时请求照常成功（握手不抛 OAuthLoginRequired）。"""
    srv = FakeOAuthServer()
    srv.mcp = build_mcp()
    srv.protect_mcp = False
    await srv.start()
    try:
        config = make_config(
            tmp_path,
            {"pub": ServerEntry(name="pub", transport="http", url=srv.mcp_url())},
        )
        registry = HealthRegistry()
        connections = await handshake_all(config, registry)
        try:
            assert registry.get("pub").state == "live"
            assert srv.register_requests == []
        finally:
            await close_all(connections.values())
    finally:
        await srv.stop()


async def test_ordinary_403_is_not_oauth_challenge(tmp_path: Path) -> None:
    """问题 5：无 insufficient_scope 的普通 403 原样返回，不续期、不当挑战。"""
    srv = FakeOAuthServer()
    srv.mcp = build_mcp()
    srv.mcp_force_status = 403
    await srv.start()
    try:
        config_path = tmp_path / "config.json"
        auth = oauth.build_oauth_auth(
            ServerEntry(name="svc", transport="http", url=srv.mcp_url()), config_path
        )
        assert auth is not None
        async with httpx2.AsyncClient(auth=auth) as client:
            response = await client.post(srv.mcp_url())
        assert response.status_code == 403
        assert auth.login_required is False
        assert srv.register_requests == []
        assert not [t for t in srv.token_requests if t.get("grant_type") == "refresh_token"]
    finally:
        await srv.stop()


@pytest.mark.parametrize("trigger", ["immediate", "startup"])
async def test_rejected_unexpired_token_still_triggers_login_and_replaces_token(
    tmp_path: Path, trigger: str
) -> None:
    """问题 2：盘上 token 未过期但被拒且续期无法救回时，必须弹登录并换新 token。

    ``trigger`` 覆盖调用触发（immediate）与启动/刷新队列入口（startup，读取被拒 token）。
    """
    srv = FakeOAuthServer()
    srv.mcp = build_mcp()
    await srv.start()
    srv.reject_registration = False
    try:
        config = make_config(
            tmp_path,
            {"svc": ServerEntry(name="svc", transport="http", url=srv.mcp_url())},
        )
        config_path = config.config_path
        prepared = await oauth.prepare_login(
            server_name="svc", server_url=srv.mcp_url(), config_path=config_path
        )
        callbacks = [simulate_callback_later(prepared.authorization_url, 0)]
        ok = await oauth.complete_login(
            prepared,
            config_path=config_path,
            open_browser=lambda url: True,
            wait_seconds=3,
        )
        for task in callbacks:
            await task
        assert ok is True
        rec = oauth.read_token_record(oauth.token_path(config_path, "svc"))
        assert rec is not None
        rec.tokens.refresh_token = None
        oauth.write_token_record(oauth.token_path(config_path, "svc"), rec)
        srv.revoked_access_tokens.add(rec.tokens.access_token)
        # 本地仍认为未过期
        assert rec.expires_at is not None and rec.expires_at > time.time()

        registry = HealthRegistry()
        connections = await handshake_all(config, registry)
        assert registry.get("svc").state == "unreachable"
        opened: list[str] = []
        new_callbacks: list[asyncio.Task] = []

        def opener(url: str) -> bool:
            opened.append(url)
            new_callbacks.append(simulate_callback_later(url, 0.05))
            return True

        coordinator = oauth.OAuthLoginCoordinator(
            config, open_browser=opener, wait_seconds=3
        )
        try:
            if trigger == "immediate":
                task = coordinator.request_login("svc", immediate=True)
                assert task is not None
                assert await asyncio.wait_for(task, timeout=6) is True
            else:
                coordinator.enqueue_startup(["svc"])
                assert coordinator._startup_task is not None
                await asyncio.wait_for(coordinator._startup_task, timeout=6)
            for cb in new_callbacks:
                await cb
            assert len(opened) == 1
            new_rec = oauth.read_token_record(oauth.token_path(config_path, "svc"))
            assert new_rec is not None
            assert new_rec.tokens.access_token != rec.tokens.access_token
            assert "svc" not in coordinator._failed
        finally:
            await coordinator.close()
            await close_all(connections.values())
    finally:
        await srv.stop()


async def test_refresh_round_logins_serialized_via_queue(tmp_path: Path) -> None:
    """问题 3：刷新轮同时发现两个上游需登录时，经队列按序一次只自动打开一个。"""
    srv_a = FakeOAuthServer()
    srv_a.mcp = build_mcp()
    await srv_a.start()
    srv_b = FakeOAuthServer()
    srv_b.mcp = build_mcp()
    await srv_b.start()
    try:
        config = make_config(
            tmp_path,
            {
                "a": ServerEntry(name="a", transport="http", url=srv_a.mcp_url()),
                "b": ServerEntry(name="b", transport="http", url=srv_b.mcp_url()),
            },
        )
        await login_server(config, "a", srv_a.mcp_url())
        await login_server(config, "b", srv_b.mcp_url())
        registry = HealthRegistry()
        connections = await handshake_all(config, registry)
        assert registry.get("a").state == "live"
        assert registry.get("b").state == "live"
        opened: list[str] = []
        a_opened = asyncio.Event()
        callbacks: list[asyncio.Task] = []

        def opener(url: str) -> bool:
            if url.startswith(srv_a.base_url):
                opened.append("a")
                callbacks.append(simulate_callback_later(url, 0.4))
                a_opened.set()
            else:
                opened.append("b")
                callbacks.append(simulate_callback_later(url, 0.05))
            return True

        proxy = ProxyServer(config, registry, connections)
        coordinator = oauth.OAuthLoginCoordinator(
            config,
            on_success=proxy._complete_oauth_login,
            open_browser=opener,
            wait_seconds=4,
        )
        proxy.login_coordinator = coordinator
        from grep_mcp_tools.server import _refresh_round

        try:
            for name, srv in (("a", srv_a), ("b", srv_b)):
                rec = oauth.read_token_record(oauth.token_path(config.config_path, name))
                assert rec is not None
                rec.expires_at = time.time() - 10
                oauth.write_token_record(oauth.token_path(config.config_path, name), rec)
                srv.revoked_access_tokens.add(rec.tokens.access_token)
                srv.refresh_override_status = 400
            await _refresh_round(proxy, config, registry, connections)
            await asyncio.wait_for(a_opened.wait(), timeout=5)
            await asyncio.sleep(0.15)
            assert opened == ["a"], f"b 不应在 a 仍等待回调时自动打开: {opened}"
            deadline = time.perf_counter() + 8
            while time.perf_counter() < deadline and len(opened) < 2:
                await asyncio.sleep(0.05)
            assert opened == ["a", "b"]
            for cb in callbacks:
                await cb
            deadline = time.perf_counter() + 8
            while time.perf_counter() < deadline and coordinator._active:
                await asyncio.sleep(0.05)
            assert not coordinator._active
            assert "a" not in coordinator._failed and "b" not in coordinator._failed
        finally:
            await coordinator.close()
            await close_all(connections.values())
    finally:
        await srv_a.stop()
        await srv_b.stop()


async def test_invoke_triggered_login_not_blocked_by_startup_queue(tmp_path: Path) -> None:
    """N1：调用触发的登录必须立即打开，不被另一上游的启动登录窗口挡住。"""
    srv_a = FakeOAuthServer()
    srv_a.mcp = build_mcp()
    await srv_a.start()
    srv_b = FakeOAuthServer()
    srv_b.mcp = build_mcp()
    await srv_b.start()
    try:
        config = make_config(
            tmp_path,
            {
                "a": ServerEntry(name="a", transport="http", url=srv_a.mcp_url()),
                "b": ServerEntry(name="b", transport="http", url=srv_b.mcp_url()),
            },
        )
        await login_server(config, "b", srv_b.mcp_url())
        registry = HealthRegistry()
        connections = await handshake_all(config, registry)
        assert registry.get("b").state == "live"
        assert registry.get("a").state == "unreachable"
        loop = asyncio.get_running_loop()
        a_opened = asyncio.Event()
        a_open_time: list[float] = []
        b_opened = asyncio.Event()
        b_open_time: list[float] = []
        callbacks: list[asyncio.Task] = []

        def opener(url: str) -> bool:
            if url.startswith(srv_a.base_url):
                a_open_time.append(loop.time())
                a_opened.set()
            else:
                b_open_time.append(loop.time())
                callbacks.append(simulate_callback_later(url, 0.05))
                b_opened.set()
            return True

        proxy = ProxyServer(config, registry, connections)
        coordinator = oauth.OAuthLoginCoordinator(
            config,
            on_success=proxy._complete_oauth_login,
            open_browser=opener,
            wait_seconds=4,
        )
        proxy.login_coordinator = coordinator
        try:
            coordinator.enqueue_startup(["a"])
            await asyncio.wait_for(a_opened.wait(), timeout=5)
            rec = oauth.read_token_record(oauth.token_path(config.config_path, "b"))
            assert rec is not None
            srv_b.revoked_access_tokens.add(rec.tokens.access_token)
            srv_b.refresh_override_status = 400
            invoke_task = asyncio.create_task(
                proxy.invoke("b__echo", {"text": "late"})
            )
            await asyncio.wait_for(b_opened.wait(), timeout=2.0)
            delay = b_open_time[0] - a_open_time[0]
            assert delay < coordinator.window_seconds, f"b 登录被启动队列挡住了 {delay:.2f}s"
            for cb in callbacks:
                await cb
            result = await asyncio.wait_for(invoke_task, timeout=8)
            assert result.is_error is False, text_of(result)
            assert "echo:late" in text_of(result)
            assert "b" not in coordinator._failed
        finally:
            await coordinator.close()
            await close_all(connections.values())
    finally:
        await srv_a.stop()
        await srv_b.stop()


async def test_sse_invoke_401_waits_for_login_retries_and_no_traceback(
    tmp_path: Path, capsys
) -> None:
    """问题 4：SSE 上游调用期 401 必须触发挂起登录并重试成功，stderr 无 traceback。"""
    srv = FakeOAuthServer()
    srv.mcp = build_mcp()
    await srv.start()
    try:
        config = make_config(
            tmp_path,
            {"svc": ServerEntry(name="svc", transport="sse", url=srv.sse_url())},
        )
        config_path = config.config_path
        prepared = await oauth.prepare_login(
            server_name="svc", server_url=srv.sse_url(), config_path=config_path
        )
        callbacks = [simulate_callback_later(prepared.authorization_url, 0)]
        ok = await oauth.complete_login(
            prepared,
            config_path=config_path,
            open_browser=lambda url: True,
            wait_seconds=3,
        )
        for task in callbacks:
            await task
        assert ok is True
        rec = oauth.read_token_record(oauth.token_path(config_path, "svc"))
        assert rec is not None

        registry = HealthRegistry()
        connections = await handshake_all(config, registry)
        assert registry.get("svc").state == "live"
        proxy = ProxyServer(config, registry, connections)
        opened: list[str] = []
        login_callbacks: list[asyncio.Task] = []

        def opener(url: str) -> bool:
            opened.append(url)
            login_callbacks.append(simulate_callback_later(url, 0.05))
            return True

        coordinator = oauth.OAuthLoginCoordinator(
            config,
            on_success=proxy._complete_oauth_login,
            open_browser=opener,
            wait_seconds=3,
        )
        proxy.login_coordinator = coordinator
        try:
            capsys.readouterr()
            srv.revoked_access_tokens.add(rec.tokens.access_token)
            srv.refresh_override_status = 400
            result = await asyncio.wait_for(
                proxy.invoke("svc__echo", {"text": "sse-late"}), timeout=8
            )
            for cb in login_callbacks:
                await cb
            assert result.is_error is False, text_of(result)
            assert "echo:sse-late" in text_of(result)
            assert len(opened) == 1
            err = capsys.readouterr().err
            assert "Traceback" not in err
            assert "Error in post_writer" not in err
        finally:
            await coordinator.close()
            await close_all(connections.values())
    finally:
        await srv.stop()


async def test_403_insufficient_scope_is_still_challenge(tmp_path: Path) -> None:
    """问题 5 正例：403 + insufficient_scope 仍进入 OAuth 挑战。"""

    from starlette.applications import Starlette
    from starlette.responses import JSONResponse
    from starlette.routing import Route
    import uvicorn

    async def forbidden(request):
        return JSONResponse(
            {"error": "forbidden"},
            status_code=403,
            headers={"WWW-Authenticate": 'Bearer error="insufficient_scope"'},
        )

    app = Starlette(routes=[Route("/mcp", forbidden, methods=["POST"])])
    config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error", access_log=False)
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve())
    while not server.started:
        if task.done():
            await task
        await asyncio.sleep(0.02)
    port = server.servers[0].sockets[0].getsockname()[1]
    try:
        auth = oauth.build_oauth_auth(
            ServerEntry(name="svc", transport="http", url=f"http://127.0.0.1:{port}/mcp"),
            tmp_path / "config.json",
        )
        assert auth is not None
        async with httpx2.AsyncClient(auth=auth) as client:
            with pytest.raises(oauth.OAuthLoginRequired):
                await client.post(f"http://127.0.0.1:{port}/mcp")
        assert auth.login_required is True
    finally:
        server.should_exit = True
        with contextlib.suppress(BaseException):
            await task
