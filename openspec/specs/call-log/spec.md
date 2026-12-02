# call-log Specification

## Purpose

让运维/测试者在真实客户端（如 Cherry Studio）中以人控开关记录每次工具调用与结果的结构化日志，供离线分析模型使用代理的行为是否符合预期；默认关闭，开启不改变任何下游可见行为。

## Requirements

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

### Requirement: 日志文件格式与记录类型

调用日志 SHALL 为 append 模式的单文件 JSONL：UTF-8 编码、非 ASCII 原样（不转义）、一行一个 JSON 对象、不轮转。每行 SHALL 含单调递增的进程内 `seq` 与带本地时区偏移（毫秒精度）的 `ts`。记录类型由 `kind` 区分：`startup`（进程启动，每次启动一行）、`session`（下游连接握手——initialize 或新代 `server/discover`——请求到达即记，每次一行，含 `protocol` 字段）、`call`（每次工具调用一行）。

#### Scenario: 启动写 startup 记录

- **WHEN** 开启日志并启动进程
- **THEN** 日志首条记录为 `kind: "startup"`

#### Scenario: 握手写 session 记录

- **WHEN** 下游客户端的连接握手请求到达（旧代 initialize 或新代 `server/discover`）
- **THEN** 日志出现一条 `kind: "session"` 记录

#### Scenario: session 记录协议版本

- **WHEN** 下游以 protocolVersion X 完成握手
- **THEN** session 记录的 `protocol` 为 X；取不到时记 null 且不得阻塞握手

#### Scenario: 追加不覆盖

- **WHEN** 以同一路径两次启动代理并各自产生调用
- **THEN** 第二次启动的记录追加在首次之后，历史行不丢失

#### Scenario: 中文原样落盘

- **WHEN** 参数或响应含中文
- **THEN** 日志中中文以 UTF-8 原样出现，不写成 `\uXXXX`

### Requirement: startup 记录自描述

`startup` 记录 SHALL 含代理版本、进程 id、config 文件路径、生效 settings 与服务健康快照（服务名、状态、工具数、不可达原因）。config 文件内容（尤其 `env`/`headers` 中的密钥）MUST NOT 写入日志。

#### Scenario: startup 含健康快照

- **WHEN** 开启日志启动，某上游不可达、某上游 live 且有 12 个工具
- **THEN** startup 的 `servers` 同时表明不可达状态及原因、`live` 状态及工具数

#### Scenario: config 密钥不入日志

- **WHEN** config 的某 HTTP 上游 `headers` 含鉴权 token
- **THEN** 日志任何位置都不出现该 token，startup 只含 config 路径

### Requirement: call 记录字段

每条 `call` 记录 SHALL 含工具名、原始参数（不归一化；例外：`report_mcp_usage` 记录的 `args` 为校验归一化后的报告，见 `round-feedback`）、耗时毫秒、`is_error`、`error_kind`、`response_chars`、`response`。`search_mcp_tool` 记录另 SHALL 含结构化 `outcome`（分支与命中数）与 `targets`（返回批次的 `server__tool` 列表）；超量分支的 `targets` SHALL 为实际返回的样品列表，顺序与响应一致，使后续 `shown_by` 能链接到样品。`response_chars`/`args_chars` SHALL 恒为截断前总长。多内容响应文本拼接、非文本以 `[<type>]` 占位。

#### Scenario: search 记录分支与 targets

- **WHEN** 调用 `search_mcp_tool(["hr","leave"])` 返回 3 条 AND 全命中
- **THEN** 该 call 记录 `outcome.branch = "matches"`、`outcome.hits = 3`，`targets` 列出 3 个 `server__tool`

#### Scenario: search 记录零命中分支

- **WHEN** 搜索无任何命中并返回服务名路标
- **THEN** 该 call 记录 `outcome.branch = "signpost"`、`targets` 为空

#### Scenario: 超量搜索记录样品 targets

- **WHEN** 搜索命中 AND 超量并返回 S 条样品
- **THEN** 该 call 记录 `outcome.branch = "over_threshold"`、`outcome.hits` 为 AND 全集总数、`targets` 为 S 条样品且顺序与响应一致

#### Scenario: invoke 记录原始参数

- **WHEN** 下游以 `params: null` 调用某无参工具
- **THEN** 该 call 记录 `args` 保留 `null`，不写成 `{}`

#### Scenario: check_mcp_status 记录

- **WHEN** 调用 `check_mcp_status()`
- **THEN** 产生一条 `tool` 为 `check_mcp_status` 的 call 记录，`response` 含状态文本

### Requirement: error_kind 分类

call 记录的 `error_kind` SHALL 取以下九值之一：`invalid_target`（target 无 `__`/分段为空）、`server_not_configured`（服务不在 config）、`tool_not_in_index`（工具不在校验表）、`server_unreachable`（服务不可达）、`connection_closed`（调用中连接关闭）、`transport_failure`（其他传输故障）、`upstream_error`（上游返回错误）、`internal`（search/status 等非 invoke 路径或 invoke 意外未分类异常的兜底）、`null`（成功）。分类 MUST 在产生错误的代码分支处确定，MUST NOT 依赖响应文案解析。

