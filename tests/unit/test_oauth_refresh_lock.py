"""B14 第 2 段测试：存储锁、过期判定、401 静默续期、4xx/5xx 语义、跨进程互斥。"""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

import httpx2
import pytest
from mcp.shared.auth import OAuthToken

from grep_mcp_tools import oauth
from grep_mcp_tools.config import ServerEntry
from tests.unit._oauth_server import FakeOAuthServer


async def _obtain_token(srv: FakeOAuthServer, config_path: Path) -> "oauth.TokenRecord":
    """跑一次准备+登录拿到初始 token 文件。"""
    prepared = await oauth.prepare_login(
        server_name="svc", server_url=srv.mcp_url(), config_path=config_path
    )

    async def sim() -> None:
        async with httpx2.AsyncClient(follow_redirects=False) as c:
            r = await c.get(prepared.authorization_url)
            assert r.status_code == 302
            await c.get(r.headers["location"])

    import contextlib

    def open_b(url: str) -> bool:
        asyncio.create_task(sim())
        return True

    ok = await oauth.complete_login(
        prepared, config_path=config_path, open_browser=open_b, wait_seconds=5
    )
    assert ok is True
    rec = oauth.read_token_record(oauth.token_path(config_path, "svc"))
    assert rec is not None
    return rec


def _expire(config_path: Path, record: "oauth.TokenRecord") -> None:
    record.expires_at = time.time() - 10
    oauth.write_token_record(oauth.token_path(config_path, "svc"), record)


def _auth(srv: FakeOAuthServer, config_path: Path) -> oauth.OAuthAuth:
    auth = oauth.build_oauth_auth(
        ServerEntry(name="svc", transport="http", url=srv.mcp_url()), config_path
    )
    assert auth is not None
    return auth


async def test_expired_token_on_disk_silently_refreshes(tmp_path: Path) -> None:
    config_path = tmp_path / "config.json"
    async with FakeOAuthServer() as srv:
        rec = await _obtain_token(srv, config_path)
        _expire(config_path, rec)
        old_access = rec.tokens.access_token
        registers_before = len(srv.register_requests)
        refresh_before = len(srv.token_requests)

        async with httpx2.AsyncClient(auth=_auth(srv, config_path)) as client:
            r = await client.post(srv.mcp_url())
        assert r.status_code == 200
        assert r.json() == {"ok": True}
        refresh_calls = [
            t for t in srv.token_requests[refresh_before:] if t["grant_type"] == "refresh_token"
        ]
        assert len(refresh_calls) == 1
        assert len(srv.register_requests) == registers_before
        new_rec = oauth.read_token_record(oauth.token_path(config_path, "svc"))
        assert new_rec is not None
        assert new_rec.tokens.access_token != old_access
        assert new_rec.expires_at is not None and new_rec.expires_at > time.time()


async def test_401_after_other_process_refreshed_uses_new_token(tmp_path: Path) -> None:
    config_path = tmp_path / "config.json"
    async with FakeOAuthServer() as srv:
        rec = await _obtain_token(srv, config_path)
        auth = _auth(srv, config_path)
        async with httpx2.AsyncClient(auth=auth) as client:
            # 先发一次请求让 provider 载入旧 token 到内存
            r1 = await client.post(srv.mcp_url())
            assert r1.status_code == 200
            refresh_before = len(
                [t for t in srv.token_requests if t["grant_type"] == "refresh_token"]
            )
            old_access = rec.tokens.access_token
            srv.revoked_access_tokens.add(old_access)
            # 另一进程写入新 token
            tokens = srv.issue_tokens_for(rec.client_info.client_id)
            new_rec = oauth.TokenRecord(
                tokens=OAuthToken.model_validate(tokens),
                client_info=rec.client_info,
                expires_at=time.time() + 3600,
                token_endpoint=rec.token_endpoint,
                resource=rec.resource,
            )
            oauth.write_token_record(oauth.token_path(config_path, "svc"), new_rec)
            r2 = await client.post(srv.mcp_url())
        assert r2.status_code == 200
        refresh_after = len(
            [t for t in srv.token_requests if t["grant_type"] == "refresh_token"]
        )
        assert refresh_after == refresh_before


async def test_401_while_unexpired_silently_refreshes_once(tmp_path: Path) -> None:
    config_path = tmp_path / "config.json"
    async with FakeOAuthServer() as srv:
        rec = await _obtain_token(srv, config_path)
        auth = _auth(srv, config_path)
        async with httpx2.AsyncClient(auth=auth) as client:
            r1 = await client.post(srv.mcp_url())
            assert r1.status_code == 200
            srv.revoked_access_tokens.add(rec.tokens.access_token)
            before = len([t for t in srv.token_requests if t["grant_type"] == "refresh_token"])
            r2 = await client.post(srv.mcp_url())
        assert r2.status_code == 200
        after = len([t for t in srv.token_requests if t["grant_type"] == "refresh_token"])
        assert after == before + 1


async def test_refresh_4xx_clears_token_file(tmp_path: Path) -> None:
    config_path = tmp_path / "config.json"
    async with FakeOAuthServer() as srv:
        rec = await _obtain_token(srv, config_path)
        _expire(config_path, rec)
        srv.refresh_override_status = 400
        with pytest.raises(oauth.OAuthLoginRequired):
            async with httpx2.AsyncClient(auth=_auth(srv, config_path)) as client:
                await client.post(srv.mcp_url())
        assert not oauth.token_path(config_path, "svc").exists()
        before = len(srv.token_requests)
        with pytest.raises(oauth.OAuthLoginRequired):
            async with httpx2.AsyncClient(auth=_auth(srv, config_path)) as client:
                await client.post(srv.mcp_url())
        assert len(srv.token_requests) == before  # 没有旧 refresh 再撞一次


