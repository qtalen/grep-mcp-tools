"""B14 第 3 段测试：握手接线、后台登录队列、失败不重弹、退出清理。"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx2
import pytest
from mcp.server import MCPServer

from grep_mcp_tools import oauth
from grep_mcp_tools.config import Config, ServerEntry, Settings
from grep_mcp_tools.health import HealthRegistry
from grep_mcp_tools.index import close_all, handshake_all
from tests.shared.proc import wait_until_async
from tests.unit._oauth_server import FakeOAuthServer


def build_mcp(name: str = "fake") -> MCPServer:
    m = MCPServer(name)

    @m.tool()
    def ping() -> str:
        """Ping the fake upstream."""
        return "pong"

    return m


async def start_server() -> FakeOAuthServer:
    srv = FakeOAuthServer()
    srv.mcp = build_mcp()
    await srv.start()
    return srv


def make_config(tmp_path: Path, servers: dict[str, ServerEntry]) -> Config:
    return Config(
        servers=servers,
        settings=Settings(handshake_timeout=10, index_dir=str(tmp_path / "idx")),
        config_path=tmp_path / "config.json",
    )


def entry_for(name: str, srv: FakeOAuthServer, transport: str = "http") -> ServerEntry:
    url = srv.mcp_url()
    return ServerEntry(name=name, transport=transport, url=url)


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


async def test_handshake_without_token_is_immediate_and_does_not_register(
    tmp_path: Path,
) -> None:
    async with await start_server() as srv:
        config = make_config(tmp_path, {"svc": entry_for("svc", srv)})
        registry = HealthRegistry()
        started = time.perf_counter()
        connections = await handshake_all(config, registry)
        elapsed = time.perf_counter() - started
        try:
            assert elapsed < 3.0
            assert srv.register_requests == []
            health = registry.get("svc")
            assert health is not None
            assert health.state == "unreachable"
            assert "OAuth login required" in (health.reason or "")
            assert connections["svc"].oauth_login_required is True
            assert connections["svc"].client is None
        finally:
            await close_all(connections.values())


async def test_startup_queue_serial_opens_in_config_order_and_lists_all_links(
    tmp_path: Path, capsys
) -> None:
    srv_a = await start_server()
    srv_b = await start_server()
    try:
        config = make_config(
            tmp_path,
            {"a": entry_for("a", srv_a), "b": entry_for("b", srv_b)},
        )
        registry = HealthRegistry()
        connections = await handshake_all(config, registry)
        try:
            assert srv_a.register_requests == []
            assert srv_b.register_requests == []
            capsys.readouterr()  # 丢弃握手 stderr

            opened: list[str] = []
            opened_at: list[float] = []
            callbacks: list[asyncio.Task] = []

            def opener(url: str) -> bool:
                opened.append(url)
                opened_at.append(time.perf_counter())
                callbacks.append(simulate_callback_later(url, 0.15))
                return True

            coordinator = oauth.OAuthLoginCoordinator(
                config, open_browser=opener, wait_seconds=3
            )
            coordinator.enqueue_startup(["a", "b"])
            assert coordinator._startup_task is not None
            await asyncio.wait_for(coordinator._startup_task, timeout=6)
            for task in callbacks:
                await task
            captured = capsys.readouterr().err

            assert len(opened) == 2
            assert opened == [
                coordinator._prepared_urls["a"],
                coordinator._prepared_urls["b"],
            ]
            assert opened_at[1] - opened_at[0] >= 0.1
            assert len(srv_a.register_requests) == 1
            assert len(srv_b.register_requests) == 1
            assert oauth.token_path(config.config_path, "a").exists()
            assert oauth.token_path(config.config_path, "b").exists()
            # stderr 一次列出全部带服务名链接，无 traceback
            assert f"a: OAuth login required: {coordinator._prepared_urls['a']}" in captured
            assert f"b: OAuth login required: {coordinator._prepared_urls['b']}" in captured
            assert "Traceback" not in captured
        finally:
            await close_all(connections.values())
    finally:
        await srv_a.stop()
        await srv_b.stop()


async def test_early_manual_callback_on_later_link_skips_its_browser(
    tmp_path: Path,
) -> None:
    srv_a = await start_server()
    srv_b = await start_server()
    try:
        config = make_config(
            tmp_path,
            {"a": entry_for("a", srv_a), "b": entry_for("b", srv_b)},
        )
        opened: list[str] = []
        first_opened = asyncio.Event()

        def opener(url: str) -> bool:
            opened.append(url)
            first_opened.set()
            return True

        coordinator = oauth.OAuthLoginCoordinator(
            config, open_browser=opener, wait_seconds=2
        )
        coordinator.enqueue_startup(["a", "b"])
        await asyncio.wait_for(first_opened.wait(), timeout=5)
        await wait_until_async(lambda: "b" in coordinator._prepared_urls, deadline=5)
        # 用户先点后面的 b 链接完成回调
        await simulate_callback_later(coordinator._prepared_urls["b"], 0)
        await wait_until_async(
            lambda: oauth.token_path(config.config_path, "b").exists(), deadline=5
        )
        assert opened == [coordinator._prepared_urls["a"]]
        # 再点 a 让队列结束
        await simulate_callback_later(opened[0], 0)
        assert coordinator._startup_task is not None
        await asyncio.wait_for(coordinator._startup_task, timeout=5)
        assert opened == [coordinator._prepared_urls["a"]]
        assert oauth.token_path(config.config_path, "a").exists()
    finally:
        await srv_a.stop()
        await srv_b.stop()


async def test_failed_login_not_reopened_in_process_but_restart_can_open(
    tmp_path: Path, capsys
) -> None:
    async with await start_server() as srv:
        config = make_config(tmp_path, {"svc": entry_for("svc", srv)})
        opened: list[str] = []

        def no_callback_opener(url: str) -> bool:
            opened.append(url)
            return True

        coordinator = oauth.OAuthLoginCoordinator(
            config, open_browser=no_callback_opener, wait_seconds=0.25
        )
        coordinator.enqueue_startup(["svc"])
        assert coordinator._startup_task is not None
        await asyncio.wait_for(coordinator._startup_task, timeout=3)
        assert len(opened) == 1
        assert not oauth.token_path(config.config_path, "svc").exists()
        assert coordinator._failed == {"svc"}
        # 同进程再次触发：不自动弹
        assert coordinator.request_login("svc", immediate=True) is None
        assert len(opened) == 1
        await coordinator.close()
        captured = capsys.readouterr().err
        assert "Traceback" not in captured
        assert len(srv.register_requests) == 1

        # 新进程（新协调器）可再弹
        opened2: list[str] = []
        callbacks: list[asyncio.Task] = []

        def opener2(url: str) -> bool:
            opened2.append(url)
            callbacks.append(simulate_callback_later(url, 0))
            return True

        coordinator2 = oauth.OAuthLoginCoordinator(
            config, open_browser=opener2, wait_seconds=2
        )
        coordinator2.enqueue_startup(["svc"])
        assert coordinator2._startup_task is not None
        await asyncio.wait_for(coordinator2._startup_task, timeout=5)
        for task in callbacks:
            await task
        assert len(opened2) == 1
        assert oauth.token_path(config.config_path, "svc").exists()
        await coordinator2.close()


async def test_success_allows_retrigger_after_token_loss(tmp_path: Path) -> None:
    async with await start_server() as srv:
        config = make_config(tmp_path, {"svc": entry_for("svc", srv)})
        opened: list[str] = []
        callbacks: list[asyncio.Task] = []

        def opener(url: str) -> bool:
            opened.append(url)
            callbacks.append(simulate_callback_later(url, 0))
            return True

        coordinator = oauth.OAuthLoginCoordinator(
            config, open_browser=opener, wait_seconds=2
        )
        task = coordinator.request_login("svc", immediate=True)
        assert task is not None
        assert await asyncio.wait_for(task, timeout=5) is True
        for c in callbacks:
            await c
        token = oauth.token_path(config.config_path, "svc")
        assert token.exists()
        assert coordinator._failed == set()

        token.unlink()
        task2 = coordinator.request_login("svc", immediate=True)
        assert task2 is not None
        assert await asyncio.wait_for(task2, timeout=5) is True
        for c in callbacks:
            await c
        assert len(opened) == 2
        assert token.exists()
        await coordinator.close()


@pytest.mark.parametrize(
    "case",
    ["prm_404", "prm_500", "as_500", "register_rejected", "token_400", "token_500"],
)
async def test_prepare_and_callback_failures_are_self_contained(
    tmp_path: Path, capsys, case: str
) -> None:
    srv = FakeOAuthServer()
    srv.mcp = build_mcp()
    if case == "prm_404":
        srv.prm_status = 404
    elif case == "prm_500":
        srv.prm_status = 500
    elif case == "as_500":
        srv.as_metadata_status = 500
    elif case == "register_rejected":
        srv.reject_registration = True
    elif case == "token_400":
        srv.code_exchange_status = 400
    elif case == "token_500":
        srv.code_exchange_status = 500
    await srv.start()
    try:
        config = make_config(tmp_path, {"svc": entry_for("svc", srv)})
        opened: list[str] = []
        callbacks: list[asyncio.Task] = []

        def opener(url: str) -> bool:
            opened.append(url)
            callbacks.append(simulate_callback_later(url, 0))
            return True

        coordinator = oauth.OAuthLoginCoordinator(
            config, open_browser=opener, wait_seconds=1
        )
        task = coordinator.request_login("svc", immediate=True)
        assert task is not None
        ok = await asyncio.wait_for(task, timeout=5)
        for c in callbacks:
            await c
        captured = capsys.readouterr().err
        assert ok is False
        assert "svc" in coordinator._failed
        assert not oauth.token_path(config.config_path, "svc").exists()
        assert "OAuth login failed" in captured
        assert "Traceback" not in captured
        if case in ("token_400", "token_500"):
            assert len(opened) == 1
        else:
            assert opened == []
        # 失败后不再自动弹
        assert coordinator.request_login("svc", immediate=True) is None
        await coordinator.close()
    finally:
        await srv.stop()


async def test_headless_browser_unavailable_smoke_keeps_link_and_unreachable(
    tmp_path: Path, capsys, monkeypatch
) -> None:
    """5.4 无头/浏览器不可用冒烟：stdlib webbrowser 打不开时仍输出完整链接、不崩、保持 unreachable。"""
    async with await start_server() as srv:
        config = make_config(tmp_path, {"svc": entry_for("svc", srv)})
        registry = HealthRegistry()
        connections = await handshake_all(config, registry)
        try:
            # 模拟无桌面/无浏览器：webbrowser.open 返回 False（真实 Windows 会回落默认浏览器，故用替身）
            monkeypatch.setattr(oauth.webbrowser, "open", lambda url: False)
            coordinator = oauth.OAuthLoginCoordinator(config, wait_seconds=0.25)
            task = coordinator.request_login("svc", immediate=True)
            assert task is not None
            assert await asyncio.wait_for(task, timeout=3) is False
            err = capsys.readouterr().err
            url = coordinator._prepared_urls["svc"]
            assert "svc: OAuth login required:" in err
            assert url in err
            assert "could not open browser" in err
            health = registry.get("svc")
            assert health is not None
            assert health.state == "unreachable"
            assert "OAuth login required" in (health.reason or "")
            await coordinator.close()
        finally:
            await close_all(connections.values())


async def test_browser_open_failure_logs_full_link_and_does_not_crash(
    tmp_path: Path, capsys
) -> None:
    async with await start_server() as srv:
        config = make_config(tmp_path, {"svc": entry_for("svc", srv)})
        coordinator = oauth.OAuthLoginCoordinator(
            config, open_browser=lambda url: False, wait_seconds=0.25
        )
        task = coordinator.request_login("svc", immediate=True)
        assert task is not None
        assert await asyncio.wait_for(task, timeout=3) is False
        err = capsys.readouterr().err
        url = coordinator._prepared_urls["svc"]
        assert url in err
        assert "could not open browser" in err
        assert "svc" in coordinator._failed
        await coordinator.close()


async def test_exit_while_waiting_callback_is_fast_and_closes_listener(
    tmp_path: Path,
) -> None:
    async with await start_server() as srv:
        config = make_config(tmp_path, {"svc": entry_for("svc", srv)})
        opened = asyncio.Event()
        coordinator = oauth.OAuthLoginCoordinator(
            config,
            open_browser=lambda url: (opened.set(), True)[1],
            wait_seconds=30,
        )
        coordinator.enqueue_startup(["svc"])
        await asyncio.wait_for(opened.wait(), timeout=5)
        url = coordinator._prepared_urls["svc"]
        redirect = parse_qs(urlparse(url).query)["redirect_uri"][0]
        port = urlparse(redirect).port
        assert port is not None
        started = time.perf_counter()
        await asyncio.wait_for(coordinator.close(), timeout=2)
        elapsed = time.perf_counter() - started
        assert elapsed < 1.0
        # 监听已关闭：端口不可连接
        with pytest.raises(OSError):
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            writer.close()
            await writer.wait_closed()


async def test_exit_while_waiting_lock_is_fast_and_releases_lock(tmp_path: Path) -> None:
    async with await start_server() as srv:
        config = make_config(tmp_path, {"svc": entry_for("svc", srv)})
        lock = oauth.FileLock(oauth.lock_path(config.config_path, "svc"))
        assert lock.try_acquire()
        opened: list[str] = []
        coordinator = oauth.OAuthLoginCoordinator(
            config,
            open_browser=lambda url: opened.append(url) or True,
            wait_seconds=30,
        )
        import threading

        before_threads = {t.ident for t in threading.enumerate()}
        task = coordinator.request_login("svc", immediate=True)
        assert task is not None
        await asyncio.sleep(0.15)
        started = time.perf_counter()
        await asyncio.wait_for(coordinator.close(), timeout=2)
        elapsed = time.perf_counter() - started
        assert elapsed < 1.0
        assert opened == []
        # 等锁用异步短轮询，不留下阻塞线程
        # 等锁用异步短轮询，不留下阻塞线程（阻塞实现会占用 asyncio 默认线程池线程）
        extra_threads = [
            t.name
            for t in threading.enumerate()
            if t.ident not in before_threads
        ]
        assert not [name for name in extra_threads if name.startswith("asyncio")], extra_threads
        lock.release()
        # 协调器退出后锁文件可再次获取
        check = oauth.FileLock(oauth.lock_path(config.config_path, "svc"))
        assert check.try_acquire()
        check.release()


async def test_secrets_stay_out_of_index_status_search_calllog_stdout(
    tmp_path: Path, capsys
) -> None:
    from mcp import Client

    from grep_mcp_tools.calllog import CallLog
    from grep_mcp_tools.server import ProxyServer, status_text

    async with await start_server() as srv:
        config = make_config(tmp_path, {"svc": entry_for("svc", srv)})
        registry = HealthRegistry()
        connections = await handshake_all(config, registry)
        call_log_path = tmp_path / "call_log.jsonl"
        call_log = CallLog.open(call_log_path)
        proxy = ProxyServer(config, registry, connections, call_log=call_log)
        callbacks: list[asyncio.Task] = []

        def opener(url: str) -> bool:
            callbacks.append(simulate_callback_later(url, 0))
            return True

        coordinator = oauth.OAuthLoginCoordinator(
            config,
            on_success=proxy._complete_oauth_login,
            open_browser=opener,
            wait_seconds=2,
        )
        proxy.login_coordinator = coordinator
        try:
            coordinator.enqueue_startup(["svc"])
            assert coordinator._startup_task is not None
            await asyncio.wait_for(coordinator._startup_task, timeout=5)
            for task in callbacks:
                await task
            assert registry.get("svc").state == "live"
            rec = oauth.read_token_record(oauth.token_path(config.config_path, "svc"))
            assert rec is not None
            token = rec.tokens.access_token
            login_url = coordinator._prepared_urls["svc"]
            login_err = capsys.readouterr()
            assert login_url in login_err.err
            assert token not in login_err.err
            assert "Bearer" not in login_err.err

            async with Client(proxy.mcp) as client:
                search = await client.call_tool(
                    "search_mcp_tool", {"keywords": ["ping"]}
                )
                search_text = "".join(
                    b.text for b in search.content if hasattr(b, "text")
                )
                status = await client.call_tool("check_mcp_status", {})
                status_out = "".join(
                    b.text for b in status.content if hasattr(b, "text")
                )
                invoked = await client.call_tool(
                    "invoke_this_tool", {"target": "svc__ping", "params": {}}
                )
                assert invoked.is_error is False
            status_text_value = status_text(registry)
            index_text = (config.index_root() / "svc.jsonl").read_text(
                encoding="utf-8"
            )
            status_json = (config.index_root() / "_status.json").read_text(
                encoding="utf-8"
            )
            description = proxy._render_search_description()
            call_log.close()
            call_log_text = call_log_path.read_text(encoding="utf-8")
            after = capsys.readouterr()

            for artifact in (
                search_text,
                status_out,
                status_text_value,
                index_text,
                status_json,
                description,
                call_log_text,
                after.out,
            ):
                assert token not in artifact
                assert "Bearer " not in artifact
                assert "Authorization" not in artifact
                assert login_url not in artifact
                assert "code_challenge" not in artifact
            assert token not in after.err
            assert "OAuth login" not in call_log_text
        finally:
            await coordinator.close()
            await close_all(connections.values())


async def test_refresh_round_hands_login_required_to_coordinator(
    tmp_path: Path,
) -> None:
    """刷新轮发现需要登录 → 标 unreachable 且交协调器（失败后不每轮重弹）。"""

    async with await start_server() as srv:
        config = make_config(tmp_path, {"svc": entry_for("svc", srv)})
        registry = HealthRegistry()
        connections = await handshake_all(config, registry)
        conn = connections["svc"]
        opened: list[str] = []

        coordinator = oauth.OAuthLoginCoordinator(
            config,
            open_browser=lambda url: opened.append(url) or True,
            wait_seconds=0.25,
        )
        from grep_mcp_tools.server import _refresh_round, ProxyServer

        proxy = ProxyServer(config, registry, connections, login_coordinator=coordinator)
        try:
            # 先拿一次 token 并上线
            prep = await oauth.prepare_login(
                server_name="svc", server_url=srv.mcp_url(), config_path=config.config_path
            )
            callbacks = [simulate_callback_later(prep.authorization_url, 0.05)]
            ok = await oauth.complete_login(
                prep,
                config_path=config.config_path,
                open_browser=lambda url: True,
                wait_seconds=2,
            )
            for c in callbacks:
                await c
            assert ok is True
            await conn.restart(10, registry, config.index_root())
            assert registry.get("svc").state == "live"

            # 令 token 过期且 refresh 被拒 400
            rec = oauth.read_token_record(oauth.token_path(config.config_path, "svc"))
            assert rec is not None
            rec.expires_at = time.time() - 10
            oauth.write_token_record(oauth.token_path(config.config_path, "svc"), rec)
            srv.revoked_access_tokens.add(rec.tokens.access_token)
            srv.refresh_override_status = 400

            await _refresh_round(proxy, config, registry, connections)
            await wait_until_async(lambda: len(opened) == 1, deadline=5)
            assert registry.get("svc").state == "unreachable"
            assert "OAuth login required" in (registry.get("svc").reason or "")
            # 等登录任务失败并记入不重弹集合
            await wait_until_async(lambda: "svc" in coordinator._failed, deadline=3)
            assert len(opened) == 1
            # 下一轮刷新不再自动弹
            await _refresh_round(proxy, config, registry, connections)
            await asyncio.sleep(0.3)
            assert len(opened) == 1
        finally:
            await coordinator.close()
            await close_all(connections.values())
