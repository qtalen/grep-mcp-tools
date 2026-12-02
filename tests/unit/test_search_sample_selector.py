"""B12 样品选择器与两个入口接线（TDD：先于实现）。"""

from __future__ import annotations

from grep_mcp_tools.search import _select_sample, search
from tests.unit.search_helpers import make_ctx, row


def targets(response) -> list[str]:
    return [tool.target for tool in response.tools]


# ---------- 纯选择器 ----------


def test_layers_descending_and_reserved_first():
    # A/B 共享双层行；C 只有单层行。限额 3：层 2 的 A/B 行与层 1 的 C 行。
    shared = row("svc", "ab_tool", "alpha beta", line_no=1)
    a_low = row("svc", "a_tool", "alpha", line_no=2)
    c_row = row("svc", "c_tool", "gamma", line_no=3)
    picked = _select_sample([shared, a_low, c_row], ["alpha", "beta", "gamma"], 3)
    assert [tool.name for tool in picked] == ["ab_tool", "c_tool", "a_tool"]


def test_selected_rows_are_grouped_by_layer_not_selection_order():
    # 预取的低层 C 必须排在更高层的 A/B 行之后（输出按层，不按选择顺序）。
    shared = row("svc", "ab_tool", "alpha beta", line_no=1)
    shared2 = row("svc", "ab2_tool", "alpha beta", line_no=2)
    c_row = row("svc", "c_tool", "gamma", line_no=3)
    picked = _select_sample(
        [shared, shared2, c_row], ["alpha", "beta", "gamma"], 3
    )
    assert [tool.name for tool in picked] == ["ab_tool", "ab2_tool", "c_tool"]


def test_coverage_prefetch_skips_covered_keywords():
    # B 已被 A/B 共享行覆盖，不应再占一个保底名额；名额要留给还没露面的 C。
    shared = row("svc", "ab_tool", "alpha beta", line_no=1)
    b_extra = row("svc", "b_tool", "beta", line_no=2)
    c_row = row("svc", "c_tool", "gamma", line_no=3)
    picked = _select_sample([shared, b_extra, c_row], ["alpha", "beta", "gamma"], 2)
    assert [tool.name for tool in picked] == ["ab_tool", "c_tool"]


def test_same_layer_keywords_rotate_not_sequential_fill():
    rows = [
        row("svc", f"a_{index}_tool", "alpha", line_no=index)
        for index in range(1, 9)
    ]
    rows += [
        row("svc", f"b_{index}_tool", "beta", line_no=100 + index)
        for index in range(1, 4)
    ]
    picked = _select_sample(rows, ["alpha", "beta"], 6)
    assert [tool.name for tool in picked] == [
        "a_1_tool",
        "b_1_tool",
        "a_2_tool",
        "b_2_tool",
        "a_3_tool",
        "b_3_tool",
    ]


def test_rotation_family_freshness_scoped_to_keyword():
    rows = [
        row("svc", "fund_nav_history", "历史", line_no=1),
        row("svc", "aaa_nav_latest", "净值", line_no=2),
        row("svc", "fund_nav_x", "净值", line_no=3),
        row("svc", "bbb_nav", "净值", line_no=4),
    ]
    picked = _select_sample(rows, ["历史", "净值"], 3)
    # 历史行与 fund_nav_x 同家族，但历史不命中「净值」，不应把它踢到 bbb_nav。
    assert [tool.name for tool in picked] == [
        "fund_nav_history",
        "aaa_nav_latest",
        "fund_nav_x",
    ]


def test_keyword_rotation_across_families():
    # 一个关键词的候选按家族轮转，不会把同家族行连续塞满。
    rows = [
        row("svc", "leave_a_1", "leave", line_no=1),
        row("svc", "leave_a_2", "leave", line_no=2),
        row("svc", "leave_a_3", "leave", line_no=3),
        row("svc", "leave_b_1", "leave", line_no=4),
        row("svc", "leave_c_1", "leave", line_no=5),
    ]
    picked = _select_sample(rows, ["leave"], 3)
    assert [tool.name for tool in picked] == ["leave_a_1", "leave_b_1", "leave_c_1"]


