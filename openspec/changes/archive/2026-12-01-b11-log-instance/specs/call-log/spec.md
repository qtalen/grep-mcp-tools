# Spec Delta

## ADDED Requirements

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

## MODIFIED Requirements

### Requirement: 上报通道日志字段

`startup` 记录 SHALL 恒含 `feedback`（bool，表示 `--feedback` 开关状态）；`session` 记录 SHALL 恒含 `client`（`{name, version}` 对象，取自握手 clientInfo，取不到记 null）。`--feedback` 开启时，`search_mcp_tool` 的 call 记录 SHALL 含并列的 `loose_targets`（批次中 `[loose]` 补充条目的 `server__tool` 列表），`invoke_this_tool` 的 call 记录 SHALL 含 `shown_by`（本进程内该 target 曾出现的 search `seq` 列表，每项含 `loose` 布尔标记，取调用时刻之前的快照）；关闭时 MUST NOT 写这两个字段；`instance` 按「日志实例号与并发标记」要求恒写，其余记录形状与既有契约一致。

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
- **THEN** 两类记录都不含 `loose_targets` / `shown_by`，但仍含 `instance`
