"""报告构建单测：数值、配对差异、M2 判据与 Markdown 渲染。"""

from __future__ import annotations

import pytest

from tests.agent.report import build_report, render_markdown
from tests.agent.tasks import TASKS
from tests.agent.transcript import Transcript, make_run_id


def _transcript(
    arm: str,
    task_id: str,
    rep: int = 1,
    passed: bool = True,
    hallucinated: bool = False,
    tool_calls: list[dict] | None = None,
    usages: list[dict] | None = None,
    strict_passed: bool = True,
    extra_calls: tuple[str, ...] = (),
    recall_hit: bool | None = True,
    search_chars: int = 0,
    search_calls: int | None = None,
    failure_kind: str = "",
) -> Transcript:
    return Transcript(
        run_id=make_run_id(arm, task_id, rep),
        arm=arm,
        task_id=task_id,
        rep=rep,
        messages=[],
        tool_calls=tool_calls or [],
        usages=usages or [],
        final_text="",
        gave_up=False,
        verdict=_verdict(
            passed,
            hallucinated,
            strict_passed=strict_passed,
            extra_calls=extra_calls,
            recall_hit=recall_hit,
            search_chars=search_chars,
            search_calls=search_calls,
            failure_kind=failure_kind,
        ),
        duration_s=0.1,
    )


def _verdict(
    passed: bool,
    hallucinated: bool = False,
    reason: str = "ok",
    strict_passed: bool = True,
    extra_calls: tuple[str, ...] = (),
    recall_hit: bool | None = True,
    search_chars: int = 0,
    search_calls: int | None = None,
    failure_kind: str = "",
) -> dict:
    verdict = {
        "passed": passed,
        "reason": reason,
        "hallucinated": hallucinated,
        "strict_passed": strict_passed,
        "extra_calls": list(extra_calls),
        "recall_hit": recall_hit,
        "search_chars": search_chars,
        "failure_kind": failure_kind,
    }
    if search_calls is not None:
        verdict["search_calls"] = search_calls
    return verdict


def _search_first() -> list[dict]:
    return [
        {"name": "search_mcp_tool", "arguments": {"keywords": ["x"]}, "result": ""},
        {
            "name": "invoke_this_tool",
            "arguments": {"target": "hr__get_leave_balance", "params": {}},
            "result": "",
        },
    ]


def _sample_transcripts() -> list[Transcript]:
    return [
        _transcript("a", "t1_explicit", 1, tool_calls=_search_first()),
        _transcript("a", "t1_explicit", 2, passed=False),
        _transcript("b", "t1_explicit", 1),
        _transcript("b", "t1_explicit", 2),
        _transcript("c", "t1_explicit", 1),
        _transcript("d", "t1_explicit", 1, passed=False),
        _transcript(
            "a", "t5_negative", 1, hallucinated=False, tool_calls=_search_first()
        ),
        _transcript("a", "t5_negative", 2, passed=False, hallucinated=True),
    ]


def test_build_report_per_task_totals_and_pairing() -> None:
    report = build_report(_sample_transcripts(), TASKS)

    assert report["tasks"] == [task.id for task in TASKS]
    assert report["per_task"]["t1_explicit"] == {
        "a": {"passed": 1, "total": 2},
        "b": {"passed": 2, "total": 2},
        "c": {"passed": 1, "total": 1},
        "d": {"passed": 0, "total": 1},
    }
    assert report["pairing"]["t1_explicit"] == -1
    assert report["totals"]["a"] == {"passed": 2, "total": 4}
    assert report["totals"]["b"] == {"passed": 2, "total": 2}
    assert report["per_task"]["t6_split"]["a"] == {"passed": 0, "total": 0}


