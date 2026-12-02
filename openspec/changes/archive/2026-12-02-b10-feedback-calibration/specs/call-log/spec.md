# Spec Delta

## MODIFIED Requirements

### Requirement: 上报通道日志字段

`startup` 记录 SHALL 恒含 `feedback`（bool，表示 `--feedback` 开关状态）；`session` 记录 SHALL 恒含 `client`（`{name, version}` 对象：旧代 `initialize` 取 `params.clientInfo`，新代 `server/discover` 取 `params._meta["io.modelcontextprotocol/clientInfo"]`，取不到记 null）与 `handshake`（经握手中间件写入时为 `initialize` 或 `server/discover`；恒写）。`--feedback` 开启时，`search_mcp_tool` 的 call 记录 SHALL 含并列的 `loose_targets`（批次中 `[loose]` 补充条目的 `server__tool` 列表），`invoke_this_tool` 的 call 记录 SHALL 含 `shown_by`（本进程内该 target 曾出现的 search `seq` 列表，每项含 `loose` 布尔标记，取调用时刻之前的快照）；关闭时 MUST NOT 写这两个字段；`instance` 按「日志实例号与并发标记」要求恒写，其余记录形状与既有契约一致。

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
