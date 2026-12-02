"""产品文案回归：触发文案与搜索提示不得复活 e2e 夹具示例（B07）。

词边界扫描，避免误伤 `search` 等普通单词。
"""

from __future__ import annotations

import re

from grep_mcp_tools.feedback import (
    FEEDBACK_INSTRUCTIONS,
    POINTER_TEXT,
    REPORT_DESCRIPTION,
    REPORT_PARAM_DESCRIPTIONS,
)
from grep_mcp_tools.search import search
from grep_mcp_tools.server import SEARCH_TRIGGER_TEXT
from tests.unit.search_helpers import make_ctx, row

FIXTURE_WORDS = (
    "hr",
    "leave",
    "itops",
    "audit",
    "fleet_gen",
    "docs",
    "records",
    "operations",
    "deployments",
    "tickets",
    "reports",
)


def assert_no_fixture_words(text: str) -> None:
    for word in FIXTURE_WORDS:
        assert not re.search(rf"\b{re.escape(word)}\b", text, re.IGNORECASE), (
            f"fixture word {word!r} leaked into product text: {text!r}"
        )


def test_trigger_text_is_domain_neutral_but_keeps_behavior() -> None:
    assert_no_fixture_words(SEARCH_TRIGGER_TEXT)
    lowered = SEARCH_TRIGGER_TEXT.lower()
    assert "call this first" in lowered
    assert "keywords" in lowered
    assert "partial match" in lowered
    assert "service name" in lowered
    assert "invoke_this_tool" in SEARCH_TRIGGER_TEXT
    assert "destructive" in lowered


def test_over_threshold_hint_has_no_fixture_examples() -> None:
    tools = [
        row("alpha", "region_one", "region tool"),
        row("alpha", "region_two", "region tool"),
    ]
    response = search(["region"], make_ctx(tools, threshold=1))
    assert response.kind == "over_threshold"
    assert "Narrow the search" in response.text
    assert "connected service name" in response.text
    assert_no_fixture_words(response.text)


def test_signpost_hint_has_no_fixture_examples() -> None:
    response = search(["zzz-no-match"], make_ctx([], live=[("alpha", 2)]))
    assert response.kind == "signpost"
    assert "connected service name" in response.text
    assert_no_fixture_words(response.text)


def test_empty_keywords_usage_has_no_fixture_examples() -> None:
    response = search([], make_ctx([], live=[("alpha", 2)]))
    assert response.kind == "empty_keywords"
    assert 'Usage: search_mcp_tool(keywords: ["keyword1", "keyword2"])' in response.text
    assert_no_fixture_words(response.text)


def test_feedback_copy_has_no_fixture_examples() -> None:
    """B10：第四工具文案与指路句同样必须领域中立。"""
    assert_no_fixture_words(REPORT_DESCRIPTION)
    assert_no_fixture_words(POINTER_TEXT)
    assert_no_fixture_words(FEEDBACK_INSTRUCTIONS)
    for name, text in REPORT_PARAM_DESCRIPTIONS.items():
        assert text, f"missing description for {name}"
        assert_no_fixture_words(text)