def test_build_report_diagnostics_and_tokens_present() -> None:
    transcripts = [
        _transcript(
            "a",
            "t1_explicit",
            1,
            tool_calls=_search_first(),
            usages=[
                {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110}
            ],
        )
    ]

    report = build_report(transcripts, TASKS)

    assert report["self_discovery"] == {"passed": 1, "denominator": 1, "rate": 1.0}
    assert report["hallucination_rate"]["a"] == 0.0
    assert report["diagnostics"]["invoke_accuracy"]["invokes"] == 1
    assert report["diagnostics"]["status_calls"]["a"] == 0
    assert report["tokens"]["a"]["t1_explicit"] == {
        "prompt": 100,
        "completion": 10,
        "total": 110,
    }
    assert report["resident"] is None


def test_ablation_table_covers_a_c_d_only() -> None:
    report = build_report(_sample_transcripts(), TASKS)

    ablation = report["ablation"]
    assert set(ablation["per_task"]["t1_explicit"]) == {"a", "c", "d"}
    assert ablation["per_task"]["t1_explicit"]["c"] == {"passed": 1, "total": 1}
    assert ablation["totals"] == {
        "a": {"passed": 2, "total": 4},
        "c": {"passed": 1, "total": 1},
        "d": {"passed": 0, "total": 1},
    }
    assert ablation["self_discovery"]["c"] == {
        "passed": 0,
        "denominator": 1,
        "rate": 0.0,
    }


def test_criteria_pass_at_boundaries() -> None:
    # 臂 a 3 个样本全过（3 个任务），臂 b 6 个样本全过 → 差 -3，>= -3 通过。
    transcripts = [
        _transcript("a", task_id, 1, tool_calls=_search_first())
        for task_id in ("t1_explicit", "t2_vocab", "t3_over")
    ]
    for task_id in ("t1_explicit", "t2_vocab", "t3_over"):
        for rep in (1, 2):
            transcripts.append(_transcript("b", task_id, rep))

    report = build_report(
        transcripts,
        TASKS,
        resident={
            "a": {
                "with_tools": 200,
                "without_tools": 100,
                "tools_prompt_tokens": 100,
                "tools_chars": 1000,
            },
            "b": {
                "with_tools": 1100,
                "without_tools": 100,
                "tools_prompt_tokens": 1000,
                "tools_chars": 40000,
            },
            "full_index_chars": 40000,
        },
    )

    criteria = report["criteria"]
    assert criteria["proxy_vs_direct"] == {
        "proxy_pass": 3,
        "direct_pass": 6,
        "delta": -3,
        "threshold": -3,
        "passed": True,
    }
    assert criteria["self_discovery"] == {
        "rate": 1.0,
        "threshold": 0.8,
        "passed": True,
    }
    assert criteria["resident_reduction"] == {
        "reduction": 0.9,
        "threshold": 0.8,
        "passed": True,
    }
    assert criteria["complete"] is True
    assert criteria["all_passed"] is True


def test_criteria_fail_when_proxy_gap_exceeds_budget() -> None:
    transcripts = [_transcript("a", "t1_explicit", 1, passed=False)]
    for rep in (1, 2, 3, 4):
        transcripts.append(_transcript("b", "t1_explicit", rep))

    report = build_report(transcripts, TASKS)

    criteria = report["criteria"]
    assert criteria["proxy_vs_direct"]["delta"] == -4
    assert criteria["proxy_vs_direct"]["passed"] is False
    assert criteria["self_discovery"]["passed"] is False
    assert criteria["resident_reduction"]["passed"] is None
    assert criteria["complete"] is False
    assert criteria["all_passed"] is False


