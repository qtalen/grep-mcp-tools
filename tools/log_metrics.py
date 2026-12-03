"""B12 离线效果账本：读 call_log.jsonl，按固定词表出指标与基线对比。

不进包（`tools/` 在 pyproject 打包白名单之外）；纯读日志，不启动代理、不调网络/LLM。
轮次切分复用 feedback_replay（reported 关窗、invalid/orphan 不关窗、600s 空闲分段）。

用法：
    uv run python tools/log_metrics.py --log call_log.jsonl [--since TS] [--until TS]
        [--baseline-before TS] [--append [PATH]] [--json]
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Sequence

_TOOLS_DIR = Path(__file__).resolve().parent
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))

from feedback_replay import build_cards, split_processes  # noqa: E402
from grep_mcp_tools.feedback import (  # noqa: E402
    FEEDBACK_GAP_SECONDS,
    POINTER_TEXT,
    REPORT_TOOL_NAME,
    VERDICTS,
)
from invoke_results import (  # noqa: E402
    MISS_RESULTS,
    classify_invoke_result,
    unrated_targets,
)

SEARCH_TOOL = "search_mcp_tool"
INVOKE_TOOL = "invoke_this_tool"
TASK_TOOLS = (SEARCH_TOOL, INVOKE_TOOL)
TRANSPARENT_TOOLS = ("check_mcp_status", REPORT_TOOL_NAME)
USEFULNESS = ("hit", "re_searched", "miss")
OUTCOMES = ("done", "partial", "failed", "no_tool_needed")
VERDICT_KEYS = ("useful", "partial", "empty", "error", "wrong_tool", "unrated")
NEXT_DIST_KEYS = (
    "end",
    "same_after_data",
    "same_after_miss",
    "same_after_unknown",
    "switch_after_data",
    "switch_after_miss",
    "switch_after_unknown",
)

METRIC_ORDER = (
    "search_to_invoke_rate",
    "hard_fail_rate",
    "over_threshold_invoke_rate",
    "re_search_chain_count",
    "re_search_chain_long_share",
    "keyword_starvation",
    "keyword_starvation_rate",
    "keyword_starvation_skipped",
    "signpost_rate",
    "matches_research_rate",
    "long_round_share",
    "report_coverage",
    "usefulness_dist",
    "outcome_dist",
    "issue_tags",
    "prev_round_wrong_rate",
    "wrong_tool_rate",
    "never_shown_invoke_rate",
    "single_tool_round_share",
    "invoke_next_dist",
    "first_tool_useful_rate",
    "tool_verdict_dist",
    "unrated_target_rate",
    "invoke_error_rate",
    "response_chars_by_branch",
    "duration_ms_p50",
)


def load_jsonl(path: str | Path) -> tuple[list[dict], int]:
    """读 JSONL；坏行/非对象行跳过并计数。文件不可读时让 OSError 冒泡给 main。"""
    text = Path(path).read_bytes().decode("utf-8", errors="replace")
    records: list[dict] = []
    bad_lines = 0
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            bad_lines += 1
            continue
        if not isinstance(record, dict):
            bad_lines += 1
            continue
        # call 的 ts 是切轮与窗口过滤的硬依赖；解析不了按坏行处理，避免下游崩溃。
        if record.get("kind") == "call" and _parse_ts(record.get("ts")) is None:
            bad_lines += 1
            continue
        records.append(record)
    return records, bad_lines


def _parse_ts(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    # 日志 ts 带本地偏移；无时区输入按本机时区补全，避免 naive/aware 比较崩溃。
    return parsed.astimezone()


def filter_window(
    records: Sequence[dict],
    *,
    since: datetime | None = None,
    until: datetime | None = None,
) -> list[dict]:
    """按 call 的 ts 过滤；startup/session 始终保留，供 settings/feedback 查询。"""
    out: list[dict] = []
    for record in records:
        if record.get("kind") != "call":
            out.append(record)
            continue
        moment = _parse_ts(record.get("ts"))
        if moment is not None:
            if since is not None and moment < since:
                continue
            if until is not None and moment >= until:
                continue
        out.append(record)
    return out


def split_baseline(
    records: Sequence[dict], cut: datetime
) -> tuple[list[dict], list[dict]]:
    """按 call 的 ts 切基线/当前；startup/session 同时保留在两侧。"""
    before: list[dict] = []
    after: list[dict] = []
    for record in records:
        if record.get("kind") != "call":
            before.append(record)
            after.append(record)
            continue
        moment = _parse_ts(record.get("ts"))
        if moment is not None and moment < cut:
            before.append(record)
        else:
            after.append(record)
    return before, after


def _rate(numerator: int, denominator: int) -> float | None:
    if denominator <= 0:
        return None
    return numerator / denominator


def _args(record: dict) -> dict:
    args = record.get("args")
    return args if isinstance(args, dict) else {}


def _invoke_target(record: dict) -> str | None:
    target = _args(record).get("target")
    return target if isinstance(target, str) else None


def _invoke_sequence(
    invokes: Sequence[dict],
) -> tuple[list[str], list[str], Counter[str]]:
    """按 seq 排好的 invoke 序列 → distinct targets、结果分类、下一条桶计数。"""
    targets: list[str] = []
    for record in invokes:
        target = _invoke_target(record)
        if target is not None and target not in targets:
            targets.append(target)
    results = [classify_invoke_result(record) for record in invokes]
    next_dist: Counter[str] = Counter()
    for index, record in enumerate(invokes):
        if index + 1 == len(invokes):
            next_dist["end"] += 1
            continue
        kind = (
            "same"
            if _invoke_target(record) == _invoke_target(invokes[index + 1])
            else "switch"
        )
        suffix = "miss" if results[index] in MISS_RESULTS else results[index]
        next_dist[f"{kind}_after_{suffix}"] += 1
    return targets, results, next_dist


def _settings(instance_records: Sequence[dict]) -> tuple[bool, int]:
    startup = next(
        (record for record in instance_records if record.get("kind") == "startup"),
        None,
    )
    if startup is None:
        return False, 10
    settings = startup.get("settings")
    fallback = 10
    if isinstance(settings, dict):
        value = settings.get("fallback_sample_size")
        if isinstance(value, int) and value >= 0:
            fallback = value
    return bool(startup.get("feedback")), fallback


def _judge_starvation(record: dict, fallback: int) -> str | None:
    """返回 None（非 partial）/ skipped / starved / clean。"""
    outcome = record.get("outcome")
    if not isinstance(outcome, dict) or outcome.get("branch") != "partial":
        return None
    # 单词 partial 不可能出现「某关键词零露面」的对照，不属于候选，也不计 skipped；
    # 缺 keywords 的旧记录无法判断，仍走响应校验并可能计入 skipped。
    keywords_arg = _args(record).get("keywords")
    if isinstance(keywords_arg, list):
        normalized = {
            str(keyword).strip().casefold()
            for keyword in keywords_arg
            if isinstance(keyword, str) and str(keyword).strip()
        }
        if len(normalized) == 1:
            return None
    response = record.get("response")
    if not isinstance(response, str):
        return "skipped"
    text = response.replace(POINTER_TEXT, "")
    lines = text.splitlines()
    header = next((line for line in lines if line.startswith("Partial match:")), "")
    hits_lines = [line for line in lines if line.startswith("Keyword hits:")]
    if not hits_lines:
        return "skipped"
    hits_line = hits_lines[0]
    payload = hits_line[len("Keyword hits:") :].strip()
    entries: list[tuple[str, int]] = []
    for part in re.split(r",\s*(?=[^,=]+=)", payload):
        part = part.strip()
        if "=" not in part:
            return "skipped"
        keyword, value = part.rsplit("=", 1)
        try:
            count = int(value)
        except ValueError:
            return "skipped"
        entries.append((keyword.strip(), count))
    if len(entries) < 2:
        return "skipped"
    match = re.search(r"Showing\s+(\d+)\s+of\s+(\d+)\s+tools", header)
    if match is None:
        return "skipped"
    shown, total = int(match.group(1)), int(match.group(2))
    hits = outcome.get("hits")
    if not isinstance(hits, int):
        return "skipped"
    if hits != total or total <= fallback or total <= shown:
        return "skipped"
    index = lines.index(hits_line)
    body = "\n".join(lines[index + 1 :]).casefold()
    if any(count > 0 and keyword.casefold() not in body for keyword, count in entries):
        return "starved"
    return "clean"


def _chain_stats(calls: Sequence[dict]) -> tuple[int, int]:
    """返回 (长度≥2 的链数, 长度≥3 的链数)；status/report 透明。"""
    chains: list[int] = []
    current = 0
    for record in calls:
        tool = record.get("tool")
        if tool == SEARCH_TOOL:
            current += 1
        elif tool in TRANSPARENT_TOOLS:
            continue
        else:
            if current >= 2:
                chains.append(current)
            current = 0
    if current >= 2:
        chains.append(current)
    return len(chains), sum(1 for length in chains if length >= 3)


def compute_metrics(records: Sequence[dict]) -> dict:
    """按 metrics.md 词表计算窗口内指标。"""
    processes = split_processes(records)

    n_searches = 0
    n_invokes = 0
    n_calls = 0
    n_instances = 0
    search_to_invoke = 0
    over_threshold_searches = 0
    over_threshold_invoke = 0
    matches_searches = 0
    matches_research = 0
    signpost_searches = 0
    hard_fail_searches = 0
    chain_count = 0
    long_chain_count = 0
    starvation = 0
    starvation_judged = 0
    starvation_skipped = 0
    never_shown = 0
    feedback_invokes = 0
    invoke_errors = 0
    response_chars: dict[str, list[int]] = {}
    durations: dict[str, list[float]] = {}

    usefulness = Counter()
    outcomes = Counter()
    issue_tags = Counter()
    prev_ok = 0
    prev_wrong = 0
    verdict_targets = 0
    wrong_verdicts = 0
    single_den = 0
    single_num = 0
    next_dist: Counter = Counter()
    first_den = 0
    first_num = 0
    verdict_dist = {key: 0 for key in (*VERDICTS, "unrated")}
    unrated_num = 0
    unrated_den = 0

    feedback_by_instance: dict[str, bool] = {}
    fallback_by_instance: dict[str, int] = {}

    for instance, instance_records in processes:
        calls = [
            record for record in instance_records if record.get("kind") == "call"
        ]
        calls.sort(key=lambda record: record.get("seq", 0))
        if not calls:
            continue
        n_instances += 1
        n_calls += len(calls)
        feedback_on, fallback = _settings(instance_records)
        feedback_by_instance[instance] = feedback_on
        fallback_by_instance[instance] = fallback

        searches = [record for record in calls if record.get("tool") == SEARCH_TOOL]
        invokes = [record for record in calls if record.get("tool") == INVOKE_TOOL]
        n_searches += len(searches)
        n_invokes += len(invokes)

        task_calls = [record for record in calls if record.get("tool") in TASK_TOOLS]
        next_task: dict[int, dict | None] = {}
        for index, record in enumerate(task_calls):
            next_task[id(record)] = (
                task_calls[index + 1] if index + 1 < len(task_calls) else None
            )

        for record in searches:
            branch = (record.get("outcome") or {}).get("branch")
            following = next_task.get(id(record))
            following_tool = following.get("tool") if following else None
            if following_tool == INVOKE_TOOL:
                search_to_invoke += 1
            if branch == "matches":
                matches_searches += 1
                if following_tool == SEARCH_TOOL:
                    matches_research += 1
            if branch == "over_threshold":
                over_threshold_searches += 1
                if following_tool == INVOKE_TOOL:
                    over_threshold_invoke += 1
            if branch == "signpost":
                signpost_searches += 1
            if branch in ("over_threshold", "signpost"):
                hard_fail_searches += 1
            if branch is not None:
                response_chars.setdefault(str(branch), []).append(
                    int(record.get("response_chars") or 0)
                )
            judged = _judge_starvation(record, fallback)
            if judged == "starved":
                starvation += 1
                starvation_judged += 1
            elif judged == "clean":
                starvation_judged += 1
            elif judged == "skipped":
                starvation_skipped += 1

        count, long_count = _chain_stats(calls)
        chain_count += count
        long_chain_count += long_count

        for record in calls:
            tool = str(record.get("tool") or "")
            durations.setdefault(tool, []).append(float(record.get("duration_ms") or 0))

        for record in invokes:
            if record.get("is_error"):
                invoke_errors += 1
            if feedback_on:
                feedback_invokes += 1
                shown = record.get("shown_by")
                if not isinstance(shown, list) or not shown:
                    never_shown += 1

        for record in calls:
            if record.get("tool") != REPORT_TOOL_NAME:
                continue
            feedback = record.get("feedback")
            if not isinstance(feedback, dict):
                continue
            if feedback.get("round_status") != "reported":
                continue
            args = _args(record)
            usefulness[str(args.get("usefulness"))] += 1
            outcomes[str(args.get("outcome"))] += 1
            tags = args.get("issue_tags")
            if isinstance(tags, list):
                for tag in tags:
                    issue_tags[str(tag)] += 1
            verdict = args.get("prev_round_verdict")
            if verdict == "ok":
                prev_ok += 1
            elif verdict == "wrong":
                prev_wrong += 1
            rated: dict[str, str] = {}
            verdicts = args.get("tool_verdicts")
            if isinstance(verdicts, list):
                for entry in verdicts:
                    if not isinstance(entry, dict):
                        continue
                    target = entry.get("target")
                    value = entry.get("verdict")
                    if isinstance(target, str) and isinstance(value, str):
                        rated[target] = value
            for value in rated.values():
                verdict_targets += 1
                if value == "wrong_tool":
                    wrong_verdicts += 1

    cards = build_cards(records, FEEDBACK_GAP_SECONDS)
    round_cards = [
        card
        for card in cards
        if card.status in ("reported", "unreported") and card.calls
    ]
    n_rounds = len(round_cards)
    long_rounds = sum(
        1
        for card in round_cards
        if sum(1 for call in card.calls if call.get("tool") == SEARCH_TOOL) >= 10
    )

    for card in round_cards:
        invokes = sorted(
            [call for call in card.calls if call.get("tool") == INVOKE_TOOL],
            key=lambda record: record.get("seq", 0),
        )
        if not invokes:
            continue
        targets, results, card_next = _invoke_sequence(invokes)
        next_dist.update(card_next)

        single_den += 1
        if len(targets) == 1 and "data" in results:
            single_num += 1

        if card.status != "reported":
            continue

        rated: dict[str, str] = {}
        verdicts = card.report_args.get("tool_verdicts") or []
        for entry in verdicts:
            if not isinstance(entry, dict):
                continue
            target = entry.get("target")
            value = entry.get("verdict")
            if isinstance(target, str) and isinstance(value, str):
                rated[target] = value

        first_den += 1
        if rated.get(_invoke_target(invokes[0])) == "useful":
            first_num += 1

        # 存储的漏评按代理侧完整窗口写；窗口切轮时只保留卡片内的 target，
        # 保证分子不超过分母。
        unrated = [
            target
            for target in unrated_targets(card.feedback, card.report_args)
            if target in targets
        ]
        unrated_num += len(unrated)
        unrated_den += len(targets)

        for value in rated.values():
            if value in VERDICTS:
                verdict_dist[value] += 1
        verdict_dist["unrated"] += len(unrated)

    coverage_denominator = 0
    coverage_numerator = 0
    for card in round_cards:
        if not feedback_by_instance.get(card.instance or "", False):
            continue
        if not any(call.get("tool") in TASK_TOOLS for call in card.calls):
            continue
        coverage_denominator += 1
        if card.status == "reported":
            coverage_numerator += 1

    metrics: dict[str, Any] = {
        "search_to_invoke_rate": _rate(search_to_invoke, n_searches),
        "hard_fail_rate": _rate(hard_fail_searches, n_searches),
        "over_threshold_invoke_rate": _rate(
            over_threshold_invoke, over_threshold_searches
        ),
        "re_search_chain_count": chain_count,
        "re_search_chain_long_share": _rate(long_chain_count, chain_count),
        "keyword_starvation": starvation,
        "keyword_starvation_rate": _rate(starvation, starvation_judged),
        "keyword_starvation_skipped": starvation_skipped,
        "signpost_rate": _rate(signpost_searches, n_searches),
        "matches_research_rate": _rate(matches_research, matches_searches),
        "long_round_share": _rate(long_rounds, n_rounds),
        "report_coverage": _rate(coverage_numerator, coverage_denominator),
        "usefulness_dist": {key: usefulness[key] for key in USEFULNESS},
        "outcome_dist": {key: outcomes[key] for key in OUTCOMES},
        "issue_tags": dict(sorted(issue_tags.items())),
        "prev_round_wrong_rate": _rate(prev_wrong, prev_ok + prev_wrong),
        "wrong_tool_rate": _rate(wrong_verdicts, verdict_targets),
        "never_shown_invoke_rate": _rate(never_shown, feedback_invokes),
        "single_tool_round_share": _rate(single_num, single_den),
        "invoke_next_dist": {key: next_dist.get(key, 0) for key in NEXT_DIST_KEYS},
        "first_tool_useful_rate": _rate(first_num, first_den),
        "tool_verdict_dist": {key: verdict_dist[key] for key in VERDICT_KEYS},
        "unrated_target_rate": _rate(unrated_num, unrated_den),
        "invoke_error_rate": _rate(invoke_errors, n_invokes),
        "response_chars_by_branch": {
            branch: {
                "n": len(values),
                "mean": statistics.fmean(values),
                "max": max(values),
            }
            for branch, values in sorted(response_chars.items())
        },
        "duration_ms_p50": {
            tool: float(statistics.median(values))
            for tool, values in sorted(durations.items())
        },
    }
    return {
        "instances": n_instances,
        "n_searches": n_searches,
        "n_invokes": n_invokes,
        "n_calls": n_calls,
        "n_rounds": n_rounds,
        "metrics": metrics,
        "diagnostics": {
            "keyword_starvation_skipped": starvation_skipped,
            "bad_lines": 0,
        },
    }


def _append_payload(result: dict, window: dict) -> dict:
    return {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "window": window,
        "instances": result["instances"],
        "n_searches": result["n_searches"],
        "n_invokes": result["n_invokes"],
        "n_rounds": result["n_rounds"],
        "metrics": result["metrics"],
    }


def _render_table(result: dict, baseline: dict | None) -> str:
    lines = [
        f"instances={result['instances']} searches={result['n_searches']} "
        f"invokes={result['n_invokes']} rounds={result['n_rounds']} "
        f"bad_lines={result['diagnostics']['bad_lines']} "
        f"starvation_skipped={result['diagnostics']['keyword_starvation_skipped']}"
    ]
    lines.append(f"{'metric':<32} {'current':>14} {'baseline':>14} {'delta':>14}")
    before_metrics = baseline["metrics"] if baseline else {}
    for name in METRIC_ORDER:
        current = result["metrics"].get(name)
        before = before_metrics.get(name)
        if isinstance(current, dict) and set(current) == {"before", "after"}:
            before, current = current["before"], current["after"]
        delta = ""
        if isinstance(current, (int, float)) and isinstance(before, (int, float)):
            delta = f"{current - before:+.4f}"
        lines.append(
            f"{name:<32} {_format_value(current):>14} "
            f"{_format_value(before):>14} {delta:>14}"
        )
    return "\n".join(lines)


def _format_value(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, float):
        return f"{value:.4f}"
    return str(value)


def _append_json(path: str | Path, payload: dict) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(line + "\n")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Read call_log.jsonl and print the B12 effect ledger."
    )
    parser.add_argument("--log", required=True, help="path to call_log.jsonl")
    parser.add_argument("--since", default=None, help="inclusive ISO timestamp")
    parser.add_argument("--until", default=None, help="exclusive ISO timestamp")
    parser.add_argument(
        "--baseline-before", default=None, help="split baseline/current at this ISO time"
    )
    parser.add_argument(
        "--append",
        nargs="?",
        const="",
        default=None,
        help="append one JSON line (default: <log dir>/call_log.metrics.jsonl)",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args(argv)

    since = _parse_ts(args.since) if args.since else None
    until = _parse_ts(args.until) if args.until else None
    baseline_before = (
        _parse_ts(args.baseline_before) if args.baseline_before else None
    )
    if args.since and since is None:
        print(f"log_metrics: invalid --since: {args.since}", file=sys.stderr)
        return 2
    if args.until and until is None:
        print(f"log_metrics: invalid --until: {args.until}", file=sys.stderr)
        return 2
    if args.baseline_before and baseline_before is None:
        print(
            f"log_metrics: invalid --baseline-before: {args.baseline_before}",
            file=sys.stderr,
        )
        return 2

    try:
        records, bad_lines = load_jsonl(args.log)
    except OSError as exc:
        print(f"log_metrics: cannot read {args.log}: {exc}", file=sys.stderr)
        return 2

    window = {
        "since": args.since,
        "until": args.until,
        "baseline_before": args.baseline_before,
    }

    if baseline_before is not None:
        before_records, after_records = split_baseline(records, baseline_before)
        before_records = filter_window(before_records, since=since, until=until)
        after_records = filter_window(after_records, since=since, until=until)
        before = compute_metrics(before_records)
        result = compute_metrics(after_records)
        result["metrics"] = {
            name: {"before": before["metrics"].get(name), "after": value}
            for name, value in result["metrics"].items()
        }
    else:
        filtered = filter_window(records, since=since, until=until)
        before = None
        result = compute_metrics(filtered)

    result["diagnostics"]["bad_lines"] = bad_lines
    payload = _append_payload(result, window)

    if args.append is not None:
        target = (
            Path(args.append)
            if args.append
            else Path(args.log).resolve().parent / "call_log.metrics.jsonl"
        )
        _append_json(target, payload)

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print(_render_table(result, before))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
