"""B14 回调监听与登录边界测试（state/code/路径/打开器失败/端口失败）。"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

import httpx2
import pytest

from grep_mcp_tools import oauth
from tests.unit._oauth_server import FakeOAuthServer


async def test_callback_validates_state_and_code(tmp_path: Path) -> None:
    config_path = tmp_path / "config.json"
    async with FakeOAuthServer() as srv:
        prepared = await oauth.prepare_login(
            server_name="svc", server_url=srv.mcp_url(), config_path=config_path
        )
        try:
            # 错误 state 被拒绝且不写 token
            bad_state = f"{prepared.redirect_uri}?code=abc&state=wrong"
            async with httpx2.AsyncClient() as c:
                resp = await c.get(bad_state)
            assert resp.status_code == 200
            ok = await oauth.complete_login(
                prepared,
                config_path=config_path,
                open_browser=lambda url: True,
                wait_seconds=0.3,
            )
            assert ok is False
            assert not oauth.token_path(config_path, "svc").exists()
        except Exception:
            await prepared.listener.close()
            raise

    async with FakeOAuthServer() as srv:
        prepared = await oauth.prepare_login(
            server_name="svc", server_url=srv.mcp_url(), config_path=config_path
        )
        try:
            # 缺 code 被拒绝
            missing_code = f"{prepared.redirect_uri}?state={prepared.state}"
            async with httpx2.AsyncClient() as c:
                await c.get(missing_code)
            ok = await oauth.complete_login(
                prepared,
                config_path=config_path,
                open_browser=lambda url: True,
                wait_seconds=0.3,
            )
            assert ok is False
            assert not oauth.token_path(config_path, "svc").exists()
        except Exception:
            await prepared.listener.close()
            raise


async def test_callback_error_param_rejected(tmp_path: Path) -> None:
    config_path = tmp_path / "config.json"
    async with FakeOAuthServer() as srv:
        prepared = await oauth.prepare_login(
            server_name="svc", server_url=srv.mcp_url(), config_path=config_path
        )
        target = f"{prepared.redirect_uri}?error=access_denied&state={prepared.state}"
        async with httpx2.AsyncClient() as c:
            await c.get(target)
        ok = await oauth.complete_login(
            prepared,
            config_path=config_path,
            open_browser=lambda url: True,
            wait_seconds=1,
        )
        assert ok is False
        assert not oauth.token_path(config_path, "svc").exists()


async def test_callback_unrelated_path_and_bad_request_do_not_resolve(tmp_path: Path) -> None:
    config_path = tmp_path / "config.json"
    async with FakeOAuthServer() as srv:
        prepared = await oauth.prepare_login(
            server_name="svc", server_url=srv.mcp_url(), config_path=config_path
        )
        port = prepared.listener.port
        try:
            async with httpx2.AsyncClient() as c:
                other = await c.get(f"http://127.0.0.1:{port}/other?code=1&state={prepared.state}")
                assert other.status_code == 404
                # 发一个非 HTTP 垃圾请求，监听不应崩
                reader, writer = await asyncio.open_connection("127.0.0.1", port)
                writer.write(b"GARBAGE\r\n\r\n")
                await writer.drain()
                await reader.read(10)
                writer.close()
                await writer.wait_closed()
            # 之后正常回调仍然成功
            async def simulate() -> None:
                await asyncio.sleep(0.02)
                async with httpx2.AsyncClient(follow_redirects=False) as c:
                    r = await c.get(prepared.authorization_url)
                    cb = await c.get(r.headers["location"])
                    assert cb.status_code == 200
                    assert "OAuth login received" in cb.text

            def opener(url: str) -> bool:
                asyncio.create_task(simulate())
                return True

            ok = await oauth.complete_login(
                prepared,
                config_path=config_path,
                open_browser=opener,
                wait_seconds=2,
            )
            assert ok is True
            assert oauth.token_path(config_path, "svc").exists()
        finally:
            await prepared.listener.close()


async def test_browser_open_failure_still_logs_full_link_and_waits(
    tmp_path: Path, capsys
) -> None:
    config_path = tmp_path / "config.json"
    async with FakeOAuthServer() as srv:
        prepared = await oauth.prepare_login(
            server_name="svc", server_url=srv.mcp_url(), config_path=config_path
        )
        opened: list[str] = []

        def failing_open(url: str) -> bool:
            opened.append(url)
            return False

        async def simulate() -> None:
            await asyncio.sleep(0.02)
            async with httpx2.AsyncClient(follow_redirects=False) as c:
                r = await c.get(prepared.authorization_url)
                await c.get(r.headers["location"])

        asyncio.get_running_loop().call_later(0.05, lambda: asyncio.create_task(simulate()))
        ok = await oauth.complete_login(
            prepared,
            config_path=config_path,
            open_browser=failing_open,
            wait_seconds=2,
        )
        captured = capsys.readouterr()
        assert ok is True
        assert opened == [prepared.authorization_url]
        assert prepared.authorization_url in captured.err
        assert "could not open browser" in captured.err


async def test_callback_port_bind_failure_fails_prepare_cleanly(
    tmp_path: Path, monkeypatch
) -> None:
    config_path = tmp_path / "config.json"
    async with FakeOAuthServer() as srv:

        async def boom(*args, **kwargs):
            raise OSError("address in use")

        monkeypatch.setattr(oauth.asyncio, "start_server", boom)
        with pytest.raises(OSError):
            await oauth.prepare_login(
                server_name="svc", server_url=srv.mcp_url(), config_path=config_path
            )
        assert not oauth.token_path(config_path, "svc").exists()


async def test_stop_event_ends_waiting_for_callback_quickly(tmp_path: Path) -> None:
    config_path = tmp_path / "config.json"
    async with FakeOAuthServer() as srv:
        prepared = await oauth.prepare_login(
            server_name="svc", server_url=srv.mcp_url(), config_path=config_path
        )
        stop = asyncio.Event()
        task = asyncio.create_task(
            oauth.complete_login(
                prepared,
                config_path=config_path,
                open_browser=lambda url: True,
                stop_event=stop,
                wait_seconds=30,
            )
        )
        await asyncio.sleep(0.05)
        started = time.perf_counter()
        stop.set()
        ok = await asyncio.wait_for(task, timeout=2)
        assert ok is False
        assert time.perf_counter() - started < 1.0