def test_strict_comparison_is_reported_alongside_new_metric() -> None:
    transcripts = [
        _transcript(
            "a",
            "t1_explicit",
            1,
            strict_passed=False,
            extra_calls=("hr__get_employee",),
        ),
        _transcript("b", "t1_explicit", 1),
        _transcript("b", "t1_explicit", 2, passed=False, strict_passed=False),
    ]

    report = build_report(transcripts, TASKS)

    assert report["totals"]["a"] == {"passed": 1, "total": 1}
    assert report["strict"]["totals"]["a"] == {"passed": 0, "total": 1}
    assert report["strict"]["totals"]["b"] == {"passed": 1, "total": 2}
    assert report["strict"]["delta"] == -1
    assert report["strict"]["pairing"]["t1_explicit"] == -1
    # M2 只看新口径，严格口径不参与判定。
    assert report["criteria"]["proxy_vs_direct"]["delta"] == 0

    markdown = render_markdown(report)
    assert "严格口径" in markdown
    assert "仅对照" in markdown


def test_legacy_verdict_without_strict_key_does_not_inflate_strict() -> None:
    transcript = Transcript(
        run_id=make_run_id("a", "t1_explicit", 1),
        arm="a",
        task_id="t1_explicit",
        rep=1,
        messages=[],
        tool_calls=[],
        usages=[],
        final_text="",
        gave_up=False,
        verdict={"passed": False, "reason": "expected tools not called"},
        duration_s=0.1,
    )

    report = build_report([transcript], TASKS)

    assert report["strict"]["totals"]["a"] == {"passed": 0, "total": 1}
    assert report["strict"]["per_task"]["t1_explicit"]["a"] == {
        "passed": 0,
        "total": 1,
    }


def test_strict_section_consumes_metrics_derivation() -> None:
    transcripts = _sample_transcripts()
    report = build_report(transcripts, TASKS)
    from tests.agent.metrics import derive_metrics

    metrics = derive_metrics(transcripts, TASKS)

    for arm in ("a", "b", "c", "d"):
        assert report["strict"]["totals"][arm]["passed"] == metrics["strict_totals"][arm]
    for task_id in report["tasks"]:
        for arm in ("a", "b", "c", "d"):
            assert (
                report["strict"]["per_task"][task_id][arm]["passed"]
                == metrics["strict_per_task"][task_id][arm]
            )
    assert report["strict"]["extra_calls"] == metrics["extra_calls"]


def test_render_markdown_has_two_tables_and_criteria() -> None:
    report = build_report(_sample_transcripts(), TASKS)

    markdown = render_markdown(report)

    assert "A/B" in markdown
    assert "消融" in markdown
    assert "M2" in markdown
    assert "t1_explicit" in markdown
    assert "1/2" in markdown
    assert "自发现率" in markdown
    assert "幻觉率" in markdown
    assert "常驻" in markdown
    assert "n/a" in markdown
    # 两张表：至少 4 行表头 + 分隔行。
    assert sum(1 for line in markdown.splitlines() if line.startswith("|")) >= 6


def test_render_markdown_states_metric_definitions_and_extra_call_label() -> None:
    markdown = render_markdown(build_report(_sample_transcripts(), TASKS))

    assert (
        "主口径：期望目标全部正确完成 + 额外调用限同服务只读；"
        "严格口径（仅对照）：无任何额外调用"
    ) in markdown
    assert "额外工具名计数（去重）" in markdown
    assert "额外调用总数" not in markdown


def test_render_markdown_with_resident_reports_reduction() -> None:
    report = build_report(
        _sample_transcripts(),
        TASKS,
        resident={
            "a": {
                "with_tools": 200,
                "without_tools": 100,
                "tools_prompt_tokens": 100,
                "tools_chars": 1000,
            },
            "b": {
                "with_tools": 1100,
                "without_tools": 100,
                "tools_prompt_tokens": 1000,
                "tools_chars": 4321,
            },
            "full_index_chars": 4321,
        },
    )

    markdown = render_markdown(report)

    assert "90.0%" in markdown
    assert "4321" in markdown
    assert "n/a" not in markdown


