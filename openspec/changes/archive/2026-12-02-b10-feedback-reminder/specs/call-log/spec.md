# Spec Delta

## MODIFIED Requirements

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