#### Scenario: 未知服务

- **WHEN** 调用 `ghost__tool` 且 ghost 不在 config
- **THEN** 记录 `error_kind = "server_not_configured"`

#### Scenario: 幻觉 target

- **WHEN** 调用不含 `__` 的 target
- **THEN** 记录 `error_kind = "invalid_target"`

#### Scenario: 上游参数错误

- **WHEN** 上游因参数不合 schema 返回错误
- **THEN** 记录 `error_kind = "upstream_error"`

#### Scenario: 搜索内部异常

- **WHEN** 索引文件损坏导致 search 抛异常
- **THEN** 记录 `error_kind = "internal"`

#### Scenario: invoke 意外异常兜底

- **WHEN** invoke 路径出现未分类的代理内部异常（非上游错误、非代理级错误分支）
- **THEN** 记录 `error_kind = "internal"`，异常按原语义传播

#### Scenario: 正常成功

- **WHEN** invoke 正常透传成功
- **THEN** 记录 `error_kind = null`

### Requirement: 上游错误两通道

上游错误按通道区分：带内错误（上游返回 `is_error=true` 的结果、无异常）SHALL 记 `error_kind: null` 且 `is_error: true`；JSON-RPC 错误（代理捕获后重抛）SHALL 记 `error_kind: "upstream_error"` 且 `response` 记富化后的 `str(exc)`（原始 message + code/data 摘要）。带内错误 SHALL 原样向下游传播；JSON-RPC 错误 MUST 保留错误码、data 与错误形态，仅 message 富化。

#### Scenario: 带内错误

- **WHEN** 上游工具返回 `is_error=true` 的结果而非抛出异常（如 boom 型工具）
- **THEN** 记录 `error_kind = null`、`is_error = true`，下游收到该结果原样

#### Scenario: 重抛错误

- **WHEN** 上游以 JSON-RPC 错误拒绝调用（code/message/data 均存在）
- **THEN** 记录 `error_kind = "upstream_error"`，`response` 含原始 message 与 code/data 摘要；下游收到同 code/data 的 JSON-RPC 错误且 message 已富化

#### Scenario: 协议错误无 data

- **WHEN** 上游 JSON-RPC 错误不带 data
- **THEN** 记录的 `response` 摘要只含 `code` 段，不出现空 data 占位

### Requirement: call 记录覆盖范围

`call` 记录 SHALL 只覆盖通过 `tools/call` 输入 schema 校验并进入工具函数的调用；被 SDK 提前拒绝的坏参数调用 MUST NOT 产生记录（首版已知边界）。

#### Scenario: 坏参数调用无记录

- **WHEN** 下游发送类型不符的参数（如 `keywords` 为字符串）
- **THEN** 下游收到协议错误，日志不产生该调用的 `call` 记录

### Requirement: 截断与体积

search/status 的响应 SHALL 记全文；`--feedback` 开启时 search 响应含末段指路句，`response` SHALL 与下发文本逐字一致；invoke 的响应 SHALL 截断至 4000 字符；三工具的参数 SHALL 按 `json.dumps(..., ensure_ascii=False)` 序列化后超过 8000 字符时截断。`report_mcp_usage` 的参数与响应上限 SHALL 遵循 `round-feedback`「报告记录的参数与响应」（20000 / 2000 字符）。截断 MUST 只发生在日志侧，下游收到的响应 MUST 保持原有透传语义（不截断）。

#### Scenario: 大响应截断

- **WHEN** invoke 上游返回 100KB 文本
- **THEN** 日志 `response` 为前 4000 字符且 `response_chars` 为 100KB 级总长；下游仍收到完整内容

#### Scenario: 大参数截断

- **WHEN** invoke 参数序列化后超过 8000 字符
- **THEN** 日志 `args` 截断且 `args_chars` 记录截断前总长

#### Scenario: 报告参数用独立上限

- **WHEN** `report_mcp_usage` 的参数序列化后为 12000 字符
- **THEN** 日志 `args` 不截断（低于 20000），`args_chars` 为实际总长

#### Scenario: 反馈尾句如实记录

- **WHEN** `--feedback` 开启且 search 响应末尾含指路句
- **THEN** 该 `call.response` 含尾句，且与下发文本逐字一致

### Requirement: 写盘失败语义

开启日志时，启动期无法创建/打开日志文件 SHALL 按配置错误 fail-fast（非零退出，stderr 指认路径），避免"以为在记实际没记"。运行期写盘失败 SHALL 只记一行 stderr（去重、不刷屏）并继续服务；工具调用 MUST NOT 因日志写失败而失败或改变结果。

#### Scenario: 启动期路径不可用

- **WHEN** 以 `--call-log` 指向无权限目录启动
- **THEN** 启动失败、退出码非零、stderr 指认日志路径

#### Scenario: 运行期写盘失败

- **WHEN** 日志文件在运行中被占用/不可写，随后发生工具调用
- **THEN** 工具调用照常返回，stderr 至多一行写盘失败提示

