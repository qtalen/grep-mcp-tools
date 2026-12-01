# round-feedback Specification

## Purpose
让模型在每轮工具使用结束后主动上报用户意图、上下文背景与工具使用体验；代理把报告钉到本进程的真实调用上并核对，为离线分析提供带标签的真实客户端数据。默认关闭，关闭时不改变任何可见行为。

## Requirements

### Requirement: 开关与工具注册

代理 SHALL 接受 argv 参数 `--feedback`（默认关）。开启时 SHALL 隐含开启调用日志（未提供 `--call-log` 时使用缺省路径）、在 stderr 输出 `feedback enabled: report_mcp_usage`（位于 `call log enabled` 行之后），并向 `tools/list` 注册第四个工具 `report_mcp_usage`。关闭时 MUST NOT 注册该工具、MUST NOT 创建日志文件、MUST NOT 改变三工具 description 或任何工具行为。开关在进程生命周期内静态，SHALL NOT 触发 list_changed 通知。

#### Scenario: 默认关闭零变化

- **WHEN** 启动代理时未提供 `--feedback`
- **THEN** `tools/list` 恰为三个工具，不创建日志文件，stderr 不含 `feedback enabled` 行

#### Scenario: 开启注册第四工具

- **WHEN** 以 `--feedback`（未给 `--call-log`）启动
- **THEN** `tools/list` 含 `report_mcp_usage` 共四个工具；config 同目录产生 `call_log.jsonl`；stderr 依次输出 `call log enabled: <path>` 与 `feedback enabled: report_mcp_usage`

#### Scenario: 沿用显式日志路径

- **WHEN** 以 `--feedback --call-log logs/call.jsonl` 启动
- **THEN** 日志写入 config 同目录下的 `logs/call.jsonl`，不另建缺省文件

#### Scenario: 只开调用日志不注册

- **WHEN** 以 `--call-log`（无 `--feedback`）启动
- **THEN** `tools/list` 仍为三个工具

### Requirement: 上报入参的必填字段与宽松签名

`report_mcp_usage` 的入参 SHALL 全部声明为不限类型（如 `Any`）、不设默认必填，协议层 MUST NOT 因缺少字段或类型不符拒绝调用；必填与类型校验全部由代理内部完成。必填字段：`user_message`（用户最新消息原文，≤2000 字符）、`intent`（≤400）、`used_targets`（≤30，可为空）、`outcome`（`done`/`partial`/`failed`/`no_tool_needed`）、`usefulness`（`hit`/`re_searched`/`miss`）。

#### Scenario: 全部必填有效

- **WHEN** 模型提交全部必填字段且取值合法
- **THEN** 工具返回固定文本 `Report recorded.`

#### Scenario: 只搜不调

- **WHEN** 本轮只调用过 `search_mcp_tool`、未调用任何上游工具
- **THEN** 以 `used_targets: []` 上报仍为有效报告

#### Scenario: 协议层不设必填

- **WHEN** 下游拉取 `tools/list` 查看 `report_mcp_usage` 的 inputSchema
- **THEN** schema 不把任何参数标记为 required

#### Scenario: 类型不符也进入工具

- **WHEN** 下游经协议把 `used_targets` 传成字符串 `"not-a-list"`（而非数组）
- **THEN** 协议层不拒绝该调用，代理判为 invalid 并返回 `Report rejected:` 纠正文案，日志留下 invalid 记录

### Requirement: 上报入参的可选字段

代理 SHALL 接受以下可选字段并按各自上限校验：`tool_verdicts`（≤30 条，每条 `{target, verdict}`，verdict 取 `useful`/`empty`/`error`/`wrong_tool`）、`friction`（≤800）、`context`（≤800）、`issue_tags`（`vocab_gap`/`param_confusion`/`desc_unclear`/`upstream_error`/`tool_useless`/`entry_tool_blind_spot`/`other`）、`irrelevant_targets`（≤30）、`topic`（≤40）、`is_followup`（bool）、`prev_round_verdict`（`ok`/`wrong`/`n/a`）、`model`（≤100）、`notes`（≤800）。

#### Scenario: 可选字段全缺

- **WHEN** 只提交五个必填字段
- **THEN** 报告有效，记录中不出现缺失的可选字段

#### Scenario: 逐工具 verdict

- **WHEN** 一轮调用过两个上游工具并分别给出 `useful` 与 `empty`
- **THEN** `tool_verdicts` 保留两条 `{target, verdict}`，顺序不限

### Requirement: 报告校验与重报

校验未通过的调用 SHALL 仍产生一条 call 记录（`round_status=invalid`），MUST NOT 关闭轮次窗口，并 SHALL 返回一句含问题清单的纠正文案供模型重报（每条 issue 的回显值截断至 100 字符）。必填缺失、枚举值非法、类型错误、未知 `issue_tags` 值、`tool_verdicts` 条目非法 SHALL 判为无效；文本字段或列表条数超上限 SHALL 截断并记入 `truncated`，MUST NOT 判为无效。invalid 记录的 `feedback` 块 SHALL 为 `{"round_status": "invalid", "issues": [...]}`（`issues` 为按上述判据生成的字符串列表，形如 `missing: intent` / `bad enum: outcome=x` / `bad type: used_targets`），`args` SHALL 为原始收到的参数。重报的有效报告 SHALL 接管同一窗口。

