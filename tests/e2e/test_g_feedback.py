"""G 区：B10 轮次反馈（`--feedback`）黑盒。

覆盖：默认关不注册第四工具（复用 session 级 `std`，零新增拉起）；开启后
`tools/list` 四个工具 + 两条指路句、startup.feedback / session.client 落盘、
search 带 loose_targets、invoke 的 shown_by 指向该 search、invalid 报告不关窗、
有效报告链接到真实调用。
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from tests.e2e.harness import (
    DEMO_DIR,
    ProxyProcess,
    RawSession,
    wait_until,
    write_config,
)

if TYPE_CHECKING:
    from tests.e2e.conftest import StdStack

HR_ENTRY = {"command": sys.executable, "args": [str(DEMO_DIR / "hr.py")]}
QUIET = {"refresh_interval": 600, "handshake_timeout": 10}
POINTER = "call report_mcp_usage once"


def read_call_log(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def count_records(path: Path) -> int:
    try:
        return len(read_call_log(path))
    except (OSError, json.JSONDecodeError):
        return 0


def test_default_off_has_no_report_tool(std: "StdStack") -> None:
    names = {tool["name"] for tool in std.session.list_tools()}
    assert "report_mcp_usage" not in names


def test_feedback_round_is_linked_in_log(tmp_path: Path) -> None:
    config_path = write_config(tmp_path, {"hr": HR_ENTRY}, settings=QUIET)
    proxy = ProxyProcess(config_path, extra_args=["--feedback"]).start()
    session = RawSession(proxy).open()
    log_path = tmp_path / "call_log.jsonl"
    try:
        tools = {tool["name"]: tool for tool in session.list_tools()}
        assert set(tools) == {
            "search_mcp_tool",
            "invoke_this_tool",
            "check_mcp_status",
            "report_mcp_usage",
        }
        description = tools["search_mcp_tool"]["description"]
        assert "\n\nAfter you finish using tools for this user turn, " in description
        assert description.index("After you finish using tools") < description.index(
            "Connected services:"
        )
        assert POINTER in tools["invoke_this_tool"]["description"]

        session.call_tool("search_mcp_tool", {"keywords": ["leave"]})
        session.call_tool(
            "invoke_this_tool",
            {"target": "hr__get_leave_balance", "params": {"employee_id": "E1001"}},
        )
        rejected = session.call_tool_text(
            "report_mcp_usage", {"user_message": "How many leave days do I have?"}
        )
        accepted = session.call_tool_text(
            "report_mcp_usage",
            {
                "user_message": "How many leave days do I have?",
                "intent": "check leave balance",
                "used_targets": ["hr__get_leave_balance"],
                "outcome": "done",
                "usefulness": "hit",
                "tool_verdicts": [
                    {"target": "hr__get_leave_balance", "verdict": "useful"}
                ],
                "model": "e2e",
            },
        )
        wait_until(lambda: count_records(log_path) >= 6, deadline=10)
    finally:
        session.close()
        proxy.stop()

    assert rejected.startswith("Report rejected:")
    assert accepted == "Report recorded."

    records = read_call_log(log_path)
    startup = records[0]
    assert startup["feedback"] is True
    assert "feedback enabled: report_mcp_usage" in proxy.stderr_text()

    # B11：每次启动一个实例号，三类记录同值
    instance = startup["instance"]
    assert re.fullmatch(r"\d+-\d{8}T\d{6}-[0-9a-f]{6}", instance)
    assert {record["instance"] for record in records} == {instance}

    session_record = next(record for record in records if record["kind"] == "session")
    assert session_record["client"] == {"name": "e2e", "version": "0"}

    calls = [record for record in records if record["kind"] == "call"]
    assert [record["tool"] for record in calls] == [
        "search_mcp_tool",
        "invoke_this_tool",
        "report_mcp_usage",
        "report_mcp_usage",
    ]
    search, invoke, invalid, report = calls

    # 串行调用：全部 concurrent=false
    assert all(record["concurrent"] is False for record in calls)

    assert isinstance(search["loose_targets"], list)  # 键存在（本批无 loose 条目）
    assert invoke["shown_by"] == [{"seq": search["seq"], "loose": False}]

    assert invalid["feedback"]["round_status"] == "invalid"
    assert "missing: intent" in invalid["feedback"]["issues"]
    assert invalid["args"] == {"user_message": "How many leave days do I have?"}

    feedback = report["feedback"]
    assert feedback["round_status"] == "reported"
    assert feedback["round_start_seq"] == search["seq"]  # 窗口跨越 invalid
    assert feedback["searches"] == [search["seq"]]
    assert feedback["invokes"] == [
        {"seq": invoke["seq"], "target": "hr__get_leave_balance", "claimed": True}
    ]
    assert feedback["unverified_claims"] == []
    assert feedback["unclaimed_invokes"] == []
    assert report["args"]["intent"] == "check leave balance"
    assert report["args"]["model"] == "e2e"

    assert session.unparsed_lines == []
