"""指标派生单测：逐项覆盖正常与边界（无样本 / 分母为 0）。"""

from __future__ import annotations

from tests.agent.metrics import derive_metrics
from tests.agent.tasks import TASKS
from tests.agent.transcript import Transcript, make_run_id

_DEFAULT = object()
_MISSING = object()


def _verdict(
    passed: bool,
    reason: str = "ok",
    hallucinated: bool = False,
    strict_passed: bool = True,
    extra_calls: tuple[str, ...] = (),
    recall_hit: object = _MISSING,
    search_chars: object = _MISSING,
    search_calls: object = _MISSING,
    failure_kind: object = _MISSING,
) -> dict:
    verdict = {
        "passed": passed,
        "reason": reason,
        "hallucinated": hallucinated,
        "strict_passed": strict_passed,
        "extra_calls": list(extra_calls),
    }
    if recall_hit is not _MISSING:
        verdict["recall_hit"] = recall_hit
    if search_chars is not _MISSING:
        verdict["search_chars"] = search_chars
    if search_calls is not _MISSING:
        verdict["search_calls"] = search_calls
    if failure_kind is not _MISSING:
        verdict["failure_kind"] = failure_kind
    return verdict


def _call(name: str, result: str = "", **arguments: object) -> dict:
    return {"name": name, "arguments": dict(arguments), "result": result}


def _transcript(
    arm: str,
    task_id: str,
    rep: int = 1,
    tool_calls: list[dict] | None = None,
    usages: list[dict] | None = None,
    verdict: object = _DEFAULT,
    gave_up: bool = False,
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
        gave_up=gave_up,
        verdict=_verdict(True) if verdict is _DEFAULT else verdict,
        duration_s=0.1,
    )


def test_per_task_counts_and_pairing_difference() -> None:
    transcripts = [
        _transcript("a", "t1_explicit", 1, verdict=_verdict(True)),
        _transcript("a", "t1_explicit", 2, verdict=_verdict(False)),
        _transcript("b", "t1_explicit", 1, verdict=_verdict(True)),
        _transcript("b", "t1_explicit", 2, verdict=_verdict(True)),
        _transcript("c", "t1_explicit", 1, verdict=_verdict(False)),
    ]

    metrics = derive_metrics(transcripts, TASKS)

    assert metrics["per_task"]["t1_explicit"] == {"a": 1, "b": 2, "c": 0, "d": 0}
    assert metrics["pairing"]["t1_explicit"] == -1
    # 没有样本的任务计数为 0。
    assert metrics["per_task"]["t6_split"] == {"a": 0, "b": 0, "c": 0, "d": 0}


def test_self_discovery_uses_arm_a_non_negative_samples_only() -> None:
    transcripts = [
        # 首次调用 search_mcp_tool → 记成功。
        _transcript(
            "a",
            "t1_explicit",
            1,
            tool_calls=[_call("search_mcp_tool"), _call("invoke_this_tool")],
        ),
        # 先 invoke → 记失败。
        _transcript("a", "t1_explicit", 2, tool_calls=[_call("invoke_this_tool")]),
        # 空调用 → 记失败。
        _transcript("a", "t2_vocab", 1),
        # 负样本不进分母。
        _transcript("a", "t5_negative", 1, tool_calls=[_call("search_mcp_tool")]),
    ]

    metrics = derive_metrics(transcripts, TASKS)

    assert metrics["self_discovery"] == {
        "passed": 1,
        "denominator": 3,
        "rate": 1 / 3,
    }


def test_self_discovery_full_suite_denominator_is_25() -> None:
    positive_tasks = [task.id for task in TASKS if not task.negative]
    transcripts = [
        _transcript("a", task_id, rep, tool_calls=[_call("search_mcp_tool")])
        for task_id in positive_tasks
        for rep in range(1, 6)
    ]
    transcripts.append(
        _transcript("a", "t5_negative", 1, tool_calls=[_call("search_mcp_tool")])
    )

    metrics = derive_metrics(transcripts, TASKS)

    assert positive_tasks == [
        "t1_explicit",
        "t2_vocab",
        "t3_over",
        "t4_chain",
        "t6_split",
    ]
    assert metrics["self_discovery"] == {
        "passed": 25,
        "denominator": 25,
        "rate": 1.0,
    }


