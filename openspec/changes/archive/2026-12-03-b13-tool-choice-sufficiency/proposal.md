# Proposal: b13-tool-choice-sufficiency

## Why

代理新挂了第二个上游服务，两个服务功能大量重叠。关注点从「有没有调到能拿数据的工具」转为「有没有调到对的工具」。用户的真值定义：最先调的工具把想要从它拿的信息给全了就是调对；没给全（给 0 也算）就得换别的工具去拿同一种信息，前面那个工具算没调够。同一工具为了翻页再调不算切换——第一次选中它时调对与否就已经定了。

现有 `call_log.jsonl`（471 次 invoke / 38 个有调用的轮次 / 6 份有效报告）按这个定义手算：整轮只调一个工具且拿到数据 9/38（23.7%）；换过工具 29 轮、共 168 次切换，其中 146 次是「前一次有数据后换」，原因（各要一种信息还是数据不对）现有日志判不了；`tool_verdicts` 缺「给了一部分」这一档，也没说同一工具多次调用怎么算，6 份报告 4 份填、18 个调过目标漏 6 个（33%）。另一类情况代理客观上看不见：拿到了数据、但数据不是想要的，只能模型回答。

## What Changes

- **BREAKING（仅 `--feedback` 面）**：`tool_verdicts` 枚举四值扩为五值，新增 `partial`；`useful` 语义改为「想要从它拿的信息都拿到了」（一个意图需要多个工具各给一块时，每个工具都评 `useful`；翻页、多只代码分批多次调用也算一次 `useful`）。
- `tool_verdicts` 改为按 distinct target 聚合：每个本轮调用过的工具一条，同一工具所有调用合起来评一次。参数说明写明「本轮调用过工具即须填写」，但**漏评不判报告无效**——代理在核对块 `feedback.unrated_targets` 记录漏了哪些，报告数 ≥10 份后漏评 >20% 再议打回。
- 有效报告的 `feedback` 块新增 `unrated_targets: [str]`：窗口内 invoke 过的 distinct target 中没有评价条目的，按首次调用顺序；全评为 `[]`；恒写。invalid 记录的块形状不变。
- 离线回放 `tools/feedback_replay.py`：verdict 白名单改为导入 `grep_mcp_tools.feedback.VERDICTS`；invoke 时间线行尾追加 `result=data|empty|error|unknown`；卡片新增逐工具评价、最先工具命中、每次切换原因、同工具连调、漏评、自报与日志打架标记；汇总新增一张独立的按 distinct target 的 verdict 表（含 `partial` / `unrated`）、first tool 计数、换工具原因分布、漏评率，既有 `## Per-tool verdicts` 表不动。
- 离线指标 `tools/log_metrics.py` 新增 5 个「选择充分性」指标：`single_tool_round_share`、`invoke_next_dist`、`first_tool_useful_rate`、`tool_verdict_dist`、`unrated_target_rate`；引入只住 `tools/` 的 invoke 结果启发式分类。分类与漏评取用放在共享模块 `tools/invoke_results.py`，回放与指标共用。
- 效果账本 `docs/design/metrics.md`、D-43、O-13 与批次文档已随设计圣经落盘（本 change 不改动，实施与归档时只做核对与回写）。

## Capabilities

### New Capabilities

（无）

### Modified Capabilities

- `round-feedback`: `tool_verdicts` 扩档为五值并按 distinct target 聚合；`useful` 语义改为「给全」；描述层必填但漏评不判无效；核对块新增 `unrated_targets`；离线回放新增选择充分性卡片与汇总。
- `log-metrics`: 新增「选择充分性」指标定义（5 个指标 + invoke 结果启发式 + 漏评取用规则）；`wrong_tool_rate` 分母明确按 distinct target 计并包含 `partial`。

## Impact

- 代码：`src/grep_mcp_tools/feedback.py`（`VERDICTS`、两处说明文案、`link_report`）；`tools/invoke_results.py`（新增共享分类与漏评取用）；`tools/feedback_replay.py`；`tools/log_metrics.py`。`server.py` / `calllog.py` 不动。
- 测试：`tests/unit/test_feedback_report.py`、`test_feedback_window.py`、`test_feedback_wiring.py`、`test_invoke_results.py`（新增）、`test_feedback_replay.py`、`test_log_metrics.py`、`test_readme_feedback.py`、`tests/e2e/test_g_feedback.py`。
- 文档与契约（本 change 阶段）：`docs/design/batches/B13-tool-choice-sufficiency.md`（设计圣经已新增，实施时回写记录）、`README.md`、`CHANGELOG.md`、`openspec/specs/round-feedback`、`openspec/specs/log-metrics`。`metrics.md` / `decisions.md` / `architecture.md` / `roadmap.md` / `B10` 已在设计圣经阶段落盘，归档时只核对不重写。
- 下游可见行为：默认关零变化；`--feedback` 开启时第四工具的参数说明与 description 变长（模型看到的上报要求更明确），报告记录多一个核对字段。
- 依赖：无新增第三方依赖；离线工具继续复用既有脚本与包内常量。