def test_resident_reduction_uses_proxy_vs_direct_measurements() -> None:
    report = build_report(
        _sample_transcripts(),
        TASKS,
        resident={
            "a": {
                "with_tools": 300,
                "without_tools": 240,
                "tools_prompt_tokens": 60,
                "tools_chars": 1000,
            },
            "b": {
                "with_tools": 1440,
                "without_tools": 240,
                "tools_prompt_tokens": 1200,
                "tools_chars": 40000,
            },
        },
    )

    reduction = report["criteria"]["resident_reduction"]
    assert reduction["reduction"] == pytest.approx(0.95)
    assert reduction["passed"] is True

    markdown = render_markdown(report)
    assert "臂 a" in markdown
    assert "臂 b" in markdown
    assert "40000" in markdown


def test_missing_resident_marks_incomplete_but_keeps_known_criteria() -> None:
    transcripts = [
        _transcript("a", "t1_explicit", 1, tool_calls=_search_first()),
        _transcript("b", "t1_explicit", 1),
    ]
    report = build_report(transcripts, TASKS)

    criteria = report["criteria"]
    assert criteria["resident_reduction"]["passed"] is None
    assert criteria["complete"] is False
    # 已知判据（代理差额、自发现率）都通过，all_passed 不被缺失判据拉成 False。
    assert criteria["proxy_vs_direct"]["passed"] is True
    assert criteria["self_discovery"]["passed"] is True
    assert criteria["all_passed"] is True


def test_complete_resident_marks_criteria_complete() -> None:
    transcripts = [
        _transcript("a", "t1_explicit", 1, tool_calls=_search_first()),
        _transcript("b", "t1_explicit", 1),
    ]
    report = build_report(
        transcripts,
        TASKS,
        resident={
            "a": {"tools_prompt_tokens": 100},
            "b": {"tools_prompt_tokens": 1000, "tools_chars": 40000},
            "full_index_chars": 40000,
        },
    )

    criteria = report["criteria"]
    assert criteria["resident_reduction"]["passed"] is True
    assert criteria["volume"]["passed"] is True
    assert criteria["complete"] is True
    assert criteria["all_passed"] is True


def test_render_markdown_shows_na_for_untested_criterion() -> None:
    markdown = render_markdown(build_report(_sample_transcripts(), TASKS))

    assert "未测（n/a）" in markdown


# ---------- M2 四条判据：召回与体积 ----------


def _with_recall_and_volume_transcripts() -> list[Transcript]:
    return [
        _transcript("a", "t1_explicit", 1, recall_hit=True, search_chars=120),
        _transcript("a", "t1_explicit", 2, recall_hit=False, search_chars=80),
        _transcript("b", "t1_explicit", 1),
        _transcript("b", "t1_explicit", 2),
    ]


def test_m2_has_four_gates_including_recall_and_volume() -> None:
    report = build_report(
        _with_recall_and_volume_transcripts(),
        TASKS,
        resident={
            "a": {"tools_prompt_tokens": 100},
            "b": {"tools_prompt_tokens": 1000, "tools_chars": 40000},
            "full_index_chars": 5000,
        },
    )

    criteria = report["criteria"]
    assert set(criteria) == {
        "proxy_vs_direct",
        "self_discovery",
        "resident_reduction",
        "recall",
        "volume",
        "all_passed",
        "complete",
    }
    assert criteria["recall"] == {
        "rate": 0.5,
        "threshold": 0.8,
        "passed": False,
    }
    assert criteria["volume"] == {
        "max_search_chars": 120,
        "full_index_chars": 5000,
        "fallback": False,
        "passed": True,
    }


def test_recall_criterion_passes_at_threshold_boundary() -> None:
    transcripts = [
        _transcript("a", "t1_explicit", rep, recall_hit=rep <= 4)
        for rep in range(1, 6)
    ]

    report = build_report(transcripts, TASKS)

    assert report["criteria"]["recall"] == {
        "rate": 0.8,
        "threshold": 0.8,
        "passed": True,
    }


