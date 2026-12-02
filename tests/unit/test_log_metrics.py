"""B12 离线指标工具单测（TDD：先于实现）。

脚本不进包，用 importlib 按路径加载；与 feedback_replay 同源切轮。
"""

from __future__ import annotations

import importlib.util
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TOOLS = REPO / "tools"
SCRIPT = TOOLS / "log_metrics.py"
BASE = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)


def load_script():
    if str(TOOLS) not in sys.path:
        sys.path.insert(0, str(TOOLS))
    spec = importlib.util.spec_from_file_location("log_metrics", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules["log_metrics"] = module
    spec.loader.exec_module(module)
    return module


def ts(at: int) -> str:
    return (BASE + timedelta(seconds=at)).isoformat()


def startup(
    instance: str = "i-1",
    *,
    at: int = -10,
    feedback: bool = True,
    fallback: int = 10,
    seq: int = 0,
) -> dict:
    return {
        "kind": "startup",
        "seq": seq,
        "ts": ts(at),
        "instance": instance,
        "feedback": feedback,
        "settings": {"fallback_sample_size": fallback, "threshold": 30},
    }


def call(
    seq: int,
    tool: str,
    *,
    at: int = 0,
    instance: str = "i-1",
    args=None,
    response: str = "",
    branch: str | None = None,
    hits: int = 0,
    duration_ms: int = 1000,
    is_error: bool = False,
    **extra,
) -> dict:
    record = {
        "kind": "call",
        "seq": seq,
        "ts": ts(at),
        "instance": instance,
        "tool": tool,
        "args": args if args is not None else {},
        "response": response,
        "response_chars": len(response),
        "duration_ms": duration_ms,
        "is_error": is_error,
        "error_kind": None,
    }
    if branch is not None:
        record["outcome"] = {"branch": branch, "hits": hits}
    record.update(extra)
    return record


def report(
    seq: int,
    *,
    at: int = 0,
    instance: str = "i-1",
    status: str = "reported",
    round_start_seq: int | None = None,
    args: dict | None = None,
    **extra,
) -> dict:
    feedback = {"round_status": status}
    if round_start_seq is not None:
        feedback["round_start_seq"] = round_start_seq
    record = call(
        seq,
        "report_mcp_usage",
        at=at,
        instance=instance,
        args=args or {},
        feedback=feedback,
        **extra,
    )
    return record


def partial_response(
    shown: int, total: int, hits_line: str, body: str, *, header: str | None = None
) -> str:
    head = header or (
        f"Partial match: no tool matched all keywords [基金, 档案]. "
        f"Showing {shown} of {total} tools matching at least one keyword, "
        "spread across keywords (best first)."
    )
    return f"{head}\n{hits_line}\n\n{body}"


def test_empty_log_reports_zeros_and_nulls(tmp_path: Path):
    module = load_script()
    log = tmp_path / "call_log.jsonl"
    log.write_text("", encoding="utf-8")
    records, bad = module.load_jsonl(log)
    result = module.compute_metrics(records)
    assert bad == 0
    assert result["n_searches"] == 0
    assert result["n_invokes"] == 0
    assert result["n_rounds"] == 0
    assert result["metrics"]["search_to_invoke_rate"] is None
    assert result["metrics"]["keyword_starvation_rate"] is None
    assert result["diagnostics"]["keyword_starvation_skipped"] == 0


def test_branch_rates_and_transitions():
    module = load_script()
    records = [
        startup(),
        call(1, "search_mcp_tool", at=0, args={"keywords": ["a"]}, branch="matches", hits=3),
        call(2, "invoke_this_tool", at=1),
        call(3, "search_mcp_tool", at=2, args={"keywords": ["z"]}, branch="signpost", hits=0),
        call(4, "search_mcp_tool", at=3, args={"keywords": ["b"]}, branch="over_threshold", hits=40),
        call(5, "invoke_this_tool", at=4),
        call(6, "search_mcp_tool", at=5, args={"keywords": ["c"]}, branch="partial", hits=1),
    ]
    result = module.compute_metrics(records)
    metrics = result["metrics"]
    assert result["n_searches"] == 4
    assert result["n_invokes"] == 2
    assert metrics["search_to_invoke_rate"] == 0.5
    assert metrics["hard_fail_rate"] == 0.5
    assert metrics["over_threshold_invoke_rate"] == 1.0
    assert metrics["matches_research_rate"] == 0.0
    assert metrics["signpost_rate"] == 0.25
    assert metrics["re_search_chain_count"] == 1
    assert metrics["re_search_chain_long_share"] == 0.0
    assert metrics["invoke_error_rate"] == 0.0
    assert metrics["never_shown_invoke_rate"] == 1.0


def test_report_closes_round_and_idle_gap_splits():
    module = load_script()
    records = [
        startup(),
        call(1, "search_mcp_tool", at=0, branch="matches", hits=1),
        call(2, "search_mcp_tool", at=1, branch="matches", hits=1),
        report(3, at=2, round_start_seq=1),
        call(4, "search_mcp_tool", at=700, branch="matches", hits=1),
    ]
    result = module.compute_metrics(records)
    assert result["n_rounds"] == 2
    assert result["metrics"]["report_coverage"] == 0.5
    assert result["metrics"]["long_round_share"] == 0.0
    # report 在重搜链中透明：S,S,report,S 是一条长 3 的链。
    assert result["metrics"]["re_search_chain_count"] == 1
    assert result["metrics"]["re_search_chain_long_share"] == 1.0


def test_invalid_report_does_not_close_window():
    module = load_script()
    records = [
        startup(),
        call(1, "search_mcp_tool", at=0, branch="matches", hits=1),
        report(2, at=1, status="invalid"),
        call(3, "search_mcp_tool", at=2, branch="matches", hits=1),
        report(4, at=3, round_start_seq=1),
    ]
    result = module.compute_metrics(records)
    assert result["n_rounds"] == 1
    assert result["metrics"]["report_coverage"] == 1.0


def test_long_round_share():
    module = load_script()
    records = [startup()]
    for index in range(1, 11):
        records.append(call(index, "search_mcp_tool", at=index, branch="matches", hits=1))
    records.append(report(11, at=11, round_start_seq=1))
    records.append(call(12, "search_mcp_tool", at=20, branch="matches", hits=1))
    records.append(report(13, at=21, round_start_seq=12))
    result = module.compute_metrics(records)
    assert result["n_rounds"] == 2
    assert result["metrics"]["long_round_share"] == 0.5


def test_keyword_starvation_conditions():
    module = load_script()
    starved = partial_response(
        10,
        12,
        "Keyword hits: 基金=5, 档案=0",
        "svc__archive_tool - 档案查询",
    )
    clean = partial_response(
        10,
        12,
        "Keyword hits: 基金=5, 档案=1",
        "svc__fund_tool - 基金列表\n\nsvc__archive_tool - 档案查询",
    )
    no_hits_line = "Partial match: ...\n\nsvc__fund_tool - 基金"
    not_truncated = partial_response(
        5, 5, "Keyword hits: 基金=5, 档案=0", "svc__archive_tool - 档案查询"
    )
    records = [
        startup(),
        call(1, "search_mcp_tool", at=0, args={"keywords": ["基金", "档案"]}, response=starved, branch="partial", hits=12),
        call(2, "search_mcp_tool", at=1, args={"keywords": ["基金", "档案"]}, response=clean, branch="partial", hits=12),
        call(3, "search_mcp_tool", at=2, args={"keywords": ["基金", "档案"]}, response=no_hits_line, branch="partial", hits=12),
        call(4, "search_mcp_tool", at=3, args={"keywords": ["基金", "档案"]}, response=not_truncated, branch="partial", hits=5),
        call(5, "search_mcp_tool", at=4, args={"keywords": ["基金"]}, response=no_hits_line, branch="partial", hits=12),
    ]
    result = module.compute_metrics(records)
    assert result["metrics"]["keyword_starvation"] == 1
    assert result["metrics"]["keyword_starvation_rate"] == 0.5
    assert result["metrics"]["keyword_starvation_skipped"] == 2
    assert result["diagnostics"]["keyword_starvation_skipped"] == 2


def test_window_filter_keeps_startup_context():
    module = load_script()
    starved = partial_response(
        10, 12, "Keyword hits: 基金=5, 档案=0", "svc__archive_tool - 档案查询"
    )
    records = [
        startup(at=-1000),
        call(1, "search_mcp_tool", at=-500, args={"keywords": ["x"]}, branch="matches", hits=1),
        call(2, "search_mcp_tool", at=10, args={"keywords": ["基金", "档案"]}, response=starved, branch="partial", hits=12),
        call(3, "search_mcp_tool", at=1000, args={"keywords": ["x"]}, branch="matches", hits=1),
    ]
    filtered = module.filter_window(
        records,
        since=datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc),
        until=datetime(2026, 1, 1, 12, 5, 0, tzinfo=timezone.utc),
    )
    result = module.compute_metrics(filtered)
    assert result["n_searches"] == 1
    assert result["metrics"]["keyword_starvation"] == 1
    assert result["metrics"]["keyword_starvation_skipped"] == 0


