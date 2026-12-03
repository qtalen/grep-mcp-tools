"""B10 上报校验纯函数单测（TDD：先于实现）。

覆盖 `validate_report`：必填缺失、枚举非法、类型错、未知标签回显、
tool_verdicts 条目非法、各文本与列表超长截断 + truncated、可选字段缺省、
归一化（首尾空白剥离）。
"""

from __future__ import annotations

import pytest

from grep_mcp_tools.feedback import (
    REPORT_ARGS_LIMIT,
    REPORT_DESCRIPTION,
    REPORT_PARAM_DESCRIPTIONS,
    REPORT_RESPONSE_LIMIT,
    REPORT_TEXT_LIMITS,
    rejection_text,
    validate_report,
)


def base(**overrides) -> dict:
    report = {
        "user_message": "How many leave days do I have?",
        "intent": "check leave balance",
        "used_targets": ["hr__get_leave_balance"],
        "outcome": "done",
        "usefulness": "hit",
    }
    report.update(overrides)
    return report


def test_full_report_is_valid_and_keeps_optional_fields() -> None:
    result = validate_report(
        base(
            tool_verdicts=[{"target": "hr__get_leave_balance", "verdict": "useful"}],
            friction=" guessed the parameter name ",
            context="follow-up on onboarding",
            issue_tags=["vocab_gap"],
            irrelevant_targets=["itops__reboot"],
            topic="hr",
            is_followup=True,
            prev_round_verdict="ok",
            model="glm-5.3",
            notes="ok",
        )
    )

    assert result.issues == []
    assert result.truncated == []
    report = result.report
    assert report["used_targets"] == ["hr__get_leave_balance"]
    assert report["tool_verdicts"] == [
        {"target": "hr__get_leave_balance", "verdict": "useful"}
    ]
    assert report["friction"] == "guessed the parameter name"
    assert report["is_followup"] is True


@pytest.mark.parametrize(
    "field",
    ["user_message", "intent", "used_targets", "outcome", "usefulness"],
)
def test_each_required_field_missing(field: str) -> None:
    raw = base()
    del raw[field]

    result = validate_report(raw)

    assert result.report is None
    assert f"missing: {field}" in result.issues


def test_bad_enum_values() -> None:
    result = validate_report(base(outcome="finished", usefulness="great"))

    assert result.report is None
    assert "bad enum: outcome=finished" in result.issues
    assert "bad enum: usefulness=great" in result.issues


def test_bad_types() -> None:
    result = validate_report(base(user_message=42, used_targets="not-a-list"))

    assert result.report is None
    assert "bad type: user_message" in result.issues
    assert "bad type: used_targets" in result.issues


def test_unknown_issue_tag_echoes_original_value() -> None:
    result = validate_report(base(issue_tags=["vocab_gap", "not-a-tag"]))

    assert result.report is None
    assert "unknown tag: not-a-tag" in result.issues


def test_tool_verdicts_entry_invalid() -> None:
    result = validate_report(
        base(tool_verdicts=[{"target": "hr__x", "verdict": "useful"}, {"target": "hr__y"}])
    )

    assert result.report is None
    assert any(issue.startswith("bad tool_verdicts: 1") for issue in result.issues)


def test_unhashable_verdict_is_invalid_not_crash() -> None:
    """verdict 传 list（不可哈希）也必须落成 invalid，而不是抛 TypeError。"""
    result = validate_report(
        base(tool_verdicts=[{"target": "hr__x", "verdict": ["useful"]}])
    )

    assert result.report is None
    assert "bad tool_verdicts: 0" in result.issues


def test_blank_required_text_is_missing() -> None:
    result = validate_report(base(user_message="   ", intent="\n"))

    assert result.report is None
    assert "missing: user_message" in result.issues
    assert "missing: intent" in result.issues


def test_text_fields_truncated_not_invalid() -> None:
    long_intent = "a" * (REPORT_TEXT_LIMITS["intent"] + 100)
    long_topic = "b" * (REPORT_TEXT_LIMITS["topic"] + 10)

    result = validate_report(base(intent=long_intent, topic=long_topic))

    assert result.issues == []
    assert len(result.report["intent"]) == REPORT_TEXT_LIMITS["intent"]
    assert len(result.report["topic"]) == REPORT_TEXT_LIMITS["topic"]
    assert set(result.truncated) == {"intent", "topic"}


def test_user_message_truncated_at_2000() -> None:
    result = validate_report(base(user_message="x" * 2100))

    assert result.issues == []
    assert len(result.report["user_message"]) == 2000
    assert result.truncated == ["user_message"]


def test_lists_truncated_at_30() -> None:
    targets = [f"hr__tool{i}" for i in range(35)]

    result = validate_report(base(used_targets=targets))

    assert result.issues == []
    assert len(result.report["used_targets"]) == 30
    assert "used_targets" in result.truncated


def test_optional_fields_absent_from_normalized_report() -> None:
    result = validate_report(base())

    assert result.issues == []
    for field in ("friction", "context", "issue_tags", "topic", "model", "notes"):
        assert field not in result.report


def test_whitespace_normalized() -> None:
    result = validate_report(base(intent="  check leave balance  "))

    assert result.issues == []
    assert result.report["intent"] == "check leave balance"


def test_rejection_text_lists_issues_and_clips_echo() -> None:
    text = rejection_text(["missing: intent", "bad enum: outcome=" + "z" * 200])

    assert text.startswith("Report rejected:")
    assert text.endswith("Call report_mcp_usage again with these fixed.")
    assert "missing: intent" in text
    assert len(text) < 400  # 回显值被截短，不把整段坏输入回灌


def test_limits_are_independent_of_three_tools() -> None:
    assert REPORT_ARGS_LIMIT == 20000
    assert REPORT_RESPONSE_LIMIT == 2000


# ---------- B13：partial 扩档与描述层必填 ----------


def test_partial_verdict_is_accepted() -> None:
    result = validate_report(
        base(tool_verdicts=[{"target": "hr__x", "verdict": "partial"}])
    )

    assert result.issues == []
    assert result.report["tool_verdicts"] == [
        {"target": "hr__x", "verdict": "partial"}
    ]


def test_partial_verdict_bad_type_is_invalid() -> None:
    result = validate_report(
        base(tool_verdicts=[{"target": "hr__x", "verdict": ["partial"]}])
    )

    assert result.report is None
    assert "bad tool_verdicts: 0" in result.issues


def test_tool_verdicts_description_locks_semantics() -> None:
    text = REPORT_PARAM_DESCRIPTIONS["tool_verdicts"]

    assert "Required whenever" in text
    assert "every one of them is useful" in text
    assert "gave only some of that" in text
    assert "distinct tool" in text
    assert "partial" in text
    assert "Max 30" in text


def test_report_description_replaces_optional_verdicts() -> None:
    assert "Rate every tool you invoked." in REPORT_DESCRIPTION
    assert "Optionally add per-tool verdicts" not in REPORT_DESCRIPTION


def test_duplicate_target_verdicts_kept_and_valid() -> None:
    """同一 target 两条评价不判无效；离线聚合取最后一条。"""
    result = validate_report(
        base(
            tool_verdicts=[
                {"target": "hr__x", "verdict": "partial"},
                {"target": "hr__x", "verdict": "useful"},
            ]
        )
    )

    assert result.issues == []
    assert len(result.report["tool_verdicts"]) == 2
