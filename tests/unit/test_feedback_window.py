"""B10 轮次窗口与链接纯函数单测（TDD：先于实现）。

覆盖 `compute_window`（空闲间隔 end→start、长调用不劈轮、10 分钟边界）与
`link_report`（reported/orphan、round_start_seq、unverified_claims、
unclaimed_invokes、status_calls、truncated）。
"""

from __future__ import annotations

from grep_mcp_tools.feedback import (
    ENTRY_TOOL_NAMES,
    FEEDBACK_GAP_SECONDS,
    CallEvent,
    compute_window,
    is_entry_tool_claim,
    link_report,
)

REPORT = {"used_targets": ["hr__a"]}


def event(
    seq: int,
    kind: str,
    *,
    target: str | None = None,
    started: float = 0.0,
    duration: float = 1.0,
) -> CallEvent:
    return CallEvent(
        seq=seq,
        kind=kind,
        target=target,
        started=started,
        ended=started + duration,
    )


def test_empty_history_yields_empty_window() -> None:
    assert compute_window([]) == []


def test_trailing_group_is_the_window() -> None:
    events = [
        event(1, "search", started=0.0),
        event(2, "invoke", target="hr__a", started=2.0),
    ]

    window = compute_window(events)

    assert [item.seq for item in window] == [1, 2]


def test_gap_at_boundary_kept_and_beyond_truncated() -> None:
    inside = FEEDBACK_GAP_SECONDS
    events = [
        event(1, "search", started=0.0, duration=1.0),
        event(2, "search", started=1.0 + inside),
    ]
    assert [item.seq for item in compute_window(events)] == [1, 2]

    beyond = FEEDBACK_GAP_SECONDS + 1
    events[-1] = event(2, "search", started=1.0 + beyond)
    assert [item.seq for item in compute_window(events)] == [2]


def test_long_invoke_does_not_split_round() -> None:
    """12 分钟 invoke：按 end→start 计量，下一次调用紧接其后仍属同轮。"""
    invoke = event(1, "invoke", target="hr__a", started=0.0, duration=720.0)
    after = event(2, "search", started=725.0)

    assert [item.seq for item in compute_window([invoke, after])] == [1, 2]


def test_link_report_marks_reported_and_claimed() -> None:
    window = [
        event(1, "search"),
        event(2, "invoke", target="hr__a"),
        event(3, "status"),
    ]

    feedback = link_report(window, REPORT, truncated=[])

    assert feedback["round_status"] == "reported"
    assert feedback["round_start_seq"] == 1
    assert feedback["searches"] == [1]
    assert feedback["invokes"] == [{"seq": 2, "target": "hr__a", "claimed": True}]
    assert feedback["status_calls"] == [3]
    assert feedback["unverified_claims"] == []
    assert feedback["unclaimed_invokes"] == []
    assert feedback["truncated"] == []


def test_link_report_unverified_claim() -> None:
    window = [event(1, "search"), event(2, "invoke", target="hr__a")]

    feedback = link_report(window, {"used_targets": ["hr__a", "itops__reboot"]}, truncated=[])

    assert feedback["unverified_claims"] == ["itops__reboot"]
    assert feedback["unclaimed_invokes"] == []


def test_entry_tool_claims_are_not_unverified() -> None:
    """入口工具名（含服务名__ 前缀）不进 unverified_claims，其余未调 target 仍进。"""
    window = [event(1, "search")]
    used = ["search_mcp_tool", "market-x__search_mcp_tool", "hr__a"]

    feedback = link_report(window, {"used_targets": used}, truncated=[])

    assert feedback["unverified_claims"] == ["hr__a"]


def test_entry_tool_filter_only_affects_unverified_claims() -> None:
    window = [event(1, "invoke", target="hr__a")]

    feedback = link_report(
        window, {"used_targets": ["search_mcp_tool", "hr__a"]}, truncated=[]
    )

    assert feedback["unverified_claims"] == []
    assert feedback["unclaimed_invokes"] == []
    assert feedback["invokes"] == [{"seq": 1, "target": "hr__a", "claimed": True}]


def test_upstream_tool_named_like_entry_tool_stays_claimed() -> None:
    """上游真有同名工具且被调/被声称：claimed 原样，不得先剥 claimed。"""
    window = [event(1, "invoke", target="hr__search_mcp_tool")]

    feedback = link_report(
        window, {"used_targets": ["hr__search_mcp_tool"]}, truncated=[]
    )

    assert feedback["unverified_claims"] == []
    assert feedback["unclaimed_invokes"] == []
    assert feedback["invokes"] == [
        {"seq": 1, "target": "hr__search_mcp_tool", "claimed": True}
    ]


