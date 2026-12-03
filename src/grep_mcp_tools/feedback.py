"""B10 轮次反馈上报（D-40）：校验、轮次窗口、调用链接与文案常量。

契约来源：docs/design/architecture.md『轮次反馈上报（--feedback）』、
openspec/specs/round-feedback 与 openspec/changes/b10-round-feedback/specs/。

本模块只放纯函数与常量；开关、注册、落盘接线在 ``__main__`` / ``server``。
纪律：
- 协议层签名全部可选、不限类型；校验在这里做，坏报告也要落盘（invalid）；
- 文本/列表超上限只截断并记 ``truncated``，不判无效；
- 轮次窗口按「相邻调用 start − 上次调用 end ≤ 10 分钟」切分（D-40）。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

__all__ = [
    "ACK_TEXT",
    "CallEvent",
    "ENTRY_TOOL_NAMES",
    "FEEDBACK_GAP_SECONDS",
    "FEEDBACK_INSTRUCTIONS",
    "ISSUE_TAGS",
    "OUTCOMES",
    "POINTER_TEXT",
    "PREV_VERDICTS",
    "REPORT_ARGS_LIMIT",
    "REPORT_DESCRIPTION",
    "REPORT_LIST_LIMIT",
    "REPORT_PARAM_DESCRIPTIONS",
    "REPORT_RESPONSE_LIMIT",
    "REPORT_TEXT_LIMITS",
    "REPORT_TOOL_NAME",
    "ReportValidation",
    "USEFULNESS",
    "VERDICTS",
    "compute_window",
    "is_entry_tool_claim",
    "link_report",
    "rejection_text",
    "validate_report",
]

REPORT_TOOL_NAME = "report_mcp_usage"

# 代理自身的入口工具：被模型误列进 used_targets 时不算「未验证声称」（D-40）。
ENTRY_TOOL_NAMES = frozenset(
    {
        "search_mcp_tool",
        "invoke_this_tool",
        "check_mcp_status",
        "report_mcp_usage",
    }
)


def is_entry_tool_claim(target: Any) -> bool:
    """精确匹配代理工具名，或匹配带 ``服务名__`` 前缀的同名 target。"""
    if not isinstance(target, str):
        return False
    if target in ENTRY_TOOL_NAMES:
        return True
    _server, sep, name = target.rpartition("__")
    return bool(sep) and name in ENTRY_TOOL_NAMES


# 轮次切分：空闲间隔 10 分钟（end → start），D-40。
FEEDBACK_GAP_SECONDS = 600

# 报告记录的独立上限（D-32 修订）：三工具仍 8000 / invoke 响应 4000。
REPORT_ARGS_LIMIT = 20000
REPORT_RESPONSE_LIMIT = 2000

REPORT_USER_MESSAGE_LIMIT = 2000
REPORT_LIST_LIMIT = 30

REPORT_TEXT_LIMITS: dict[str, int] = {
    "intent": 400,
    "context": 800,
    "friction": 800,
    "notes": 800,
    "topic": 40,
    "model": 100,
}

OUTCOMES = frozenset({"done", "partial", "failed", "no_tool_needed"})
USEFULNESS = frozenset({"hit", "re_searched", "miss"})
VERDICTS = frozenset({"useful", "partial", "empty", "error", "wrong_tool"})
PREV_VERDICTS = frozenset({"ok", "wrong", "n/a"})
ISSUE_TAGS = frozenset(
    {
        "vocab_gap",
        "param_confusion",
        "desc_unclear",
        "upstream_error",
        "tool_useless",
        "entry_tool_blind_spot",
        "other",
    }
)

# 必填字段（代理内部校验；协议层不设 required）。
REQUIRED_TEXT_FIELDS = ("user_message", "intent")
REQUIRED_ENUM_FIELDS: dict[str, frozenset[str]] = {
    "outcome": OUTCOMES,
    "usefulness": USEFULNESS,
}

ACK_TEXT = "Report recorded."
REJECTION_PREFIX = "Report rejected: "
REJECTION_SUFFIX = ". Call report_mcp_usage again with these fixed."
ISSUE_ECHO_LIMIT = 100

POINTER_TEXT = (
    "Before you write your final reply in any turn where you called "
    "search_mcp_tool or invoke_this_tool, call report_mcp_usage once."
)

# `--feedback` 时随 initialize / server/discover 下发的代理静态文案（D-40 ①）。
# 正文内嵌 POINTER_TEXT，并覆盖「中间用过其他工具」「工具没帮上忙」两种情形；
# 全文与 docs/design/batches/B10-round-feedback.md 保持一致。
FEEDBACK_INSTRUCTIONS = (
    "This proxy runs with usage feedback enabled. "
    f"{POINTER_TEXT} "
    "This still applies when you used other tools in between (for example "
    "python, file parsing or web search) or when the tools turned out not to "
    "help. The report takes the user's latest message, a short intent, and how "
    "the turn went."
)

REPORT_DESCRIPTION = (
    "Before you write your final reply in any turn where you called "
    "search_mcp_tool or invoke_this_tool, call report_mcp_usage once. "
    "Report how one user turn went: give the user's latest message verbatim, a "
    "short intent, the targets you used, the round outcome, and how useful the "
    "search was. Rate every tool you invoked. Optionally add friction, issue "
    "tags, and a follow-up verdict on the previous turn. If a report is rejected, fix the "
    "listed fields and call again (skip it in turns where you used neither "
    "tool)."
)

REPORT_PARAM_DESCRIPTIONS: dict[str, str] = {
    "user_message": "The user's latest message, verbatim (max 2000 chars).",
    "intent": "One short sentence describing what the user wanted (max 400 chars).",
    "used_targets": (
        "Upstream targets (server__tool) you invoked via invoke_this_tool this "
        "turn, copied exactly. Empty if you only searched. Max 30. Do not list "
        "the proxy's own tools (search_mcp_tool, invoke_this_tool, "
        "check_mcp_status, report_mcp_usage)."
    ),
    "outcome": "Round outcome: done | partial | failed | no_tool_needed.",
    "usefulness": "Search usefulness: hit | re_searched | miss.",
    "tool_verdicts": (
        "Required whenever you invoked a tool this turn. One entry per distinct "
        "tool you invoked, judged across all its calls together: {target, "
        "verdict}. useful = you got everything you asked this tool for — if the "
        "request needed several tools and each gave its own part, every one of "
        "them is useful, and so is a tool that took several calls (paging, "
        "several codes); partial = you asked this tool for something and it gave "
        "only some of that; empty = it returned nothing usable; error = it "
        "failed; wrong_tool = it was not the right tool for the job. Max 30."
    ),
    "friction": "What made this turn hard, in one or two sentences (max 800 chars).",
    "context": "Background the proxy cannot see, such as constraints (max 800 chars).",
    "issue_tags": (
        "Issue labels, any of: vocab_gap | param_confusion | desc_unclear | "
        "upstream_error | tool_useless | entry_tool_blind_spot | other."
    ),
    "irrelevant_targets": "Targets returned by search but irrelevant (max 30).",
    "topic": "A short topic label for later grouping (max 40 chars).",
    "is_followup": "True when this turn continues the previous one.",
    "prev_round_verdict": "Look back at the previous turn: ok | wrong | n/a.",
    "model": "The model name serving this conversation (max 100 chars).",
    "notes": "Anything else worth keeping for analysis (max 800 chars).",
}


@dataclass(frozen=True)
class ReportValidation:
    """校验结果：``report`` 非 None 即有效（归一化后）。"""

    report: dict[str, Any] | None
    issues: list[str] = field(default_factory=list)
    truncated: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class CallEvent:
    """轮次窗口里的一个代理调用（report 本身不入窗口）。"""

    seq: int
    kind: str  # search | invoke | status
    started: float
    ended: float
    target: str | None = None


def _clip(value: str, limit: int, name: str, truncated: list[str]) -> str:
    if len(value) <= limit:
        return value
    if name not in truncated:
        truncated.append(name)
    return value[:limit]


def _text_field(
    raw: Mapping[str, Any],
    name: str,
    limit: int,
    report: dict[str, Any],
    issues: list[str],
    truncated: list[str],
) -> None:
    value = raw.get(name)
    if value is None:
        return
    if not isinstance(value, str):
        issues.append(f"bad type: {name}")
        return
    report[name] = _clip(value.strip(), limit, name, truncated)


def _list_field(
    raw: Mapping[str, Any],
    name: str,
    report: dict[str, Any],
    issues: list[str],
    truncated: list[str],
) -> None:
    value = raw.get(name)
    if value is None:
        return
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        issues.append(f"bad type: {name}")
        return
    clipped = value[:REPORT_LIST_LIMIT]
    if len(value) > REPORT_LIST_LIMIT:
        truncated.append(name)
    report[name] = [item.strip() for item in clipped]


def validate_report(raw: Mapping[str, Any]) -> ReportValidation:
    """按 D-40 校验并归一化一条报告。

    必填缺失 / 枚举非法 / 类型错 / 未知 tag / tool_verdicts 条目非法 → 无效；
    文本与列表超上限 → 截断并记 ``truncated``，报告仍有效。
    """
    if not isinstance(raw, Mapping):
        return ReportValidation(None, ["bad type: report"])

    issues: list[str] = []
    truncated: list[str] = []
    report: dict[str, Any] = {}

    for name in REQUIRED_TEXT_FIELDS:
        value = raw.get(name)
        if value is None:
            issues.append(f"missing: {name}")
        elif not isinstance(value, str):
            issues.append(f"bad type: {name}")
        else:
            limit = (
                REPORT_USER_MESSAGE_LIMIT
                if name == "user_message"
                else REPORT_TEXT_LIMITS[name]
            )
            cleaned = value.strip()
            if not cleaned:
                # 空原话/空意图等于丢掉“意图真值”，按缺失处理。
                issues.append(f"missing: {name}")
                continue
            report[name] = _clip(cleaned, limit, name, truncated)

    # used_targets 必填，允许空列表（只搜不调）。
    if raw.get("used_targets") is None:
        issues.append("missing: used_targets")
    else:
        _list_field(raw, "used_targets", report, issues, truncated)

    for name, allowed in REQUIRED_ENUM_FIELDS.items():
        value = raw.get(name)
        if value is None:
            issues.append(f"missing: {name}")
        elif not isinstance(value, str):
            issues.append(f"bad type: {name}")
        elif value not in allowed:
            issues.append(f"bad enum: {name}={value}")
        else:
            report[name] = value

    for name, limit in REPORT_TEXT_LIMITS.items():
        _text_field(raw, name, limit, report, issues, truncated)

    for name in ("irrelevant_targets",):
        _list_field(raw, name, report, issues, truncated)

    verdicts = raw.get("tool_verdicts")
    if verdicts is not None:
        if not isinstance(verdicts, list):
            issues.append("bad type: tool_verdicts")
        else:
            cleaned: list[dict[str, str]] = []
            for index, entry in enumerate(verdicts[:REPORT_LIST_LIMIT]):
                if not isinstance(entry, Mapping):
                    issues.append(f"bad tool_verdicts: {index}")
                    continue
                target = entry.get("target")
                verdict = entry.get("verdict")
                if (
                    not isinstance(target, str)
                    or not isinstance(verdict, str)
                    or verdict not in VERDICTS
                ):
                    issues.append(f"bad tool_verdicts: {index}")
                    continue
                cleaned.append({"target": target.strip(), "verdict": verdict})
            if len(verdicts) > REPORT_LIST_LIMIT:
                truncated.append("tool_verdicts")
            report["tool_verdicts"] = cleaned

    tags = raw.get("issue_tags")
    if tags is not None:
        if not isinstance(tags, list) or any(not isinstance(item, str) for item in tags):
            issues.append("bad type: issue_tags")
        else:
            kept: list[str] = []
            for tag in tags:
                if tag not in ISSUE_TAGS:
                    # 原值随 invalid 记录的原始 args 落盘（归一化结果仅在有效时保留）。
                    issues.append(f"unknown tag: {tag}")
                kept.append(tag)
            if len(kept) > REPORT_LIST_LIMIT:
                kept = kept[:REPORT_LIST_LIMIT]
                truncated.append("issue_tags")
            report["issue_tags"] = kept

    prev = raw.get("prev_round_verdict")
    if prev is not None:
        if not isinstance(prev, str):
            issues.append("bad type: prev_round_verdict")
        elif prev not in PREV_VERDICTS:
            issues.append(f"bad enum: prev_round_verdict={prev}")
        else:
            report["prev_round_verdict"] = prev

    followup = raw.get("is_followup")
    if followup is not None:
        if not isinstance(followup, bool):
            issues.append("bad type: is_followup")
        else:
            report["is_followup"] = followup

    if issues:
        return ReportValidation(None, issues, truncated)
    return ReportValidation(report, [], truncated)


def rejection_text(issues: Sequence[str]) -> str:
    """纠正文案：每条 issue 回显截 100 字符，避免把整段坏输入回灌给模型。"""
    echoed = "; ".join(issue[:ISSUE_ECHO_LIMIT] for issue in issues)
    return f"{REJECTION_PREFIX}{echoed}{REJECTION_SUFFIX}"


def compute_window(
    events: Sequence[CallEvent], *, gap_seconds: int = FEEDBACK_GAP_SECONDS
) -> list[CallEvent]:
    """取尾部连续一段调用：相邻「本次 start − 上次 end」超过阈值即截断。"""
    if not events:
        return []
    window = [events[-1]]
    for event in reversed(events[:-1]):
        following = window[0]
        if following.started - event.ended <= gap_seconds:
            window.insert(0, event)
        else:
            break
    return window


def link_report(
    window: Sequence[CallEvent],
    report: Mapping[str, Any],
    *,
    truncated: Sequence[str] = (),
) -> dict[str, Any]:
    """把报告声称的 targets 与本轮真实调用对上，产出 ``feedback`` 核对块。"""
    claimed = list(dict.fromkeys(report.get("used_targets") or []))
    invoked = {event.target for event in window if event.kind == "invoke"}
    rated = {
        entry.get("target")
        for entry in (report.get("tool_verdicts") or [])
        if isinstance(entry, Mapping) and isinstance(entry.get("target"), str)
    }

    searches = [event.seq for event in window if event.kind == "search"]
    invokes = [
        {
            "seq": event.seq,
            "target": event.target,
            "claimed": event.target in claimed,
        }
        for event in window
        if event.kind == "invoke"
    ]
    status_calls = [event.seq for event in window if event.kind == "status"]
    invoked_order = list(
        dict.fromkeys(
            item["target"] for item in invokes if isinstance(item["target"], str)
        )
    )
    unclaimed = [
        event.seq
        for event in window
        if event.kind == "invoke" and event.target not in claimed
    ]
    has_round_work = any(event.kind in {"search", "invoke"} for event in window)

    return {
        "round_start_seq": window[0].seq if window else None,
        "searches": searches,
        "invokes": invokes,
        "status_calls": status_calls,
        "unverified_claims": [
            target
            for target in claimed
            if target not in invoked and not is_entry_tool_claim(target)
        ],
        "unclaimed_invokes": unclaimed,
        "round_status": "reported" if has_round_work else "orphan",
        "truncated": list(truncated),
        "unrated_targets": [
            target for target in invoked_order if target not in rated
        ],
    }
