"""G 区：B06 调用日志（`--call-log`）黑盒。

覆盖：默认关不落文件；开启后 startup/session/call 三类记录可解析且字段正确；
启动期打开失败 fail-fast 退出 2。默认关断言复用 session 级 `std`（零新增拉起）。
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from tests.e2e.harness import (
    DEMO_DIR,
    PROTOCOL_VERSION,
    ProxyProcess,
    RawSession,
    wait_until,
    write_config,
)

if TYPE_CHECKING:
    from tests.e2e.conftest import StdStack

HR_ENTRY = {"command": sys.executable, "args": [str(DEMO_DIR / "hr.py")]}
QUIET = {"refresh_interval": 600, "handshake_timeout": 10}


def read_call_log(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def count_records(path: Path) -> int:
    try:
        return len(read_call_log(path))
    except (OSError, json.JSONDecodeError):
        return 0


def test_default_off_writes_no_log(std: "StdStack") -> None:
    """未开启 --call-log：config 目录不得出现日志文件。"""
    assert not (std.root / "call_log.jsonl").exists()


def test_enabled_writes_parseable_records(tmp_path: Path) -> None:
    config_path = write_config(tmp_path, {"hr": HR_ENTRY}, settings=QUIET)
    proxy = ProxyProcess(config_path, extra_args=["--call-log"]).start()
    session = RawSession(proxy).open()
    log_path = tmp_path / "call_log.jsonl"
    try:
        session.call_tool("search_mcp_tool", {"keywords": ["leave"]})
        session.call_tool(
            "invoke_this_tool",
            {"target": "hr__get_leave_balance", "params": {"employee_id": "E1001"}},
        )
        session.call_tool("invoke_this_tool", {"target": "ghost", "params": {}})
        session.call_tool("check_mcp_status", {})
        wait_until(lambda: count_records(log_path) >= 6, deadline=10)
    finally:
        session.close()
        proxy.stop()

    records = read_call_log(log_path)

    startup = records[0]
    assert startup["kind"] == "startup"
    assert startup["version"]
    assert str(startup["config_path"]).endswith("config.json")
    assert "hr" in startup["servers"]
    assert "call log enabled" in proxy.stderr_text()

    # B11：每次启动一个实例号，三类记录同值；单独 --call-log 不写 concurrent
    instance = startup["instance"]
    assert re.fullmatch(r"\d+-\d{8}T\d{6}-[0-9a-f]{6}", instance)
    assert {record["instance"] for record in records} == {instance}
    assert all("concurrent" not in record for record in records)

    sessions = [record for record in records if record["kind"] == "session"]
    assert sessions and sessions[0]["protocol"] == PROTOCOL_VERSION
    assert sessions[0]["handshake"] == "initialize"
    assert sessions[0]["client"] == {"name": "e2e", "version": "0"}

    calls = [record for record in records if record["kind"] == "call"]
    assert [record["tool"] for record in calls] == [
        "search_mcp_tool",
        "invoke_this_tool",
        "invoke_this_tool",
        "check_mcp_status",
    ]

    search = calls[0]
    assert search["outcome"]["branch"] == "matches"
    assert search["outcome"]["hits"] >= 1
    assert any(target.startswith("hr__") for target in search["targets"])
    assert search["error_kind"] is None

    assert calls[1]["error_kind"] is None
    assert calls[1]["is_error"] is False
    assert "12 days" in calls[1]["response"]

    assert calls[2]["error_kind"] == "invalid_target"
    assert calls[2]["is_error"] is True

    assert "Upstream services" in calls[3]["response"]

    seqs = [record["seq"] for record in records]
    assert seqs == sorted(seqs)
    # stdout 零污染：所有行都是合法 JSON-RPC
    assert session.unparsed_lines == []


def test_startup_open_failure_exits_2(tmp_path: Path) -> None:
    config_path = write_config(tmp_path, {}, settings=QUIET)
    bad_path = tmp_path / "call_log.jsonl"
    bad_path.mkdir()  # 目录不可作为日志文件打开

    proxy = ProxyProcess(
        config_path, extra_args=["--call-log", str(bad_path)]
    ).start()
    code = proxy.wait_exit(15)
    proxy.stop()

    assert code == 2
    stderr = proxy.stderr_text()
    assert "call log error" in stderr
    assert "call_log.jsonl" in stderr
