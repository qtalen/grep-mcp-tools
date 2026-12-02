"""tool-description delta：render_search_description 纯函数全分支（TDD 先红）。

对照 spec 场景：清单注入、服务级说明、超上限 (of M) 降级、
(k unavailable) 后缀、被隐藏服务、空配置/全挂文案。
"""

from __future__ import annotations

from grep_mcp_tools.search import (
    LiveServer,
    SearchContext,
    render_search_description,
    roster_signature,
    search,
)

TRIGGER = "Search the indexed tool catalog FIRST when a task may need upstream tools."


def servers(*pairs: tuple[str, int]) -> list[LiveServer]:
    return [LiveServer(name=name, tool_count=count) for name, count in pairs]


def test_roster_lists_live_servers_sorted_as_bullets() -> None:
    text = render_search_description(
        TRIGGER, servers(("hr", 8), ("itops", 12), ("docs", 6)), 0, 15
    )
    assert TRIGGER in text
    assert "Connected services:" in text
    assert "- docs (6 tools)" in text
    assert "- hr (8 tools)" in text
    assert "- itops (12 tools)" in text
    assert text.index("docs (6 tools)") < text.index("hr (8 tools)") < text.index(
        "itops (12 tools)"
    )


def test_service_description_rendered_after_tool_count() -> None:
    text = render_search_description(
        TRIGGER, [LiveServer("hr", 8, "Employee records and leave management")], 0, 15
    )
    assert "- hr (8 tools): Employee records and leave management" in text


def test_service_without_description_has_no_separator() -> None:
    text = render_search_description(TRIGGER, servers(("hr", 8)), 0, 15)
    assert "- hr (8 tools)" in text
    assert "hr (8 tools):" not in text


def test_description_whitespace_collapsed_to_single_line() -> None:
    text = render_search_description(
        TRIGGER, [LiveServer("hr", 8, " line one\n  line two ")], 0, 15
    )
    assert "- hr (8 tools): line one line two" in text


def test_description_empty_after_normalization_is_omitted() -> None:
    text = render_search_description(TRIGGER, [LiveServer("hr", 8, "   \n ")], 0, 15)
    assert "- hr (8 tools)" in text
    assert "hr (8 tools):" not in text


def _rendered_blurb(description: str) -> str:
    text = render_search_description(
        TRIGGER, [LiveServer("hr", 8, description)], 0, 15
    )
    return text.split("- hr (8 tools): ", 1)[1].split("\n", 1)[0]


def test_description_length_boundaries() -> None:
    assert _rendered_blurb("x" * 499) == "x" * 499
    assert _rendered_blurb("x" * 500) == "x" * 500
    assert _rendered_blurb("x" * 501) == "x" * 497 + "..."


def test_description_clipped_by_code_point_for_chinese() -> None:
    rendered = _rendered_blurb("中" * 501)
    assert rendered == "中" * 497 + "..."
    assert len(rendered) == 500


def test_description_clip_keeps_space_at_497th_code_point() -> None:
    description = "a" * 496 + " " + "b" * 10
    rendered = _rendered_blurb(description)
    assert rendered == "a" * 496 + " ..."
    assert len(rendered) == 500


def test_unavailable_count_suffix_and_pointer() -> None:
    text = render_search_description(TRIGGER, servers(("hr", 8)), 1, 15)
    assert "(1 unavailable" in text
    assert "check_mcp_status" in text


def test_over_limit_shows_first_n_with_of_m() -> None:
    text = render_search_description(
        TRIGGER, servers(("alpha", 1), ("beta", 2), ("gamma", 3)), 0, 2
    )
    assert "Connected services (of 3):" in text
    assert "- alpha (1 tool)" in text  # 前 N 字典序
    assert "- beta (2 tools)" in text
    assert "gamma" not in text  # 总数标注
    assert "(of 3)" in text


def test_empty_config_self_consistent() -> None:
    text = render_search_description(TRIGGER, [], 0, 15)
    assert "no upstream services configured" in text
    assert "unavailable" not in text


def test_all_down_message_distinct_from_empty() -> None:
    text = render_search_description(TRIGGER, [], 5, 15)
    assert "no upstream services currently connected (5 unavailable)" in text
    assert "Run check_mcp_status for details." in text