def test_transparent_calls_do_not_break_chain_or_transition():
    module = load_script()
    records = [
        startup(),
        call(1, "search_mcp_tool", at=0, branch="matches", hits=1),
        call(2, "check_mcp_status", at=1),
        call(3, "search_mcp_tool", at=2, branch="matches", hits=1),
        call(4, "search_mcp_tool", at=3, branch="matches", hits=1),
        call(5, "invoke_this_tool", at=4),
    ]
    metrics = module.compute_metrics(records)["metrics"]
    assert metrics["re_search_chain_count"] == 1
    assert metrics["re_search_chain_long_share"] == 1.0
    assert metrics["search_to_invoke_rate"] == 1 / 3
    assert metrics["matches_research_rate"] == 2 / 3


def test_over_threshold_and_invoke_error_negatives():
    module = load_script()
    records = [
        startup(),
        call(1, "search_mcp_tool", at=0, branch="over_threshold", hits=40),
        call(2, "search_mcp_tool", at=1, branch="over_threshold", hits=40),
        call(3, "invoke_this_tool", at=2, is_error=True),
        call(4, "search_mcp_tool", at=3, branch="over_threshold", hits=40),
        call(5, "invoke_this_tool", at=4),
    ]
    metrics = module.compute_metrics(records)["metrics"]
    # 首个超量搜索后接搜索而不是 invoke，分母仍是 3 次超量搜索。
    assert metrics["over_threshold_invoke_rate"] == 2 / 3
    assert metrics["invoke_error_rate"] == 1 / 2
    assert metrics["never_shown_invoke_rate"] == 1.0


