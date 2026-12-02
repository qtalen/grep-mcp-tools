"""4.3 路标/空关键词/结果格式的单测（TDD：先于实现）。"""

from __future__ import annotations

from grep_mcp_tools.search import _clip, search
from tests.unit.search_helpers import make_ctx, row

LIVE = [("hr", 8), ("itops", 12), ("audit", 3)]


def test_clip_within_limit_unchanged():
    assert _clip("abc", 3) == "abc"
    assert _clip("abcdef", 6) == "abcdef"
    assert _clip("", 5) == ""


def test_clip_over_limit_uses_ellipsis():
    assert _clip("abcdefg", 6) == "abc..."
    assert _clip("a" * 241, 240) == "a" * 237 + "..."


def test_clip_counts_unicode_codepoints():
    assert _clip("中文字符甲乙丙", 6) == "中文字..."


def test_clip_tiny_limits_cut_without_ellipsis():
    assert _clip("abcd", 3) == "abc"
    assert _clip("abcde", 4) == "a..."


def test_signpost_lists_live_services_with_counts():
    response = search(["zzz_no_match"], make_ctx([], live=LIVE, unavailable_count=1))
    assert response.kind == "signpost"
    for name, count in LIVE:
        assert f"- {name}: {count} tools" in response.text


def test_signpost_has_unavailable_count_line_and_pointer():
    response = search(["zzz_no_match"], make_ctx([], live=LIVE, unavailable_count=1))
    assert "(1 unavailable -- run check_mcp_status" in response.text


def test_signpost_never_leaks_dead_names_or_reasons():
    response = search(
        ["zzz_no_match"],
        make_ctx([], live=LIVE, unavailable_count=2),
    )
    assert "dead_http" not in response.text
    assert "connection refused" not in response.text.lower()


def test_signpost_all_unavailable_is_warning_with_strong_pointer():
    response = search(["zzz"], make_ctx([], live=[], unavailable_count=4))
    assert response.kind == "signpost"
    assert "check_mcp_status" in response.text
    lowered = response.text.lower()
    assert "no upstream services" in lowered or "no services" in lowered
    assert "4" in response.text  # 不可达计数在场，但无明细


def test_signpost_zero_tool_service_listed_as_zero():
    response = search(["zzz"], make_ctx([], live=[("empty_srv", 0)], unavailable_count=0))
    assert "empty_srv" in response.text
    assert "0" in response.text


def test_empty_keywords_usage_and_directions():
    response = search([], make_ctx([], live=LIVE, unavailable_count=1))
    assert response.kind == "empty_keywords"
    assert "usage" in response.text.lower()
    for name, _count in LIVE:
        assert name in response.text
    assert "1 unavailable" in response.text


def test_result_entry_contains_copyable_target_and_description():
    tools = [
        row(
            "hr",
            "get_employee",
            "Fetch the employee record",
            input_schema={
                "type": "object",
                "properties": {
                    "employee_id": {"type": "string"},
                    "include_leave": {"type": "boolean"},
                },
                "required": ["employee_id"],
            },
        )
    ]
    response = search(["employee"], make_ctx(tools))
    assert response.kind == "matches"
    assert "hr__get_employee" in response.text
    assert "Fetch the employee record" in response.text
    assert "employee_id" in response.text
    assert "string" in response.text
    assert "boolean" in response.text
    assert "optional" in response.text  # include_leave 非必填


def test_destructive_tool_marked():
    tools = [
        row(
            "itops",
            "delete_cluster",
            "Delete a cluster permanently",
            annotations={"destructiveHint": True, "readOnlyHint": False},
        )
    ]
    response = search(["delete"], make_ctx(tools))
    assert "[destructive]" in response.text


def test_non_destructive_tool_not_marked():
    tools = [row("hr", "read_only", "Read a record", annotations={"readOnlyHint": True})]
    response = search(["record"], make_ctx(tools))
    assert "[destructive]" not in response.text


