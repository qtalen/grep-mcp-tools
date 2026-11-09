"""tools/list 的 search_mcp_tool description 动态含服务清单与服务级说明。"""

from __future__ import annotations

from pathlib import Path

from mcp import Client

from grep_mcp_tools.config import Config, ServerEntry, Settings
from grep_mcp_tools.health import HealthRegistry
from grep_mcp_tools.server import ProxyServer


class FakeConnection:
    def __init__(self, instructions: str | None = None) -> None:
        self.client = None
        self.instructions = instructions


def make_proxy(
    tmp_path: Path,
    registry: HealthRegistry,
    *,
    servers: dict[str, ServerEntry] | None = None,
    connections: dict | None = None,
) -> ProxyServer:
    config = Config(
        servers=servers or {},
        settings=Settings(),
        config_path=tmp_path / "config.json",
    )
    return ProxyServer(
        config,
        registry,
        connections or {},
        index_root=tmp_path / "idx",
    )


def entry(name: str, description: str | None = None) -> ServerEntry:
    return ServerEntry(
        name=name,
        transport="stdio",
        command="python",
        description=description,
    )


async def description_of(proxy: ProxyServer) -> str:
    async with Client(proxy.mcp) as client:
        listing = await client.list_tools()
        by_name = {tool.name: tool for tool in listing.tools}
    return by_name["search_mcp_tool"].description or ""


async def status_description_of(proxy: ProxyServer) -> str:
    async with Client(proxy.mcp) as client:
        listing = await client.list_tools()
        by_name = {tool.name: tool for tool in listing.tools}
    return by_name["check_mcp_status"].description or ""


async def test_tools_list_description_contains_roster(tmp_path: Path) -> None:
    registry = HealthRegistry()
    registry.record_live("hr", tool_count=8)
    registry.record_live("itops", tool_count=12)
    registry.record_live("docs", tool_count=6)
    registry.record_unreachable("broken", reason="exit code 3")

    description = await description_of(make_proxy(tmp_path, registry))

    assert "Connected services:" in description
    assert "- docs (6 tools)" in description
    assert "- hr (8 tools)" in description
    assert "- itops (12 tools)" in description
    assert description.index("- docs") < description.index("- hr") < description.index(
        "- itops"
    )
    assert "(1 unavailable" in description
    assert "check_mcp_status" in description
    assert "broken" not in description  # 被动信道：死服务名不出场


async def test_tools_list_description_empty_config(tmp_path: Path) -> None:
    description = await description_of(make_proxy(tmp_path, HealthRegistry()))

    assert "no upstream services configured" in description


async def test_config_description_is_rendered(tmp_path: Path) -> None:
    registry = HealthRegistry()
    registry.record_live("hr", tool_count=8)

    description = await description_of(
        make_proxy(
            tmp_path,
            registry,
            servers={"hr": entry("hr", "Employee records and leave management")},
        )
    )

    assert "- hr (8 tools): Employee records and leave management" in description


async def test_upstream_instructions_used_when_config_has_none(
    tmp_path: Path,
) -> None:
    registry = HealthRegistry()
    registry.record_live("hr", tool_count=8)

    description = await description_of(
        make_proxy(
            tmp_path,
            registry,
            servers={"hr": entry("hr")},
            connections={"hr": FakeConnection("Upstream server instructions")},
        )
    )

    assert "- hr (8 tools): Upstream server instructions" in description


async def test_config_description_wins_over_instructions(tmp_path: Path) -> None:
    registry = HealthRegistry()
    registry.record_live("hr", tool_count=8)

    description = await description_of(
        make_proxy(
            tmp_path,
            registry,
            servers={"hr": entry("hr", "Config description wins")},
            connections={"hr": FakeConnection("Upstream instructions lose")},
        )
    )

    assert "- hr (8 tools): Config description wins" in description
    assert "Upstream instructions lose" not in description


async def test_unreachable_service_description_not_shown(tmp_path: Path) -> None:
    registry = HealthRegistry()
    registry.record_unreachable("hr", reason="connection refused")

    description = await description_of(
        make_proxy(
            tmp_path,
            registry,
            servers={"hr": entry("hr", "Dead service blurb")},
            connections={"hr": FakeConnection("Dead service instructions")},
        )
    )

    assert "Dead service blurb" not in description
    assert "Dead service instructions" not in description
    assert "no upstream services currently connected" in description


async def test_check_mcp_status_description_declares_call_policy(
    tmp_path: Path,
) -> None:
    """description 钉住调用策略：默认克制 + 三触发 + 清单 redirect。"""
    description = await status_description_of(
        make_proxy(tmp_path, HealthRegistry())
    )

    # 默认不调用，且把已连接服务清单纯指向 search_mcp_tool
    assert "Do not call this during normal tasks" in description
    assert "search_mcp_tool" in description
    # 三触发：错误 / 响应或 description 指针 / 用户主动询问
    assert "invoke_this_tool" in description
    assert "tells you to run this" in description
    assert "user explicitly asks" in description
    # 好奇型调用理由移除
    assert "currently connected" not in description
