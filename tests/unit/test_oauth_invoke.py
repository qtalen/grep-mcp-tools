"""B14 第 4 段测试：调用中挂起登录、重试一次、超时失败、取消续行。"""

from __future__ import annotations

import asyncio
import contextlib
import time
from pathlib import Path

import httpx2
from mcp.server import MCPServer
from mcp.types import CallToolResult

from grep_mcp_tools import oauth
from grep_mcp_tools.config import Config, ServerEntry, Settings
from grep_mcp_tools.health import HealthRegistry
from grep_mcp_tools.index import close_all, handshake_all
from grep_mcp_tools.server import ProxyServer
from tests.shared.proc import wait_until_async
from tests.unit._oauth_server import FakeOAuthServer


def build_mcp() -> MCPServer:
    m = MCPServer("fake-oauth")

    @m.tool()
    def echo(text: str) -> str:
        """Echo text back."""
        return f"echo:{text}"

    return m


def text_of(result: CallToolResult) -> str:
    return "".join(
        block.text for block in result.content if hasattr(block, "text")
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


async def obtain_initial_token(srv: FakeOAuthServer, config_path: Path) -> oauth.TokenRecord:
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
    return rec


async def make_stack(
    tmp_path: Path,
    *,
    wait_seconds: float = 2.0,
    opener=None,
):
    srv = FakeOAuthServer()
    srv.mcp = build_mcp()
    await srv.start()
    config_path = tmp_path / "config.json"
    initial = await obtain_initial_token(srv, config_path)
    config = Config(
        servers={
            "svc": ServerEntry(name="svc", transport="http", url=srv.mcp_url())
        },
        settings=Settings(handshake_timeout=10, refresh_interval=600),
        config_path=config_path,
    )
    registry = HealthRegistry()
    connections = await handshake_all(config, registry)
    proxy = ProxyServer(config, registry, connections)
    coordinator = oauth.OAuthLoginCoordinator(
        config,
        on_success=proxy._complete_oauth_login,
        open_browser=opener or (lambda url: True),
        wait_seconds=wait_seconds,
    )
    proxy.login_coordinator = coordinator
    return srv, config, registry, connections, proxy, coordinator, initial


def revoke_access_and_refresh(srv: FakeOAuthServer, rec: oauth.TokenRecord, config_path: Path) -> None:
    srv.revoked_access_tokens.add(rec.tokens.access_token)
    srv.refresh_override_status = 400
    current = oauth.read_token_record(oauth.token_path(config_path, "svc"))
    if current is not None:
        current.expires_at = time.time() - 10
        oauth.write_token_record(oauth.token_path(config_path, "svc"), current)


async def test_invoke_401_triggers_login_retries_same_call_once_and_retriggers(
    tmp_path: Path,
) -> None:
    opened: list[str] = []
    callbacks: list[asyncio.Task] = []

    def opener(url: str) -> bool:
        opened.append(url)
        callbacks.append(simulate_callback_later(url, 0.05))
        return True

    srv, config, registry, connections, proxy, coordinator, rec = await make_stack(
        tmp_path, wait_seconds=3, opener=opener
    )
    try:
        first = await proxy.invoke("svc__echo", {"text": "one"})
        assert first.is_error is False
        assert "echo:one" in text_of(first)
        auth_before = len(
            [t for t in srv.token_requests if t.get("grant_type") == "authorization_code"]
        )
        assert auth_before == 1

        revoke_access_and_refresh(srv, rec, config.config_path)
        refresh_before = len(
            [t for t in srv.token_requests if t.get("grant_type") == "refresh_token"]
        )
        second = await proxy.invoke("svc__echo", {"text": "two"})
        for task in callbacks:
            await task
        assert second.is_error is False, text_of(second)
        assert "echo:two" in text_of(second)
        auth_after = len(
            [t for t in srv.token_requests if t.get("grant_type") == "authorization_code"]
        )
        assert auth_after == auth_before + 1  # 只换一次授权码，无重放
        refresh_after = len(
            [t for t in srv.token_requests if t.get("grant_type") == "refresh_token"]
        )
        # 401 后续期被拒 4xx 一次，不无限刷新
        assert refresh_after == refresh_before + 1
        assert len(opened) == 1
        assert registry.get("svc").state == "live"
        assert coordinator._failed == set()
        new_rec = oauth.read_token_record(oauth.token_path(config.config_path, "svc"))
        assert new_rec is not None and new_rec.tokens.access_token != rec.tokens.access_token

        # 成功后再次失效：允许再触发一次
        revoke_access_and_refresh(srv, new_rec, config.config_path)
        third = await proxy.invoke("svc__echo", {"text": "three"})
        for task in callbacks:
            await task
        assert third.is_error is False, text_of(third)
        assert "echo:three" in text_of(third)
        assert len(opened) == 2
    finally:
        await coordinator.close()
        await close_all(connections.values())
        await srv.stop()


async def test_invoke_login_timeout_returns_transport_failure_and_no_reopen(
    tmp_path: Path,
) -> None:
    opened: list[str] = []

    def opener(url: str) -> bool:
        opened.append(url)
        return True

    srv, config, registry, connections, proxy, coordinator, rec = await make_stack(
        tmp_path, wait_seconds=0.3, opener=opener
    )
    try:
        revoke_access_and_refresh(srv, rec, config.config_path)
        started = time.perf_counter()
        result = await proxy.invoke("svc__echo", {"text": "fail"})
        elapsed = time.perf_counter() - started
        assert result.is_error is True
        text = text_of(result)
        assert "OAuth login" in text
        assert "check_mcp_status" in text
        assert elapsed < 3.0
        assert len(opened) == 1
        # 等登录任务超时收尾并记入不重弹集合
        await wait_until_async(lambda: "svc" in coordinator._failed, deadline=3)
        second = await proxy.invoke("svc__echo", {"text": "again"})
        assert second.is_error is True
        assert "OAuth login" in text_of(second)
        assert len(opened) == 1
    finally:
        await coordinator.close()
        await close_all(connections.values())
        await srv.stop()


async def test_invoke_waiting_for_cross_process_lock_is_bounded(
    tmp_path: Path,
) -> None:
    opened: list[str] = []

    def opener(url: str) -> bool:
        opened.append(url)
        return True

    srv, config, registry, connections, proxy, coordinator, rec = await make_stack(
        tmp_path, wait_seconds=0.3, opener=opener
    )
    lock = oauth.FileLock(oauth.lock_path(config.config_path, "svc"))
    assert lock.try_acquire()
    try:
        revoke_access_and_refresh(srv, rec, config.config_path)
        started = time.perf_counter()
        result = await proxy.invoke("svc__echo", {"text": "locked"})
        elapsed = time.perf_counter() - started
        assert result.is_error is True
        assert elapsed < 3.0
        assert opened == []
        await wait_until_async(lambda: "svc" in coordinator._failed, deadline=3)
    finally:
        lock.release()
        await coordinator.close()
        await close_all(connections.values())
        await srv.stop()


async def test_cancelled_invoke_does_not_cancel_login_and_upstream_comes_live(
    tmp_path: Path,
) -> None:
    opened = asyncio.Event()
    callbacks: list[asyncio.Task] = []

    def opener(url: str) -> bool:
        callbacks.append(simulate_callback_later(url, 0.35))
        opened.set()
        return True

    srv, config, registry, connections, proxy, coordinator, rec = await make_stack(
        tmp_path, wait_seconds=3, opener=opener
    )
    try:
        revoke_access_and_refresh(srv, rec, config.config_path)
        invoke_task = asyncio.create_task(proxy.invoke("svc__echo", {"text": "late"}))
        await asyncio.wait_for(opened.wait(), timeout=5)
        await asyncio.sleep(0.05)
        invoke_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await invoke_task
        for task in callbacks:
            await task
        # 登录后台任务继续运行：写新 token、重握手、注册表恢复 live
        await wait_until_async(
            lambda: (
                (rec2 := oauth.read_token_record(oauth.token_path(config.config_path, "svc")))
                is not None
                and rec2.tokens.access_token != rec.tokens.access_token
                and registry.get("svc").state == "live"
            ),
            deadline=5,
        )
        again = await proxy.invoke("svc__echo", {"text": "after-cancel"})
        assert again.is_error is False, text_of(again)
        assert "echo:after-cancel" in text_of(again)
        # 只弹了一次登录（首次授权用于初始 token，这次是第二次）
        auth_count = len(
            [t for t in srv.token_requests if t.get("grant_type") == "authorization_code"]
        )
        assert auth_count == 2
    finally:
        await coordinator.close()
        await close_all(connections.values())
        await srv.stop()