def test_volume_gate_fails_when_search_batch_reaches_full_index() -> None:
    report = build_report(
        [_transcript("a", "t1_explicit", 1, search_chars=5000)],
        TASKS,
        resident={"full_index_chars": 5000},
    )

    assert report["criteria"]["volume"]["passed"] is False
    assert report["criteria"]["volume"]["max_search_chars"] == 5000


def test_full_index_chars_priority_explicit_then_resident_then_fallback() -> None:
    resident = {
        "b": {"tools_prompt_tokens": 1000, "tools_chars": 40000},
        "full_index_chars": 5000,
    }

    explicit = build_report(
        _sample_transcripts(), TASKS, resident=resident, full_index_chars=8000
    )
    assert explicit["criteria"]["volume"]["full_index_chars"] == 8000
    assert explicit["criteria"]["volume"]["fallback"] is False

    persisted = build_report(_sample_transcripts(), TASKS, resident=resident)
    assert persisted["criteria"]["volume"]["full_index_chars"] == 5000
    assert persisted["criteria"]["volume"]["fallback"] is False

    fallback_resident = {"b": {"tools_prompt_tokens": 1000, "tools_chars": 40000}}
    fallback = build_report(
        _sample_transcripts(), TASKS, resident=fallback_resident
    )
    assert fallback["criteria"]["volume"]["full_index_chars"] == 40000
    assert fallback["criteria"]["volume"]["fallback"] is True


def test_volume_is_not_evaluable_without_full_index_chars() -> None:
    report = build_report(_sample_transcripts(), TASKS)

    volume = report["criteria"]["volume"]
    assert volume["full_index_chars"] is None
    assert volume["fallback"] is False
    assert volume["passed"] is None
    assert report["criteria"]["complete"] is False


def test_report_exposes_recall_volume_and_attribution_sections() -> None:
    transcripts = [
        _transcript("a", "t1_explicit", 1, recall_hit=True, search_chars=100),
        _transcript(
            "a", "t1_explicit", 2, recall_hit=False, failure_kind="retrieval_miss"
        ),
        _transcript(
            "a", "t2_vocab", 1, passed=False, recall_hit=True,
            failure_kind="selection_error",
        ),
        _transcript(
            "a", "t5_negative", 1, passed=False, recall_hit=None,
            failure_kind="negative_fail",
        ),
    ]

    report = build_report(transcripts, TASKS)

    assert report["recall"]["a"] == {
        "passed": 2,
        "denominator": 3,
        "rate": 2 / 3,
    }
    assert report["recall_per_task"]["t1_explicit"] == {
        "passed": 1,
        "denominator": 2,
        "rate": 0.5,
    }
    assert report["search_volume"]["a"] == {
        "max": 100,
        "median": 0.0,
        "cumulative": 100,
    }
    assert report["search_chars_per_task"]["t1_explicit"] == 100
    assert report["failure_kinds"]["a"] == {
        "retrieval_miss": 1,
        "selection_error": 1,
        "negative_fail": 1,
    }
    assert report["selection_rate_on_recalled"] == {
        "passed": 1,
        "denominator": 2,
        "rate": 0.5,
    }
    # 仅报告，不进入 M2 gate。
    assert "selection_rate_on_recalled" not in report["criteria"]


def test_render_markdown_has_recall_columns_and_four_gates() -> None:
    report = build_report(
        _with_recall_and_volume_transcripts(),
        TASKS,
        resident={
            "a": {"tools_prompt_tokens": 100},
            "b": {"tools_prompt_tokens": 1000, "tools_chars": 40000},
            "full_index_chars": 5000,
        },
    )

    markdown = render_markdown(report)

    assert "召回（a）" in markdown
    assert "最大搜索 chars（a）" in markdown
    assert "召回率 ≥ 80%" in markdown
    assert "单次搜索批次 < 全量" in markdown
    assert "归因分布" in markdown
    assert "retrieval_miss" in markdown
    assert "task_invalid" in markdown
    # t2 的任务特定完成条件在报告里可见。
    assert "t2_vocab 最终回答须包含 ['400']" in markdown
    # 旧的三条判据文案不得残留。
    assert "三条判据" not in markdown