def test_shared_row_covers_two_keywords_without_duplicate():
    shared = row("svc", "ab_tool", "alpha beta", line_no=1)
    a_only = row("svc", "a_tool", "alpha", line_no=2)
    b_only = row("svc", "b_tool", "beta", line_no=3)
    picked = _select_sample([shared, a_only, b_only], ["alpha", "beta"], 2)
    names = [tool.name for tool in picked]
    assert names[0] == "ab_tool"
    assert len(names) == len(set(names)) == 2


def test_family_freshness_is_scoped_to_keyword():
    # 历史行与净值最佳行同家族；净值仍可取该家族最佳行（家族新鲜度只看命中该词的已露面行）。
    history = row("svc", "fund_nav_history", "历史", line_no=1)
    nav_best = row("svc", "fund_nav_latest", "净值", line_no=2)
    nav_other = row("svc", "fund_other_nav", "净值", line_no=3)
    picked = _select_sample([history, nav_best, nav_other], ["历史", "净值"], 2)
    assert "fund_nav_latest" in [tool.name for tool in picked]
    assert "fund_nav_history" in [tool.name for tool in picked]


def test_field_score_name_beats_description():
    name_hit = row("svc", "alpha_tool", "no keyword here", line_no=1)
    desc_hit = row("svc", "other_tool", "alpha", line_no=2)
    picked = _select_sample([desc_hit, name_hit], ["alpha"], 1)
    assert [tool.name for tool in picked] == ["alpha_tool"]


def test_prefetch_prefers_layer_over_field_score():
    # A 的层 2 行字段分不高，但仍应胜过层 1 的高分行（层大优先）。
    shared = row(
        "svc",
        "zzz_tool",
        "x",
        input_schema={
            "type": "object",
            "properties": {"q": {"type": "string", "description": "alpha beta"}},
        },
        line_no=1,
    )
    a_low = row("svc", "alpha_tool", "alpha", line_no=2)
    gamma = row("svc", "gamma_tool", "gamma", line_no=3)
    picked = _select_sample([shared, a_low, gamma], ["alpha", "beta", "gamma"], 2)
    assert [tool.name for tool in picked] == ["zzz_tool", "gamma_tool"]


def test_single_family_falls_back_to_next_rows():
    rows = [
        row("svc", "same_fam_1", "alpha", line_no=1),
        row("svc", "same_fam_2", "alpha", line_no=2),
        row("svc", "same_fam_3", "alpha", line_no=3),
    ]
    picked = _select_sample(rows, ["alpha"], 2)
    assert [tool.name for tool in picked] == ["same_fam_1", "same_fam_2"]


def test_no_underscore_name_uses_whole_name_as_family():
    rows = [
        row("svc", "alpha", "alpha", line_no=1),
        row("svc", "beta", "alpha", line_no=2),
    ]
    picked = _select_sample(rows, ["alpha"], 2)
    assert [tool.name for tool in picked] == ["alpha", "beta"]


def test_selector_is_deterministic():
    rows = [
        row("svc", f"tool_{index}", "alpha", line_no=index)
        for index in range(1, 8)
    ]
    first = [tool.name for tool in _select_sample(rows, ["alpha"], 4)]
    second = [tool.name for tool in _select_sample(list(reversed(rows)), ["alpha"], 4)]
    assert first == second


def test_limit_zero_returns_empty():
    assert _select_sample([row("svc", "alpha_tool", "alpha")], ["alpha"], 0) == []


# ---------- search() 接线 ----------


