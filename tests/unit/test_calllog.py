"""B06 1.x：CallLog 记录器单测（TDD：先于实现）。

契约来源：openspec/changes/b06-call-log/specs/call-log/spec.md 与
docs/design/architecture.md『调用日志』。
"""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

from grep_mcp_tools.calllog import ARGS_LIMIT, CALL_RESPONSE_LIMIT, CallLog


def read_jsonl(path: Path) -> list[dict]:
    text = path.read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]


async def test_records_startup_session_call_in_order(tmp_path: Path) -> None:
    log = CallLog.open(tmp_path / "call.jsonl")
    log.startup(
        version="0.1.0",
        config_path=tmp_path / "config.json",
        settings={"threshold": 30},
        servers={"hr": {"state": "live", "tools": 12, "reason": None}},
    )
    await log.session("2025-06-18")
    await log.call(
        tool="search_mcp_tool",
        args={"keywords": ["hr"]},
        duration_ms=3,
        response="1 tool(s) matched [hr]:",
    )
    log.close()

    records = read_jsonl(tmp_path / "call.jsonl")
    assert [record["kind"] for record in records] == ["startup", "session", "call"]
    assert [record["seq"] for record in records] == [0, 1, 2]

    startup = records[0]
    assert startup["version"] == "0.1.0"
    assert str(startup["config_path"]).endswith("config.json")
    assert startup["servers"]["hr"]["tools"] == 12
    assert isinstance(startup["pid"], int)

    assert records[1]["protocol"] == "2025-06-18"

    call = records[2]
    assert call["tool"] == "search_mcp_tool"
    assert call["args"] == {"keywords": ["hr"]}
    assert call["args_chars"] == len(json.dumps({"keywords": ["hr"]}, ensure_ascii=False))
    assert call["response"] == "1 tool(s) matched [hr]:"
    assert call["response_chars"] == len("1 tool(s) matched [hr]:")
    assert call["is_error"] is False
    assert call["error_kind"] is None
    assert isinstance(call["duration_ms"], int)
    assert isinstance(call["ts"], str)


async def test_search_outcome_and_targets_recorded(tmp_path: Path) -> None:
    log = CallLog.open(tmp_path / "call.jsonl")
    await log.call(
        tool="search_mcp_tool",
        args={"keywords": ["hr"]},
        duration_ms=1,
        response="partial body",
        outcome={"branch": "partial", "hits": 2},
        targets=["hr__a", "hr__b"],
    )
    log.close()

    call = read_jsonl(tmp_path / "call.jsonl")[0]
    assert call["outcome"] == {"branch": "partial", "hits": 2}
    assert call["targets"] == ["hr__a", "hr__b"]


async def test_response_truncated_when_limit_given(tmp_path: Path) -> None:
    log = CallLog.open(tmp_path / "call.jsonl")
    big = "x" * (CALL_RESPONSE_LIMIT + 500)
    await log.call(
        tool="invoke_this_tool",
        args={"target": "hr__x"},
        duration_ms=1,
        response=big,
        response_limit=CALL_RESPONSE_LIMIT,
    )
    log.close()

    call = read_jsonl(tmp_path / "call.jsonl")[0]
    assert len(call["response"]) == CALL_RESPONSE_LIMIT
    assert call["response_chars"] == len(big)


async def test_response_full_by_default(tmp_path: Path) -> None:
    log = CallLog.open(tmp_path / "call.jsonl")
    big = "z" * (CALL_RESPONSE_LIMIT + 500)
    await log.call(
        tool="search_mcp_tool",
        args={"keywords": ["hr"]},
        duration_ms=1,
        response=big,
    )
    log.close()

    call = read_jsonl(tmp_path / "call.jsonl")[0]
    assert call["response"] == big
    assert call["response_chars"] == len(big)


async def test_args_truncated_and_chars_total(tmp_path: Path) -> None:
    log = CallLog.open(tmp_path / "call.jsonl")
    big_value = "y" * (ARGS_LIMIT + 100)
    args = {"target": "hr__x", "params": {"blob": big_value}}
    serialized = json.dumps(args, ensure_ascii=False)
    assert len(serialized) > ARGS_LIMIT

    await log.call(
        tool="invoke_this_tool",
        args=args,
        duration_ms=1,
        response="ok",
    )
    log.close()

    call = read_jsonl(tmp_path / "call.jsonl")[0]
    assert isinstance(call["args"], str)
    assert len(call["args"]) == ARGS_LIMIT
    assert call["args_chars"] == len(serialized)


async def test_small_args_kept_as_object_and_null_preserved(tmp_path: Path) -> None:
    log = CallLog.open(tmp_path / "call.jsonl")
    await log.call(
        tool="invoke_this_tool",
        args={"target": "hr__x", "params": None},
        duration_ms=1,
        response="ok",
    )
    log.close()

    call = read_jsonl(tmp_path / "call.jsonl")[0]
    assert call["args"] == {"target": "hr__x", "params": None}
    assert call["args_chars"] == len(
        json.dumps({"target": "hr__x", "params": None}, ensure_ascii=False)
    )


