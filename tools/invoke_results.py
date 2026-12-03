"""B13 离线共享模块：invoke 结果启发式分类与漏评取用。

不进包（`tools/` 在打包白名单之外）；只读调用日志字段，不接触运行时、
不改变代理行为。`feedback_replay.py` 与 `log_metrics.py` 共用本模块，保证
「同源」不靠两份复制。
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

__all__ = ["MISS_RESULTS", "NESTED_LIST_KEYS", "classify_invoke_result", "unrated_targets"]

# `miss` = empty ∪ error（unknown 单列，不算 miss）。
MISS_RESULTS = frozenset({"empty", "error"})
NESTED_LIST_KEYS = ("list", "rows", "items", "records")


def classify_invoke_result(record: Mapping[str, Any]) -> str:
    """把一条 invoke 的日志响应按上游返回形状判为 data/empty/error/unknown。"""
    if record.get("is_error") is True:
        return "error"
    response = record.get("response")
    if not isinstance(response, str) or response == "":
        return "unknown"
    response_chars = record.get("response_chars")
    if isinstance(response_chars, int) and response_chars > len(response):
        # 调用日志按 4000 字截断；原始更长即说明返回体有内容。
        return "data"
    try:
        payload = json.loads(response)
    except (json.JSONDecodeError, TypeError):
        return "unknown"
    if not isinstance(payload, dict):
        return "unknown"
    if "data" in payload:
        data = payload["data"]
        if data is None or data == [] or data == {}:
            return "empty"
        if isinstance(data, dict):
            for key in NESTED_LIST_KEYS:
                value = data.get(key)
                if isinstance(value, list) and not value:
                    return "empty"
            if data.get("totalCount") == 0:
                return "empty"
    if payload.get("totalCount") == 0:
        return "empty"
    return "data"


def unrated_targets(feedback: Mapping[str, Any], args: Mapping[str, Any]) -> list[str]:
    """取漏评 target：有 `feedback.unrated_targets` 键时直接用，否则离线补算。"""
    stored = feedback.get("unrated_targets")
    if isinstance(stored, list):
        return [item for item in stored if isinstance(item, str)]

    ordered: list[str] = []
    invokes = feedback.get("invokes")
    if isinstance(invokes, list):
        for item in invokes:
            if not isinstance(item, Mapping):
                continue
            target = item.get("target")
            if isinstance(target, str) and target not in ordered:
                ordered.append(target)

    rated: set[str] = set()
    verdicts = args.get("tool_verdicts")
    if isinstance(verdicts, list):
        for entry in verdicts:
            if isinstance(entry, Mapping) and isinstance(entry.get("target"), str):
                rated.add(entry["target"])
    return [target for target in ordered if target not in rated]