async def test_refresh_5xx_keeps_token_file(tmp_path: Path) -> None:
    config_path = tmp_path / "config.json"
    async with FakeOAuthServer() as srv:
        rec = await _obtain_token(srv, config_path)
        _expire(config_path, rec)
        srv.refresh_override_status = 503
        with pytest.raises(oauth.OAuthTransientError):
            async with httpx2.AsyncClient(auth=_auth(srv, config_path)) as client:
                await client.post(srv.mcp_url())
        assert oauth.token_path(config_path, "svc").exists()
        srv.refresh_override_status = None
        async with httpx2.AsyncClient(auth=_auth(srv, config_path)) as client:
            r = await client.post(srv.mcp_url())
        assert r.status_code == 200


async def test_cross_process_refresh_mutex_and_rotation(tmp_path: Path) -> None:
    config_path = tmp_path / "config.json"
    async with FakeOAuthServer() as srv:
        rec = await _obtain_token(srv, config_path)
        _expire(config_path, rec)
        before = len([t for t in srv.token_requests if t["grant_type"] == "refresh_token"])

        async def call_once() -> int:
            async with httpx2.AsyncClient(auth=_auth(srv, config_path)) as client:
                r = await client.post(srv.mcp_url())
                return r.status_code

        statuses = await asyncio.gather(call_once(), call_once())
        assert statuses == [200, 200]
        after = len([t for t in srv.token_requests if t["grant_type"] == "refresh_token"])
        assert after == before + 1


async def test_prepare_does_not_persist_client_info(tmp_path: Path) -> None:
    config_path = tmp_path / "config.json"
    async with FakeOAuthServer() as srv:
        prepared = await oauth.prepare_login(
            server_name="svc", server_url=srv.mcp_url(), config_path=config_path
        )
        try:
            assert not oauth.token_path(config_path, "svc").exists()
            assert len(srv.register_requests) == 1
        finally:
            await prepared.listener.close()


async def test_login_lock_blocks_and_honors_window(tmp_path: Path) -> None:
    config_path = tmp_path / "config.json"
    async with FakeOAuthServer() as srv:
        prepared = await oauth.prepare_login(
            server_name="svc", server_url=srv.mcp_url(), config_path=config_path
        )
        lock = oauth.FileLock(oauth.lock_path(config_path, "svc"))
        assert lock.try_acquire()
        try:
            opened: list[str] = []
            started = asyncio.get_running_loop().time()
            ok = await oauth.complete_login(
                prepared,
                config_path=config_path,
                open_browser=lambda url: opened.append(url) or True,
                timeout=0.2,
            )
            elapsed = asyncio.get_running_loop().time() - started
            assert ok is False
            assert opened == []
            assert elapsed < 1.5
        finally:
            lock.release()
            await prepared.listener.close()


async def test_acquire_lock_wakes_on_stop_event(tmp_path: Path) -> None:
    lock = oauth.FileLock(oauth.lock_path(tmp_path / "config.json", "svc"))
    assert lock.try_acquire()
    stop = asyncio.Event()
    try:
        task = asyncio.create_task(
            oauth.acquire_file_lock(
                oauth.lock_path(tmp_path / "config.json", "svc"),
                timeout=10,
                stop_event=stop,
            )
        )
        await asyncio.sleep(0.05)
        stop.set()
        started = asyncio.get_running_loop().time()
        got = await asyncio.wait_for(task, timeout=1.0)
        assert got is None
        assert asyncio.get_running_loop().time() - started < 0.5
    finally:
        lock.release()


async def test_complete_login_pairs_tokens_with_current_client_info(tmp_path: Path) -> None:
    config_path = tmp_path / "config.json"
    async with FakeOAuthServer() as srv:
        # 旧记录：同文件有过期 token 与旧 client_info
        old_prep = await oauth.prepare_login(
            server_name="svc", server_url=srv.mcp_url(), config_path=config_path
        )
        await old_prep.listener.close()
        old_record = oauth.TokenRecord(
            tokens=OAuthToken(access_token="old-access", expires_in=60),
            client_info=old_prep.client_info,
            expires_at=time.time() - 10,
        )
        oauth.write_token_record(oauth.token_path(config_path, "svc"), old_record)

        prepared = await oauth.prepare_login(
            server_name="svc", server_url=srv.mcp_url(), config_path=config_path
        )

        async def sim() -> None:
            async with httpx2.AsyncClient(follow_redirects=False) as c:
                r = await c.get(prepared.authorization_url)
                await c.get(r.headers["location"])

        def open_b(url: str) -> bool:
            asyncio.create_task(sim())
            return True

        ok = await oauth.complete_login(
            prepared, config_path=config_path, open_browser=open_b, wait_seconds=5
        )
        assert ok is True
        rec = oauth.read_token_record(oauth.token_path(config_path, "svc"))
        assert rec is not None
        assert rec.client_info.client_id == prepared.client_info.client_id
        assert rec.client_info.client_id != old_record.client_info.client_id
        assert rec.tokens.access_token.startswith("access-")
