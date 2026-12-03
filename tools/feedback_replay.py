"""B10 离线回放：把 call_log.jsonl 切成轮次卡片并出汇总。

不进包（`tools/` 在 pyproject 打包白名单之外）；纯读日志，不启动代理。

用法：
    uv run python tools/feedback_replay.py call_log.jsonl [more.jsonl ...] \
        [--gap-minutes 10] [--annotations call_log.annotations.jsonl] [--out DIR]

轮次切分（与代理内 D-40 一致）：
- `round_status=reported` 的报告关闭一轮，窗口起点取 `feedback.round_start_seq`；
- `invalid` / `orphan` 不关闭轮次；
- 未关闭的调用按空闲间隔（下一次 start − 上一次 end > gap）成段，标 `unreported`。

汇总里的 D-30 归因列由模型自报的 `usefulness` / `outcome` 推导，
是**自报推导、非判分器结论**（批次文档 B10 第 255 行口径）。
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Sequence

from grep_mcp_tools.feedback import (
    FEEDBACK_GAP_SECONDS,
    REPORT_TOOL_NAME,
    VERDICTS,
    is_entry_tool_claim,
)

_TOOLS_DIR = Path(__file__).resolve().parent
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))
from invoke_results import (  # noqa: E402
    MISS_RESULTS,
    classify_invoke_result,
    unrated_targets,
)

DEFAULT_GAP_MINUTES = FEEDBACK_GAP_SECONDS / 60.0
LEGACY_PREFIX = "legacy:"
REPORT_STATUSES = ("reported", "unreported", "orphan", "invalid")
ROUND_STATUSES = ("reported", "unreported")


@dataclass
class Card:
    """一轮（或一段未上报调用 / 一条异常报告）。"""

    status: str
    instance: str | None = None
    client: dict | None = None
    calls: list[dict] = field(default_factory=list)
    report: dict | None = None
    feedback: dict = field(default_factory=dict)
    prev_round_verdict: str | None = None
    annotation: dict | None = None
    is_followup: bool = False
    topic: str | None = None

    @property
    def anchor_seq(self) -> int | None:
        """旁挂注解的键：报告 seq；无报告时取首条调用 seq。"""
        if self.report is not None:
            return self.report.get("seq")
        if self.calls:
            return self.calls[0].get("seq")
        return None

    @property
    def report_args(self) -> dict:
        return _args_dict(self.report or {})

    def label(self) -> str:
        seq = self.anchor_seq
        if self.instance and not self.instance.startswith(LEGACY_PREFIX):
            return f"[{self.status}] {self.instance} seq {seq if seq is not None else '?'}"
        return f"[{self.status}] seq {seq if seq is not None else '?'}"


# ---------- 读入与切分 ----------


def load_records(
    paths: Iterable[str | Path], *, skipped: list[str] | None = None
) -> list[dict]:
    """读多个 JSONL；残行/坏行跳过并计数（append 日志崩溃时可能留半行）。"""
    records: list[dict] = []
    for path in paths:
        text = Path(path).read_text(encoding="utf-8")
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError as exc:
                if skipped is not None:
                    skipped.append(f"{path}: {exc}")
    return records


def split_processes(records: Sequence[dict]) -> list[tuple[str, list[dict]]]:
    """按 `instance` 分组；无 `instance` 的旧记录回退到 `startup` 分界。

    新日志即使多进程行交错，也按实例号正确归组；旧日志保持"同进程记录
    连续"的既有假设，编 `legacy:N` 替身号（首个 startup 前为 `legacy:0`）。
    """
    groups: dict[str, list[dict]] = {}
    order: list[str] = []
    current_legacy: str | None = None
    legacy_n = 0

    def add(key: str, record: dict) -> None:
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(record)

    for record in records:
        instance = record.get("instance")
        if isinstance(instance, str) and instance:
            key = instance
        elif record.get("kind") == "startup":
            legacy_n += 1
            key = f"{LEGACY_PREFIX}{legacy_n}"
            current_legacy = key
        elif current_legacy is not None:
            key = current_legacy
        else:
            key = f"{LEGACY_PREFIX}0"
            current_legacy = key
        add(key, record)

    return [(key, groups[key]) for key in order]


def _call_start(record: dict) -> float:
    ts = datetime.fromisoformat(record["ts"])
    return ts.timestamp() - (record.get("duration_ms") or 0) / 1000.0


def _call_end(record: dict) -> float:
    return datetime.fromisoformat(record["ts"]).timestamp()


def _args_dict(record: dict) -> dict:
    """`args` 被截断时是字符串（B06 契约），回放按空对象处理。"""
    args = record.get("args")
    return args if isinstance(args, dict) else {}


def split_by_idle(calls: Sequence[dict], gap_seconds: float) -> list[list[dict]]:
    """未上报调用按空闲间隔成段（end → start）。"""
    segments: list[list[dict]] = []
    current: list[dict] = []
    previous_end: float | None = None
    for record in calls:
        started = _call_start(record)
        if (
            current
            and previous_end is not None
            and started - previous_end > gap_seconds
        ):
            segments.append(current)
            current = []
        current.append(record)
        previous_end = _call_end(record)
    if current:
        segments.append(current)
    return segments


def _attach_prev_verdict(cards: Sequence[Card], prev: str | None) -> None:
    """`prev_round_verdict` 挂到最近一张真正跑过工具的卡（invalid/orphan 不算一轮）。"""
    if not prev:
        return
    for card in reversed(cards):
        if card.status in ROUND_STATUSES:
            card.prev_round_verdict = prev
            return


def _unreported_cards(
    calls: Sequence[dict],
    gap_seconds: float,
    *,
    instance: str | None,
    client: dict | None,
) -> list[Card]:
    return [
        Card(
            status="unreported",
            instance=instance,
            client=client,
            calls=segment,
        )
        for segment in split_by_idle(calls, gap_seconds)
    ]


def _process_cards(
    process: Sequence[dict], gap_seconds: float, *, instance: str | None
) -> list[Card]:
    client = next(
        (
            record.get("client")
            for record in process
            if record.get("kind") == "session" and record.get("client")
        ),
        None,
    )
    calls = [record for record in process if record.get("kind") == "call"]

    cards: list[Card] = []
    pending: list[dict] = []
    for record in calls:
        if record.get("tool") != REPORT_TOOL_NAME:
            pending.append(record)
            continue
        feedback = dict(record.get("feedback") or {})
        claims = feedback.get("unverified_claims")
        if isinstance(claims, list):
            # 改前日志的入口工具假阳性：读侧与写入侧同源过滤（D-40 校准）。
            feedback["unverified_claims"] = [
                target for target in claims if not is_entry_tool_claim(target)
            ]
        status = feedback.get("round_status") or "invalid"
        args = _args_dict(record)
        # 未校验通过的报告不可信：不带裁决回挂（同轮重报成功会覆盖）。
        prev = None if status == "invalid" else args.get("prev_round_verdict")

        if status == "reported":
            start_seq = feedback.get("round_start_seq")
            if isinstance(start_seq, int):
                before = [call for call in pending if call.get("seq", -1) < start_seq]
                window = [call for call in pending if call.get("seq", -1) >= start_seq]
                cards.extend(
                    _unreported_cards(
                        before,
                        gap_seconds,
                        instance=instance,
                        client=client,
                    )
                )
            else:
                window = pending
            # 先补齐 before 的未上报卡，再挂裁决，避免挂到更早一轮或丢失。
            _attach_prev_verdict(cards, prev)
            cards.append(
                Card(
                    status="reported",
                    instance=instance,
                    client=client,
                    calls=window,
                    report=record,
                    feedback=feedback,
                    is_followup=bool(args.get("is_followup")),
                    topic=args.get("topic") if isinstance(args.get("topic"), str) else None,
                )
            )
            pending = []
        else:
            _attach_prev_verdict(cards, prev)
            cards.append(
                Card(
                    status=status if status in {"invalid", "orphan"} else "invalid",
                    instance=instance,
                    client=client,
                    report=record,
                    feedback=feedback,
                )
            )

    cards.extend(
        _unreported_cards(pending, gap_seconds, instance=instance, client=client)
    )
    # 进程内按 seq 还原时间顺序（未上报段可能由报告前的调用拆出）。
    cards.sort(key=lambda card: card.anchor_seq if card.anchor_seq is not None else -1)
    return cards


def build_cards(
    records: Sequence[dict], gap_seconds: float = FEEDBACK_GAP_SECONDS
) -> list[Card]:
    cards: list[Card] = []
    for instance, process in split_processes(records):
        cards.extend(_process_cards(process, gap_seconds, instance=instance))
    return cards


# ---------- 旁挂注解 ----------


def load_annotations(path: str | Path) -> dict[tuple[Any, Any], dict]:
    annotations: dict[tuple[Any, Any], dict] = {}
    text = Path(path).read_text(encoding="utf-8")
    for line in text.splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        instance = item.get("instance")
        if not instance:
            if item.get("startup_seq") is not None:
                print(
                    "grep-mcp-tools: annotation uses legacy startup_seq; "
                    "use instance (legacy:N for old logs) instead: "
                    f"startup_seq={item.get('startup_seq')} seq={item.get('seq')}",
                    file=sys.stderr,
                )
            continue
        annotations[(instance, item.get("seq"))] = item
    return annotations


def apply_annotations(
    cards: Sequence[Card], annotations: dict[tuple[Any, Any], dict]
) -> None:
    for card in cards:
        item = annotations.get((card.instance, card.anchor_seq))
        if item is not None:
            card.annotation = item


def _effective(card: Card, key: str) -> Any:
    """人工修正优先，其次模型原报。"""
    if card.annotation and key in card.annotation:
        return card.annotation[key]
    return card.report_args.get(key)


# ---------- 汇总 ----------


def _new_verdict_row() -> dict[str, int]:
    return {
        "useful": 0,
        "partial": 0,
        "empty": 0,
        "error": 0,
        "wrong_tool": 0,
        "unrated": 0,
        "is_error": 0,
    }


def _invoke_calls(card: Card) -> list[dict]:
    """卡内 invoke 调用，按 seq 升序。"""
    return sorted(
        [call for call in card.calls if call.get("tool") == "invoke_this_tool"],
        key=lambda call: call.get("seq", 0),
    )


def _call_target(call: dict) -> str | None:
    args = call.get("args")
    if isinstance(args, dict) and isinstance(args.get("target"), str):
        return args["target"]
    return None


def _card_targets(invoke_calls: Sequence[dict]) -> list[str]:
    """target 去重、保留首次出现顺序。"""
    targets: list[str] = []
    for call in invoke_calls:
        target = _call_target(call)
        if target is not None and target not in targets:
            targets.append(target)
    return targets


def _rated_verdicts(card: Card) -> dict[str, str]:
    """reported 卡的自报裁决，同 target 后写覆盖前写（last-wins）。"""
    rated: dict[str, str] = {}
    if card.status != "reported":
        return rated
    for entry in card.report_args.get("tool_verdicts") or []:
        if not isinstance(entry, dict):
            continue
        target = entry.get("target")
        verdict = entry.get("verdict")
        if isinstance(target, str) and isinstance(verdict, str) and verdict in VERDICTS:
            rated[target] = verdict
    return rated


def _switch_reason(verdict: str | None) -> str:
    if verdict == "useful":
        return "another piece"
    if verdict in {"partial", "empty", "error", "wrong_tool"}:
        return "filling a gap"
    return "unrated"


def _is_cross_service(first: str, second: str) -> bool:
    if "__" not in first or "__" not in second:
        return False
    return first.split("__", 1)[0] != second.split("__", 1)[0]


def _switch_events(
    invoke_calls: Sequence[dict],
) -> list[tuple[dict, str, str]]:
    """相邻 invoke 的 target 变化：返回 (前一条调用, 前 target, 新 target)。"""
    events: list[tuple[dict, str, str]] = []
    prev_call: dict | None = None
    prev_target: str | None = None
    for call in invoke_calls:
        target = _call_target(call)
        if target is None:
            continue
        if prev_target is not None and target != prev_target:
            events.append((prev_call, prev_target, target))  # type: ignore[arg-type]
        prev_call = call
        prev_target = target
    return events


_RESULT_LABELS = {
    "data": "after data",
    "empty": "retry after empty",
    "error": "retry after error",
    "unknown": "after unknown",
}


def _same_tool_segments(
    invoke_calls: Sequence[dict],
) -> list[tuple[str, int, Counter[str]]]:
    """同 target 的极大连续段（长度 ≥2）及其结果计数。"""
    segments: list[tuple[str, int, Counter[str]]] = []
    current_target: str | None = None
    current: list[dict] = []

    def flush() -> None:
        if current_target is not None and len(current) >= 2:
            # 按段内每条调用自身的结果计数（用户批准的示例：5 次全 data 为
            # "5 after data"），与汇总 invoke_next_dist 的“前一条”分桶是两回事。
            results: Counter[str] = Counter(
                classify_invoke_result(call) for call in current
            )
            segments.append((current_target, len(current), results))

    for call in invoke_calls:
        target = _call_target(call)
        if target is None or target != current_target:
            flush()
            current_target = target
            current = [] if target is None else [call]
        else:
            current.append(call)
    flush()
    return segments


def _d30_bucket(usefulness: Any, outcome: Any) -> str:
    """批次文档 B10 第 255 行：自报推导，非判分器结论。"""
    if usefulness == "miss":
        return "retrieval_miss"
    if usefulness in {"hit", "re_searched"} and outcome in {"failed", "partial"}:
        return "selection_error"
    return "no_failure"


def _is_suspect(card: Card) -> bool:
    """轮内任一调用（含报告记录自身）开始时另有调用在飞。"""
    if card.report is not None and card.report.get("concurrent") is True:
        return True
    return any(call.get("concurrent") is True for call in card.calls)


def summarize(cards: Sequence[Card]) -> dict[str, Any]:
    counts = Counter(card.status for card in cards)
    searches = 0
    invokes = 0
    verdicts: dict[str, dict[str, int]] = {}
    misses: Counter[str] = Counter()
    d30: Counter[str] = Counter(
        {"retrieval_miss": 0, "selection_error": 0, "no_failure": 0}
    )
    usefulness: Counter[str] = Counter()
    outcome: Counter[str] = Counter()
    corrected_usefulness: Counter[str] = Counter()
    corrected_outcome: Counter[str] = Counter()
    issue_tags: Counter[str] = Counter()
    friction: dict[str, list[str]] = defaultdict(list)
    topics: dict[str, list[int | None]] = defaultdict(list)
    loose_total = 0
    loose_claimed = 0
    unverified_rounds = 0
    reported_rounds = 0
    suspect_interleave = 0
    first_tool: Counter[str] = Counter({"hit": 0, "miss": 0, "unrated": 0})
    switch_reasons: Counter[str] = Counter()
    unrated_numerator = 0
    unrated_denominator = 0

    for card in cards:
        if _is_suspect(card):
            suspect_interleave += 1
        for call in card.calls:
            tool = call.get("tool")
            if tool == "search_mcp_tool":
                searches += 1
            elif tool == "invoke_this_tool":
                invokes += 1
            if call.get("is_error"):
                target = _args_dict(call).get("target")
                if isinstance(target, str):
                    verdicts.setdefault(target, _new_verdict_row())["is_error"] += 1

        if card.status != "reported":
            continue
        reported_rounds += 1
        args = card.report_args
        usefulness[args.get("usefulness", "?")] += 1
        outcome[args.get("outcome", "?")] += 1
        if card.annotation:
            if "usefulness" in card.annotation:
                corrected_usefulness[card.annotation["usefulness"]] += 1
            if "outcome" in card.annotation:
                corrected_outcome[card.annotation["outcome"]] += 1

        if card.feedback.get("unverified_claims") or card.feedback.get(
            "unclaimed_invokes"
        ):
            unverified_rounds += 1

        if _effective(card, "usefulness") == "miss":
            for call in card.calls:
                if call.get("tool") == "search_mcp_tool":
                    for keyword in _args_dict(call).get("keywords") or []:
                        misses[keyword] += 1

        invoke_calls = _invoke_calls(card)
        targets = _card_targets(invoke_calls)
        rated = _rated_verdicts(card)
        for target, verdict in rated.items():
            verdicts.setdefault(target, _new_verdict_row())[verdict] += 1
        card_unrated = [
            target
            for target in unrated_targets(card.feedback, args)
            if target in targets
        ]
        for target in card_unrated:
            verdicts.setdefault(target, _new_verdict_row())["unrated"] += 1
        unrated_denominator += len(targets)
        unrated_numerator += len(card_unrated)
        if invoke_calls:
            first_target = _call_target(invoke_calls[0])
            first_verdict = rated.get(first_target) if first_target is not None else None
            if first_verdict == "useful":
                first_tool["hit"] += 1
            elif first_verdict is None:
                first_tool["unrated"] += 1
            else:
                first_tool["miss"] += 1
        for prev_call, prev_target, target in _switch_events(invoke_calls):
            result = classify_invoke_result(prev_call)
            suffix = "miss" if result in MISS_RESULTS else result
            reason = _switch_reason(rated.get(prev_target))
            cross = _is_cross_service(prev_target, target)
            switch_reasons[
                f"after {suffix} / {reason} / "
                f"{'cross-service' if cross else 'same-service'}"
            ] += 1

        for tag in _effective(card, "issue_tags") or []:
            issue_tags[tag] += 1
        d30[_d30_bucket(_effective(card, "usefulness"), _effective(card, "outcome"))] += 1

        text = args.get("friction") or args.get("notes")
        for text in (args.get("friction"), args.get("notes")):
            if not text:
                continue
            tags = _effective(card, "issue_tags") or ["(no tag)"]
            for tag in tags:
                friction[tag].append(str(text))

        if card.topic:
            topics[card.topic].append(card.anchor_seq)

        claimed_by_seq = {
            item.get("seq"): bool(item.get("claimed"))
            for item in card.feedback.get("invokes") or []
        }
        for call in card.calls:
            if call.get("tool") != "invoke_this_tool":
                continue
            shown = call.get("shown_by") or []
            if any(isinstance(item, dict) and item.get("loose") for item in shown):
                loose_total += 1
                if claimed_by_seq.get(call.get("seq")):
                    loose_claimed += 1

    total = len(cards)
    abnormal = counts["unreported"] + counts["orphan"] + counts["invalid"]
    return {
        "counts": {status: counts[status] for status in REPORT_STATUSES},
        "total": total,
        "compliance": (total - abnormal) / total if total else 0.0,
        "reported_rounds": reported_rounds,
        "suspect_interleave": suspect_interleave,
        "unverified_rate": (
            unverified_rounds / reported_rounds if reported_rounds else 0.0
        ),
        "searches": searches,
        "invokes": invokes,
        "usefulness": dict(usefulness),
        "outcome": dict(outcome),
        "corrected_usefulness": dict(corrected_usefulness),
        "corrected_outcome": dict(corrected_outcome),
        "issue_tags": dict(issue_tags),
        "verdicts": verdicts,
        "first_tool": dict(first_tool),
        "switch_reasons": dict(switch_reasons),
        "unrated_numerator": unrated_numerator,
        "unrated_denominator": unrated_denominator,
        "unrated_rate": (
            unrated_numerator / unrated_denominator if unrated_denominator else 0.0
        ),
        "misses": dict(misses),
        "d30": dict(d30),
        "loose": {"total": loose_total, "claimed": loose_claimed},
        "friction": dict(friction),
        "topics": dict(topics),
        "annotations": {
            "model": reported_rounds,
            "corrected": sum(1 for card in cards if card.annotation),
        },
        "skipped_lines": 0,
    }


# ---------- 渲染 ----------


def _time_range(card: Card) -> str:
    stamps = [call.get("ts") for call in card.calls if call.get("ts")]
    if card.report and card.report.get("ts"):
        stamps.append(card.report["ts"])
    if not stamps:
        return "?"
    return f"{stamps[0]} → {stamps[-1]}"


def _render_call(call: dict) -> str:
    args = _args_dict(call)
    tool = call.get("tool")
    parts = [f"{call.get('seq')}: {tool}"]
    if args.get("keywords"):
        parts.append(f"keywords={args['keywords']}")
    if args.get("target"):
        parts.append(str(args["target"]))
    if call.get("outcome"):
        branch = call["outcome"].get("branch")
        hits = call["outcome"].get("hits")
        parts.append(f"branch={branch} hits={hits}")
    if call.get("targets") is not None:
        parts.append(f"targets={len(call['targets'])}")
    if call.get("shown_by") is not None:
        shown = [item.get("seq") for item in call["shown_by"] if isinstance(item, dict)]
        loose = [
            item.get("seq")
            for item in call["shown_by"]
            if isinstance(item, dict) and item.get("loose")
        ]
        parts.append(f"shown_by={shown}")
        if loose:
            parts.append(f"loose={loose}")
    if call.get("is_error"):
        parts.append(f"error={call.get('error_kind')}")
    if tool == "invoke_this_tool":
        parts.append("result=" + classify_invoke_result(call))
    return " | ".join(parts)


def _render_choice_block(card: Card) -> list[str]:
    """卡片的工具选择充分性行（objective 部分所有人都有，主观部分仅 reported）。"""
    invoke_calls = _invoke_calls(card)
    if not invoke_calls:
        return []
    targets = _card_targets(invoke_calls)
    if not targets:
        return []
    reported = card.status == "reported"
    rated = _rated_verdicts(card)
    target_counts = Counter(
        target for target in (_call_target(call) for call in invoke_calls) if target
    )
    lines: list[str] = []

    if reported:
        parts = []
        for target in targets:
            count = target_counts[target]
            suffix = "call" if count == 1 else "calls"
            if target in rated:
                parts.append(f"{target}={rated[target]} ({count} {suffix})")
            else:
                parts.append(f"{target}=(unrated, {count} {suffix})")
        lines.append("- tool verdicts: " + " | ".join(parts))

        first_target = _call_target(invoke_calls[0])
        first_verdict = rated.get(first_target) if first_target is not None else None
        if first_target is None:
            lines.append("- first tool: (unknown)=(unrated)")
        elif first_verdict is None:
            lines.append(f"- first tool: {first_target}=(unrated)")
        else:
            mark = "hit" if first_verdict == "useful" else "miss"
            lines.append(f"- first tool: {first_target}={first_verdict} → {mark}")
    else:
        first_target = _call_target(invoke_calls[0])
        lines.append(
            f"- first tool: {first_target}"
            if first_target is not None
            else "- first tool: (unknown)"
        )

    for prev_call, prev_target, target in _switch_events(invoke_calls):
        line = (
            f"- switches: {prev_target}→{target} after "
            f"{classify_invoke_result(prev_call)}"
        )
        if reported:
            line += (
                f" (model: {rated.get(prev_target) or 'unrated'} → "
                f"{_switch_reason(rated.get(prev_target))})"
            )
        if _is_cross_service(prev_target, target):
            line += " [cross-service]"
        lines.append(line)

    for target, count, results in _same_tool_segments(invoke_calls):
        items = ", ".join(
            f"{results[result]} {_RESULT_LABELS[result]}"
            for result in ("data", "empty", "error", "unknown")
            if results[result]
        )
        lines.append(f"- same tool: {target} ×{count} ({items})")

    if reported:
        missing = [
            target
            for target in unrated_targets(card.feedback, card.report_args)
            if target in targets
        ]
        if missing:
            lines.append("- unrated tools: " + ", ".join(missing))

        flagged = []
        for target in targets:
            if rated.get(target) != "useful":
                continue
            calls = [call for call in invoke_calls if _call_target(call) == target]
            if all(classify_invoke_result(call) != "data" for call in calls):
                flagged.append(target)
        if flagged:
            lines.append(
                "- [self-report disagrees with log] " + ", ".join(flagged)
            )

    return lines


def render_rounds(cards: Sequence[Card]) -> str:
    lines = ["# Round cards", ""]
    for card in cards:
        lines.append(f"## {card.label()}")
        lines.append(f"- time: {_time_range(card)}")
        if card.client:
            lines.append(f"- client: {json.dumps(card.client, ensure_ascii=False)}")
        if card.topic:
            lines.append(f"- topic: {card.topic}")
        if card.is_followup:
            lines.append("- follow-up: yes (承接上一轮)")
        if _is_suspect(card):
            lines.append("- suspect interleave: yes (轮内含并发调用)")
        args = card.report_args
        if args.get("user_message"):
            # orphan / invalid 也显示：分析“为何没工具也上报”需要原话。
            lines.append(f"- user_message: {args['user_message']}")
        if card.status == "reported":
            if args.get("used_targets") is not None:
                lines.append(f"- used_targets: {args['used_targets']}")
            if args.get("tool_verdicts"):
                verdicts = ", ".join(
                    f"{item.get('target')}={item.get('verdict')}"
                    for item in args["tool_verdicts"]
                )
                lines.append(f"- tool_verdicts: {verdicts}")
            lines.append(
                "- outcome: {outcome} | usefulness: {usefulness} | issue_tags: {tags}".format(
                    outcome=args.get("outcome", "?"),
                    usefulness=args.get("usefulness", "?"),
                    tags=", ".join(args.get("issue_tags") or []) or "-",
                )
            )
            if args.get("friction"):
                lines.append(f"- friction: {args['friction']}")
            if args.get("notes"):
                lines.append(f"- notes: {args['notes']}")
            for key in ("unverified_claims", "unclaimed_invokes"):
                if card.feedback.get(key):
                    lines.append(f"- {key}: {card.feedback[key]}")
        if card.feedback.get("issues"):
            lines.append(f"- rejected: {'; '.join(card.feedback['issues'])}")
        if card.prev_round_verdict:
            lines.append(f"- prev_round_verdict: {card.prev_round_verdict}")
        if card.annotation:
            lines.append(f"- annotation: {json.dumps(card.annotation, ensure_ascii=False)}")
        if card.calls:
            lines.append("- timeline:")
            for call in card.calls:
                lines.append(f"  - {_render_call(call)}")
        lines.extend(_render_choice_block(card))
        lines.append("")
    return "\n".join(lines) + "\n"


def render_summary(summary: dict[str, Any]) -> str:
    lines = ["# Summary", ""]
    lines.append("## Rounds")
    lines.append("| status | count |")
    lines.append("|---|---|")
    for status, count in summary["counts"].items():
        lines.append(f"| {status} | {count} |")
    lines.append(
        f"\nreported share: {summary['compliance']:.1%}"
        f" | searches: {summary['searches']} | invokes: {summary['invokes']}"
    )
    lines.append(
        f"unverified rate (reported rounds): {summary['unverified_rate']:.1%}"
    )
    if summary["suspect_interleave"]:
        lines.append(
            f"suspect_interleave: {summary['suspect_interleave']} card(s)"
        )
    lines.append("")

    lines.append("## Self-reported distributions (model; corrected listed separately)")
    for name in ("usefulness", "outcome"):
        model = ", ".join(
            f"{key}={value}" for key, value in summary[name].items()
        ) or "-"
        corrected = ", ".join(
            f"{key}={value}" for key, value in summary[f"corrected_{name}"].items()
        ) or "-"
        lines.append(f"- {name}: model [{model}] | corrected [{corrected}]")
    lines.append(
        "- issue_tags: "
        + (", ".join(f"{key}={value}" for key, value in summary["issue_tags"].items()) or "-")
    )
    lines.append("")

    lines.append("## D-30 attribution (self-reported, not a judge verdict)")
    lines.append(
        "- "
        + ", ".join(f"{key}={value}" for key, value in summary["d30"].items())
    )
    lines.append("")

    if summary["verdicts"]:
        lines.append("## Per-tool verdicts")
        lines.append(
            "| target | useful | empty | error | wrong_tool | is_error |"
        )
        lines.append("|---|---|---|---|---|---|")
        for target, row in sorted(summary["verdicts"].items()):
            # 旧表只承载四值 verdict；partial / unrated 是 B13 新增列，只进新表。
            # 全零行会让旧表把“评了 partial / 漏评”误显示成“没评”。
            if not any(
                row[key] for key in ("useful", "empty", "error", "wrong_tool", "is_error")
            ):
                continue
            lines.append(
                f"| {target} | {row['useful']} | {row['empty']} | {row['error']} "
                f"| {row['wrong_tool']} | {row['is_error']} |"
            )
        lines.append("")

    first_tool = summary["first_tool"]
    if (
        summary["verdicts"]
        or summary["unrated_denominator"] > 0
        or any(count > 0 for count in first_tool.values())
    ):
        lines.append("## Tool choice sufficiency")
        lines.append(
            "| target | useful | partial | empty | error | wrong_tool | unrated | is_error |"
        )
        lines.append("|---|---|---|---|---|---|---|---|")
        for target, row in sorted(summary["verdicts"].items()):
            lines.append(
                f"| {target} | {row['useful']} | {row['partial']} | {row['empty']} "
                f"| {row['error']} | {row['wrong_tool']} | {row['unrated']} "
                f"| {row['is_error']} |"
            )
        lines.append(
            f"first tool: hit={first_tool['hit']} | miss={first_tool['miss']} "
            f"| unrated={first_tool['unrated']}"
        )
        for key, count in sorted(summary["switch_reasons"].items()):
            lines.append(f"- {key}: {count}")
        lines.append(
            f"unrated: {summary['unrated_numerator']}/"
            f"{summary['unrated_denominator']} ({summary['unrated_rate']:.1%})"
        )
        lines.append("")

    if summary["misses"]:
        lines.append("## Miss keywords")
        for keyword, count in sorted(
            summary["misses"].items(), key=lambda item: (-item[1], item[0])
        ):
            lines.append(f"- {keyword}: {count}")
        lines.append("")

    loose = summary["loose"]
    lines.append("## Loose adoption (D-36)")
    if loose["total"]:
        lines.append(
            f"- loose-shown invokes: {loose['total']}, claimed: {loose['claimed']}"
            f" ({loose['claimed'] / loose['total']:.1%})"
        )
    else:
        lines.append("- no loose-shown invokes")
    lines.append("")

    if summary["friction"]:
        lines.append("## Friction / notes by issue tag")
        for tag, texts in summary["friction"].items():
            lines.append(f"### {tag}")
            for text in texts:
                lines.append(f"- {text}")
            lines.append("")

    if summary["topics"]:
        lines.append("## Topic index")
        for topic, seqs in summary["topics"].items():
            lines.append(f"- {topic}: {seqs}")
        lines.append("")

    annotations = summary["annotations"]
    lines.append(
        f"annotations: model rounds={annotations['model']}, corrected={annotations['corrected']}"
    )
    return "\n".join(lines) + "\n"


# ---------- CLI ----------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="feedback_replay",
        description="Replay call_log.jsonl into round cards and a summary.",
    )
    parser.add_argument("logs", nargs="+", help="One or more call_log JSONL files.")
    parser.add_argument(
        "--gap-minutes",
        type=float,
        default=DEFAULT_GAP_MINUTES,
        help="Idle gap that splits unreported calls (default: 10).",
    )
    parser.add_argument("--annotations", help="Optional annotations JSONL sidecar.")
    parser.add_argument(
        "--out", metavar="DIR", help="Write rounds.md + summary.md into this directory."
    )
    args = parser.parse_args(argv)

    skipped: list[str] = []
    records = load_records(args.logs, skipped=skipped)
    cards = build_cards(records, gap_seconds=args.gap_minutes * 60.0)
    if args.annotations:
        apply_annotations(cards, load_annotations(args.annotations))
    summary = summarize(cards)
    summary["skipped_lines"] = len(skipped)

    rounds_text = render_rounds(cards)
    summary_text = render_summary(summary)

    if args.out:
        out_dir = Path(args.out)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "rounds.md").write_text(rounds_text, encoding="utf-8")
        (out_dir / "summary.md").write_text(summary_text, encoding="utf-8")
    else:
        print(rounds_text, end="")
        print(summary_text, end="")
    if skipped:
        print(f"skipped {len(skipped)} malformed line(s)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