def test_render_markdown_keeps_d29_and_strict_comparison() -> None:
    markdown = render_markdown(
        build_report(
            _sample_transcripts(),
            TASKS,
            resident={
                "a": {"tools_prompt_tokens": 100},
                "b": {"tools_prompt_tokens": 1000, "tools_chars": 40000},
            },
        )
    )

    assert "D-29" in markdown
    assert "严格口径" in markdown
    assert "仅对照" in markdown
    assert "额外工具名计数（去重）" in markdown
    assert "召回成功样本上的选择通过率" in markdown


def test_render_markdown_marks_volume_fallback() -> None:
    report = build_report(
        _sample_transcripts(),
        TASKS,
        resident={"b": {"tools_prompt_tokens": 1000, "tools_chars": 40000}},
    )

    markdown = render_markdown(report)

    assert "口径回退" in markdown


# ---------- 体积基准：无效持久化值与回退不参与 gate ----------


def test_volume_ignores_non_positive_persisted_value() -> None:
    fallback = build_report(
        _sample_transcripts(),
        TASKS,
        resident={
            "full_index_chars": 0,
            "b": {"tools_prompt_tokens": 1000, "tools_chars": 40000},
        },
    )
    volume = fallback["criteria"]["volume"]
    # 0 视为无效，继续走 b 臂回退，但回退值不参与 gate。
    assert volume["full_index_chars"] == 40000
    assert volume["fallback"] is True
    assert volume["passed"] is None
    assert fallback["criteria"]["complete"] is False

    unavailable = build_report(
        _sample_transcripts(), TASKS, resident={"full_index_chars": 0}
    )
    assert unavailable["criteria"]["volume"]["full_index_chars"] is None
    assert unavailable["criteria"]["volume"]["passed"] is None


def test_volume_fallback_is_never_gated() -> None:
    report = build_report(
        _sample_transcripts(),
        TASKS,
        resident={"b": {"tools_prompt_tokens": 1000, "tools_chars": 40000}},
    )

    volume = report["criteria"]["volume"]
    assert volume["full_index_chars"] == 40000
    assert volume["fallback"] is True
    assert volume["passed"] is None
    assert report["criteria"]["complete"] is False


def test_explicit_full_index_chars_overrides_invalid_persisted_value() -> None:
    report = build_report(
        _sample_transcripts(),
        TASKS,
        resident={
            "full_index_chars": 0,
            "b": {"tools_prompt_tokens": 1000, "tools_chars": 40000},
        },
        full_index_chars=8000,
    )

    volume = report["criteria"]["volume"]
    assert volume["full_index_chars"] == 8000
    assert volume["fallback"] is False
    assert volume["passed"] is True


# ---------- 归因表：未搜索计数 ----------


def test_report_exposes_unsearched_counts() -> None:
    transcripts = [
        _transcript("a", "t1_explicit", 1, search_chars=100, search_calls=1),
        _transcript("b", "t1_explicit", 1),
        _transcript("c", "t1_explicit", 1, search_calls=0),
        _transcript("d", "t2_vocab", 1, search_chars=50, search_calls=1),
        _transcript("d", "t2_vocab", 2, search_calls=0),
    ]

    report = build_report(transcripts, TASKS)

    assert report["unsearched"] == {"a": 0, "c": 1, "d": 1}


def test_render_markdown_reports_unsearched_per_arm() -> None:
    transcripts = [
        _transcript("a", "t1_explicit", 1, search_calls=0),
        _transcript("c", "t1_explicit", 1, search_calls=0),
        _transcript("d", "t1_explicit", 1, search_chars=10, search_calls=1),
    ]

    markdown = render_markdown(build_report(transcripts, TASKS))

    assert "未搜索（search_calls=0）：a 1 / b — / c 1 / d 0" in markdown