def test_over_threshold_uses_selector_not_position_order():
    rows = [
        row("svc", "leave_a_1", "leave", line_no=1),
        row("svc", "leave_a_2", "leave", line_no=2),
        row("svc", "leave_b_1", "leave", line_no=3),
        row("svc", "leave_c_1", "leave", line_no=4),
    ]
    response = search(["leave"], make_ctx(rows, threshold=2, fallback_sample_size=10))
    assert response.kind == "over_threshold"
    assert targets(response) == ["svc__leave_a_1", "svc__leave_b_1"]
    assert "Too many matches: 4 tools match [leave] (threshold: 2)." in response.text
    assert "Showing 2 of 4 — a sample, not the full set." in response.text
    assert "Families:" in response.text


def test_families_line_counts_and_caps():
    rows = [
        row("svc", f"leave_f{family}_{index}", "leave", line_no=family * 2 + index)
        for family in range(10)
        for index in range(2)
    ]
    response = search(
        ["leave"], make_ctx(rows, threshold=3, fallback_sample_size=3)
    )
    families = next(
        line for line in response.text.splitlines() if line.startswith("Families:")
    )
    assert families == (
        "Families: svc__leave_f0 ×2, svc__leave_f1 ×2, svc__leave_f2 ×2, "
        "svc__leave_f3 ×2, svc__leave_f4 ×2, svc__leave_f5 ×2, "
        "svc__leave_f6 ×2, svc__leave_f7 ×2, ..."
    )


def test_families_line_orders_by_count_then_name():
    rows = [
        row("svc", f"zeta_leave_{index}", "leave", line_no=index) for index in range(1, 4)
    ]
    rows += [
        row("svc", f"beta_leave_{index}", "leave", line_no=10 + index)
        for index in (1, 2)
    ]
    rows += [
        row("svc", f"alpha_leave_{index}", "leave", line_no=20 + index)
        for index in (1, 2)
    ]
    response = search(
        ["leave"], make_ctx(rows, threshold=3, fallback_sample_size=3)
    )
    families = next(
        line for line in response.text.splitlines() if line.startswith("Families:")
    )
    assert families == (
        "Families: svc__zeta_leave ×3, svc__alpha_leave ×2, svc__beta_leave ×2"
    )


def test_partial_truncation_fills_every_keyword():
    rows = [
        row("svc", f"history_{index}", "历史", line_no=index)
        for index in range(1, 25)
    ]
    rows += [
        row("svc", f"nav_{index}", "基金净值", line_no=100 + index)
        for index in range(1, 4)
    ]
    response = search(
        ["基金净值", "历史"], make_ctx(rows, threshold=1000, fallback_sample_size=10)
    )
    assert response.kind == "partial"
    assert "Showing 10 of 27 tools matching at least one keyword, spread across keywords (best first)." in response.text
    nav_targets = [target for target in targets(response) if "nav_" in target]
    assert len(nav_targets) == 3


# ---------- 未截断快照（改 _render_partial 前采集） ----------


def test_untruncated_partial_text_is_byte_identical():
    rows = [
        row("svc", "alpha_tool", "Alpha tool", line_no=1),
        row("svc", "beta_tool", "Beta tool", line_no=2),
    ]
    response = search(["alpha", "beta"], make_ctx(rows))
    assert response.text == (
        "Partial match: no tool matched all keywords [alpha, beta]. "
        "Showing 2 of 2 tools matching at least one keyword, "
        "sorted by match count (best first).\n"
        "Keyword hits: alpha=1, beta=1\n\n"
        "svc__alpha_tool - Alpha tool\n  params: none\n\n"
        "svc__beta_tool - Beta tool\n  params: none"
    )


def test_untruncated_partial_with_loose_text_is_byte_identical():
    rows = [row("svc", "concept_tool", "概念", line_no=1)]
    response = search(["概念板块", "成分股"], make_ctx(rows))
    assert response.text == (
        "Partial match: no tool matched all keywords [概念板块, 成分股]. "
        "Showing 0 of 0 tools matching at least one keyword, "
        "plus 1 loose fragment match, sorted by match count (best first).\n"
        "Keyword hits: 概念板块=0, 成分股=0\n\n"
        "svc__concept_tool - 概念 [loose]\n  params: none"
    )
