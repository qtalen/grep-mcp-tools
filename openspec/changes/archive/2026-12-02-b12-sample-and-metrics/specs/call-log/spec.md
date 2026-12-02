# Spec Delta: call-log

## MODIFIED Requirements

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