def test_tool_without_params_renders_none():
    tools = [row("hr", "ping", "health check")]
    response = search(["health"], make_ctx(tools))
    assert "params: none" in response.text


def test_empty_config_signpost_says_not_configured():
    response = search(["anything"], make_ctx([], live=[], unavailable_count=0))
    assert response.kind == "signpost"
    assert "No upstream services are configured" in response.text
    assert "0 configured" not in response.text


def test_empty_config_empty_keywords_says_not_configured():
    response = search([], make_ctx([], live=[], unavailable_count=0))
    assert response.kind == "empty_keywords"
    assert "No upstream services are configured" in response.text
    assert "0 configured" not in response.text


# ---------- 参数描述渲染（D-34） ----------


def _tool_with_params(properties: dict, required: tuple[str, ...] = ()):
    return [
        row(
            "hr",
            "get_leave",
            "Fetch the leave record",
            input_schema={
                "type": "object",
                "properties": properties,
                "required": list(required),
            },
        )
    ]


def test_param_enum_description_rendered_verbatim():
    enum_desc = "搜索类型 枚举值: 11:沪深京A股;21:基金;22:ETF"
    tools = _tool_with_params(
        {"query_type": {"type": "string", "description": enum_desc}}
    )
    text = search(["leave"], make_ctx(tools)).text
    assert f"  - query_type (string, optional) - {enum_desc}" in text


def test_param_description_folds_whitespace_to_single_line():
    tools = _tool_with_params(
        {"keyword": {"type": "string", "description": "line1\n  line2\t x"}}
    )
    text = search(["leave"], make_ctx(tools)).text
    assert "line1 line2 x" in text
    assert "  - keyword (string, optional) - line1 line2 x" in text


def test_param_description_rendered_in_full_without_truncation():
    description = "a" * 300
    tools = _tool_with_params({"keyword": {"type": "string", "description": description}})
    text = search(["leave"], make_ctx(tools)).text
    assert description in text
    assert "..." not in text


def test_param_description_long_unicode_rendered_in_full():
    description = "中" * 300
    tools = _tool_with_params({"keyword": {"type": "string", "description": description}})
    text = search(["leave"], make_ctx(tools)).text
    assert description in text
    assert "..." not in text


def test_param_without_description_has_no_dash_suffix():
    tools = _tool_with_params({"name": {"type": "string"}})
    lines = search(["leave"], make_ctx(tools)).text.splitlines()
    assert "  - name (string, optional)" in lines
    assert "  - name (string, optional) -" not in lines


def test_required_param_without_description_has_no_optional_or_dash():
    tools = _tool_with_params({"name": {"type": "string"}}, required=("name",))
    lines = search(["leave"], make_ctx(tools)).text.splitlines()
    assert "  - name (string)" in lines


def test_partial_branch_renders_param_descriptions():
    tools = [
        row(
            "hr",
            "alpha_tool",
            "Alpha tool",
            input_schema={
                "type": "object",
                "properties": {
                    "a": {"type": "string", "description": "参数甲说明"},
                },
                "required": [],
            },
        ),
        row(
            "itops",
            "beta_tool",
            "Beta tool",
            input_schema={
                "type": "object",
                "properties": {
                    "b": {"type": "string", "description": "参数乙说明"},
                },
                "required": [],
            },
        ),
    ]
    response = search(["alpha", "beta"], make_ctx(tools))
    assert response.kind == "partial"
    assert "参数甲说明" in response.text
    assert "参数乙说明" in response.text


def test_over_threshold_lists_sample_params():
    tools = [
        row(
            "hr",
            f"leave_{index}",
            "leave tool",
            input_schema={
                "type": "object",
                "properties": {"x": {"type": "string", "description": "参数说明"}},
                "required": [],
            },
        )
        for index in range(3)
    ]
    response = search(["leave"], make_ctx(tools, threshold=2))
    assert response.kind == "over_threshold"
    assert len(response.tools) == 2
    assert response.text.count("params:") == 2
    assert "  - x (string, optional) - 参数说明" in response.text