async def test_args_exactly_at_limit_kept_as_object(tmp_path: Path) -> None:
    base = json.dumps({"target": "hr__x", "params": {"blob": ""}}, ensure_ascii=False)
    args = {"target": "hr__x", "params": {"blob": "y" * (ARGS_LIMIT - len(base))}}
    serialized = json.dumps(args, ensure_ascii=False)
    assert len(serialized) == ARGS_LIMIT

    log = CallLog.open(tmp_path / "call.jsonl")
    await log.call(
        tool="invoke_this_tool",
        args=args,
        duration_ms=1,
        response="ok",
    )
    log.close()

    call = read_jsonl(tmp_path / "call.jsonl")[0]
    assert isinstance(call["args"], dict)
    assert call["args_chars"] == ARGS_LIMIT


async def test_empty_args_and_empty_response(tmp_path: Path) -> None:
    log = CallLog.open(tmp_path / "call.jsonl")
    await log.call(
        tool="check_mcp_status",
        args={},
        duration_ms=0,
        response="",
    )
    log.close()

    call = read_jsonl(tmp_path / "call.jsonl")[0]
    assert call["args"] == {}
    assert call["args_chars"] == len("{}")
    assert call["response"] == ""
    assert call["response_chars"] == 0


async def test_append_across_openings(tmp_path: Path) -> None:
    path = tmp_path / "call.jsonl"
    first = CallLog.open(path)
    await first.call(
        tool="search_mcp_tool",
        args={"keywords": ["a"]},
        duration_ms=1,
        response="one",
    )
    first.close()

    second = CallLog.open(path)
    await second.call(
        tool="search_mcp_tool",
        args={"keywords": ["b"]},
        duration_ms=1,
        response="two",
    )
    second.close()

    records = read_jsonl(path)
    assert [record["response"] for record in records] == ["one", "two"]
    # seq 为进程内单调：重新打开（新进程语义）从 0 起，startup 行负责分段。
    assert [record["seq"] for record in records] == [0, 0]


async def test_chinese_not_escaped(tmp_path: Path) -> None:
    log = CallLog.open(tmp_path / "call.jsonl")
    await log.call(
        tool="search_mcp_tool",
        args={"keywords": ["假期"]},
        duration_ms=1,
        response="中文响应",
    )
    log.close()

    raw = (tmp_path / "call.jsonl").read_text(encoding="utf-8")
    assert "中文响应" in raw
    assert "假期" in raw
    assert "\\u" not in raw


async def test_concurrent_calls_have_unique_monotonic_seq(tmp_path: Path) -> None:
    log = CallLog.open(tmp_path / "call.jsonl")
    await asyncio.gather(
        *[
            log.call(
                tool="search_mcp_tool",
                args={"keywords": [str(index)]},
                duration_ms=1,
                response=str(index),
            )
            for index in range(20)
        ]
    )
    log.close()

    records = read_jsonl(tmp_path / "call.jsonl")
    assert [record["seq"] for record in records] == list(range(20))


async def test_runtime_write_failure_is_fail_soft_and_warns_once(
    tmp_path: Path, capsys
) -> None:
    log = CallLog.open(tmp_path / "call.jsonl")
    log._handle.close()  # 模拟运行期写盘故障

    await log.call(
        tool="search_mcp_tool",
        args={"keywords": ["a"]},
        duration_ms=1,
        response="one",
    )
    await log.call(
        tool="search_mcp_tool",
        args={"keywords": ["b"]},
        duration_ms=1,
        response="two",
    )

    err = capsys.readouterr().err
    assert err.count("call log write failed") == 1


# ---------- B10：反馈通道新增字段（D-40 / D-32 修订） ----------


async def test_startup_always_records_feedback_flag(tmp_path: Path) -> None:
    log = CallLog.open(tmp_path / "call.jsonl")
    log.startup(
        version="0.1.0",
        config_path=tmp_path / "config.json",
        settings={},
        servers={},
        feedback=True,
    )
    log.startup(
        version="0.1.0",
        config_path=tmp_path / "config.json",
        settings={},
        servers={},
    )
    log.close()

    records = read_jsonl(tmp_path / "call.jsonl")
    assert records[0]["feedback"] is True
    assert records[1]["feedback"] is False  # 恒写，默认 false


async def test_session_always_records_client(tmp_path: Path) -> None:
    log = CallLog.open(tmp_path / "call.jsonl")
    await log.session("2025-06-18", client={"name": "Cherry Studio", "version": "1.5"})
    await log.session("2025-06-18")
    log.close()

    records = read_jsonl(tmp_path / "call.jsonl")
    assert records[0]["client"] == {"name": "Cherry Studio", "version": "1.5"}
    assert records[1]["client"] is None  # 取不到也写键


