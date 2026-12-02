"""B10 校准：握手 clientInfo 双来源与 session.handshake（TDD 先红）。"""

from __future__ import annotations

import json
from pathlib import Path

from mcp_types import CLIENT_INFO_META_KEY

from grep_mcp_tools.calllog import CallLog
from grep_mcp_tools.server import _SessionCapture, _client_info

OLD = {"clientInfo": {"name": "old-client", "version": "1.0"}}
NEW = {"_meta": {CLIENT_INFO_META_KEY: {"name": "new-client", "version": "2.0"}}}


class Ctx:
    def __init__(self, method: str, params: dict) -> None:
        self.method = method
        self.params = params
        self.session = object()
        self.protocol_version = "2026-07-28"


async def _next(ctx):
    return "ok"


def test_client_info_meta_key_is_pinned() -> None:
    assert CLIENT_INFO_META_KEY == "io.modelcontextprotocol/clientInfo"


def test_client_info_reads_legacy_params() -> None:
    assert _client_info(Ctx("initialize", OLD)) == {
        "name": "old-client",
        "version": "1.0",
    }


def test_client_info_falls_back_to_meta() -> None:
    assert _client_info(Ctx("server/discover", NEW)) == {
        "name": "new-client",
        "version": "2.0",
    }


def test_client_info_missing_both_is_none() -> None:
    assert _client_info(Ctx("server/discover", {})) is None


def test_client_info_bad_name_is_none() -> None:
    params = {"_meta": {CLIENT_INFO_META_KEY: {"name": 42, "version": "2.0"}}}
    assert _client_info(Ctx("server/discover", params)) is None


def test_client_info_bad_legacy_name_does_not_fall_back() -> None:
    """旧代来源存在（名非法）即按旧代为准，不再回退 _meta。"""
    params = {
        "clientInfo": {"name": 42, "version": "1.0"},
        "_meta": {CLIENT_INFO_META_KEY: {"name": "new-client", "version": "2.0"}},
    }
    assert _client_info(Ctx("server/discover", params)) is None


def test_client_info_prefers_legacy_when_both_present() -> None:
    both = {
        "clientInfo": {"name": "old-client", "version": "1.0"},
        "_meta": {CLIENT_INFO_META_KEY: {"name": "new-client", "version": "2.0"}},
    }
    assert _client_info(Ctx("server/discover", both)) == {
        "name": "old-client",
        "version": "1.0",
    }


async def _sessions(path: Path) -> list[dict]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if json.loads(line)["kind"] == "session"
    ]


async def test_session_capture_records_modern_handshake(tmp_path: Path) -> None:
    log = CallLog.open(tmp_path / "call.jsonl")
    capture = _SessionCapture(log)
    await capture(Ctx("server/discover", NEW), _next)
    log.close()

    [record] = await _sessions(tmp_path / "call.jsonl")
    assert record["client"] == {"name": "new-client", "version": "2.0"}
    assert record["handshake"] == "server/discover"


async def test_session_capture_records_legacy_handshake(tmp_path: Path) -> None:
    log = CallLog.open(tmp_path / "call.jsonl")
    capture = _SessionCapture(log)
    await capture(Ctx("initialize", OLD), _next)
    log.close()

    [record] = await _sessions(tmp_path / "call.jsonl")
    assert record["client"] == {"name": "old-client", "version": "1.0"}
    assert record["handshake"] == "initialize"
