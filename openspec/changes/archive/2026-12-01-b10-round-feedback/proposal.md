# Proposal

## Why

`call_log.jsonl` 只记调用侧事实（关键词、批次 target、参数、结果、错误），记不到用户意图、上下文背景、搜索结果好不好用与任务结果——真实客户端日志因此没有标签，O-03（跨服务只读探索判分）自 2026-11-06 阻塞，M2 选择差无法由单臂日志判定。MCP 协议里代理永远看不到对话，这三样只有模型知道；给模型一个显式的上报通道、再把报告与代理自己的调用记录核对起来，才能让真实客户端日志变成可归因的数据。

## What Changes

- 新增 argv `--feedback`（默认关）：开启时隐含开启调用日志（未给 `--call-log` 时用缺省路径），stderr 多一行 `feedback enabled: report_mcp_usage`。
- 新增第四个工具 `report_mcp_usage`（仅 `--feedback` 开启时注册）：模型每轮用完 search/invoke 后上报用户消息原文、意图、用过的 target、轮级 outcome/usefulness、逐工具 verdict、摩擦描述、issue 标签、话题标签与上一轮裁决。签名全部可选、宽松类型，代理内部校验；无效报告落盘不关窗、返回纠正文案、可重报。
- 轮次与核对：代理按「上一条 `round_status=reported` 的报告 + 空闲间隔 ≤10 分钟」确定窗口，把报告声称的 target 与本进程实际 invoke 对上，写入 `feedback` 核对块（`round_start_seq` / `searches` / `invokes` / `status_calls` / `unverified_claims` / `unclaimed_invokes` / `round_status` / `truncated`）。
- 调用日志字段扩展（只增不改）：`startup.feedback`、`session.client`、search `loose_targets`、invoke `shown_by`；report 记录的 `args` 为校验归一化后的报告（原始未归一化的唯一例外）且上限 20000；invalid 报告 `feedback={round_status:"invalid", issues:[...]}`、`args` 为原始参数。
- description 注入面：`--feedback` 开启时 `search_mcp_tool` 与 `invoke_this_tool` 的 description 末尾各追加一句固定指路（英文、领域中立）。
- 仓库内新增离线回放脚本 `tools/feedback_replay.py`（不进 wheel/sdist）：把日志切成轮次卡片并出汇总（含 D-30 归因映射列）。
- 默认关时零变化：`tools/list` 仍为三工具、三工具 description 不变、不建日志文件、stderr 无新增。
- 非 **BREAKING**：默认产品面（三工具、settings 键表、stdout 零污染）不变；新增字段均为并列字段，旧解析不受影响。

## Capabilities

### New Capabilities

- `round-feedback`: 轮次反馈上报——`--feedback` 开关与第四个上报工具的注册、入参 schema 与内部校验、轮次窗口与调用链接、`feedback` 核对块、以及开启时的 description 指路句。

### Modified Capabilities

- `call-log`: 新增 `startup.feedback`、`session.client`、search `loose_targets`、invoke `shown_by`、report `feedback` 块与 20000 args 上限；`report` 记录 `args` 为校验归一化后的报告；invalid 报告形状。
- `tool-description`: 新增一条 requirement——`--feedback` 开启时 `search_mcp_tool` / `invoke_this_tool` description 末尾追加固定指路句，关闭时不得出现。

## Impact

- 代码：新增 `src/grep_mcp_tools/feedback.py`（校验/窗口/链接纯函数与文案常量）；`calllog.py`（新字段、`args_limit`、`call()` 返回 seq）；`search.py`（`SearchResponse.loose_tools`）；`server.py`（`_FeedbackTracker`、条件注册、`_observe` 接线、clientInfo、指路句）；`__main__.py`（`--feedback`）。约 300~400 行。
- 测试：六个新单测文件（report/window/wiring/cli/replay + copy-no-fixtures 增例），G 区新增 e2e 变体（约 +6~7s，`-n 4` 守 150s 线）；真实 Cherry Studio 一轮对话日志作交付证据。
- 文档：设计圣经已同步（D-40、D-32 修订、B10 批次文档）；README 增 `--feedback` 用法与隐私警告；`.gitignore` 增 `call_log.annotations.jsonl`。
- 体积与隐私：开启时第四个工具与两句指路文案产生常驻增量（估算 +250~400 token，实施实测回写 vision）；报告含用户消息原文，敏感级同 invoke params，仅限测试/诊断开启。
- 开放项：O-09（观测者效应，首份真实日志到货后对比基线）；为 O-03 提供真实客户端标签。
