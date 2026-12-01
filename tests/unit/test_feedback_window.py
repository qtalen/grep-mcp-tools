"""B10 轮次窗口与链接纯函数单测（TDD：先于实现）。

覆盖 `compute_window`（空闲间隔 end→start、长调用不劈轮、10 分钟边界）与
`link_report`（reported/orphan、round_start_seq、unverified_claims、
unclaimed_invokes、status_calls、truncated）。
"""

from __future__ import annotations

from grep_mcp_tools.feedback import (
    FEEDBACK_GAP_SECONDS,
    CallEvent,
    compute_window,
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
