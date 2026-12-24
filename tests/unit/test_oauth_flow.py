"""B14 首个切片红测试：触发判定、最小 token 存储、发现/登记/浏览器登录/换 token。"""

from __future__ import annotations

import json
from pathlib import Path

import httpx2
import pytest
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

from grep_mcp_tools.config import Config, ServerEntry, Settings
from tests.unit._oauth_server import FakeOAuthServer


def test_oauth_enabled_decision() -> None:
    from grep_mcp_tools.oauth import oauth_enabled

    assert oauth_enabled(ServerEntry(name="a", transport="http", url="http://x/mcp")) is True
    assert oauth_enabled(ServerEntry(name="a", transport="sse", url="http://x/sse")) is True
    assert oauth_enabled(
        ServerEntry(name="a", transport="http", url="http://x/mcp", headers={"x-api-key": "1"})
    ) is True
    for headers in (
        {"Authorization": "Bearer static"},
        {"authorization": "Bearer static"},
        {"AUTHORIZATION": "Bearer static"},
        {"X-Trace": "1", "aUtHoRiZaTiOn": "Bearer static"},
    ):
        assert (
            oauth_enabled(ServerEntry(name="a", transport="http", url="http://x/mcp", headers=headers))
            is False
        )
    assert oauth_enabled(ServerEntry(name="a", transport="stdio", command="x")) is False


def test_client_auth_wiring_only_for_oauth_entries(tmp_path: Path) -> None:
    from grep_mcp_tools.oauth import build_oauth_auth

    cfg = tmp_path / "config.json"
    with_auth = ServerEntry(
        name="a",
        transport="http",
        url="http://127.0.0.1:9/mcp",
        headers={"Authorization": "Bearer x"},
    )
    without = ServerEntry(name="b", transport="http", url="http://127.0.0.1:9/mcp")
    stdio = ServerEntry(name="c", transport="stdio", command="x")
    assert build_oauth_auth(with_auth, cfg) is None
    assert build_oauth_auth(stdio, cfg) is None
    auth = build_oauth_auth(without, cfg)
    assert auth is not None
    assert isinstance(auth, httpx2.Auth)


def test_login_wait_constant_and_settings_unchanged() -> None:
    from grep_mcp_tools import oauth
    from grep_mcp_tools.config import Settings

    assert oauth.LOGIN_WAIT_SECONDS == 180
    assert set(Settings.__dataclass_fields__) == {
        "threshold",
        "refresh_interval",
        "fallback_sample_size",
        "description_max_servers",
        "handshake_timeout",
        "index_dir",
    }


def test_token_path_relative_to_config_dir(tmp_path: Path, monkeypatch) -> None:
    from grep_mcp_tools.oauth import token_path

    cfg_dir = tmp_path / "cfg"
    cfg_dir.mkdir()
    monkeypatch.chdir(tmp_path)
    assert token_path(cfg_dir / "config.json", "svc") == cfg_dir / "oauth_tokens" / "svc.json"


def test_token_file_roundtrip_and_corruption(tmp_path: Path) -> None:
    from grep_mcp_tools.oauth import read_token_record, write_token_record, TokenRecord

    path = tmp_path / "oauth_tokens" / "svc.json"
    tokens = OAuthToken(
        access_token="access-1",
        expires_in=60,
        refresh_token="refresh-1",
        scope="mcp:tools",
    )
    client = OAuthClientInformationFull(
        client_id="client-1",
        redirect_uris=["http://127.0.0.1:12345/oauth/callback"],
        token_endpoint_auth_method="none",
        grant_types=["authorization_code", "refresh_token"],
    )
    write_token_record(
        path,
        TokenRecord(
            tokens=tokens,
            client_info=client,
            expires_at=123456.0,
            token_endpoint="http://127.0.0.1:9/token",
            resource="http://127.0.0.1:9/mcp",
        ),
    )
    loaded = read_token_record(path)
    assert loaded is not None
    assert loaded.tokens.access_token == "access-1"
    assert loaded.tokens.refresh_token == "refresh-1"
    assert loaded.client_info.client_id == "client-1"
    assert loaded.expires_at == 123456.0
    assert loaded.token_endpoint == "http://127.0.0.1:9/token"

    path.write_text("{not json", encoding="utf-8")
    assert read_token_record(path) is None

    path.write_text(json.dumps({"tokens": {"access_token": "x"}}), encoding="utf-8")
    assert read_token_record(path) is None


async def test_non_interactive_provider_does_not_register_or_open_browser(tmp_path: Path) -> None:
    from grep_mcp_tools.oauth import OAuthLoginRequired, build_oauth_auth

    async with FakeOAuthServer() as srv:
        auth = build_oauth_auth(
            ServerEntry(name="svc", transport="http", url=srv.mcp_url()),
            tmp_path / "config.json",
        )
        assert auth is not None
        async with httpx2.AsyncClient(auth=auth) as client:
            with pytest.raises(OAuthLoginRequired):
                await client.post(srv.mcp_url(), json={"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        assert srv.register_requests == []


async def test_prepare_login_register_and_exchange_token(tmp_path: Path, monkeypatch) -> None:
    from grep_mcp_tools import oauth
    from grep_mcp_tools.oauth import prepare_login, complete_login, read_token_record

    async with FakeOAuthServer() as srv:
        config_path = tmp_path / "config.json"
        prepared = await prepare_login(
            server_name="svc",
            server_url=srv.mcp_url(),
            config_path=config_path,
        )
        try:
            assert srv.register_requests, "应发起动态登记"
            body = srv.register_requests[-1]
            assert body["token_endpoint_auth_method"] == "none"
            assert body["grant_types"] == ["authorization_code", "refresh_token"]
            assert body["redirect_uris"][0].startswith("http://127.0.0.1:")
            assert "/oauth/callback" in body["redirect_uris"][0]
            assert "code_challenge_method=S256" in prepared.authorization_url
            assert "state=" in prepared.authorization_url
            assert "client_id=" in prepared.authorization_url
        except Exception:
            await prepared.listener.close()
            raise

        opened: list[str] = []

        def fake_open(url: str) -> bool:
            opened.append(url)
            return True

        async def simulate_user(auth_url: str) -> None:
            async with httpx2.AsyncClient(follow_redirects=False) as client:
                resp = await client.get(auth_url)
                assert resp.status_code == 302
                location = resp.headers["location"]
                # 模拟浏览器访问回环回调
                cb = await client.get(location)
                assert cb.status_code == 200

        import asyncio

        sim_task = None
        original_complete_open = fake_open

        def open_and_simulate(url: str) -> bool:
            nonlocal sim_task
            sim_task = asyncio.create_task(simulate_user(url))
            return original_complete_open(url)

        ok = await complete_login(
            prepared,
            config_path=config_path,
            open_browser=open_and_simulate,
        )
        assert ok is True
        if sim_task is not None:
            await sim_task
        assert opened and "code_challenge=" in opened[0]
        record = read_token_record(oauth.token_path(config_path, "svc"))
        assert record is not None
        assert record.tokens.access_token.startswith("access-")
        assert record.tokens.refresh_token and record.tokens.refresh_token.startswith("refresh-")
        assert record.expires_at is not None and record.expires_at > 0
        assert record.client_info.client_id in srv.clients
        assert record.client_info.redirect_uris
        assert record.token_endpoint == f"{srv.base_url}/token"
        # token 端点只换了一次
        assert len([r for r in srv.token_requests if r.get("grant_type") == "authorization_code"]) == 1