def test_never_shown_requires_feedback_instance():
    module = load_script()
    no_feedback = [
        startup(feedback=False),
        call(1, "invoke_this_tool", shown_by=[{"seq": 0, "loose": False}]),
    ]
    shown = [
        startup(instance="i-2", feedback=True),
        call(1, "invoke_this_tool", instance="i-2", shown_by=[{"seq": 0, "loose": False}]),
    ]
    assert module.compute_metrics(no_feedback)["metrics"]["never_shown_invoke_rate"] is None
    assert module.compute_metrics(shown)["metrics"]["never_shown_invoke_rate"] == 0.0


def test_missing_keywords_args_still_validates_response():
    module = load_script()
    starved = partial_response(
        10, 12, "Keyword hits: 基金=5, 档案=0", "svc__archive_tool - 档案查询"
    )
    result = module.compute_metrics(
        [
            startup(),
            call(1, "search_mcp_tool", response=starved, branch="partial", hits=12),
        ]
    )
    # args 缺 keywords → 未知 → 不走单词守卫，仍按响应判定。
    assert result["metrics"]["keyword_starvation"] == 1


def test_report_coverage_requires_feedback_instance():
    module = load_script()
    no_feedback = [
        startup(feedback=False),
        call(1, "search_mcp_tool", at=0, branch="matches", hits=1),
        report(2, at=1, instance="i-1", round_start_seq=1),
    ]
    feedback = [
        startup(instance="i-2", feedback=True),
        call(1, "search_mcp_tool", instance="i-2", at=0, branch="matches", hits=1),
        report(2, at=1, instance="i-2", round_start_seq=1),
    ]
    assert module.compute_metrics(no_feedback)["metrics"]["report_coverage"] is None
    assert module.compute_metrics(feedback)["metrics"]["report_coverage"] == 1.0


