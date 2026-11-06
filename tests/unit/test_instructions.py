"""上游 `instructions` 采集：握手读取、优先级跳过、fail-soft、清空。

契约：B07 change `specs/tool-description/spec.md`『服务级说明来源与长度』。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from mcp.types import Tool

from grep_mcp_tools.config import ServerEntry, Settings
from grep_mcp_tools.health import HealthRegistry
from grep_mcp_tools.index import UpstreamConnection


class FakeListing:
    def __init__(self, tools: list[Tool]) -> None:
        self.tools = tools


class FakeClient:
    def __init__(self, instructions: str | None = "Fake upstream instructions") -> None:
        self._instructions = instructions
        self.reads = 0

    @property
    def instructions(self) -> str | None:
        self.reads += 1
        if isinstance(self._instructions, Exception):
            raise self._instructions
        return self._instructions

    async def list_tools(self) -> FakeListing:
        return FakeListing(
            [
                Tool(
                    name="echo",
                    description="Echo text.",
                    input_schema={"type": "object", "properties": {}},
                )
            ]
        )


class FakeClientContext:
    def __init__(self, client: FakeClient) -> None:
        self._client = client

    async def __aenter__(self) -> FakeClient:
        return self._client

    async def __aexit__(self, *_args) -> bool:
        return False


def entry(*, description: str | None = None) -> ServerEntry:
    return ServerEntry(
        name="hr",
        transport="stdio",
        command="python",
        description=description,
    )


@pytest.fixture
def patch_client(monkeypatch):
    def apply(client: FakeClient) -> FakeClient:
        monkeypatch.setattr(
            "grep_mcp_tools.index.client_for",
            lambda _entry: FakeClientContext(client),
        )
        return client

    return apply


async def start(
    tmp_path: Path,
    server_entry: ServerEntry,
) -> tuple[UpstreamConnection, HealthRegistry]:
    registry = HealthRegistry()
    connection = UpstreamConnection(server_entry)
    await connection.start(10, registry, tmp_path / "idx")
    return connection, registry


async def test_handshake_captures_instructions(tmp_path: Path, patch_client) -> None:
    client = patch_client(FakeClient("Employee records and leave."))
    connection, registry = await start(tmp_path, entry())
    try:
        assert registry.get("hr").state == "live"  # type: ignore[union-attr]
        assert connection.instructions == "Employee records and leave."
        assert client.reads >= 1
    finally:
        await connection.stop()


async def test_config_description_skips_instructions_read(
    tmp_path: Path, patch_client
) -> None:
    client = patch_client(FakeClient("should not be read"))
    connection, _registry = await start(tmp_path, entry(description="Config wins"))
    try:
        assert connection.instructions is None
        assert client.reads == 0
    finally:
        await connection.stop()


async def test_instructions_read_failure_keeps_service_live(
    tmp_path: Path, patch_client
) -> None:
    patch_client(FakeClient(RuntimeError("no instructions")))
    connection, registry = await start(tmp_path, entry())
    try:
        health = registry.get("hr")
        assert health is not None and health.state == "live"
        assert connection.instructions is None
        assert connection.client is not None
        assert (tmp_path / "idx" / "hr.jsonl").is_file()
    finally:
        await connection.stop()


async def test_stop_clears_instructions(tmp_path: Path, patch_client) -> None:
    patch_client(FakeClient("will be cleared"))
    connection, _registry = await start(tmp_path, entry())
    assert connection.instructions == "will be cleared"
    await connection.stop()
    assert connection.instructions is None


async def test_index_write_failure_clears_instructions(
    tmp_path: Path, patch_client, monkeypatch
) -> None:
    import grep_mcp_tools.index as index_module

    patch_client(FakeClient("cleared on write failure"))

    def boom(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(index_module, "write_tools_index", boom)
    connection, registry = await start(tmp_path, entry())
    try:
        health = registry.get("hr")
        assert health is not None and health.state == "unreachable"
        assert connection.client is None
        assert connection.instructions is None
    finally:
        await connection.stop()