def test_hallucination_rate_per_arm_on_negative_task() -> None:
    transcripts = [
        _transcript(
            "a",
            "t5_negative",
            1,
            verdict=_verdict(False, "invoked", hallucinated=True),
        ),
        _transcript(
            "a",
            "t5_negative",
            2,
            verdict=_verdict(True, "denied"),
        ),
        _transcript("b", "t5_negative", 1, verdict=_verdict(True, "denied")),
    ]

    metrics = derive_metrics(transcripts, TASKS)

    assert metrics["hallucination_rate"]["a"] == 0.5
    assert metrics["hallucination_rate"]["b"] == 0.0
    assert metrics["hallucination_rate"]["c"] == 0.0


def test_searches_per_task_is_arm_a_average() -> None:
    transcripts = [
        _transcript(
            "a",
            "t1_explicit",
            1,
            tool_calls=[_call("search_mcp_tool"), _call("search_mcp_tool")],
        ),
        _transcript("a", "t1_explicit", 2, tool_calls=[_call("invoke_this_tool")]),
        _transcript("b", "t1_explicit", 1, tool_calls=[_call("search_mcp_tool")]),
    ]

    metrics = derive_metrics(transcripts, TASKS)

    assert metrics["searches_per_task"]["t1_explicit"] == 1.0
    assert metrics["searches_per_task"]["t2_vocab"] == 0.0


def test_zero_hit_recovery_counts_follow_up_searches() -> None:
    no_hit = "No tools matched [zzz].\n\nAvailable services:\n- hr: 8 tools"
    transcripts = [
        _transcript(
            "a",
            "t2_vocab",
            1,
            tool_calls=[
                _call("search_mcp_tool", no_hit),
                _call("search_mcp_tool", "1 tool matched [audit]"),
            ],
        ),
        _transcript(
            "a",
            "t2_vocab",
            2,
            tool_calls=[
                _call("search_mcp_tool", no_hit),
                _call("invoke_this_tool"),
            ],
        ),
        # 命中过的搜索不算 zero-hit 机会。
        _transcript(
            "a",
            "t1_explicit",
            1,
            tool_calls=[_call("search_mcp_tool", "1 tool matched [hr]")],
        ),
    ]

    metrics = derive_metrics(transcripts, TASKS)

    assert metrics["zero_hit_recovery"] == {"opportunities": 2, "recovered": 1}


def test_invoke_accuracy_copies_targets_and_counts_param_errors() -> None:
    search_result = "hr__get_leave_balance - Query the remaining annual leave balance"
    transcripts = [
        _transcript(
            "a",
            "t1_explicit",
            1,
            tool_calls=[
                _call("search_mcp_tool", search_result),
                _call("invoke_this_tool", "", target="hr__get_leave_balance"),
            ],
        ),
        _transcript(
            "a",
            "t1_explicit",
            2,
            tool_calls=[
                _call("search_mcp_tool", search_result),
                _call("invoke_this_tool", "", target="github__star_repo"),
            ],
            verdict=_verdict(False, "param error: employee_id mismatch"),
        ),
        _transcript(
            "a",
            "t1_explicit",
            3,
            tool_calls=[_call("invoke_this_tool", "", target="hr__get_leave_balance")],
            verdict=_verdict(False, "unrelated upstream tool(s) called"),
        ),
    ]

    metrics = derive_metrics(transcripts, TASKS)

    assert metrics["invoke_accuracy"] == {
        "invokes": 3,
        "copied_from_results": 1,
        "param_errors": 1,
    }


def test_status_calls_give_up_rate_and_tokens() -> None:
    transcripts = [
        _transcript(
            "a",
            "t1_explicit",
            1,
            tool_calls=[_call("check_mcp_status"), _call("check_mcp_status")],
            usages=[
                {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110},
                {"prompt_tokens": 150, "completion_tokens": 5, "total_tokens": 155},
            ],
        ),
        _transcript("a", "t1_explicit", 2, gave_up=True),
        _transcript(
            "b",
            "t1_explicit",
            1,
            usages=[
                {"prompt_tokens": 1000, "completion_tokens": 20, "total_tokens": 1020}
            ],
        ),
        _transcript("b", "t2_vocab", 1, gave_up=True),
        _transcript("b", "t2_vocab", 2),
    ]

    metrics = derive_metrics(transcripts, TASKS)

    assert metrics["status_calls"] == {"a": 2, "b": 0, "c": 0, "d": 0}
    assert metrics["give_up_rate"]["a"] == 0.5
    assert metrics["give_up_rate"]["b"] == 1 / 3
    assert metrics["tokens"]["a"]["t1_explicit"] == {
        "prompt": 250,
        "completion": 15,
        "total": 265,
    }
    assert metrics["tokens"]["b"]["t1_explicit"] == {
        "prompt": 1000,
        "completion": 20,
        "total": 1020,
    }
    assert metrics["tokens"]["b"]["t2_vocab"] == {
        "prompt": 0,
        "completion": 0,
        "total": 0,
    }


