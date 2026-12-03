# Spec Delta: round-feedback

## MODIFIED Requirements

### Requirement: 上报入参的可选字段

代理 SHALL 接受以下可选字段并按各自上限校验：`tool_verdicts`（≤30 条，每条 `{target, verdict}`，verdict 取 `useful`/`partial`/`empty`/`error`/`wrong_tool`）、`friction`（≤800）、`context`（≤800）、`issue_tags`（`vocab_gap`/`param_confusion`/`desc_unclear`/`upstream_error`/`tool_useless`/`entry_tool_blind_spot`/`other`）、`irrelevant_targets`（≤30）、`topic`（≤40）、`is_followup`（bool）、`prev_round_verdict`（`ok`/`wrong`/`n/a`）、`model`（≤100）、`notes`（≤800）。

`tool_verdicts` SHALL 按 distinct target 聚合：每个本轮调用过的工具一条，同一工具的所有调用合起来评一次，翻页、多只代码分批不改变评价。语义 SHALL 为：`useful` = 想要从它拿的信息都拿到了（一个意图需要多个工具各给一块时，每个工具都评 `useful`；同一工具多次调用拿齐也算一次 `useful`）；`partial` = 问它要某样东西只给了一部分、剩下给不了；`empty` = 没有返回可用内容；`error` = 调用失败；`wrong_tool` = 不是干这件事的合适工具。`tool_verdicts` 的参数说明 SHALL 写明「本轮调用过工具即须填写」，并包含 `Required whenever`、`every one of them is useful`、`gave only some of that` 三个口径短语；`report_mcp_usage` 的 description SHALL 以 `Rate every tool you invoked.` 取代旧的「可选地补充逐工具评价」措辞。

该字段是「描述层必填、校验层不强制」：模型本轮调用过工具但缺少某个 target 的评价时，代理 MUST NOT 因此判报告无效；漏评由核对块 `unrated_targets` 记录（见「轮次窗口与调用链接」）。同一 target 出现多条评价时报告仍有效，离线聚合取最后一条。

#### Scenario: 可选字段全缺

- **WHEN** 只提交五个必填字段
- **THEN** 报告有效，记录中不出现缺失的可选字段

#### Scenario: 逐工具 verdict

- **WHEN** 一轮调用过两个上游工具并分别给出 `useful` 与 `empty`
- **THEN** `tool_verdicts` 保留两条 `{target, verdict}`，顺序不限

#### Scenario: 新增 partial

- **WHEN** 一轮对一个上游工具给出 `verdict: "partial"`
- **THEN** 报告有效且该条 `{target, "partial"}` 原样保留

#### Scenario: 同一工具多次调用评一次

- **WHEN** 一轮对同一 target 先后翻页调用 3 次，`tool_verdicts` 只给它一条 `useful`
- **THEN** 报告有效，该 target 不算漏评；不会因 3 次调用要求 3 条评价

#### Scenario: 漏评不判无效

- **WHEN** 本轮调用过两个上游工具，但 `tool_verdicts` 只评价了其中一个
- **THEN** 报告仍有效（`Report recorded.`），缺失的评价由 `feedback.unrated_targets` 记录

#### Scenario: 参数说明锁住口径

- **WHEN** 下游拉取 `tools/list` 查看 `tool_verdicts` 的参数说明与 `report_mcp_usage` 的 description
- **THEN** 说明含 `Required whenever`、`every one of them is useful`、`gave only some of that`，description 含 `Rate every tool you invoked.`

#### Scenario: verdict 类型错仍无效

- **WHEN** `tool_verdicts` 某条的 `verdict` 是列表（不可哈希）或缺 `target`
- **THEN** 报告判为 invalid，`issues` 含 `bad tool_verdicts: <index>`

### Requirement: 轮次窗口与调用链接

代理 SHALL 以上一条 `round_status=reported` 报告之后、相邻调用空闲间隔（end→start）≤10 分钟确定本轮窗口；窗口含至少一条 search/invoke 时记为 `reported` 并推进起点，否则 `orphan` 不推进。窗口内全部代理调用（含 `check_mcp_status`）归属该轮。`feedback` 块 SHALL 含 `round_start_seq`、`searches`、`invokes`（含 `seq`/`target`/`claimed`）、`status_calls`、`unverified_claims`、`unclaimed_invokes`、`round_status`、`truncated`、`unrated_targets`。`unrated_targets` SHALL 为窗口内 invoke 过的 distinct target 中没有 `tool_verdicts` 条目的 target，按首次被调用顺序排列，全评了为 `[]`，有效报告恒写；invalid 记录的 `feedback` 块仍只含 `{round_status, issues}`。`unverified_claims` SHALL 在 `claimed − invoked` 后剔除代理自身工具名（可带 `服务名__` 前缀）；`invokes[].claimed` 与 `unclaimed_invokes` SHALL 仍按原始 `used_targets` 计算。

#### Scenario: 正常链接

- **WHEN** 一轮内依次发生 search、invoke、search、invoke，随后提交声称调用过这两个 target 的报告
- **THEN** `feedback.searches` 含两条 search 的 seq，`invokes` 两条且 `claimed=true`，`unverified_claims` 与 `unclaimed_invokes` 为空，`round_status=reported`，`unrated_targets` 按报告实际评价计算

#### Scenario: 声称未实际调用

- **WHEN** 报告声称调用过某上游 target，但窗口内没有该 target 的 invoke（形如代理自身工具名的条目见下条）
- **THEN** 该 target 进入 `unverified_claims`

#### Scenario: 入口工具不算未验证

- **WHEN** 报告把 `search_mcp_tool` 或 `服务名__search_mcp_tool` 列入 `used_targets`，窗口内没有对应 invoke
- **THEN** 该条目 MUST NOT 进入 `unverified_claims`；`args.used_targets` 中该条目仍保留（不因本规则剔除，仅按既有归一化去首尾空白）

