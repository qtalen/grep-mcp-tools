"""实验报告：A/B 主表、消融对照表与 M2 判据（transcript 的纯函数）。

报告结构可由 `build_report` 离线重算，`render_markdown` 只做展示，不藏判据。
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from tests.agent.metrics import ARMS, PROXY_ARMS, derive_metrics
from tests.agent.tasks import TASKS, TaskSpec
from tests.agent.transcript import Transcript

SELF_DISCOVERY_THRESHOLD = 0.8
RESIDENT_REDUCTION_THRESHOLD = 0.8
RECALL_THRESHOLD = 0.8
PAIRING_BUDGET = -3


def _verdict_field(transcript: Transcript, key: str, default: Any) -> Any:
    verdict = transcript.verdict
    if verdict is None:
        return default
    if isinstance(verdict, dict):
        return verdict.get(key, default)
    return getattr(verdict, key, default)


def _search_chars(transcript: Transcript) -> int:
    return int(_verdict_field(transcript, "search_chars", 0) or 0)


def _passed(transcript: Transcript) -> bool:
    verdict = transcript.verdict
    if verdict is None:
        return False
    if isinstance(verdict, dict):
        return bool(verdict.get("passed", False))
    return bool(getattr(verdict, "passed", False))


def _arm_totals(
    transcripts: Sequence[Transcript],
    task_ids: Sequence[str],
    arms: Sequence[str],
    passed_fn: Callable[[Transcript], bool] = _passed,
) -> tuple[dict[str, dict[str, dict[str, int]]], dict[str, dict[str, int]]]:
    """逐任务 / 逐臂的 passed/total 计数，以及各臂总计。"""
    per_task: dict[str, dict[str, dict[str, int]]] = {
        task_id: {arm: {"passed": 0, "total": 0} for arm in arms}
        for task_id in task_ids
    }
    totals: dict[str, dict[str, int]] = {
        arm: {"passed": 0, "total": 0} for arm in arms
    }
    for transcript in transcripts:
        bucket = per_task.get(transcript.task_id)
        if bucket is None or transcript.arm not in bucket:
            continue
        bucket[transcript.arm]["total"] += 1
        totals[transcript.arm]["total"] += 1
        if passed_fn(transcript):
            bucket[transcript.arm]["passed"] += 1
            totals[transcript.arm]["passed"] += 1
    return per_task, totals


def _resident_reduction(resident: dict | None) -> float | None:
    """常驻缩减口径：优先显式值，其次 a/b 两臂工具 token 差。"""
    if not resident:
        return None
    if "reduction" in resident and resident["reduction"] is not None:
        return float(resident["reduction"])
    proxy = resident.get("a")
    direct = resident.get("b")
    if isinstance(proxy, dict) and isinstance(direct, dict):
        direct_tokens = int(direct.get("tools_prompt_tokens", 0) or 0)
        if direct_tokens > 0:
            proxy_tokens = int(proxy.get("tools_prompt_tokens", 0) or 0)
            return 1.0 - proxy_tokens / direct_tokens
    return None


def build_report(
    transcripts: Sequence[Transcript],
    tasks: Sequence[TaskSpec] = TASKS,
    resident: dict | None = None,
    full_index_chars: int | None = None,
) -> dict:
    """构建完整报告数据（数值 + 判据布尔值）。"""
    metrics = derive_metrics(transcripts, tasks)
    task_ids = [task.id for task in tasks]

    per_task, totals = _arm_totals(transcripts, task_ids, ARMS)
    pairing = {
        task_id: per_task[task_id]["a"]["passed"] - per_task[task_id]["b"]["passed"]
        for task_id in task_ids
    }

    ablation_per_task, ablation_totals = _arm_totals(transcripts, task_ids, PROXY_ARMS)

    # 严格口径直接消费 metrics 的派生结果（passed 数），total 复用同一批样本计数。
    strict_metrics_per_task = metrics["strict_per_task"]
    strict_metrics_totals = metrics["strict_totals"]
    strict_per_task = {
        task_id: {
            arm: {
                "passed": strict_metrics_per_task.get(task_id, {}).get(arm, 0),
                "total": per_task[task_id][arm]["total"],
            }
            for arm in ARMS
        }
        for task_id in task_ids
    }
    strict_totals = {
        arm: {
            "passed": strict_metrics_totals.get(arm, 0),
            "total": totals[arm]["total"],
        }
        for arm in ARMS
    }
    strict_pairing = {
        task_id: strict_per_task[task_id]["a"]["passed"]
        - strict_per_task[task_id]["b"]["passed"]
        for task_id in task_ids
    }
    strict_delta = strict_totals["a"]["passed"] - strict_totals["b"]["passed"]

    proxy_pass = totals["a"]["passed"]
    direct_pass = totals["b"]["passed"]
    delta = proxy_pass - direct_pass

    reduction = _resident_reduction(resident)
    self_discovery = metrics["self_discovery"]

    # 体积基准优先级：显式参数 → 有效持久化值 → 直挂臂工具序列化字符（回退）。
    # 持久化值 <= 0 视为无效（旧版 bug 写下的 0），继续走下一级。
    # 回退值只作参考：标记 fallback 且不参与 gate。
    index_fallback = False
    resolved_full_index = full_index_chars
    if resolved_full_index is None and resident:
        persisted = resident.get("full_index_chars")
        if persisted is not None and int(persisted) > 0:
            resolved_full_index = int(persisted)
        elif isinstance(resident.get("b"), dict):
            direct_chars = resident["b"].get("tools_chars")
            if direct_chars is not None and int(direct_chars) > 0:
                resolved_full_index = int(direct_chars)
                index_fallback = True

    recall_rate = metrics["recall_rate"]["a"]
    max_search_chars = metrics["search_volume"]["a"]["max"]

    criteria: dict[str, Any] = {
        "proxy_vs_direct": {
            "proxy_pass": proxy_pass,
            "direct_pass": direct_pass,
            "delta": delta,
            "threshold": PAIRING_BUDGET,
            "passed": delta >= PAIRING_BUDGET,
        },
        "self_discovery": {
            "rate": self_discovery["rate"],
            "threshold": SELF_DISCOVERY_THRESHOLD,
            "passed": self_discovery["rate"] >= SELF_DISCOVERY_THRESHOLD,
        },
        "resident_reduction": {
            "reduction": reduction,
            "threshold": RESIDENT_REDUCTION_THRESHOLD,
            "passed": (
                None if reduction is None else reduction >= RESIDENT_REDUCTION_THRESHOLD
            ),
        },
        "recall": {
            "rate": recall_rate["rate"],
            "threshold": RECALL_THRESHOLD,
            "passed": recall_rate["rate"] >= RECALL_THRESHOLD,
        },
        "volume": {
            "max_search_chars": max_search_chars,
            "full_index_chars": resolved_full_index,
            "fallback": index_fallback,
            "passed": (
                None
                if resolved_full_index is None or index_fallback
                else max_search_chars < resolved_full_index
            ),
        },
    }
    passed_values = [criterion["passed"] for criterion in criteria.values()]
    criteria["all_passed"] = all(
        value is True for value in passed_values if value is not None
    )
    criteria["complete"] = all(value is not None for value in passed_values)

    search_chars_per_task = {
        task_id: max(
            (
                _search_chars(transcript)
                for transcript in transcripts
                if transcript.arm == "a" and transcript.task_id == task_id
            ),
            default=0,
        )
        for task_id in task_ids
    }

    return {
        "tasks": task_ids,
        "per_task": per_task,
        "pairing": pairing,
        "totals": totals,
        "strict": {
            "per_task": strict_per_task,
            "pairing": strict_pairing,
            "totals": strict_totals,
            "delta": strict_delta,
            "extra_calls": metrics["extra_calls"],
        },
        "self_discovery": self_discovery,
        "hallucination_rate": metrics["hallucination_rate"],
        "recall": metrics["recall_rate"],
        "recall_per_task": metrics["recall_per_task"],
        "completion_conditions": {
            task.id: list(task.final_contains)
            for task in tasks
            if task.final_contains
        },
        "search_volume": metrics["search_volume"],
        "search_chars_per_task": search_chars_per_task,
        "failure_kinds": metrics["failure_kinds"],
        "unsearched": metrics["unsearched"],
        "selection_rate_on_recalled": metrics["selection_rate_on_recalled"],
        "diagnostics": {
            "searches_per_task": metrics["searches_per_task"],
            "zero_hit_recovery": metrics["zero_hit_recovery"],
            "invoke_accuracy": metrics["invoke_accuracy"],
            "status_calls": metrics["status_calls"],
            "give_up_rate": metrics["give_up_rate"],
        },
        "tokens": metrics["tokens"],
        "resident": resident,
        "ablation": {
            "per_task": ablation_per_task,
            "totals": ablation_totals,
            "self_discovery": metrics["ablation"]["self_discovery"],
        },
        "criteria": criteria,
    }


def _ratio(count: dict[str, int]) -> str:
    return f"{count['passed']}/{count['total']}"


def _percent(value: float) -> str:
    return f"{value * 100:.1f}%"


def _mark(value: bool | None) -> str:
    if value is None:
        return "未测（n/a）"
    return "✅" if value else "❌"


def _arm_list(
    values: dict[str, Any], formatter, arms: Sequence[str] = ARMS
) -> str:
    return " / ".join(f"{arm} {formatter(values.get(arm))}" for arm in arms)


def render_markdown(report: dict) -> str:
    """把报告数据渲染成两张 Markdown 表 + 判据清单。"""
    arms = ARMS
    lines: list[str] = ["# B04 agent harness 报告", ""]

    # ---- A/B 主表 ----
    lines.append("## A/B 主表")
    lines.append("")
    lines.append(
        "- 主口径：期望目标全部正确完成 + 额外调用限同服务只读；"
        "严格口径（仅对照）：无任何额外调用"
    )
    lines.append("")
    lines.append("| 任务 | " + " | ".join(arms) + " | a-b | 召回（a） | 最大搜索 chars（a） |")
    lines.append("|---|" + "---|" * (len(arms) + 3))
    for task_id in report["tasks"]:
        row = [
            _ratio(report["per_task"][task_id][arm])
            for arm in arms
        ]
        recall = report["recall_per_task"].get(task_id) or {}
        if recall.get("denominator"):
            recall_cell = f"{recall['passed']}/{recall['denominator']}"
        else:
            recall_cell = "—"
        volume_cell = str(report["search_chars_per_task"].get(task_id, 0))
        lines.append(
            f"| {task_id} | "
            + " | ".join(row)
            + f" | {report['pairing'][task_id]:+d}"
            + f" | {recall_cell} | {volume_cell} |"
        )
    lines.append("")
    lines.append(
        "- 召回（臂 a）：搜索批次里每个召回目标作为独立行出现的比例；"
        "负样本与不可评估样本记为 —"
    )
    lines.append(
        "- 最大搜索 chars（臂 a）：该任务样本中单次搜索返回的最大字符数"
    )
    conditions = report.get("completion_conditions") or {}
    if conditions:
        lines.append(
            "- 任务特定完成条件："
            + "；".join(
                f"{task_id} 最终回答须包含 {words}"
                for task_id, words in conditions.items()
            )
        )

    strict = report["strict"]
    lines.append(
        "- 严格口径（无任何额外调用，仅对照；D-29 精确调用）："
        + _arm_list(strict["totals"], _ratio)
        + f"；a-b 差值 {strict['delta']:+d}；额外工具名计数（去重） "
        + _arm_list(strict["extra_calls"], str)
    )
    selection = report["selection_rate_on_recalled"]
    lines.append(
        "- 召回成功样本上的选择通过率（臂 a，仅报告不 gate）："
        f"{_percent(selection['rate'])}"
        f"（{selection['passed']}/{selection['denominator']}）"
    )
    recall_summary = report["recall"]["a"]
    lines.append(
        "- 召回率（臂 a，排除负样本）："
        f"{_percent(recall_summary['rate'])}"
        f"（{recall_summary['passed']}/{recall_summary['denominator']}）"
    )

    self_discovery = report["self_discovery"]
    lines.append(
        "- 自发现率（臂 a，排除负样本）："
        f"{_percent(self_discovery['rate'])}"
        f"（{self_discovery['passed']}/{self_discovery['denominator']}）"
    )
    lines.append(
        "- 幻觉率（负样本）："
        + _arm_list(report["hallucination_rate"], _percent)
    )
    diagnostics = report["diagnostics"]
    lines.append(
        "- 搜索次数/任务（臂 a）："
        + ", ".join(
            f"{task_id} {value:.1f}"
            for task_id, value in diagnostics["searches_per_task"].items()
        )
    )
    recovery = diagnostics["zero_hit_recovery"]
    lines.append(
        f"- 零命中恢复（臂 a）：{recovery['recovered']}/{recovery['opportunities']}"
    )
    accuracy = diagnostics["invoke_accuracy"]
    lines.append(
        "- invoke 正确率（臂 a）："
        f"target 原样复制 {accuracy['copied_from_results']}/{accuracy['invokes']}，"
        f"参数错误 {accuracy['param_errors']}"
    )
    lines.append(
        "- check_mcp_status 调用次数："
        + _arm_list(diagnostics["status_calls"], str)
    )
    lines.append("- 放弃率：" + _arm_list(diagnostics["give_up_rate"], _percent))
    tokens = report["tokens"]
    for arm in arms:
        totals = ", ".join(
            f"{task_id} {values['prompt']}/{values['completion']}/{values['total']}"
            for task_id, values in tokens.get(arm, {}).items()
        )
        lines.append(f"- token（{arm}：prompt/completion/total）：{totals}")

    resident = report["resident"]
    if resident is None:
        lines.append("- 常驻对比：未测（n/a）")
    else:
        for arm in arms:
            measurement = resident.get(arm)
            if not isinstance(measurement, dict):
                continue
            lines.append(
                f"- 常驻对比（臂 {arm}）："
                f"有工具 {measurement.get('with_tools')} / "
                f"无工具 {measurement.get('without_tools')} tokens；"
                f"差值 {measurement.get('tools_prompt_tokens')} tokens；"
                f"序列化 {measurement.get('tools_chars')} chars"
            )
    lines.append("")

    # ---- 归因分布 ----
    lines.append("## 归因分布")
    lines.append("")
    lines.append(
        "失败归因只自动产出可确证的四类；`task_invalid` 需要语义判断，"
        "留人工标注列（默认 0）。"
    )
    lines.append("")
    kind_names = ("gave_up", "retrieval_miss", "selection_error", "negative_fail")
    for arm in arms:
        counts = report["failure_kinds"].get(arm, {})
        cells = " / ".join(
            f"{kind} {counts.get(kind, 0)}" for kind in kind_names
        )
        lines.append(f"- 臂 {arm}：{cells} / task_invalid 0（人工标注）")
    unsearched = report.get("unsearched") or {}
    lines.append(
        "- 未搜索（search_calls=0）："
        + " / ".join(
            f"{arm} {'—' if arm == 'b' else unsearched.get(arm, 0)}"
            for arm in arms
        )
    )
    lines.append("")

    # ---- 消融对照表 ----
    ablation = report["ablation"]
    lines.append("## 消融对照表")
    lines.append("")
    lines.append("| 任务 | " + " | ".join(PROXY_ARMS) + " |")
    lines.append("|---|" + "---|" * len(PROXY_ARMS))
    for task_id in report["tasks"]:
        row = [
            _ratio(ablation["per_task"][task_id][arm]) for arm in PROXY_ARMS
        ]
        lines.append(f"| {task_id} | " + " | ".join(row) + " |")
    lines.append("")
    lines.append(
        "- 通过总数："
        + _arm_list(ablation["totals"], _ratio, PROXY_ARMS)
    )
    lines.append(
        "- 自发现率："
        + _arm_list(
            ablation["self_discovery"],
            lambda value: _percent(value["rate"]),
            PROXY_ARMS,
        )
    )
    lines.append("")

    # ---- M2 判据 ----
    criteria = report["criteria"]
    pairing = criteria["proxy_vs_direct"]
    discovery = criteria["self_discovery"]
    resident_criterion = criteria["resident_reduction"]
    recall_criterion = criteria["recall"]
    volume_criterion = criteria["volume"]
    lines.append("## M2 判据")
    lines.append("")
    lines.append(
        "- 代理通过总数 ≥ 直挂 − 3："
        f"{pairing['proxy_pass']} ≥ {pairing['direct_pass']} − 3"
        f"（差 {pairing['delta']:+d}）"
        f"{_mark(pairing['passed'])}"
    )
    lines.append(
        "- 自主发现率 ≥ 80%："
        f"{_percent(discovery['rate'])}{_mark(discovery['passed'])}"
    )
    if resident_criterion["reduction"] is None:
        resident_text = "未测（n/a）"
    else:
        resident_text = _percent(resident_criterion["reduction"]) + _mark(
            resident_criterion["passed"]
        )
    lines.append(f"- 常驻上下文缩减 ≥ 80%：{resident_text}")
    lines.append(
        "- 召回率 ≥ 80%："
        f"{_percent(recall_criterion['rate'])}"
        f"{_mark(recall_criterion['passed'])}"
    )
    if volume_criterion["full_index_chars"] is None:
        volume_text = "未测（n/a）"
    else:
        fallback_note = "（口径回退）" if volume_criterion["fallback"] else ""
        volume_text = (
            f"{volume_criterion['max_search_chars']} < "
            f"{volume_criterion['full_index_chars']} chars"
            f"{fallback_note}{_mark(volume_criterion['passed'])}"
        )
    lines.append(f"- 单次搜索批次 < 全量：{volume_text}")
    lines.append(f"- 判据完整：{_mark(criteria['complete'])}")
    lines.append(f"- 全部通过：{_mark(criteria['all_passed'])}")
    lines.append("")
    return "\n".join(lines)