def test_link_report_keeps_report_used_targets_untouched() -> None:
    report = {"used_targets": ["search_mcp_tool", "hr__a"]}
    link_report([], report, truncated=[])
    assert report["used_targets"] == ["search_mcp_tool", "hr__a"]


def test_entry_tool_name_matching_is_exact_on_suffix() -> None:
    assert ENTRY_TOOL_NAMES == frozenset(
        {
            "search_mcp_tool",
            "invoke_this_tool",
            "check_mcp_status",
            "report_mcp_usage",
        }
    )
    assert is_entry_tool_claim("search_mcp_tool")
    assert is_entry_tool_claim("hr__report_mcp_usage")
    assert not is_entry_tool_claim("hr__search")
    assert not is_entry_tool_claim("search_mcp_tool_v2")


def test_link_report_unclaimed_invoke() -> None:
    window = [event(1, "invoke", target="hr__a"), event(2, "invoke", target="hr__b")]

    feedback = link_report(window, {"used_targets": ["hr__a"]}, truncated=["notes"])

    assert feedback["unclaimed_invokes"] == [2]
    assert feedback["invokes"][1]["claimed"] is False
    assert feedback["truncated"] == ["notes"]


def test_empty_window_is_orphan_with_null_start() -> None:
    feedback = link_report([], REPORT, truncated=[])

    assert feedback["round_status"] == "orphan"
    assert feedback["round_start_seq"] is None
    assert feedback["searches"] == []
    assert feedback["invokes"] == []


def test_status_only_window_is_orphan_but_keeps_start_seq() -> None:
    feedback = link_report([event(7, "status")], REPORT, truncated=[])

    assert feedback["round_status"] == "orphan"
    assert feedback["round_start_seq"] == 7
    assert feedback["status_calls"] == [7]


# ---------- B13：unrated_targets ----------


def test_unrated_targets_all_rated_is_empty() -> None:
    window = [event(1, "invoke", target="hr__a"), event(2, "invoke", target="hr__b")]
    report = {
        "used_targets": ["hr__a", "hr__b"],
        "tool_verdicts": [
            {"target": "hr__a", "verdict": "useful"},
            {"target": "hr__b", "verdict": "empty"},
        ],
    }

    feedback = link_report(window, report, truncated=[])

    assert feedback["unrated_targets"] == []


def test_unrated_targets_follow_first_invoke_order_and_dedup() -> None:
    window = [
        event(1, "invoke", target="hr__b"),
        event(2, "invoke", target="hr__a"),
        event(3, "invoke", target="hr__b"),
    ]
    report = {
        "used_targets": ["hr__b", "hr__a"],
        "tool_verdicts": [{"target": "hr__a", "verdict": "useful"}],
    }

    feedback = link_report(window, report, truncated=[])

    assert feedback["unrated_targets"] == ["hr__b"]


def test_unrated_targets_preserve_order_with_multiple_missing() -> None:
    window = [
        event(1, "invoke", target="hr__c"),
        event(2, "invoke", target="hr__a"),
        event(3, "invoke", target="hr__b"),
    ]
    report = {
        "used_targets": ["hr__c", "hr__a", "hr__b"],
        "tool_verdicts": [{"target": "hr__b", "verdict": "useful"}],
    }

    feedback = link_report(window, report, truncated=[])

    assert feedback["unrated_targets"] == ["hr__c", "hr__a"]


def test_unrated_targets_ignore_rated_target_not_invoked() -> None:
    window = [event(1, "invoke", target="hr__a")]
    report = {
        "used_targets": ["hr__a"],
        "tool_verdicts": [
            {"target": "hr__a", "verdict": "useful"},
            {"target": "hr__ghost", "verdict": "useful"},
        ],
    }

    feedback = link_report(window, report, truncated=[])

    assert feedback["unrated_targets"] == []


def test_unrated_targets_same_tool_twice_rated_once() -> None:
    window = [event(1, "invoke", target="hr__a"), event(2, "invoke", target="hr__a")]
    report = {
        "used_targets": ["hr__a"],
        "tool_verdicts": [{"target": "hr__a", "verdict": "useful"}],
    }

    feedback = link_report(window, report, truncated=[])

    assert feedback["unrated_targets"] == []


def test_unrated_targets_empty_window_is_empty_list() -> None:
    feedback = link_report([], REPORT, truncated=[])

    assert feedback["unrated_targets"] == []


def test_unrated_targets_written_even_when_report_has_none() -> None:
    window = [event(1, "invoke", target="hr__a")]

    feedback = link_report(window, {"used_targets": ["hr__a"]}, truncated=[])

    assert feedback["unrated_targets"] == ["hr__a"]