#### Scenario: 实际调用未声称

- **WHEN** 窗口内有 invoke 但报告的 `used_targets` 未列出
- **THEN** 该 invoke 的 seq 进入 `unclaimed_invokes` 且 `claimed=false`

#### Scenario: 漏评目标按首次调用顺序

- **WHEN** 窗口内依次调用 `A`、`B`、`A`（`A` 调两次），报告只评价了 `A`
- **THEN** `unrated_targets` 为 `["B"]`（去重、按首次调用顺序，不重复列 `A`）

#### Scenario: 全评目标为空列表

- **WHEN** 窗口内调用过的每个 distinct target 都有评价条目
- **THEN** `unrated_targets` 为 `[]`，键仍存在

#### Scenario: 评了没调过的目标被忽略

- **WHEN** `tool_verdicts` 含一个未在本轮窗口 invoke 过的 target
- **THEN** 该条目不影响 `unrated_targets`（按实际调用集合计算）

#### Scenario: 无调用的有效报告

- **WHEN** 只搜不调、窗口内没有任何 invoke，报告有效
- **THEN** `unrated_targets` 为 `[]`

#### Scenario: invalid 块形状不变

- **WHEN** 报告判为 invalid
- **THEN** 记录的 `feedback` 块只含 `round_status` 与 `issues`，不含 `unrated_targets`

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

## ADDED Requirements

### Requirement: 选择充分性回放卡片

离线脚本 `tools/feedback_replay.py` SHALL 在既有轮次卡片上增加选择充分性视图：verdict 白名单从 `grep_mcp_tools.feedback.VERDICTS` 导入；invoke 结果分类与 `log-metrics`「选择充分性轮内序列与结果分类」同源。reported 卡片 SHALL 输出逐工具评价、`first tool`、`switches:`、同工具连调压缩、漏评与打架标记；unreported 卡片只输出客观部分，MUST NOT 虚构模型评价。打架标记 SHALL 为：某工具被评 `useful`，但该工具本轮没有任何一次 invoke 结果为 `data`（`empty` / `error` / `unknown` 均算未拿到），与是否换工具无关。

#### Scenario: verdict 表含 partial 与 unrated

- **WHEN** 回放一份报告，其 `tool_verdicts` 含 `useful`、`partial` 与一条漏评
- **THEN** 卡片逐工具评价行显示三者，汇总 verdict 表含 `partial` 与 `unrated` 列

#### Scenario: 最先工具命中

- **WHEN** 一轮最先调用的 target 评 `useful`
- **THEN** 卡片 `first tool` 行为 `→ hit`，汇总 `first tool` 计数加一

#### Scenario: 最先工具漏评算未命中

- **WHEN** 一轮最先调用的 target 没有评价条目
- **THEN** 卡片 `first tool` 行为 `(unrated)`，汇总按未命中计

#### Scenario: 换工具原因

- **WHEN** A 返回数据后换到 B，且模型把 A 评为 `useful`
- **THEN** `switches:` 行显示 `A→B after data` 与 `another piece` 归因，跨服务时标 `[cross-service]`

#### Scenario: 同工具连调压缩

- **WHEN** 同一 target 在轮内连续调用 5 次，其中 4 次前一次有数据、1 次前一次为空
- **THEN** 卡片压成一行并分别显示 `after data` 与 `retry after empty` 计数

#### Scenario: 打架标记只看是否拿到过数据

- **WHEN** A 依次 returns data、data、empty，随后换到 B，模型评 A=useful
- **THEN** 卡片 MUST NOT 标 `[self-report disagrees with log]`（A 本轮拿到过数据）

#### Scenario: 全空却评 useful 才标打架

- **WHEN** A 本轮所有 invoke 都为空、失败或 unknown，模型仍评 A=useful
- **THEN** 卡片标 `[self-report disagrees with log]`，与是否换工具无关

#### Scenario: 未上报只出客观部分

- **WHEN** 回放一段未上报调用
- **THEN** 卡片输出 `first tool: <target>`、`switches:` 与同工具连调等客观行，不出现模型 verdict 归因

### Requirement: 选择充分性回放汇总与旧日志兼容

汇总 SHALL 新增一张独立的按 distinct target 的 verdict 表（含 `partial` / `unrated`），既有 `## Per-tool verdicts` 表及其行 MUST NOT 改动；另增 `first tool` 的 hit/miss/unrated 计数（只统计 reported 且含 invoke 的轮，与 `first_tool_useful_rate` 同口径）、换工具原因分布（前一次 `data`/`miss`/`unknown` × 模型归因 × 同服务/跨服务）与漏评率。漏评取用规则与 `log-metrics`「漏评数据取用规则」共用。旧日志输出 SHALL 只增不改：原有行既有文本不变，仅在既有 invoke 行尾追加 `result=`，其余新增行追加在后。只读、打包与旁挂约束同「离线回放基础契约」。

#### Scenario: 汇总新增块

- **WHEN** 回放含多轮 reported / unreported 的日志
- **THEN** 汇总出现新的 verdict 表（含 `partial` / `unrated`）、`first tool` 计数、换工具原因分布与漏评率，既有 `## Per-tool verdicts` 表头与行逐字不变

#### Scenario: 旧记录补算漏评

- **WHEN** 回放记录没有 `feedback.unrated_targets` 键，但有 `feedback.invokes` 与 `args.tool_verdicts`
- **THEN** 脚本用两者差集补算漏评，不崩溃，卡片照常输出

#### Scenario: 旧输出只增不改

- **WHEN** 回放旧日志
- **THEN** 原有行既有文本不变，仅 invoke 行尾多出 `result=`，其余新增行追加在后