def test_signature_includes_service_description() -> None:
    base = [LiveServer("hr", 8, "one")]
    assert roster_signature(base, 0, 15) == roster_signature(
        [LiveServer("hr", 8, "one")], 0, 15
    )
    assert roster_signature(base, 0, 15) != roster_signature(
        [LiveServer("hr", 8, "two")], 0, 15
    )
    assert roster_signature(base, 0, 15) != roster_signature(
        [LiveServer("hr", 8)], 0, 15
    )


def test_signature_hidden_description_does_not_trigger_beyond_limit() -> None:
    base = [
        LiveServer("alpha", 1, "A"),
        LiveServer("beta", 2, "B"),
        LiveServer("gamma", 3, "C"),
    ]
    changed_hidden = [
        LiveServer("alpha", 1, "A"),
        LiveServer("beta", 2, "B"),
        LiveServer("gamma", 3, "D"),
    ]
    assert roster_signature(base, 0, 2) == roster_signature(changed_hidden, 0, 2)


def test_signpost_service_list_excludes_service_description() -> None:
    ctx = SearchContext(
        tools=(),
        live_servers=(LiveServer("hr", 8, "Secret capability blurb"),),
        unavailable_count=0,
    )
    empty_keywords = search([], ctx)
    no_match = search(["zzz-no-hit"], ctx)
    for response in (empty_keywords, no_match):
        assert "hr: 8 tools" in response.text
        assert "Secret capability blurb" not in response.text


def test_signature_visible_set_only_beyond_limit() -> None:
    """签名 = description 文本决定因素：超上限时被隐藏服务变化不改变签名。"""
    base = servers(("alpha", 1), ("beta", 2), ("gamma", 3))
    assert roster_signature(base, 0, 15) == roster_signature(base, 0, 15)
    # 未超上限：全集即可见集，任何变化都变签名
    assert roster_signature(base, 0, 15) != roster_signature(
        servers(("alpha", 1), ("beta", 2), ("gamma", 4)), 0, 15
    )
    # 超上限（max=2，gamma 被隐藏）：gamma 工具数变化不变签名
    assert roster_signature(base, 0, 2) == roster_signature(
        servers(("alpha", 1), ("beta", 2), ("gamma", 9)), 0, 2
    )
    # 可见服务或总数或不可达数变化 → 签名变
    assert roster_signature(base, 0, 2) != roster_signature(
        servers(("alpha", 1), ("beta", 3), ("gamma", 3)), 0, 2
    )
    assert roster_signature(base, 0, 2) != roster_signature(base, 1, 2)


# ---------- 指路句：独立段落，位于触发文案后、清单前（B10 校准） ----------

POINTER = "Before you write your final reply in any turn where you called search_mcp_tool or invoke_this_tool, call report_mcp_usage once."


def test_pointer_text_between_trigger_and_live_roster() -> None:
    text = render_search_description(
        TRIGGER, servers(("hr", 8)), 0, 15, pointer_text=POINTER
    )
    assert text.startswith(f"{TRIGGER}\n\n{POINTER}\n\nConnected services:")


def test_pointer_text_between_trigger_and_over_limit_roster() -> None:
    text = render_search_description(
        TRIGGER, servers(("alpha", 1), ("beta", 2), ("gamma", 3)), 0, 2,
        pointer_text=POINTER,
    )
    assert text.startswith(f"{TRIGGER}\n\n{POINTER}\n\nConnected services (of 3):")
    assert text.count(POINTER) == 1


def test_pointer_text_between_trigger_and_all_down_text() -> None:
    text = render_search_description(TRIGGER, [], 1, 15, pointer_text=POINTER)
    assert text.startswith(
        f"{TRIGGER}\n\n{POINTER}\n\nno upstream services currently connected"
    )


def test_pointer_text_between_trigger_and_empty_config_text() -> None:
    text = render_search_description(TRIGGER, [], 0, 15, pointer_text=POINTER)
    assert text == f"{TRIGGER}\n\n{POINTER}\n\nno upstream services configured"


def test_pointer_text_none_keeps_previous_output() -> None:
    """关闭反馈（pointer_text 缺省）时输出与改动前逐字一致。"""
    for live, unavailable, maximum in (
        (servers(("hr", 8)), 0, 15),
        (servers(("alpha", 1), ("beta", 2), ("gamma", 3)), 0, 2),
        ([], 1, 15),
        ([], 0, 15),
    ):
        without = render_search_description(TRIGGER, live, unavailable, maximum)
        explicit = render_search_description(
            TRIGGER, live, unavailable, maximum, pointer_text=None
        )
        assert without == explicit
        assert POINTER not in without
