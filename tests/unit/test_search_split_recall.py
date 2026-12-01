"""B09 拆词召回补充层单测（TDD：先于实现）。

契约来源：docs/design/architecture.md『拆词补充层（D-36）』与
openspec/changes/b09-split-keyword-recall/specs/tool-search/spec.md。
"""

from __future__ import annotations

from grep_mcp_tools.search import _split_keyword, _split_keywords, search
from tests.unit.search_helpers import make_ctx, row


# ---------- 拆词纯函数 ----------


def test_split_cjk_compound_uses_bigrams():
    assert _split_keyword("概念板块") == ("概念", "念板", "板块")


def test_split_cjk_three_chars_uses_bigrams():
    assert _split_keyword("成分股") == ("成分", "分股")


def test_split_cjk_two_chars_not_split():
    assert _split_keyword("基金") == ()


def test_split_single_char_dropped():
    assert _split_keyword("中") == ()


def test_split_ascii_boundaries_and_camel_case():
    assert _split_keyword("fund_code") == ("fund", "code")
    assert _split_keyword("fund-code") == ("fund", "code")
    assert _split_keyword("fund.code") == ("fund", "code")
    assert _split_keyword("fund/code") == ("fund", "code")
    assert _split_keyword("fundCode") == ("fund", "Code")
    assert _split_keyword("fund code") == ("fund", "code")


def test_split_ascii_whole_word_is_not_a_fragment():
    assert _split_keyword("search") == ()
    assert _split_keyword("ABC") == ()
    assert _split_keyword("q" * 4000) == ()


def test_split_camel_case_cuts_before_upper_after_digits():
    assert _split_keyword("sha256Hash") == ("sha256", "Hash")


def test_split_cjk_range_endpoints():
    # U+4E00 与 U+9FFF 都在范围内；紧邻区外（U+4DFF）只作边界。
    assert _split_keyword("\u4e00\u4e01\u4e02") == ("\u4e00\u4e01", "\u4e01\u4e02")
    assert _split_keyword("\u9ffd\u9ffe\u9fff") == ("\u9ffd\u9ffe", "\u9ffe\u9fff")
    assert _split_keyword("\u4dff\u4e00\u4e01") == ("\u4e00\u4e01",)
    # 范围两端相邻仍视为连续 CJK 段。
    assert _split_keyword("\u9fff\u4e00\u4e01") == ("\u9fff\u4e00", "\u4e00\u4e01")


def test_split_cjk_five_chars_produces_four_bigrams():
    assert _split_keyword("概念板块轮") == ("概念", "念板", "板块", "块轮")


def test_split_mixed_splits_contiguous_runs():
    # 先按 CJK/ASCII 连续段切分，各段套各自规则（"概念"长度 2 保留整段）。
    assert _split_keyword("概念board") == ("概念", "board")
    assert _split_keyword("概念-板块") == ("概念", "板块")


def test_split_non_cjk_ascii_chars_are_boundaries_only():
    assert _split_keyword("🚀") == ()
    assert _split_keyword("概念🚀板块") == ("概念", "板块")


def test_split_keywords_merges_and_dedupes_across_keywords():
    assert _split_keywords(["概念板块", "概念"]) == ("概念", "念板", "板块")


def test_split_keywords_empty_and_single_chars():
    assert _split_keywords([]) == ()
    assert _split_keywords(["a", "🚀"]) == ()


# ---------- 补充池与排序 ----------


def _tools():
    return [
        row("s", "concept_hold", "持有该概念的基金列表", line_no=1),
        row("s", "etf_constituent", "ETF 成分股信息", line_no=2),
        row("s", "stock_board", "上市板块信息", line_no=3),
        row("s", "unrelated", "无关内容", line_no=4),
    ]


def test_fragment_supplement_is_appended_after_exact_hits():
    response = search(["概念板块", "成分股"], make_ctx(_tools()))

    assert response.kind == "partial"
    # 整串 OR 只命中 etf_constituent；概念/板块经片段补充。
    assert [t.name for t in response.tools] == [
        "etf_constituent",
        "concept_hold",
        "stock_board",
    ]
    # B10：loose 条目单列，供日志 loose_targets 与 shown_by 标记使用。
    assert [t.name for t in response.loose_tools] == ["concept_hold", "stock_board"]
    assert response.total_matches == 1  # 维持整串命中总数口径
    lines = response.text.splitlines()
    assert any(line.endswith("[loose]") and "concept_hold" in line for line in lines)
    assert any(line.endswith("[loose]") and "stock_board" in line for line in lines)
    assert not any(line.endswith("[loose]") and "etf_constituent" in line for line in lines)