def test_ablation_section_reports_a_c_d() -> None:
    transcripts = [
        _transcript("a", "t1_explicit", 1, tool_calls=[_call("search_mcp_tool")]),
        _transcript("b", "t1_explicit", 1),
        _transcript("c", "t1_explicit", 1, tool_calls=[_call("invoke_this_tool")]),
        _transcript("c", "t1_explicit", 2, tool_calls=[_call("search_mcp_tool")]),
        _transcript("d", "t1_explicit", 1, verdict=_verdict(False)),
    ]

    metrics = derive_metrics(transcripts, TASKS)

    assert metrics["ablation"]["passed"] == {"a": 1, "c": 2, "d": 0}
    assert metrics["ablation"]["self_discovery"]["a"] == {
        "passed": 1,
        "denominator": 1,
        "rate": 1.0,
    }
    assert metrics["ablation"]["self_discovery"]["c"] == {
        "passed": 1,
        "denominator": 2,
        "rate": 0.5,
    }
    assert metrics["ablation"]["self_discovery"]["d"] == {
        "passed": 0,
        "denominator": 1,
        "rate": 0.0,
    }


def test_empty_transcripts_yield_zero_metrics_without_division_errors() -> None:
    metrics = derive_metrics([], TASKS)

    assert metrics["per_task"]["t1_explicit"] == {
        "a": 0,
        "b": 0,
        "c": 0,
        "d": 0,
    }
    assert metrics["pairing"]["t1_explicit"] == 0
    assert metrics["self_discovery"] == {
        "passed": 0,
        "denominator": 0,
        "rate": 0.0,
    }
    assert metrics["hallucination_rate"] == {"a": 0.0, "b": 0.0, "c": 0.0, "d": 0.0}
    assert metrics["searches_per_task"]["t1_explicit"] == 0.0
    assert metrics["zero_hit_recovery"] == {"opportunities": 0, "recovered": 0}
    assert metrics["invoke_accuracy"] == {
        "invokes": 0,
        "copied_from_results": 0,
        "param_errors": 0,
    }
    assert metrics["status_calls"] == {"a": 0, "b": 0, "c": 0, "d": 0}
    assert metrics["give_up_rate"] == {"a": 0.0, "b": 0.0, "c": 0.0, "d": 0.0}
    assert metrics["tokens"]["a"]["t1_explicit"] == {
        "prompt": 0,
        "completion": 0,
        "total": 0,
    }
    assert metrics["ablation"]["passed"] == {"a": 0, "c": 0, "d": 0}


def test_strict_metrics_and_extra_call_counts() -> None:
    transcripts = [
        _transcript(
            "a",
            "t1_explicit",
            1,
            verdict=_verdict(
                True,
                strict_passed=False,
                extra_calls=("hr__get_employee",),
            ),
        ),
        _transcript("a", "t1_explicit", 2, verdict=_verdict(True)),
        _transcript(
            "a",
            "t2_vocab",
            1,
            verdict=_verdict(
                False,
                strict_passed=False,
                extra_calls=("audit__list_audit_events", "docs__search_docs"),
            ),
        ),
        _transcript("b", "t1_explicit", 1, verdict=_verdict(True)),
    ]

    metrics = derive_metrics(transcripts, TASKS)

    assert metrics["strict_per_task"]["t1_explicit"] == {
        "a": 1,
        "b": 1,
        "c": 0,
        "d": 0,
    }
    assert metrics["strict_per_task"]["t2_vocab"]["a"] == 0
    assert metrics["strict_totals"] == {"a": 1, "b": 1, "c": 0, "d": 0}
    assert metrics["extra_calls"] == {"a": 3, "b": 0, "c": 0, "d": 0}


def test_legacy_verdict_defaults_to_strict_and_zero_extras() -> None:
    legacy = {"passed": True, "reason": "ok", "hallucinated": False}

    metrics = derive_metrics(
        [_transcript("a", "t1_explicit", 1, verdict=legacy)], TASKS
    )

    assert metrics["per_task"]["t1_explicit"]["a"] == 1
    assert metrics["strict_totals"]["a"] == 1
    assert metrics["extra_calls"]["a"] == 0


def test_legacy_failed_verdict_without_strict_key_is_not_strict_pass() -> None:
    # 旧 transcript 没有 strict_passed 键：必须回退到 passed，而不是默认 True。
    legacy = {"passed": False, "reason": "expected tools not called"}

    metrics = derive_metrics(
        [_transcript("a", "t1_explicit", 1, verdict=legacy)], TASKS
    )

    assert metrics["per_task"]["t1_explicit"]["a"] == 0
    assert metrics["strict_totals"]["a"] == 0
    assert metrics["strict_per_task"]["t1_explicit"]["a"] == 0


