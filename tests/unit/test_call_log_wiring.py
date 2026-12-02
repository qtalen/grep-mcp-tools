"""B06 3.x：三工具观测接线与 error_kind 单测（TDD：先于实现）。"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from mcp import Client, MCPError
from mcp.types import CallToolResult, ImageContent, TextContent, Tool
from mcp_types import CONNECTION_CLOSED

from grep_mcp_tools.calllog import CALL_RESPONSE_LIMIT
from grep_mcp_tools.config import Config, ServerEntry, Settings
from grep_mcp_tools.health import HealthRegistry
from grep_mcp_tools.index import write_tools_index
from grep_mcp_tools.server import (
    ProxyServer,
    _invoke_fields,
    _search_fields,
    _status_fields,
    status_text,
)


class FakeCallLog:
    """只实现 ProxyServer 依赖的 session/call 接口。"""

    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.sessions: list[str | None] = []
        self.handshakes: list[str | None] = []

    async def session(
        self,
        protocol: str | None,
        client: dict | None = None,
        handshake: str | None = None,
    ) -> None:
        self.sessions.append(protocol)
        self.handshakes.append(handshake)

    async def call(self, **kwargs) -> None:
        self.calls.append(kwargs)


class FakeClient:
    def __init__(self, handler) -> None:
        self._handler = handler
        self.calls: list[tuple[str, dict]] = []

    async def call_tool(self, name: str, arguments: dict | None = None) -> CallToolResult:
        self.calls.append((name, arguments or {}))
        return await self._handler(name, arguments or {})


class FakeUpstream:
    def __init__(self, handler) -> None:
        self.client = FakeClient(handler)
        self.lock = asyncio.Lock()


def build_proxy(
    tmp_path: Path,
    *,
    registry: HealthRegistry,
    connections: dict,
    call_log=None,
    config_servers: dict[str, ServerEntry] | None = None,
) -> ProxyServer:
    servers = config_servers or {
        name: ServerEntry(name=name, transport="stdio", command="python")
        for name in connections
    }
    config = Config(
        servers=servers,
        settings=Settings(),
        config_path=tmp_path / "config.json",
    )
    return ProxyServer(
        config,
        registry,
        connections,
        index_root=tmp_path / "idx",
        call_log=call_log,
    )


def seed_index(tmp_path: Path, server: str, tool_names: list[str]) -> None:
    tools = [
        Tool(
            name=name,
            description=f"{name} description",
            input_schema={"type": "object", "properties": {}},
        )
        for name in tool_names
    ]
    write_tools_index(server, tools, tmp_path / "idx")


async def ok_handler(name: str, args: dict) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text="upstream ok")])


async def test_three_tools_emit_call_records_through_protocol(tmp_path: Path) -> None:
    registry = HealthRegistry()
    registry.record_live("hr", tool_count=1)
    seed_index(tmp_path, "hr", ["get_employee"])
    log = FakeCallLog()
    proxy = build_proxy(
        tmp_path,
        registry=registry,
        connections={"hr": FakeUpstream(ok_handler)},
        call_log=log,
    )

    async with Client(proxy.mcp) as client:
        await client.call_tool("search_mcp_tool", {"keywords": ["get_employee"]})
        await client.call_tool(
            "invoke_this_tool", {"target": "hr__get_employee", "params": {}}
        )
        await client.call_tool("check_mcp_status", {})

    assert [call["tool"] for call in log.calls] == [
        "search_mcp_tool",
        "invoke_this_tool",
        "check_mcp_status",
    ]

    search = log.calls[0]
    assert search["outcome"] == {"branch": "matches", "hits": 1}
    assert "hr__get_employee" in search["targets"]
    assert search["is_error"] is False
    assert search["error_kind"] is None
    assert search["response_limit"] is None  # search 记全文

    invoke = log.calls[1]
    assert invoke["args"] == {"target": "hr__get_employee", "params": {}}
    assert invoke["response"] == "upstream ok"
    assert invoke["is_error"] is False
    assert invoke["error_kind"] is None
    assert invoke["response_limit"] == CALL_RESPONSE_LIMIT  # invoke 截 4000

    status = log.calls[2]
    assert "Upstream services" in status["response"]
    assert status["is_error"] is False
    assert status["response_limit"] is None

    # initialize 握手经 middleware 落成 session 记录
    assert log.sessions
    assert isinstance(log.sessions[0], str) and log.sessions[0]


async def test_in_band_error_keeps_error_kind_null(tmp_path: Path) -> None:
    async def handler(name: str, args: dict) -> CallToolResult:
        return CallToolResult(
            content=[TextContent(type="text", text="boom")], is_error=True
        )

    registry = HealthRegistry()
    registry.record_live("hr", tool_count=1)
    seed_index(tmp_path, "hr", ["get_employee"])
    log = FakeCallLog()
    proxy = build_proxy(
        tmp_path,
        registry=registry,
        connections={"hr": FakeUpstream(handler)},
        call_log=log,
    )

    result = await proxy._observe(
        "invoke_this_tool",
        {"target": "hr__get_employee", "params": None},
        lambda: proxy.invoke("hr__get_employee", None),
        _invoke_fields,
    )

    assert result.is_error is True
    record = log.calls[-1]
    assert record["error_kind"] is None
    assert record["is_error"] is True
    assert record["response"] == "boom"


async def test_invalid_target_kind(tmp_path: Path) -> None:
    registry = HealthRegistry()
    log = FakeCallLog()
    proxy = build_proxy(
        tmp_path, registry=registry, connections={}, call_log=log
    )

    await proxy._observe(
        "invoke_this_tool",
        {"target": "ghost", "params": {}},
        lambda: proxy.invoke("ghost", {}),
        _invoke_fields,
    )

    assert log.calls[-1]["error_kind"] == "invalid_target"
    assert log.calls[-1]["is_error"] is True


async def test_server_not_configured_kind(tmp_path: Path) -> None:
    registry = HealthRegistry()
    log = FakeCallLog()
    proxy = build_proxy(
        tmp_path, registry=registry, connections={}, call_log=log
    )

    await proxy._observe(
        "invoke_this_tool",
        {"target": "nope__tool", "params": {}},
        lambda: proxy.invoke("nope__tool", {}),
        _invoke_fields,
    )

    assert log.calls[-1]["error_kind"] == "server_not_configured"


async def test_tool_not_in_index_kind(tmp_path: Path) -> None:
    registry = HealthRegistry()
    registry.record_live("hr", tool_count=1)
    seed_index(tmp_path, "hr", ["get_employee"])
    log = FakeCallLog()
    proxy = build_proxy(
        tmp_path,
        registry=registry,
        connections={"hr": FakeUpstream(ok_handler)},
        call_log=log,
    )

    await proxy._observe(
        "invoke_this_tool",
        {"target": "hr__nope", "params": {}},
        lambda: proxy.invoke("hr__nope", {}),
        _invoke_fields,
    )

    assert log.calls[-1]["error_kind"] == "tool_not_in_index"


async def test_server_unreachable_kind(tmp_path: Path) -> None:
    registry = HealthRegistry()
    registry.record_unreachable("hr", reason="connection refused")
    upstream = FakeUpstream(ok_handler)
    upstream.client = None
    log = FakeCallLog()
    proxy = build_proxy(
        tmp_path,
        registry=registry,
        connections={"hr": upstream},
        call_log=log,
    )

    await proxy._observe(
        "invoke_this_tool",
        {"target": "hr__get_employee", "params": {}},
        lambda: proxy.invoke("hr__get_employee", {}),
        _invoke_fields,
    )

    assert log.calls[-1]["error_kind"] == "server_unreachable"
    assert "connection refused" in log.calls[-1]["response"]


async def test_upstream_error_kind_and_str_exc(tmp_path: Path) -> None:
    async def handler(name: str, args: dict) -> CallToolResult:
        raise MCPError(-32603, "upstream boom")

    registry = HealthRegistry()
    registry.record_live("hr", tool_count=1)
    seed_index(tmp_path, "hr", ["weird"])
    log = FakeCallLog()
    proxy = build_proxy(
        tmp_path,
        registry=registry,
        connections={"hr": FakeUpstream(handler)},
        call_log=log,
    )

    with pytest.raises(MCPError):
        await proxy._observe(
            "invoke_this_tool",
            {"target": "hr__weird", "params": {}},
            lambda: proxy.invoke("hr__weird", {}),
            _invoke_fields,
        )

    record = log.calls[-1]
    assert record["error_kind"] == "upstream_error"
    assert "upstream boom" in record["response"]
    assert "upstream jsonrpc error" in record["response"]
    assert "code=-32603" in record["response"]
    assert "data=" not in record["response"]


async def test_connection_closed_kind(tmp_path: Path) -> None:
    async def handler(name: str, args: dict) -> CallToolResult:
        raise MCPError(CONNECTION_CLOSED, "closed")

    registry = HealthRegistry()
    registry.record_live("hr", tool_count=1)
    seed_index(tmp_path, "hr", ["get_employee"])
    log = FakeCallLog()
    proxy = build_proxy(
        tmp_path,
        registry=registry,
        connections={"hr": FakeUpstream(handler)},
        call_log=log,
    )

    await proxy._observe(
        "invoke_this_tool",
        {"target": "hr__get_employee", "params": {}},
        lambda: proxy.invoke("hr__get_employee", {}),
        _invoke_fields,
    )

    assert log.calls[-1]["error_kind"] == "connection_closed"


async def test_transport_failure_kind(tmp_path: Path) -> None:
    async def handler(name: str, args: dict) -> CallToolResult:
        raise RuntimeError("socket dead")

    registry = HealthRegistry()
    registry.record_live("hr", tool_count=1)
    seed_index(tmp_path, "hr", ["get_employee"])
    log = FakeCallLog()
    proxy = build_proxy(
        tmp_path,
        registry=registry,
        connections={"hr": FakeUpstream(handler)},
        call_log=log,
    )

    await proxy._observe(
        "invoke_this_tool",
        {"target": "hr__get_employee", "params": {}},
        lambda: proxy.invoke("hr__get_employee", {}),
        _invoke_fields,
    )

    assert log.calls[-1]["error_kind"] == "transport_failure"


async def test_unexpected_invoke_exception_marked_internal(tmp_path: Path) -> None:
    registry = HealthRegistry()
    log = FakeCallLog()
    config_servers = {
        "hr": ServerEntry(name="hr", transport="stdio", command="python")
    }
    # 路由表缺 hr 连接：invoke 内部 KeyError（未分类异常）
    proxy = build_proxy(
        tmp_path,
        registry=registry,
        connections={},
        call_log=log,
        config_servers=config_servers,
    )

    with pytest.raises(KeyError):
        await proxy._observe(
            "invoke_this_tool",
            {"target": "hr__get_employee", "params": {}},
            lambda: proxy.invoke("hr__get_employee", {}),
            _invoke_fields,
        )

    assert log.calls[-1]["error_kind"] == "internal"


async def test_search_exception_marked_internal_and_reraised(tmp_path: Path) -> None:
    registry = HealthRegistry()
    registry.record_live("hr", tool_count=1)
    log = FakeCallLog()
    proxy = build_proxy(
        tmp_path, registry=registry, connections={}, call_log=log
    )
    # 构造后再损坏索引：search 路径（而非 __init__ 的校验表加载）抛错
    (tmp_path / "idx").mkdir(exist_ok=True)
    (tmp_path / "idx" / "hr.jsonl").write_text("{broken", encoding="utf-8")

    with pytest.raises(json.JSONDecodeError):
        await proxy._observe(
            "search_mcp_tool",
            {"keywords": ["hr"]},
            lambda: proxy.search(["hr"]),
            _search_fields,
        )

    record = log.calls[-1]
    assert record["error_kind"] == "internal"
    assert record["is_error"] is True


async def test_status_record_fields(tmp_path: Path) -> None:
    registry = HealthRegistry()
    registry.record_live("hr", tool_count=8)
    log = FakeCallLog()
    proxy = build_proxy(
        tmp_path, registry=registry, connections={}, call_log=log
    )

    text = await proxy._observe(
        "check_mcp_status",
        {},
        lambda: status_text(registry),
        _status_fields,
    )

    assert text == status_text(registry)
    record = log.calls[-1]
    assert record["tool"] == "check_mcp_status"
    assert record["args"] == {}
    assert "hr: live" in record["response"]
    assert record["is_error"] is False


async def test_without_call_log_returns_value_unchanged(tmp_path: Path) -> None:
    registry = HealthRegistry()
    proxy = build_proxy(tmp_path, registry=registry, connections={}, call_log=None)

    text = await proxy._observe(
        "check_mcp_status",
        {},
        lambda: status_text(registry),
        _status_fields,
    )

    assert text == "no upstream services configured"
    assert proxy.call_log is None


def test_invoke_fields_renders_non_text_placeholder() -> None:
    result = CallToolResult(
        content=[
            TextContent(type="text", text="caption"),
            ImageContent(type="image", data="", mimeType="image/png"),
        ]
    )

    fields = _invoke_fields(result)

    assert fields["response"] == "caption\n[image]"
    assert fields["is_error"] is False


async def test_concurrent_invokes_do_not_cross_error_kinds(tmp_path: Path) -> None:
    registry = HealthRegistry()
    registry.record_live("hr", tool_count=1)
    seed_index(tmp_path, "hr", ["get_employee"])
    log = FakeCallLog()
    proxy = build_proxy(
        tmp_path,
        registry=registry,
        connections={"hr": FakeUpstream(ok_handler)},
        call_log=log,
    )

    targets = [
        "ghost" if index % 2 else "hr__get_employee" for index in range(20)
    ]
    await asyncio.gather(
        *[
            proxy._observe(
                "invoke_this_tool",
                {"target": target, "params": {}},
                lambda target=target: proxy.invoke(target, {}),
                _invoke_fields,
                response_limit=CALL_RESPONSE_LIMIT,
            )
            for target in targets
        ]
    )

    assert len(log.calls) == 20
    for record in log.calls:
        expected = (
            "invalid_target" if record["args"]["target"] == "ghost" else None
        )
        assert record["error_kind"] == expected


async def test_schema_rejected_call_produces_no_record(tmp_path: Path) -> None:
    registry = HealthRegistry()
    log = FakeCallLog()
    proxy = build_proxy(
        tmp_path, registry=registry, connections={}, call_log=log
    )

    async with Client(proxy.mcp) as client:
        result = await client.call_tool("search_mcp_tool", {"keywords": "not-a-list"})

    assert result.is_error is True
    assert [record["tool"] for record in log.calls] == []