def test_loose_tools_empty_on_plain_matches():
    response = search(["unrelated"], make_ctx(_tools()))

    assert response.kind == "matches"
    assert response.loose_tools == ()


def test_fragment_supplement_is_ordered_by_fragment_hit_count():
    tools = [
        row("s", "one_frag", "概念", line_no=1),
        row("s", "two_frags", "概念 板块", line_no=2),
        row("s", "exact", "成分股", line_no=3),
    ]
    response = search(["概念板块", "成分股"], make_ctx(tools))
    assert [t.name for t in response.tools] == ["exact", "two_frags", "one_frag"]


def test_fragment_only_hits_return_partial_not_signpost():
    tools = [row("s", "concept_hold", "持有该概念的基金列表", line_no=1)]
    response = search(["概念板块"], make_ctx(tools))
    assert response.kind == "partial"
    assert [t.name for t in response.tools] == ["concept_hold"]
    assert response.total_matches == 0


def test_string_full_set_is_excluded_from_supplement():
    # 12 个工具整串命中"概念"，样品上限 10：被裁掉的 2 个含"概念"片段，
    # 但已在整串命中全集中，不得以 loose 回流补充池。
    tools = [row("s", f"concept_{i}", "概念", line_no=i) for i in range(1, 13)]
    response = search(["概念板块", "概念"], make_ctx(tools, fallback_sample_size=10))
    assert response.kind == "partial"
    assert len(response.tools) == 10
    assert all("[loose]" not in line for line in response.text.splitlines())
    assert response.total_matches == 12


def test_sample_cap_applies_to_exact_plus_supplement():
    tools = [row("s", "exact", "成分股", line_no=1)]
    tools += [row("s", f"loose_{i}", "概念", line_no=i + 1) for i in range(1, 20)]
    response = search(["概念板块", "成分股"], make_ctx(tools, fallback_sample_size=10))
    assert len(response.tools) == 10
    assert response.tools[0].name == "exact"


def test_header_reports_loose_count_only_when_present():
    loose = search(["概念板块"], make_ctx([row("s", "c", "概念", line_no=1)]))
    assert "loose fragment" in loose.text

    exact_only = search(
        ["leave"],
        make_ctx([row("s", "leave", "leave request", line_no=1)]),
    )
    assert exact_only.kind == "matches"
    assert "loose" not in exact_only.text

    partial_no_loose = search(
        ["leave", "ticket"],
        make_ctx([row("s", "leave", "leave", line_no=1)]),
    )
    assert partial_no_loose.kind == "partial"
    assert "loose" not in partial_no_loose.text


def test_loose_marker_not_pasted_into_target():
    response = search(["概念板块"], make_ctx([row("s", "c", "概念", line_no=1)]))
    for line in response.text.splitlines():
        if "[loose]" in line:
            assert line.endswith("[loose]")
            assert line.startswith("s__c - ")
            assert "s__c[loose]" not in line


# ---------- 既有分支不受影响 ----------


def test_and_matches_unchanged():
    tools = [row("s", "both", "概念 板块", line_no=1)]
    response = search(["概念", "板块"], make_ctx(tools))
    assert response.kind == "matches"
    assert response.tools[0].name == "both"


def test_over_threshold_still_counts_only_and_hits():
    tools = [row("s", f"t{i}", "概念 板块", line_no=i) for i in range(1, 4)]
    response = search(["概念", "板块"], make_ctx(tools, threshold=2))
    assert response.kind == "over_threshold"
    assert response.total_matches == 3


def test_dual_zero_still_signposts():
    # 单段 ASCII 关键词拆不出片段（等于整串），双零仍走路标。
    response = search(["zzzz"], make_ctx([row("s", "x", "无关", line_no=1)]))
    assert response.kind == "signpost"


def test_supplement_ordering_is_deterministic():
    tools = [
        row("s", "b_one", "概念", line_no=2),
        row("s", "a_two", "概念 板块", line_no=1),
        row("s", "c_one", "板块", line_no=3),
    ]
    first = search(["概念板块"], make_ctx(tools))
    second = search(["概念板块"], make_ctx(tools))
    assert [t.name for t in first.tools] == [t.name for t in second.tools]
    assert first.text == second.text