#### Scenario: 缺必填

- **WHEN** 报告缺少 `intent`
- **THEN** 记录 `round_status=invalid` 且 `feedback.issues` 含 `missing: intent`；工具返回 `Report rejected:` 开头的纠正文案；窗口起点不变

#### Scenario: 未知标签

- **WHEN** `issue_tags` 含 `not-a-tag`
- **THEN** 判为 invalid，`issues` 含未知值，原值在归一化结果中保留

#### Scenario: 超长截断不判无效

- **WHEN** `intent` 写 500 字符
- **THEN** 截断至 400 并记 `truncated: ["intent"]`，报告仍有效

#### Scenario: 重报接管窗口

- **WHEN** 一次 invalid 报告之后，同一轮再提交有效报告
- **THEN** 有效报告 `round_status=reported` 且窗口包含 invalid 之前的调用

### Requirement: 轮次窗口与调用链接

代理 SHALL 以「上一条 `round_status=reported` 的报告记录之后、相邻调用的空闲间隔（下一次调用开始时刻 − 上一次调用结束时刻）≤10 分钟」确定本轮窗口；窗口含至少一条 `search_mcp_tool` 或 `invoke_this_tool` 调用时报告 SHALL 记为 `reported` 并推进窗口起点，否则记为 `orphan` 且不推进。窗口内全部代理调用（含 `check_mcp_status`）SHALL 归属于该轮。报告记录的 `feedback` 块 SHALL 含 `round_start_seq`（本轮第一条被计入调用的 seq，空窗口为 null）、`searches`、`invokes`（每项含 `seq`/`target`/`claimed`）、`status_calls`、`unverified_claims`、`unclaimed_invokes`、`round_status`、`truncated`。

#### Scenario: 正常链接

- **WHEN** 一轮内依次发生 search、invoke、search、invoke，随后提交声称调用过这两个 target 的报告
- **THEN** `feedback.searches` 含两条 search 的 seq，`invokes` 两条且 `claimed=true`，`unverified_claims` 与 `unclaimed_invokes` 为空，`round_status=reported`

#### Scenario: 声称未实际调用

- **WHEN** 报告声称调用过某 target，但窗口内没有该 target 的 invoke
- **THEN** 该 target 进入 `unverified_claims`

#### Scenario: 实际调用未声称

- **WHEN** 窗口内有 invoke 但报告的 `used_targets` 未列出
- **THEN** 该 invoke 的 seq 进入 `unclaimed_invokes` 且 `claimed=false`

#### Scenario: 空窗口为 orphan

- **WHEN** 报告之前本进程没有任何调用记录
- **THEN** `round_status=orphan`，`round_start_seq` 为 null，窗口起点不推进

#### Scenario: 只有 status 调用也是 orphan

- **WHEN** 报告之前窗口内只有 `check_mcp_status` 调用
- **THEN** `round_status=orphan`，`round_start_seq` 为该 status 调用的 seq，窗口起点不推进

#### Scenario: 重复报告为 orphan

- **WHEN** 同一轮内已有一条 `round_status=reported` 的报告之后没有新调用，又提交一条报告
- **THEN** 第二条记为 `orphan`，不推进窗口起点

#### Scenario: 空闲超时截断窗口

- **WHEN** 相邻调用的空闲间隔超过 10 分钟
- **THEN** 窗口在间隔处截断，更早的调用不计入本轮

#### Scenario: 长调用不劈轮

- **WHEN** 单次 invoke 执行耗时 12 分钟，随后立即提交报告
- **THEN** 该 invoke 仍属于本轮（空闲间隔按调用结束到下一次开始计算）

### Requirement: 报告记录的参数与响应

有效报告的 call 记录 `args` SHALL 为校验归一化后的报告，是「call 记录参数原始未归一化」规则唯一的例外；invalid 报告的 `args` SHALL 为原始收到的参数。报告记录 `args` 截断上限 SHALL 为 20000 字符、`response` 上限 SHALL 为 2000 字符，`args_chars`/`response_chars` SHALL 恒记截断前总长。报告记录 `is_error` SHALL 为 false、`error_kind` SHALL 为 null。写盘失败 SHALL NOT 改变工具返回值。

#### Scenario: 有效报告归一化

- **WHEN** 报告含重复空白与超长字段并校验通过
- **THEN** 记录的 `args` 为归一化后的报告，`truncated` 列出被截断字段

#### Scenario: 无效报告保留原始参数

- **WHEN** 报告因枚举非法被判 invalid
- **THEN** 记录的 `args` 为模型原始提交的参数，`feedback.round_status=invalid`

#### Scenario: 超过三工具上限不截断

- **WHEN** 报告序列化后为 12000 字符（低于 20000、高于三工具的 8000）
- **THEN** 记录 `args` 不截断，`args_chars` 为实际总长

#### Scenario: 写盘失败不影响返回

- **WHEN** 日志在运行中不可写，报告通过校验
- **THEN** 工具仍返回 `Report recorded.`，影响仅为 stderr 一行提示