def test_report_self_metrics():
    module = load_script()
    records = [
        startup(),
        call(1, "search_mcp_tool", at=0, branch="matches", hits=1),
        call(2, "invoke_this_tool", at=1, shown_by=[{"seq": 1, "loose": False}]),
        report(
            3,
            at=2,
            round_start_seq=1,
            args={
                "usefulness": "hit",
                "outcome": "done",
                "issue_tags": ["vocab_gap"],
                "prev_round_verdict": "wrong",
                "tool_verdicts": [
                    {"target": "svc__a", "verdict": "wrong_tool"},
                    {"target": "svc__b", "verdict": "ok"},
                ],
            },
        ),
        report(4, at=3, status="invalid", args={"usefulness": "miss"}),
    ]
    result = module.compute_metrics(records)
    metrics = result["metrics"]
    assert metrics["usefulness_dist"] == {"hit": 1, "re_searched": 0, "miss": 0}
    assert metrics["outcome_dist"] == {
        "done": 1,
        "partial": 0,
        "failed": 0,
        "no_tool_needed": 0,
    }
    assert metrics["issue_tags"] == {"vocab_gap": 1}
    assert metrics["prev_round_wrong_rate"] == 1.0
    assert metrics["wrong_tool_rate"] == 0.5


def test_response_chars_and_duration():
    module = load_script()
    records = [
        startup(),
        call(1, "search_mcp_tool", at=0, branch="matches", hits=1, response="abcd", duration_ms=100),
        call(2, "search_mcp_tool", at=1, branch="matches", hits=2, response="abcdefgh", duration_ms=300),
        call(3, "invoke_this_tool", at=2, response="ok", duration_ms=200),
    ]
    result = module.compute_metrics(records)
    metrics = result["metrics"]
    assert metrics["response_chars_by_branch"]["matches"] == {"n": 2, "mean": 6.0, "max": 8}
    assert metrics["duration_ms_p50"]["search_mcp_tool"] == 200.0
    assert metrics["duration_ms_p50"]["invoke_this_tool"] == 200.0


def test_baseline_comparison(tmp_path: Path, capsys):
    module = load_script()
    records = [
        startup(),
        call(1, "search_mcp_tool", at=0, branch="matches", hits=1),
        call(2, "invoke_this_tool", at=1),
        call(3, "search_mcp_tool", at=100, branch="signpost", hits=0),
        call(4, "invoke_this_tool", at=101),
    ]
    log = tmp_path / "call_log.jsonl"
    log.write_text(
        "\n".join(json.dumps(record, ensure_ascii=False) for record in records) + "\n",
        encoding="utf-8",
    )
    code = module.main(
        [
            "--log",
            str(log),
            "--baseline-before",
            ts(50),
            "--json",
        ]
    )
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["metrics"]["search_to_invoke_rate"] == {"before": 1.0, "after": 1.0}
    assert payload["metrics"]["signpost_rate"] == {"before": 0.0, "after": 1.0}


