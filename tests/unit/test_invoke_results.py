"""B13 共享模块单测：invoke 结果分类与漏评取用（TDD：先于实现）。

脚本不进包，用 importlib 按路径加载。
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TOOLS = REPO / "tools"
SCRIPT = TOOLS / "invoke_results.py"


def load_module():
    if str(TOOLS) not in sys.path:
        sys.path.insert(0, str(TOOLS))
    spec = importlib.util.spec_from_file_location("invoke_results", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules["invoke_results"] = module
    spec.loader.exec_module(module)
    return module


def record(
    response: str | None = "",
    *,
    response_chars: int | None = None,
    is_error: bool = False,
) -> dict:
    chars = len(response) if response_chars is None and isinstance(response, str) else response_chars
    return {
        "response": response,
        "response_chars": chars,
        "is_error": is_error,
    }


def test_empty_data_list_is_empty() -> None:
    module = load_module()
    assert module.classify_invoke_result(record('{"code": 0, "data": []}')) == "empty"


def test_truncated_response_is_data() -> None:
    module = load_module()
    body = '{"code": 0, "data": []}'
    assert (
        module.classify_invoke_result(record(body, response_chars=5000)) == "data"
    )


def test_non_json_is_unknown() -> None:
    module = load_module()
    assert module.classify_invoke_result(record("not-json")) == "unknown"


def test_empty_response_is_unknown() -> None:
    module = load_module()
    assert module.classify_invoke_result(record("")) == "unknown"
    assert module.classify_invoke_result(record(None)) == "unknown"


def test_top_level_array_is_unknown() -> None:
    module = load_module()
    assert module.classify_invoke_result(record("[]")) == "unknown"


def test_is_error_wins() -> None:
    module = load_module()
    assert (
        module.classify_invoke_result(
            record('{"code": 0, "data": [{"a": 1}]}', is_error=True)
        )
        == "error"
    )


def test_nested_empty_list_is_empty() -> None:
    module = load_module()
    body = '{"code": 0, "data": {"list": [], "totalCount": 5}}'
    assert module.classify_invoke_result(record(body)) == "empty"


def test_nested_total_count_zero_is_empty() -> None:
    module = load_module()
    body = '{"code": 0, "data": {"rows": [{"a": 1}], "totalCount": 0}}'
    assert module.classify_invoke_result(record(body)) == "empty"


def test_top_level_total_count_zero_is_empty() -> None:
    module = load_module()
    assert module.classify_invoke_result(record('{"code": 0, "totalCount": 0}')) == "empty"


def test_non_empty_data_is_data() -> None:
    module = load_module()
    assert (
        module.classify_invoke_result(record('{"code": 0, "data": [{"a": 1}]}'))
        == "data"
    )
    assert (
        module.classify_invoke_result(record('{"code": 0, "data": "ok"}')) == "data"
    )


def test_unrated_uses_stored_field_when_present() -> None:
    module = load_module()
    feedback = {
        "invokes": [
            {"seq": 1, "target": "svc__a"},
            {"seq": 2, "target": "svc__b"},
        ],
        "unrated_targets": ["svc__b"],
    }
    args = {"tool_verdicts": [{"target": "svc__a", "verdict": "useful"}]}

    assert module.unrated_targets(feedback, args) == ["svc__b"]


def test_unrated_falls_back_to_invokes_minus_verdicts() -> None:
    module = load_module()
    feedback = {
        "invokes": [
            {"seq": 1, "target": "svc__c"},
            {"seq": 2, "target": "svc__b"},
            {"seq": 3, "target": "svc__c"},
            {"seq": 4, "target": "svc__a"},
        ]
    }
    args = {"tool_verdicts": [{"target": "svc__a", "verdict": "useful"}]}

    assert module.unrated_targets(feedback, args) == ["svc__c", "svc__b"]


def test_unrated_bad_stored_type_falls_back() -> None:
    module = load_module()
    feedback = {
        "invokes": [{"seq": 1, "target": "svc__a"}],
        "unrated_targets": "oops",
    }

    assert module.unrated_targets(feedback, {}) == ["svc__a"]


def test_unrated_without_invokes_is_empty() -> None:
    module = load_module()
    assert module.unrated_targets({}, {}) == []