async def test_session_always_records_handshake(tmp_path: Path) -> None:
    log = CallLog.open(tmp_path / "call.jsonl")
    await log.session("2026-07-28", handshake="server/discover")
    await log.session("2025-06-18", handshake="initialize")
    await log.session("2025-06-18")
    log.close()

    records = read_jsonl(tmp_path / "call.jsonl")
    assert records[0]["handshake"] == "server/discover"
    assert records[1]["handshake"] == "initialize"
    assert records[2]["handshake"] is None  # 恒写，直接调用缺省为 null


async def test_call_returns_monotonic_seq(tmp_path: Path) -> None:
    log = CallLog.open(tmp_path / "call.jsonl")
    first = await log.call(tool="check_mcp_status", args={}, duration_ms=1, response="x")
    second = await log.call(tool="check_mcp_status", args={}, duration_ms=1, response="x")
    log.close()

    assert (first, second) == (0, 1)


async def test_call_returns_none_when_serialization_fails(tmp_path: Path) -> None:
    log = CallLog.open(tmp_path / "call.jsonl")
    circular: dict = {}
    circular["self"] = circular

    seq = await log.call(
        tool="search_mcp_tool", args=circular, duration_ms=1, response="x"
    )
    log.close()

    assert seq is None


async def test_report_args_limit_independent_of_three_tools(tmp_path: Path) -> None:
    log = CallLog.open(tmp_path / "call.jsonl")
    args = {"user_message": "x" * 12000}
    await log.call(
        tool="report_mcp_usage",
        args=args,
        duration_ms=1,
        response="Report recorded.",
        args_limit=20000,
        response_limit=2000,
    )
    log.close()

    record = read_jsonl(tmp_path / "call.jsonl")[0]
    assert record["args"] == args  # 12000 < 20000，不截断
    assert record["args_chars"] == len(json.dumps(args, ensure_ascii=False))
    assert record["response"] == "Report recorded."


async def test_feedback_fields_only_written_when_passed(tmp_path: Path) -> None:
    log = CallLog.open(tmp_path / "call.jsonl")
    await log.call(
        tool="search_mcp_tool",
        args={"keywords": ["a"]},
        duration_ms=1,
        response="x",
        loose_targets=["hr__loose"],
    )
    await log.call(
        tool="invoke_this_tool",
        args={"target": "hr__a", "params": None},
        duration_ms=1,
        response="y",
        shown_by=[{"seq": 0, "loose": True}],
    )
    await log.call(
        tool="report_mcp_usage",
        args={"intent": "x"},
        duration_ms=1,
        response="Report recorded.",
        feedback={"round_status": "reported", "round_start_seq": 0},
    )
    await log.call(
        tool="search_mcp_tool",
        args={"keywords": ["b"]},
        duration_ms=1,
        response="z",
    )
    log.close()

    search, invoke, report, plain = read_jsonl(tmp_path / "call.jsonl")
    assert search["loose_targets"] == ["hr__loose"]
    assert invoke["shown_by"] == [{"seq": 0, "loose": True}]
    assert report["feedback"]["round_status"] == "reported"
    # 旧形状回归：未传的反馈字段不得出现
    for record in (search, invoke, report, plain):
        if record is not plain:
            continue
        assert "loose_targets" not in record
        assert "shown_by" not in record
        assert "feedback" not in record


# ---------- B11：日志实例号与并发标记（D-32 修订） ----------


def test_instance_format_and_unique_per_open(tmp_path: Path) -> None:
    first = CallLog.open(tmp_path / "call.jsonl")
    second = CallLog.open(tmp_path / "call.jsonl")
    try:
        pattern = r"^\d+-\d{8}T\d{6}-[0-9a-f]{6}$"
        assert re.fullmatch(pattern, first.instance)
        assert re.fullmatch(pattern, second.instance)
        assert not first.instance.startswith("legacy:")
        # 同一进程同一秒内两次打开也不能撞
        assert first.instance != second.instance
    finally:
        first.close()
        second.close()


async def test_instance_on_startup_session_and_call(tmp_path: Path) -> None:
    log = CallLog.open(tmp_path / "call.jsonl")
    instance = log.instance
    log.startup(
        version="0.1.0",
        config_path=tmp_path / "config.json",
        settings={},
        servers={},
    )
    await log.session("2025-06-18")
    await log.call(
        tool="search_mcp_tool",
        args={"keywords": ["hr"]},
        duration_ms=1,
        response="x",
    )
    log.close()

    records = read_jsonl(tmp_path / "call.jsonl")
    assert [record["kind"] for record in records] == ["startup", "session", "call"]
    assert {record["instance"] for record in records} == {instance}


async def test_concurrent_only_written_when_passed(tmp_path: Path) -> None:
    log = CallLog.open(tmp_path / "call.jsonl")
    await log.call(
        tool="search_mcp_tool",
        args={"keywords": ["a"]},
        duration_ms=1,
        response="x",
        concurrent=True,
    )
    await log.call(
        tool="search_mcp_tool",
        args={"keywords": ["b"]},
        duration_ms=1,
        response="y",
    )
    log.close()

    first, second = read_jsonl(tmp_path / "call.jsonl")
    assert first["concurrent"] is True
    assert "concurrent" not in second
