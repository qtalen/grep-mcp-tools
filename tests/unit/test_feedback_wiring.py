"""B10 反馈接线单测（TDD：先于实现）。

覆盖：开关关零变化；开关开注册第四工具 + 指路句 + 无 required；
search/invoke 的 loose_targets / shown_by 接线；报告核对块；invalid 不关窗、
可重报；协议层不因类型不符拒绝；写盘失败仍确认；刷新重注册后指路句不丢。
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from mcp import Client
from mcp.types import CallToolResult, TextContent, Tool

from grep_mcp_tools.calllog import CallLog
from grep_mcp_tools.config import Config, ServerEntry, Settings
from grep_mcp_tools.feedback import ACK_TEXT, ENTRY_TOOL_NAMES, POINTER_TEXT, REPORT_TOOL_NAME
from grep_mcp_tools.health import HealthRegistry
from grep_mcp_tools.index import write_tools_index
from grep_mcp_tools.server import SEARCH_TRIGGER_TEXT, ProxyServer

LOOSE_TOOLS = [
    Tool(
        name="concept_hold",
        description="持有该概念的基金列表",
        input_schema={"type": "object", "properties": {}},
    ),
    Tool(
        name="etf_constituent",
        description="ETF 成分股信息",
        input_schema={"type": "object", "properties": {}},
    ),
    Tool(
        name="get_employee",
        description="employee record lookup",
        input_schema={"type": "object", "properties": {}},
    ),
]


class FakeClient:
    def __init__(self, handler) -> None:
        self._handler = handler
        self.calls: list[tuple[str, dict]] = []

    async def call_tool(self, name: str, arguments: dict | None = None) -> CallToolResult:
        self.calls.append((name, arguments or {}))
        return await self._handler(name, arguments or {})


class FakeUpstream:
    def __init__(self) -> None:
        self.client = FakeClient(self._handle)
        self.lock = asyncio.Lock()
        self.instructions = None

    async def _handle(self, name: str, args: dict) -> CallToolResult:
        return CallToolResult(content=[TextContent(type="text", text="upstream ok")])


def build_proxy(tmp_path: Path, *, log, feedback: bool) -> ProxyServer:
    registry = HealthRegistry()
    registry.record_live("hr", tool_count=len(LOOSE_TOOLS))
    write_tools_index("hr", LOOSE_TOOLS, tmp_path / "idx")
    config = Config(
        servers={"hr": ServerEntry(name="hr", transport="stdio", command="python")},
        settings=Settings(),
        config_path=tmp_path / "config.json",
    )
    return ProxyServer(
        config,
        registry,
        {"hr": FakeUpstream()},
        index_root=tmp_path / "idx",
        call_log=log,
        feedback=feedback,
    )


def read_records(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


async def list_tools(proxy: ProxyServer) -> list:
    async with Client(proxy.mcp) as client:
        return list((await client.list_tools()).tools)


async def test_feedback_off_keeps_three_tools_and_old_record_shape(
    tmp_path: Path,
) -> None:
    log = CallLog.open(tmp_path / "call.jsonl")
    proxy = build_proxy(tmp_path, log=log, feedback=False)

    tools = await list_tools(proxy)
    assert [tool.name for tool in tools] == [
        "search_mcp_tool",
        "invoke_this_tool",
        "check_mcp_status",
    ]
    descriptions = {tool.name: tool.description or "" for tool in tools}
    assert POINTER_TEXT not in descriptions["search_mcp_tool"]
    assert POINTER_TEXT not in descriptions["invoke_this_tool"]

    async with Client(proxy.mcp) as client:
        await client.call_tool("search_mcp_tool", {"keywords": ["get_employee"]})
        await client.call_tool(
            "invoke_this_tool", {"target": "hr__get_employee", "params": {}}
        )
    log.close()

    calls = [record for record in read_records(tmp_path / "call.jsonl") if record["kind"] == "call"]
    assert [record["tool"] for record in calls] == [
        "search_mcp_tool",
        "invoke_this_tool",
    ]
    for record in calls:
        assert "loose_targets" not in record
        assert "shown_by" not in record
        assert "feedback" not in record
        assert "instance" in record
        assert "concurrent" not in record


async def test_feedback_on_registers_report_tool_with_pointer(tmp_path: Path) -> None:
    log = CallLog.open(tmp_path / "call.jsonl")
    proxy = build_proxy(tmp_path, log=log, feedback=True)

    tools = await list_tools(proxy)
    assert [tool.name for tool in tools] == [
        "search_mcp_tool",
        "invoke_this_tool",
        "check_mcp_status",
        REPORT_TOOL_NAME,
    ]
    descriptions = {tool.name: tool.description or "" for tool in tools}
    assert descriptions["search_mcp_tool"].startswith(
        f"{SEARCH_TRIGGER_TEXT}\n\n{POINTER_TEXT}\n\n"
    )
    assert descriptions["invoke_this_tool"].endswith(f"\n\n{POINTER_TEXT}")
    assert POINTER_TEXT not in descriptions["check_mcp_status"]

    report = next(tool for tool in tools if tool.name == REPORT_TOOL_NAME)
    assert "required" not in (report.input_schema or {})
    log.close()


async def test_used_targets_description_excludes_entry_tools(tmp_path: Path) -> None:
    log = CallLog.open(tmp_path / "call.jsonl")
    proxy = build_proxy(tmp_path, log=log, feedback=True)

    tools = await list_tools(proxy)
    report = next(tool for tool in tools if tool.name == REPORT_TOOL_NAME)
    description = report.input_schema["properties"]["used_targets"]["description"]
    assert "Upstream targets" in description
    assert "Do not list the proxy's own tools" in description
    for name in ENTRY_TOOL_NAMES:
        assert name in description
    assert {tool.name for tool in tools} == set(ENTRY_TOOL_NAMES)
    log.close()


async def test_search_and_invoke_records_carry_feedback_fields(tmp_path: Path) -> None:
    log = CallLog.open(tmp_path / "call.jsonl")
    proxy = build_proxy(tmp_path, log=log, feedback=True)

    async with Client(proxy.mcp) as client:
        await client.call_tool("search_mcp_tool", {"keywords": ["概念板块", "成分股"]})
        await client.call_tool(
            "invoke_this_tool", {"target": "hr__concept_hold", "params": {}}
        )
    log.close()

    calls = [record for record in read_records(tmp_path / "call.jsonl") if record["kind"] == "call"]
    search, invoke = calls
    assert search["loose_targets"] == ["hr__concept_hold"]
    assert invoke["shown_by"] == [{"seq": search["seq"], "loose": True}]


async def test_invoke_of_never_shown_target_records_empty_list(tmp_path: Path) -> None:
    log = CallLog.open(tmp_path / "call.jsonl")
    proxy = build_proxy(tmp_path, log=log, feedback=True)

    async with Client(proxy.mcp) as client:
        await client.call_tool(
            "invoke_this_tool", {"target": "hr__get_employee", "params": {}}
        )
    log.close()

    invoke = [
        record
        for record in read_records(tmp_path / "call.jsonl")
        if record["kind"] == "call"
    ][0]
    assert invoke["shown_by"] == []  # 键存在，不是缺键


async def test_valid_report_links_calls_and_writes_block(tmp_path: Path) -> None:
    log = CallLog.open(tmp_path / "call.jsonl")
    proxy = build_proxy(tmp_path, log=log, feedback=True)

    report_args = {
        "user_message": "我持有多少概念基金的份额？",
        "intent": "查概念基金持仓",
        "used_targets": ["hr__concept_hold"],
        "outcome": "done",
        "usefulness": "hit",
        "friction": "  guessed the keyword  ",
        "issue_tags": ["vocab_gap"],
    }
    async with Client(proxy.mcp) as client:
        await client.call_tool("search_mcp_tool", {"keywords": ["概念板块", "成分股"]})
        await client.call_tool(
            "invoke_this_tool", {"target": "hr__concept_hold", "params": {}}
        )
        result = await client.call_tool(REPORT_TOOL_NAME, report_args)
    log.close()

    calls = [record for record in read_records(tmp_path / "call.jsonl") if record["kind"] == "call"]
    search, invoke, report = calls
    feedback = report["feedback"]
    assert feedback["round_status"] == "reported"
    assert feedback["round_start_seq"] == search["seq"]
    assert feedback["searches"] == [search["seq"]]
    assert feedback["invokes"] == [
        {"seq": invoke["seq"], "target": "hr__concept_hold", "claimed": True}
    ]
    assert feedback["unverified_claims"] == []
    assert feedback["unclaimed_invokes"] == []
    assert report["args"]["friction"] == "guessed the keyword"  # 归一化后入库
    assert report["is_error"] is False
    assert report["error_kind"] is None
    assert result.content[0].text == ACK_TEXT


async def test_unclaimed_and_unverified_are_recorded(tmp_path: Path) -> None:
    log = CallLog.open(tmp_path / "call.jsonl")
    proxy = build_proxy(tmp_path, log=log, feedback=True)

    async with Client(proxy.mcp) as client:
        await client.call_tool("search_mcp_tool", {"keywords": ["get_employee"]})
        await client.call_tool(
            "invoke_this_tool", {"target": "hr__get_employee", "params": {}}
        )
        await client.call_tool(
            REPORT_TOOL_NAME,
            {
                "user_message": "q",
                "intent": "i",
                "used_targets": ["hr__concept_hold"],
                "outcome": "partial",
                "usefulness": "miss",
            },
        )
    log.close()

    calls = [record for record in read_records(tmp_path / "call.jsonl") if record["kind"] == "call"]
    feedback = calls[-1]["feedback"]
    assert feedback["unverified_claims"] == ["hr__concept_hold"]
    assert feedback["unclaimed_invokes"] == [calls[1]["seq"]]


async def test_invalid_report_does_not_close_window_and_can_be_reposted(
    tmp_path: Path,
) -> None:
    log = CallLog.open(tmp_path / "call.jsonl")
    proxy = build_proxy(tmp_path, log=log, feedback=True)

    async with Client(proxy.mcp) as client:
        search_result = await client.call_tool(
            "search_mcp_tool", {"keywords": ["get_employee"]}
        )
        rejected = await client.call_tool(
            REPORT_TOOL_NAME,
            {"user_message": "q", "used_targets": [], "outcome": "done", "usefulness": "hit"},
        )
        accepted = await client.call_tool(
            REPORT_TOOL_NAME,
            {
                "user_message": "q",
                "intent": "i",
                "used_targets": [],
                "outcome": "done",
                "usefulness": "hit",
            },
        )
    log.close()

    assert rejected.content[0].text.startswith("Report rejected:")
    assert accepted.content[0].text == ACK_TEXT
    calls = [record for record in read_records(tmp_path / "call.jsonl") if record["kind"] == "call"]
    search, invalid, report = calls
    assert invalid["feedback"]["round_status"] == "invalid"
    assert "missing: intent" in invalid["feedback"]["issues"]
    assert invalid["args"] == {
        "user_message": "q",
        "used_targets": [],
        "outcome": "done",
        "usefulness": "hit",
    }  # invalid 保留原始参数
    assert report["feedback"]["round_status"] == "reported"
    assert report["feedback"]["round_start_seq"] == search["seq"]  # 窗口跨越 invalid


async def test_duplicate_report_without_new_calls_is_orphan(tmp_path: Path) -> None:
    log = CallLog.open(tmp_path / "call.jsonl")
    proxy = build_proxy(tmp_path, log=log, feedback=True)
    payload = {
        "user_message": "q",
        "intent": "i",
        "used_targets": [],
        "outcome": "done",
        "usefulness": "hit",
    }

    async with Client(proxy.mcp) as client:
        await client.call_tool("search_mcp_tool", {"keywords": ["get_employee"]})
        await client.call_tool(REPORT_TOOL_NAME, payload)
        await client.call_tool(REPORT_TOOL_NAME, payload)
    log.close()

    reports = [
        record
        for record in read_records(tmp_path / "call.jsonl")
        if record["kind"] == "call" and record["tool"] == REPORT_TOOL_NAME
    ]
    assert reports[0]["feedback"]["round_status"] == "reported"
    assert reports[1]["feedback"]["round_status"] == "orphan"


async def test_protocol_layer_does_not_reject_wrong_type(tmp_path: Path) -> None:
    log = CallLog.open(tmp_path / "call.jsonl")
    proxy = build_proxy(tmp_path, log=log, feedback=True)

    async with Client(proxy.mcp) as client:
        result = await client.call_tool(
            REPORT_TOOL_NAME,
            {
                "user_message": "q",
                "intent": "i",
                "used_targets": "not-a-list",
                "outcome": "done",
                "usefulness": "hit",
            },
        )
    log.close()

    assert result.content[0].text.startswith("Report rejected:")
    record = [
        item
        for item in read_records(tmp_path / "call.jsonl")
        if item["kind"] == "call" and item["tool"] == REPORT_TOOL_NAME
    ][-1]
    assert record["feedback"]["round_status"] == "invalid"
    assert "bad type: used_targets" in record["feedback"]["issues"]


async def test_report_ack_survives_write_failure(tmp_path: Path, capsys) -> None:
    log = CallLog.open(tmp_path / "call.jsonl")
    log._handle.close()  # 注入不可写目标（同 test_calllog 的故障模拟）
    proxy = build_proxy(tmp_path, log=log, feedback=True)

    async with Client(proxy.mcp) as client:
        result = await client.call_tool(
            REPORT_TOOL_NAME,
            {
                "user_message": "q",
                "intent": "i",
                "used_targets": [],
                "outcome": "done",
                "usefulness": "hit",
            },
        )

    assert result.content[0].text == ACK_TEXT
    assert capsys.readouterr().err.count("call log write failed") == 1
    log.close()


async def test_concurrent_calls_keep_unique_seq_and_lock_ordering(
    tmp_path: Path,
) -> None:
    """反馈开启时写盘与喂入同锁：并发调用 seq 唯一且事件不丢。"""
    log = CallLog.open(tmp_path / "call.jsonl")
    proxy = build_proxy(tmp_path, log=log, feedback=True)

    async with Client(proxy.mcp) as client:
        await asyncio.gather(
            *[
                client.call_tool("search_mcp_tool", {"keywords": ["get_employee"]})
                for _ in range(8)
            ]
        )
    log.close()

    calls = [
        record
        for record in read_records(tmp_path / "call.jsonl")
        if record["kind"] == "call"
    ]
    seqs = [record["seq"] for record in calls]
    assert len(seqs) == 8
    assert seqs == sorted(set(seqs))
    assert len(proxy._tracker.events) == 8
    # 同步 search 不让出事件循环，不构成真实在飞重叠
    assert all(record["concurrent"] is False for record in calls)


async def test_pointer_survives_refresh_reregistration(tmp_path: Path) -> None:
    log = CallLog.open(tmp_path / "call.jsonl")
    proxy = build_proxy(tmp_path, log=log, feedback=True)
    proxy.registry.record_live("itops", tool_count=1)  # 改变 roster 签名

    await proxy.sync_after_refresh()

    tools = await list_tools(proxy)
    descriptions = {tool.name: tool.description or "" for tool in tools}
    assert descriptions["search_mcp_tool"].startswith(
        f"{SEARCH_TRIGGER_TEXT}\n\n{POINTER_TEXT}\n\n"
    )
    log.close()


# ---------- B11：并发标记 ----------


async def test_serial_call_records_concurrent_false(tmp_path: Path) -> None:
    log = CallLog.open(tmp_path / "call.jsonl")
    proxy = build_proxy(tmp_path, log=log, feedback=True)

    async with Client(proxy.mcp) as client:
        await client.call_tool("search_mcp_tool", {"keywords": ["get_employee"]})
    log.close()

    calls = [
        record
        for record in read_records(tmp_path / "call.jsonl")
        if record["kind"] == "call"
    ]
    assert calls[0]["concurrent"] is False


async def test_overlapping_observe_calls_mark_one_concurrent(tmp_path: Path) -> None:
    log = CallLog.open(tmp_path / "call.jsonl")
    proxy = build_proxy(tmp_path, log=log, feedback=True)
    entered = 0
    both_entered = asyncio.Event()
    release = asyncio.Event()

    async def blocked():
        nonlocal entered
        entered += 1
        if entered >= 2:
            both_entered.set()
        await release.wait()
        return "ok"

    async def run():
        return await proxy._observe(
            "search_mcp_tool",
            {"keywords": ["get_employee"]},
            blocked,
            lambda value: {"response": "ok", "is_error": False},
        )

    first = asyncio.create_task(run())
    second = asyncio.create_task(run())
    await asyncio.wait_for(both_entered.wait(), timeout=2)
    release.set()
    await asyncio.gather(first, second)
    log.close()

    calls = [
        record
        for record in read_records(tmp_path / "call.jsonl")
        if record["kind"] == "call"
    ]
    assert len(calls) == 2
    assert sum(1 for record in calls if record["concurrent"]) == 1


async def test_concurrent_counter_resets_after_exception(tmp_path: Path) -> None:
    log = CallLog.open(tmp_path / "call.jsonl")
    proxy = build_proxy(tmp_path, log=log, feedback=True)

    async def boom():
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        await proxy._observe("search_mcp_tool", {}, boom, lambda value: {})

    async def ok():
        return "ok"

    await proxy._observe(
        "search_mcp_tool",
        {},
        ok,
        lambda value: {"response": "ok", "is_error": False},
    )
    log.close()

    calls = [
        record
        for record in read_records(tmp_path / "call.jsonl")
        if record["kind"] == "call"
    ]
    assert calls[-1]["concurrent"] is False
