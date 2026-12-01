"""B10 离线回放脚本单测（TDD：先于实现）。

脚本不进包，用 importlib 按路径加载。覆盖：reported / unreported / orphan /
invalid 切分、`round_start_seq` 起点、prev_round_verdict 回挂、miss 关键词、
按工具 verdict 表（含 is_error 交叉列）、D-30 自报推导、topic 索引、annotations
合并、截断 args 与残行稳健、--out 目录输出。
"""

from __future__ import annotations

import importlib.util
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "tools" / "feedback_replay.py"
BASE = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)


def load_script():
    spec = importlib.util.spec_from_file_location("feedback_replay", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules["feedback_replay"] = module
    spec.loader.exec_module(module)
    return module


def rec(
    seq: int,
    tool: str,
    *,
    at: int = 0,
    duration_ms: int = 1000,
    args=None,
    feedback: dict | None = None,
    is_error: bool = False,
    **extra,
) -> dict:
    record = {
        "seq": seq,
        "kind": "call",
        "ts": (BASE + timedelta(seconds=at)).isoformat(),
        "tool": tool,
        "args": {} if args is None else args,
        "args_chars": 0,
        "duration_ms": duration_ms,
        "is_error": is_error,
        "error_kind": None,
        "response_chars": 0,
        "response": "",
        **extra,
    }
    if feedback is not None:
        record["feedback"] = feedback
    return record


def startup(seq: int = 0) -> dict:
    return {
        "seq": seq,
        "kind": "startup",
        "ts": BASE.isoformat(),
        "version": "0.1.0",
        "config_path": "config.json",
        "settings": {},
        "servers": {},
        "feedback": True,
    }


def session(seq: int, client: dict | None = None) -> dict:
    return {
        "seq": seq,
        "kind": "session",
        "ts": BASE.isoformat(),
        "protocol": "2025-06-18",
        "client": client,
    }


def report(
    seq: int,
    *,
    at: int = 0,
    status: str = "reported",
    args: dict | None = None,
    start_seq: int | None = None,
    extra_feedback: dict | None = None,
) -> dict:
    feedback = {"round_status": status}
    if start_seq is not None:
        feedback["round_start_seq"] = start_seq
    if extra_feedback:
        feedback.update(extra_feedback)
    return rec(seq, "report_mcp_usage", at=at, args=args or {"user_message": "q"}, feedback=feedback)


def write_log(path: Path, records: list[dict]) -> Path:
    path.write_text(
        "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in records),
        encoding="utf-8",
    )
    return path


def sample_records() -> list[dict]:
    return [
        startup(),
        rec(1, "search_mcp_tool", at=0, args={"keywords": ["leave", "balance"]}),
        rec(2, "invoke_this_tool", at=2, args={"target": "hr__leave"}, shown_by=[{"seq": 1, "loose": False}]),
        report(
            3,
            at=4,
            start_seq=1,
            args={
                "user_message": "q",
                "intent": "check balance",
                "used_targets": ["hr__leave"],
                "outcome": "done",
                "usefulness": "hit",
                "tool_verdicts": [{"target": "hr__leave", "verdict": "useful"}],
                "topic": "leave",
            },
        ),
        report(4, at=6, status="invalid", args={"user_message": "q"}),
        report(5, at=8, status="orphan", start_seq=None),
    ]


def test_build_cards_splits_statuses() -> None:
    replay = load_script()

    cards = replay.build_cards(sample_records())

    assert [card.status for card in cards] == ["reported", "invalid", "orphan"]
    reported = cards[0]
    assert [call["seq"] for call in reported.calls] == [1, 2]
    assert reported.feedback["round_status"] == "reported"
    assert cards[1].calls == []
    assert cards[1].feedback["round_status"] == "invalid"


def test_invalid_does_not_consume_calls_and_repost_takes_over() -> None:
    replay = load_script()
    records = [
        startup(),
        rec(1, "search_mcp_tool", at=0),
        report(2, at=1, status="invalid"),
        report(
            3,
            at=2,
            start_seq=1,
            args={
                "user_message": "q",
                "intent": "i",
                "used_targets": [],
                "outcome": "done",
                "usefulness": "hit",
            },
        ),
    ]

    cards = replay.build_cards(records)

    assert [card.status for card in cards] == ["invalid", "reported"]
    assert [call["seq"] for call in cards[1].calls] == [1]


def test_round_start_seq_splits_off_stale_calls() -> None:
    """代理窗口在空闲间隔处截断；回放必须按 round_start_seq 还原同一口径。"""
    replay = load_script()
    records = [
        startup(),
        rec(1, "search_mcp_tool", at=0, args={"keywords": ["stale"]}),
        # 空闲 20 分钟后再开一轮
        rec(2, "search_mcp_tool", at=1203, args={"keywords": ["fresh"]}),
        rec(3, "invoke_this_tool", at=1205, args={"target": "hr__x"}),
        report(
            4,
            at=1207,
            start_seq=2,
            args={
                "user_message": "q",
                "intent": "i",
                "used_targets": ["hr__x"],
                "outcome": "done",
                "usefulness": "hit",
                "prev_round_verdict": "wrong",
            },
        ),
    ]

    cards = replay.build_cards(records)

    assert [card.status for card in cards] == ["unreported", "reported"]
    assert [call["seq"] for call in cards[0].calls] == [1]
    assert [call["seq"] for call in cards[1].calls] == [2, 3]
    # 裁决要挂到刚拆出来的上一段未上报卡，而不是丢失或挂到更早的轮
    assert cards[0].prev_round_verdict == "wrong"
    assert cards[1].prev_round_verdict is None


def test_truncated_report_args_string_does_not_crash() -> None:
    """invalid 报告的 raw args 不受字段上限约束，超 20000 会被截成字符串。"""
    replay = load_script()
    records = [
        startup(),
        rec(1, "search_mcp_tool", at=0, args={"keywords": ["x"]}),
        rec(
            2,
            "report_mcp_usage",
            at=2,
            args='{"user_message": "' + "x" * 30000,
            feedback={"round_status": "invalid", "issues": ["missing: intent"]},
        ),
    ]

    cards = replay.build_cards(records)
    summary = replay.summarize(cards)

    assert [card.status for card in cards] == ["unreported", "invalid"]
    assert cards[1].report_args == {}
    assert "invalid" in replay.render_rounds(cards)
    assert summary["counts"]["invalid"] == 1


def test_invalid_report_prev_verdict_is_not_trusted() -> None:
    replay = load_script()
    records = [
        startup(),
        rec(1, "search_mcp_tool", at=0, args={"keywords": ["x"]}),
        rec(
            2,
            "report_mcp_usage",
            at=2,
            args={"user_message": "q", "prev_round_verdict": "wrong"},
            feedback={"round_status": "invalid", "issues": ["missing: intent"]},
        ),
    ]

    cards = replay.build_cards(records)

    assert cards[0].status == "unreported"
    assert cards[0].prev_round_verdict is None


def test_unreported_calls_split_by_idle_gap() -> None:
    replay = load_script()
    records = [
        startup(),
        rec(1, "search_mcp_tool", at=0, duration_ms=1000),
        rec(2, "invoke_this_tool", at=2, duration_ms=1000),
        rec(3, "search_mcp_tool", at=1203, duration_ms=1000),
    ]

    cards = replay.build_cards(records)

    assert [card.status for card in cards] == ["unreported", "unreported"]
    assert [call["seq"] for card in cards for call in card.calls] == [1, 2, 3]


def test_old_format_log_without_feedback_fields_does_not_crash() -> None:
    replay = load_script()
    records = [
        {
            "seq": 0,
            "kind": "startup",
            "ts": BASE.isoformat(),
            "version": "0.1.0",
            "config_path": "config.json",
            "settings": {},
            "servers": {},
        },
        {
            "seq": 1,
            "kind": "session",
            "ts": BASE.isoformat(),
            "protocol": "2025-06-18",
        },
        {
            "seq": 2,
            "kind": "call",
            "ts": (BASE + timedelta(seconds=1)).isoformat(),
            "tool": "search_mcp_tool",
            "args": {"keywords": ["x"]},
            "args_chars": 0,
            "duration_ms": 5,
            "is_error": False,
            "error_kind": None,
            "response_chars": 0,
            "response": "",
        },
    ]

    cards = replay.build_cards(records)

    assert [card.status for card in cards] == ["unreported"]
    assert cards[0].calls[0]["seq"] == 2


def test_truncated_args_string_does_not_crash() -> None:
    replay = load_script()
    records = [
        startup(),
        rec(1, "invoke_this_tool", at=0, args='{"target": "hr__x", "params": {', shown_by=[]),
        report(
            2,
            at=2,
            start_seq=1,
            args={
                "user_message": "q",
                "intent": "i",
                "used_targets": ["hr__x"],
                "outcome": "done",
                "usefulness": "hit",
            },
        ),
    ]

    cards = replay.build_cards(records)

    assert "invoke_this_tool" in replay.render_rounds(cards)


def test_prev_round_verdict_attaches_to_last_real_round() -> None:
    """invalid / orphan 卡不是一轮；裁决要挂回最近一张 reported/unreported 卡。"""
    replay = load_script()
    records = sample_records()
    records.append(rec(6, "search_mcp_tool", at=20, args={"keywords": ["x"]}))
    records.append(
        report(
            7,
            at=22,
            start_seq=6,
            args={
                "user_message": "q2",
                "intent": "i2",
                "used_targets": [],
                "outcome": "done",
                "usefulness": "hit",
                "prev_round_verdict": "wrong",
            },
        )
    )

    cards = replay.build_cards(records)

    assert [card.status for card in cards] == ["reported", "invalid", "orphan", "reported"]
    assert cards[0].prev_round_verdict == "wrong"
    assert cards[-1].prev_round_verdict is None


def test_summary_collects_distributions_and_verdicts() -> None:
    replay = load_script()
    records = sample_records()
    records[3]["args"]["usefulness"] = "miss"  # 让 D-30 走 retrieval_miss

    cards = replay.build_cards(records)
    summary = replay.summarize(cards)

    assert summary["counts"] == {
        "reported": 1,
        "unreported": 0,
        "orphan": 1,
        "invalid": 1,
    }
    assert summary["searches"] == 1
    assert summary["invokes"] == 1
    assert summary["usefulness"] == {"miss": 1}
    assert summary["outcome"] == {"done": 1}
    assert summary["misses"] == {"leave": 1, "balance": 1}
    assert summary["verdicts"]["hr__leave"] == {
        "useful": 1,
        "empty": 0,
        "error": 0,
        "wrong_tool": 0,
        "is_error": 0,
    }
    assert summary["d30"] == {"retrieval_miss": 1, "selection_error": 0, "unmapped": 0}
    assert summary["topics"] == {"leave": [3]}
    assert summary["loose"] == {"total": 0, "claimed": 0}
    assert summary["unverified_rate"] == 0.0


def test_d30_rules_follow_batch_contract() -> None:
    replay = load_script()

    assert replay._d30_bucket("miss", "done") == "retrieval_miss"
    assert replay._d30_bucket("hit", "partial") == "selection_error"
    assert replay._d30_bucket("re_searched", "failed") == "selection_error"
    assert replay._d30_bucket("hit", "done") == "unmapped"
    assert replay._d30_bucket("re_searched", "no_tool_needed") == "unmapped"


def test_loose_adoption_and_unverified_rate() -> None:
    replay = load_script()
    records = [
        startup(),
        rec(1, "search_mcp_tool", at=0, args={"keywords": ["x"]}),
        rec(
            2,
            "invoke_this_tool",
            at=2,
            args={"target": "hr__loose"},
            shown_by=[{"seq": 1, "loose": True}],
        ),
        report(
            3,
            at=4,
            start_seq=1,
            args={
                "user_message": "q",
                "intent": "i",
                "used_targets": ["hr__loose", "hr__ghost"],
                "outcome": "done",
                "usefulness": "hit",
            },
            extra_feedback={
                "invokes": [{"seq": 2, "target": "hr__loose", "claimed": True}],
                "unverified_claims": ["hr__ghost"],
                "unclaimed_invokes": [],
            },
        ),
    ]

    cards = replay.build_cards(records)
    summary = replay.summarize(cards)

    assert summary["loose"] == {"total": 1, "claimed": 1}
    assert summary["unverified_rate"] == 1.0


def test_annotations_merged_and_counted_separately(tmp_path: Path) -> None:
    replay = load_script()
    annotations = tmp_path / "call_log.annotations.jsonl"
    annotations.write_text(
        json.dumps(
            {"startup_seq": 0, "seq": 3, "usefulness": "re_searched", "note": "judge"}
        )
        + "\n",
        encoding="utf-8",
    )
    cards = replay.build_cards(sample_records())

    replay.apply_annotations(cards, replay.load_annotations(annotations))
    summary = replay.summarize(cards)

    assert cards[0].annotation["note"] == "judge"
    assert summary["corrected_usefulness"] == {"re_searched": 1}
    assert summary["annotations"] == {"model": 1, "corrected": 1}


def test_malformed_line_is_skipped_and_counted(tmp_path: Path) -> None:
    replay = load_script()
    path = tmp_path / "call_log.jsonl"
    path.write_text(
        json.dumps(startup()) + "\n" + '{"seq": 1, "kind": "call"\n',
        encoding="utf-8",
    )
    skipped: list[str] = []

    records = replay.load_records([path], skipped=skipped)

    assert len(records) == 1
    assert len(skipped) == 1


def test_main_renders_cards_and_summary(tmp_path: Path, capsys) -> None:
    replay = load_script()
    log = write_log(tmp_path / "call_log.jsonl", sample_records())

    code = replay.main([str(log)])

    out = capsys.readouterr().out
    assert code == 0
    assert "Round cards" in out
    assert "Summary" in out
    assert "reported" in out
    assert "invalid" in out
    assert "D-30" in out
    assert "leave" in out


def test_main_writes_markdown_files_with_out_dir(tmp_path: Path) -> None:
    replay = load_script()
    log = write_log(tmp_path / "call_log.jsonl", sample_records())
    out_dir = tmp_path / "report"

    assert replay.main([str(log), "--out", str(out_dir)]) == 0

    assert (out_dir / "rounds.md").exists()
    assert (out_dir / "summary.md").exists()
    assert "Round cards" in (out_dir / "rounds.md").read_text(encoding="utf-8")