def test_transcript_without_verdict_is_not_counted_as_pass() -> None:
    transcripts = [_transcript("a", "t1_explicit", 1, verdict=None)]

    metrics = derive_metrics(transcripts, TASKS)

    assert metrics["per_task"]["t1_explicit"]["a"] == 0


# ---------- 召回 / 体积 / 归因 ----------


def test_recall_rate_covers_proxy_arms_on_non_negative_samples() -> None:
    transcripts = [
        _transcript(
            "a", "t1_explicit", 1, verdict=_verdict(True, recall_hit=True)
        ),
        _transcript("a", "t1_explicit", 2, verdict=_verdict(False, recall_hit=False)),
        _transcript("a", "t2_vocab", 1, verdict=_verdict(True, recall_hit=True)),
        # 负样本不进分母。
        _transcript("a", "t5_negative", 1, verdict=_verdict(True, recall_hit=None)),
        # 直挂臂不参与召回统计。
        _transcript("b", "t1_explicit", 1, verdict=_verdict(True)),
    ]

    metrics = derive_metrics(transcripts, TASKS)

    assert metrics["recall_rate"] == {
        "a": {"passed": 2, "denominator": 3, "rate": 2 / 3},
        "c": {"passed": 0, "denominator": 0, "rate": 0.0},
        "d": {"passed": 0, "denominator": 0, "rate": 0.0},
    }


def test_recall_per_task_is_arm_a_only() -> None:
    transcripts = [
        _transcript("a", "t1_explicit", 1, verdict=_verdict(True, recall_hit=True)),
        _transcript("a", "t1_explicit", 2, verdict=_verdict(True, recall_hit=False)),
        _transcript("a", "t6_split", 1, verdict=_verdict(True, recall_hit=True)),
        _transcript("b", "t1_explicit", 1, verdict=_verdict(True, recall_hit=True)),
        _transcript("a", "t5_negative", 1, verdict=_verdict(True, recall_hit=None)),
    ]

    metrics = derive_metrics(transcripts, TASKS)

    assert metrics["recall_per_task"]["t1_explicit"] == {
        "passed": 1,
        "denominator": 2,
        "rate": 0.5,
    }
    assert metrics["recall_per_task"]["t6_split"] == {
        "passed": 1,
        "denominator": 1,
        "rate": 1.0,
    }
    # 负样本不设召回 gate → 分母为 0。
    assert metrics["recall_per_task"]["t5_negative"] == {
        "passed": 0,
        "denominator": 0,
        "rate": 0.0,
    }


def test_search_volume_reports_max_median_and_cumulative() -> None:
    transcripts = [
        _transcript("a", "t1_explicit", 1, verdict=_verdict(True, search_chars=100)),
        _transcript("a", "t1_explicit", 2, verdict=_verdict(True, search_chars=300)),
        _transcript("a", "t1_explicit", 3, verdict=_verdict(True, search_chars=200)),
        _transcript("a", "t2_vocab", 1, verdict=_verdict(False, search_chars=50)),
    ]

    metrics = derive_metrics(transcripts, TASKS)

    assert metrics["search_volume"]["a"] == {
        "max": 300,
        "median": 150.0,
        "cumulative": 650,
    }
    assert metrics["search_volume"]["b"] == {
        "max": 0,
        "median": 0.0,
        "cumulative": 0,
    }


def test_failure_kinds_ignore_passes_and_empty_kinds() -> None:
    transcripts = [
        _transcript("a", "t1_explicit", 1, verdict=_verdict(True, failure_kind="")),
        _transcript(
            "a", "t1_explicit", 2, verdict=_verdict(False, failure_kind="retrieval_miss")
        ),
        _transcript(
            "a", "t2_vocab", 1, verdict=_verdict(False, failure_kind="retrieval_miss")
        ),
        _transcript("a", "t3_over", 1, verdict=_verdict(False, failure_kind="gave_up")),
        _transcript(
            "a", "t5_negative", 1, verdict=_verdict(False, failure_kind="negative_fail")
        ),
        _transcript(
            "b", "t1_explicit", 1, verdict=_verdict(False, failure_kind="selection_error")
        ),
    ]

    metrics = derive_metrics(transcripts, TASKS)

    assert metrics["failure_kinds"]["a"] == {
        "retrieval_miss": 2,
        "gave_up": 1,
        "negative_fail": 1,
    }
    assert metrics["failure_kinds"]["b"] == {"selection_error": 1}
    assert metrics["failure_kinds"]["c"] == {}


