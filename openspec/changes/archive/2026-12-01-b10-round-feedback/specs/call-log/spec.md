# Spec Delta

## ADDED Requirements

### Requirement: 上报通道日志字段

`startup` 记录 SHALL 恒含 `feedback`（bool，表示 `--feedback` 开关状态）；`session` 记录 SHALL 恒含 `client`（`{name, version}` 对象，取自握手 clientInfo，取不到记 null）。`--feedback` 开启时，`search_mcp_tool` 的 call 记录 SHALL 含并列的 `loose_targets`（批次中 `[loose]` 补充条目的 `server__tool` 列表），`invoke_this_tool` 的 call 记录 SHALL 含 `shown_by`（本进程内该 target 曾出现的 search `seq` 列表，每项含 `loose` 布尔标记，取调用时刻之前的快照）；关闭时 MUST NOT 写这两个字段，其余记录形状与既有契约一致。

#### Scenario: startup 标开关状态

- **WHEN** 以 `--call-log` 单独启动
- **THEN** `startup` 记录含 `feedback: false`；以 `--feedback` 启动时为 `true`

#### Scenario: session 记客户端身份

- **WHEN** 旧代 initialize 握手携带 `clientInfo: {name, version}`
- **THEN** `session` 记录 `client` 为该对象的 name/version；取不到时记 null

#### Scenario: search 记录 loose 条目

- **WHEN** `--feedback` 开启，partial 响应含拆词补充条目
- **THEN** 该 search 记录的 `targets` 与并列的 `loose_targets` 分别列出整串命中与补充条目的 target

#### Scenario: invoke 记录 shown_by

- **WHEN** `--feedback` 开启，某 target 先出现在两次 search 批次中，随后被 invoke
- **THEN** 该 invoke 记录的 `shown_by` 含两个 search 的 seq，条目带 `loose` 标记

#### Scenario: 关闭时无反馈字段

- **WHEN** 以 `--call-log` 单独启动并产生 search/invoke
- **THEN** 两类记录都不含 `loose_targets` / `shown_by`

## MODIFIED Requirements

### Requirement: 调用日志开关与路径解析

代理 SHALL 接受 argv 参数 `--call-log [path]` 作为调用日志开关，缺省关闭；提供 `--feedback` 时视同提供 `--call-log`（路径解析规则相同，见 `round-feedback`）。未提供 `--call-log` 且未提供 `--feedback` 时 MUST NOT 创建日志文件、MUST NOT 改变任何工具行为。提供但省略路径时，日志路径 SHALL 为 config 文件同目录下的 `call_log.jsonl`；提供相对路径时 SHALL 按 config 文件同目录解析（与 `index_dir` 同纪律）。开启时 stderr SHALL 输出一行 `call log enabled: <path>`，stdout MUST 保持协议通道零污染。

#### Scenario: 默认关闭

- **WHEN** 启动代理时既未提供 `--call-log` 也未提供 `--feedback`
- **THEN** config 目录下不产生 `call_log.jsonl`，三工具行为与既有实现一致

#### Scenario: 无路径值使用缺省路径

- **WHEN** 以 `--call-log`（无路径值）启动，config 位于 `/tmp/x/config.json`
- **THEN** 日志写入 `/tmp/x/call_log.jsonl`

#### Scenario: 相对路径按 config 目录解析

- **WHEN** 以 `--call-log logs/call.jsonl` 启动且进程 cwd 与 config 目录不同
- **THEN** 日志写入 config 同目录下的 `logs/call.jsonl`

#### Scenario: 绝对路径原样生效

- **WHEN** 以 `--call-log D:/logs/call.jsonl` 启动
- **THEN** 日志写入该绝对路径

#### Scenario: feedback 隐含开启日志

- **WHEN** 以 `--feedback`（无 `--call-log`）启动，config 位于 `/tmp/x/config.json`
- **THEN** 日志写入 `/tmp/x/call_log.jsonl`，stderr 先输出该路径再输出 `feedback enabled: report_mcp_usage`

### Requirement: call 记录字段

每条 `call` 记录 SHALL 含工具名、原始参数（不归一化；例外：`report_mcp_usage` 记录的 `args` 为校验归一化后的报告，见 `round-feedback`）、耗时毫秒、`is_error`、`error_kind`、`response_chars`、`response`。`search_mcp_tool` 记录另 SHALL 含结构化 `outcome`（分支与命中数）与 `targets`（返回批次的 `server__tool` 列表）。`response_chars`/`args_chars` SHALL 恒为截断前总长。多内容响应文本拼接、非文本以 `[<type>]` 占位。

#### Scenario: search 记录分支与 targets

- **WHEN** 调用 `search_mcp_tool(["hr","leave"])` 返回 3 条 AND 全命中
- **THEN** 该 call 记录 `outcome.branch = "matches"`、`outcome.hits = 3`，`targets` 列出 3 个 `server__tool`

#### Scenario: search 记录零命中分支

- **WHEN** 搜索无任何命中并返回服务名路标
- **THEN** 该 call 记录 `outcome.branch = "signpost"`、`targets` 为空

#### Scenario: invoke 记录原始参数

- **WHEN** 下游以 `params: null` 调用某无参工具
- **THEN** 该 call 记录 `args` 保留 `null`，不写成 `{}`

#### Scenario: check_mcp_status 记录

- **WHEN** 调用 `check_mcp_status()`
- **THEN** 产生一条 `tool` 为 `check_mcp_status` 的 call 记录，`response` 含状态文本

### Requirement: 截断与体积

search/status 的响应 SHALL 记全文；invoke 的响应 SHALL 截断至 4000 字符；三工具的参数 SHALL 按 `json.dumps(..., ensure_ascii=False)` 序列化后超过 8000 字符时截断。`report_mcp_usage` 的参数与响应上限 SHALL 遵循 `round-feedback`「报告记录的参数与响应」（20000 / 2000 字符）。截断 MUST 只发生在日志侧，下游收到的响应 MUST 保持原有透传语义（不截断）。

#### Scenario: 大响应截断

- **WHEN** invoke 上游返回 100KB 文本
- **THEN** 日志 `response` 为前 4000 字符且 `response_chars` 为 100KB 级总长；下游仍收到完整内容

#### Scenario: 大参数截断

- **WHEN** invoke 参数序列化后超过 8000 字符
- **THEN** 日志 `args` 截断且 `args_chars` 记录截断前总长

#### Scenario: 报告参数用独立上限

- **WHEN** `report_mcp_usage` 的参数序列化后为 12000 字符
- **THEN** 日志 `args` 不截断（低于 20000），`args_chars` 为实际总长