def test_baseline_table_shows_current_and_delta(tmp_path: Path, capsys):
    module = load_script()
    records = [
        startup(),
        call(1, "search_mcp_tool", at=0, branch="matches", hits=1),
        call(2, "invoke_this_tool", at=1),
        call(3, "search_mcp_tool", at=100, branch="signpost", hits=0),
        call(4, "invoke_this_tool", at=101),
    ]
    log = tmp_path / "call_log.jsonl"
    log.write_text(
        "\n".join(json.dumps(record, ensure_ascii=False) for record in records) + "\n",
        encoding="utf-8",
    )
    assert module.main(["--log", str(log), "--baseline-before", ts(50)]) == 0
    out = capsys.readouterr().out
    assert "'before'" not in out
    signpost_line = next(
        line for line in out.splitlines() if line.startswith("signpost_rate")
    )
    assert "+1.0000" in signpost_line


def test_naive_timestamp_is_accepted(tmp_path: Path, capsys):
    module = load_script()
    log = tmp_path / "call_log.jsonl"
    log.write_text(
        json.dumps(
            call(1, "search_mcp_tool", at=0, branch="matches", hits=1),
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    assert module.main(["--log", str(log), "--since", "2020-01-01T00:00:00", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["n_searches"] == 1


def test_append_default_path_schema_and_preserves_history(tmp_path: Path):
    module = load_script()
    records = [
        startup(),
        call(1, "search_mcp_tool", at=0, branch="matches", hits=1),
    ]
    log = tmp_path / "call_log.jsonl"
    log.write_text(
        "\n".join(json.dumps(record, ensure_ascii=False) for record in records) + "\n",
        encoding="utf-8",
    )
    out = tmp_path / "call_log.metrics.jsonl"
    out.write_text("old-line\n", encoding="utf-8")
    code = module.main(["--log", str(log), "--append"])
    assert code == 0
    lines = out.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "old-line"
    payload = json.loads(lines[1])
    assert set(payload) == {
        "generated_at",
        "window",
        "instances",
        "n_searches",
        "n_invokes",
        "n_rounds",
        "metrics",
    }
    assert list(payload) == sorted(payload)
    assert payload["n_searches"] == 1


def test_append_custom_path(tmp_path: Path):
    module = load_script()
    records = [startup(), call(1, "search_mcp_tool", at=0, branch="matches", hits=1)]
    log = tmp_path / "call_log.jsonl"
    log.write_text(
        "\n".join(json.dumps(record, ensure_ascii=False) for record in records) + "\n",
        encoding="utf-8",
    )
    custom = tmp_path / "metrics.jsonl"
    assert module.main(["--log", str(log), "--append", str(custom)]) == 0
    assert custom.exists()


def test_bad_lines_are_skipped_and_counted(tmp_path: Path, capsys):
    module = load_script()
    log = tmp_path / "call_log.jsonl"
    log.write_text('{"kind": "startup", "instance": "i"}\nnot-json\n', encoding="utf-8")
    assert module.main(["--log", str(log), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["diagnostics"]["bad_lines"] == 1


def test_non_utf8_and_non_object_lines_are_skipped(tmp_path: Path, capsys):
    module = load_script()
    log = tmp_path / "call_log.jsonl"
    log.write_bytes(
        b'{"kind": "startup", "instance": "i"}\n\xff\nnull\n'
    )
    assert module.main(["--log", str(log), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["diagnostics"]["bad_lines"] == 2


def test_call_with_bad_ts_is_counted_and_skipped(tmp_path: Path, capsys):
    module = load_script()
    log = tmp_path / "call_log.jsonl"
    log.write_text(
        json.dumps(
            {
                "kind": "call",
                "seq": 1,
                "ts": "not-a-time",
                "instance": "i",
                "tool": "search_mcp_tool",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    assert module.main(["--log", str(log), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["diagnostics"]["bad_lines"] == 1
    assert payload["n_searches"] == 0


def test_unreadable_log_exits_nonzero(tmp_path: Path, capsys):
    module = load_script()
    code = module.main(["--log", str(tmp_path / "missing.jsonl")])
    assert code == 2
    assert "cannot read" in capsys.readouterr().err
