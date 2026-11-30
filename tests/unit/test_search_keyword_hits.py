"""D-39 partial 逐关键词命中数单测（TDD：先于实现）。

契约来源：docs/design/architecture.md『partial 逐关键词命中数（D-39）』与
openspec/changes/partial-keyword-hits/specs/tool-search/spec.md。
"""

from __future__ import annotations

from grep_mcp_tools.search import search
from tests.unit.search_helpers import make_ctx, row


def _keyword_hits_line(text: str) -> str:
    """取 header 之后的那一行（逐关键词命中数行）。"""
    return text.splitlines()[1]


# ---------- 1.1 红灯用例 ----------


def test_single_keyword_noise_reports_per_keyword_counts():
    # 3 个工具含"基金"，没有工具含"档案"：单词噪声场景。
    tools = [
        row("s", "fund_a", "基金 数据", line_no=1),
        row("s", "fund_b", "基金 列表", line_no=2),
        row("s", "fund_c", "基金 净值", line_no=3),
    ]
    response = search(["基金", "档案"], make_ctx(tools))

    assert response.kind == "partial"
    lines = response.text.splitlines()
    # header 不再以冒号引出列表，以句号结尾。
    assert lines[0].endswith(".")
    assert lines[1] == "Keyword hits: 基金=3, 档案=0"
    # 该行之后空行，再是工具条目。
    assert lines[2] == ""
    assert lines[3].startswith("s__fund_a")


def test_tool_matching_two_keywords_counts_once_per_keyword():
    # AND=0（没有工具同时命中三词），但 two_of 命中 kubernetes + deploy。
    tools = [
        row("s", "two_of", "kubernetes deploy guide", line_no=1),
        row("s", "deploy_only", "deploy guide", line_no=2),
    ]
    response = search(["kubernetes", "deploy", "helm"], make_ctx(tools))

    assert response.kind == "partial"
    # 各词计数之和（1+2）可以大于工具总数 2：计数按词独立累计。
    assert response.total_matches == 2
    assert _keyword_hits_line(response.text) == (
        "Keyword hits: kubernetes=1, deploy=2, helm=0"
    )


def test_counts_cover_full_exact_set_not_sample():
    # 15 个工具命中 deploy；kubernetes 零命中保证 AND=0。
    tools = [row("s", f"d_{i}", "deploy guide", line_no=i + 1) for i in range(15)]
    response = search(
        ["kubernetes", "deploy"], make_ctx(tools, fallback_sample_size=10)
    )

    assert response.kind == "partial"
    assert response.total_matches == 15
    assert len(response.tools) == 10  # 样品仍只出 10 条
    assert _keyword_hits_line(response.text) == (
        "Keyword hits: kubernetes=0, deploy=15"
    )


def test_loose_only_hits_report_all_zero():
    # 整串全零，只有拆词片段（板块）命中。
    tools = [row("s", "board", "上市板块信息", line_no=1)]
    response = search(["概念板块", "成分股"], make_ctx(tools))

    assert response.kind == "partial"
    lines = response.text.splitlines()
    assert lines[0].endswith(".")
    assert lines[1] == "Keyword hits: 概念板块=0, 成分股=0"
    assert any(line.endswith("[loose]") and "board" in line for line in lines)


def test_loose_fragment_hits_do_not_count_toward_keyword_hits():
    # exact 工具命中"成分股"；loose 工具只含片段"概念"/"板块"。
    tools = [
        row("s", "exact", "成分股 信息", line_no=1),
        row("s", "loose_a", "概念 说明", line_no=2),
        row("s", "loose_b", "上市板块", line_no=3),
    ]
    response = search(["概念板块", "成分股"], make_ctx(tools))

    assert response.kind == "partial"
    # 计数只认整串：片段命中不把 概念板块 从 0 抬起来。
    assert _keyword_hits_line(response.text) == (
        "Keyword hits: 概念板块=0, 成分股=1"
    )
    loose_lines = [
        line for line in response.text.splitlines() if line.endswith("[loose]")
    ]
    assert any("loose_a" in line for line in loose_lines)
    assert any("loose_b" in line for line in loose_lines)


def test_keywords_normalized_deduped_and_in_header_order():
    # 索引行用大写，钉住匹配侧的大小写不敏感（与关键词侧归一化各管一段）。
    tools = [row("s", "fund_info", "FUND DATA", line_no=1)]
    response = search(["Fund", "fund ", "档案"], make_ctx(tools))

    assert response.kind == "partial"
    assert response.text.startswith(
        "Partial match: no tool matched all keywords [fund, 档案]."
    )
    assert _keyword_hits_line(response.text) == "Keyword hits: fund=1, 档案=0"


# ---------- 1.2 其他分支回归守卫（改前改后都应绿） ----------


def test_matches_branch_has_no_keyword_hits_line():
    tools = [row("s", "leave_tool", "leave balance", line_no=1)]
    response = search(["leave"], make_ctx(tools))

    assert response.kind == "matches"
    assert response.text.startswith("1 tool(s) matched [leave]:")
    assert "Keyword hits:" not in response.text


def test_over_threshold_branch_has_no_keyword_hits_line():
    tools = [row("s", f"t_{i}", "region report", line_no=i + 1) for i in range(4)]
    response = search(["region"], make_ctx(tools, threshold=3))

    assert response.kind == "over_threshold"
    assert "Keyword hits:" not in response.text


def test_signpost_branch_has_no_keyword_hits_line():
    response = search(["nothinghere"], make_ctx([]))

    assert response.kind == "signpost"
    assert "Keyword hits:" not in response.text


def test_empty_keywords_branch_has_no_keyword_hits_line():
    response = search(["", " "], make_ctx([]))

    assert response.kind == "empty_keywords"
    assert "Keyword hits:" not in response.text