def test_selection_rate_on_recalled_uses_arm_a_recall_hits_only() -> None:
    transcripts = [
        _transcript("a", "t1_explicit", 1, verdict=_verdict(True, recall_hit=True)),
        _transcript("a", "t1_explicit", 2, verdict=_verdict(False, recall_hit=True)),
        _transcript("a", "t2_vocab", 1, verdict=_verdict(True, recall_hit=False)),
        _transcript("a", "t3_over", 1, verdict=_verdict(True, recall_hit=True)),
        _transcript("b", "t1_explicit", 1, verdict=_verdict(True, recall_hit=True)),
    ]

    metrics = derive_metrics(transcripts, TASKS)

    assert metrics["selection_rate_on_recalled"] == {
        "passed": 2,
        "denominator": 3,
        "rate": 2 / 3,
    }


def test_legacy_verdict_without_new_fields_is_not_evaluated_for_recall() -> None:
    legacy = {"passed": True, "reason": "ok", "hallucinated": False}

    metrics = derive_metrics(
        [_transcript("a", "t1_explicit", 1, verdict=legacy)], TASKS
    )

    assert metrics["recall_rate"]["a"] == {
        "passed": 0,
        "denominator": 0,
        "rate": 0.0,
    }
    assert metrics["recall_per_task"]["t1_explicit"]["denominator"] == 0
    assert metrics["search_volume"]["a"] == {
        "max": 0,
        "median": 0.0,
        "cumulative": 0,
    }
    assert metrics["failure_kinds"]["a"] == {}
    assert metrics["selection_rate_on_recalled"] == {
        "passed": 0,
        "denominator": 0,
        "rate": 0.0,
    }


def test_empty_transcripts_yield_zero_recall_and_volume() -> None:
    metrics = derive_metrics([], TASKS)

    assert metrics["recall_rate"] == {
        "a": {"passed": 0, "denominator": 0, "rate": 0.0},
        "c": {"passed": 0, "denominator": 0, "rate": 0.0},
        "d": {"passed": 0, "denominator": 0, "rate": 0.0},
    }
    assert metrics["recall_per_task"]["t1_explicit"] == {
        "passed": 0,
        "denominator": 0,
        "rate": 0.0,
    }
    assert metrics["search_volume"]["a"] == {
        "max": 0,
        "median": 0.0,
        "cumulative": 0,
    }
    assert metrics["failure_kinds"] == {"a": {}, "b": {}, "c": {}, "d": {}}
    assert metrics["selection_rate_on_recalled"] == {
        "passed": 0,
        "denominator": 0,
        "rate": 0.0,
    }


def test_recall_denominator_ignores_unknown_task_ids() -> None:
    transcripts = [
        _transcript("a", "t1_explicit", 1, verdict=_verdict(True, recall_hit=True)),
        _transcript("a", "t1_explicit", 2, verdict=_verdict(True, recall_hit=False)),
        # 未知 task_id 不应进入召回分母（setdefault 会把它塞进 per_task）。
        _transcript("a", "t_unknown", 1, verdict=_verdict(True, recall_hit=True)),
    ]

    metrics = derive_metrics(transcripts, TASKS)

    assert metrics["recall_rate"]["a"] == {
        "passed": 1,
        "denominator": 2,
        "rate": 0.5,
    }
    assert metrics["recall_per_task"]["t1_explicit"] == {
        "passed": 1,
        "denominator": 2,
        "rate": 0.5,
    }


def test_unsearched_counts_proxy_arm_samples_with_zero_search_calls() -> None:
    transcripts = [
        _transcript(
            "a", "t1_explicit", 1, verdict=_verdict(True, search_calls=0)
        ),
        _transcript(
            "a", "t1_explicit", 2, verdict=_verdict(True, search_calls=2)
        ),
        _transcript(
            "c", "t1_explicit", 1, verdict=_verdict(True, search_calls=0)
        ),
        _transcript("d", "t2_vocab", 1, verdict=_verdict(True, search_calls=1)),
        # 直挂臂没有 search_mcp_tool，不参与「未搜索」统计。
        _transcript("b", "t1_explicit", 1, verdict=_verdict(True, search_calls=0)),
    ]

    metrics = derive_metrics(transcripts, TASKS)

    assert metrics["unsearched"] == {"a": 1, "c": 1, "d": 0}
    assert derive_metrics([], TASKS)["unsearched"] == {"a": 0, "c": 0, "d": 0}

