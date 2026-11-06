# Spec Delta

## MODIFIED Requirements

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
