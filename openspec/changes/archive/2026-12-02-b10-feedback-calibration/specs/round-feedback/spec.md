# Spec Delta

## MODIFIED Requirements

### Requirement: 上报入参的必填字段与宽松签名

`report_mcp_usage` 的入参 SHALL 全部声明为不限类型（如 `Any`）、不设默认必填，协议层 MUST NOT 因缺少字段或类型不符拒绝调用；必填与类型校验全部由代理内部完成。必填字段：`user_message`（用户最新消息原文，≤2000 字符）、`intent`（≤400）、`used_targets`（≤30，可为空）、`outcome`（`done`/`partial`/`failed`/`no_tool_needed`）、`usefulness`（`hit`/`re_searched`/`miss`）。`used_targets` 的参数说明 SHALL 明确其只列上游 `server__tool` target、不列代理自身工具名（`search_mcp_tool` / `invoke_this_tool` / `check_mcp_status` / `report_mcp_usage`）。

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

#### Scenario: 参数说明排除入口工具

- **WHEN** 下游拉取 `tools/list` 查看 `report_mcp_usage` 的 `used_targets` 说明
- **THEN** 说明要求只列上游 `server__tool` target，并明确不列 `search_mcp_tool` / `invoke_this_tool` / `check_mcp_status` / `report_mcp_usage`

### Requirement: 轮次窗口与调用链接

代理 SHALL 以「上一条 `round_status=reported` 的报告记录之后、相邻调用的空闲间隔（下一次调用开始时刻 − 上一次调用结束时刻）≤10 分钟」确定本轮窗口；窗口含至少一条 `search_mcp_tool` 或 `invoke_this_tool` 调用时报告 SHALL 记为 `reported` 并推进窗口起点，否则记为 `orphan` 且不推进。窗口内全部代理调用（含 `check_mcp_status`）SHALL 归属于该轮。报告记录的 `feedback` 块 SHALL 含 `round_start_seq`（本轮第一条被计入调用的 seq，空窗口为 null）、`searches`、`invokes`（每项含 `seq`/`target`/`claimed`）、`status_calls`、`unverified_claims`、`unclaimed_invokes`、`round_status`、`truncated`。`unverified_claims` SHALL 在 `claimed − invoked` 的基础上再剔除形如代理自身工具名（可带 `服务名__` 前缀）的条目；`invokes[].claimed` 与 `unclaimed_invokes` SHALL 仍按原始 `used_targets` 计算。

#### Scenario: 正常链接

- **WHEN** 一轮内依次发生 search、invoke、search、invoke，随后提交声称调用过这两个 target 的报告
- **THEN** `feedback.searches` 含两条 search 的 seq，`invokes` 两条且 `claimed=true`，`unverified_claims` 与 `unclaimed_invokes` 为空，`round_status=reported`

#### Scenario: 声称未实际调用

- **WHEN** 报告声称调用过某上游 target，但窗口内没有该 target 的 invoke（形如代理自身工具名的条目见下条）
- **THEN** 该 target 进入 `unverified_claims`

#### Scenario: 入口工具不算未验证

- **WHEN** 报告把 `search_mcp_tool` 或 `服务名__search_mcp_tool` 列入 `used_targets`，窗口内没有对应 invoke
- **THEN** 该条目 MUST NOT 进入 `unverified_claims`；`args.used_targets` 中该条目仍保留（不因本规则剔除，仅按既有归一化去首尾空白）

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

### Requirement: 离线回放基础契约

仓库内离线脚本 `tools/feedback_replay.py` SHALL 读取一个或多个 `call_log.jsonl`，输出轮次卡片与汇总：默认写 stdout，提供 `--out DIR` 时写 `DIR/rounds.md` 与 `DIR/summary.md`。脚本 MUST 纯读日志、不启动代理、不修改日志，且 MUST NOT 进入 wheel/sdist。汇总的 D-30 映射残余桶标签 SHALL 为 `no_failure`（覆盖 `outcome` 为 `done` 或 `no_tool_needed` 的非失败轮）；回放 SHALL 在读取既有日志时对每张轮次卡片的 `feedback.unverified_claims` 剔除形如代理自身工具名（可带 `服务名__` 前缀）的条目，卡片与汇总同源，且 MUST NOT 改动 `args.used_targets`。

#### Scenario: 默认输出到 stdout

- **WHEN** 运行 `tools/feedback_replay.py call_log.jsonl`
- **THEN** stdout 出现轮次卡片与汇总，日志文件不被修改

#### Scenario: 输出到目录

- **WHEN** 运行时提供 `--out report/`
- **THEN** 生成 `report/rounds.md` 与 `report/summary.md`

#### Scenario: 不进安装包

- **WHEN** 构建 wheel 与 sdist
- **THEN** 两个产物都不含 `tools/feedback_replay.py`

#### Scenario: 残余桶标签为 no_failure

- **WHEN** 回放一条 `usefulness=hit` 且 `outcome=done`（或 `outcome=no_tool_needed`）的报告
- **THEN** 汇总的 D-30 映射列为 `no_failure=<n>`，MUST NOT 出现 `unmapped=`

#### Scenario: 旧日志假阳性在回放中剔除

- **WHEN** 回放含 `feedback.unverified_claims: ["服务名__search_mcp_tool"]` 的改前日志
- **THEN** 该卡片与汇总都不再显示该条未验证声称，`args.used_targets` 内容不变