### Requirement: 敏感边界

日志 MUST NOT 包含 config 文件内容；invoke 的 params/results 属上游业务数据，SHALL 按截断策略原样记录（仅限测试/诊断用途，默认关闭）。该文件日志为既有“日志只走 stderr”纪律的既定例外（architecture 已修订），但日志写入 MUST NOT 触碰 stdout。

#### Scenario: config 内容不入日志

- **WHEN** 开启日志并完成一轮调用
- **THEN** 日志中不出现 config 的 `env`/`headers` 字段值

#### Scenario: stdout 零污染

- **WHEN** 开启日志运行完整会话
- **THEN** stdout 仅含 MCP 协议消息，无日志文本

### Requirement: 上报通道日志字段

`startup` 记录 SHALL 恒含 `feedback`（bool 开关状态）；`session` 记录 SHALL 恒含 `client`（`{name, version}`，旧代取 `params.clientInfo`、新代取 `_meta`，取不到记 null）与 `handshake`（`initialize` | `server/discover`，恒写）。`--feedback` 开启时，`search_mcp_tool` 的 call 记录 SHALL 含并列的 `loose_targets`（`[loose]` 补充条目的 target 列表），`invoke_this_tool` 的 call 记录 SHALL 含 `shown_by`（调用时刻前该 target 出现过的 search `seq` 列表，带 `loose` 标记）；关闭时 MUST NOT 写这两个字段；`instance` 按「日志实例号与并发标记」恒写，其余记录形状不变。

#### Scenario: startup 标开关状态

- **WHEN** 以 `--call-log` 单独启动
- **THEN** `startup` 记录含 `feedback: false`；以 `--feedback` 启动时为 `true`

#### Scenario: session 记客户端身份

- **WHEN** 旧代 initialize 握手携带 `clientInfo: {name, version}`
- **THEN** `session` 记录 `client` 为该对象的 name/version；取不到时记 null

#### Scenario: 新协议握手记客户端身份

- **WHEN** 新代 `server/discover` 握手的 `params._meta` 含 `io.modelcontextprotocol/clientInfo`，且无 `params.clientInfo`
- **THEN** `session` 记录 `client` 取该 `_meta` 值

#### Scenario: 新旧来源同时存在以旧代为准

- **WHEN** 握手同时携带 `params.clientInfo` 与 `params._meta` 的 clientInfo
- **THEN** `session` 记录的 `client` 取 `params.clientInfo`

#### Scenario: handshake 恒写

- **WHEN** 以 `--call-log` 单独启动并完成一次 `initialize` 或 `server/discover` 握手
- **THEN** 该 `session` 记录含 `handshake`，值为实际握手方法；不因 `--feedback` 开关而缺省

#### Scenario: search 记录 loose 条目

- **WHEN** `--feedback` 开启，partial 响应含拆词补充条目
- **THEN** 该 search 记录的 `targets` 与并列的 `loose_targets` 分别列出整串命中与补充条目的 target

#### Scenario: invoke 记录 shown_by

- **WHEN** `--feedback` 开启，某 target 先出现在两次 search 批次中，随后被 invoke
- **THEN** 该 invoke 记录的 `shown_by` 含两个 search 的 seq，条目带 `loose` 标记

#### Scenario: 关闭时无反馈字段

- **WHEN** 以 `--call-log` 单独启动并产生 search/invoke
- **THEN** 两类记录都不含 `loose_targets` / `shown_by`，但仍含 `instance`

### Requirement: 日志实例号与并发标记

调用日志开启时，`startup` / `session` / `call` 记录 SHALL 恒含 `instance`（每次打开日志一个，即每次代理启动一个；同一次打开内各行同值、跨进程不撞；格式 `<pid>-<YYYYMMDDTHHMMSS>-<6 hex>`，不以 `legacy:` 开头）。`--feedback` 开启时，`call` 记录 SHALL 含 `concurrent`（bool，本调用开始时另有调用在飞）；`--call-log` 单独使用时 MUST NOT 写 `concurrent`。关闭日志时 MUST NOT 生成实例号或写这些字段。

#### Scenario: 实例号恒写三类记录

- **WHEN** 以 `--call-log` 单独启动并产生 session 与 call
- **THEN** `startup`、`session`、`call` 三类记录都含同一个 `instance`，且格式匹配 `<pid>-<YYYYMMDDTHHMMSS>-<6 hex>`

#### Scenario: 同进程两次打开实例号不同

- **WHEN** 同一进程内先后两次打开日志（同一 pid、同一秒）
- **THEN** 两个 `CallLog` 的 `instance` 不同

#### Scenario: 并发标记仅在反馈开启时写

- **WHEN** 分别以 `--call-log` 与 `--feedback` 启动并产生调用
- **THEN** `--feedback` 的 call 记录含布尔 `concurrent`；`--call-log` 单独的 call 记录不含该字段

#### Scenario: 关闭日志零字段

- **WHEN** 既未提供 `--call-log` 也未提供 `--feedback`
- **THEN** 不创建日志文件，任何记录都不含 `instance` / `concurrent`
