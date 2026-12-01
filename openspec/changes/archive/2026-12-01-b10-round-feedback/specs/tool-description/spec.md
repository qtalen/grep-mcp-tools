# Spec Delta

## ADDED Requirements

### Requirement: 反馈指路句注入

`--feedback` 开启时，`search_mcp_tool` 与 `invoke_this_tool` 的 description 末尾 SHALL 各追加一句固定的英文指路文案，要求模型在本轮 search/invoke 使用结束后调用 `report_mcp_usage` 一次；文案 SHALL 领域中立、不含 e2e 夹具示例词，且不改变服务清单、签名或 list_changed 逻辑。关闭时两者 MUST NOT 含该指路句，description 与既有实现逐字一致。

#### Scenario: 开启含指路句

- **WHEN** 以 `--feedback` 启动后拉取 `tools/list`
- **THEN** `search_mcp_tool` 与 `invoke_this_tool` 的 description 末尾各含指路句，`check_mcp_status` 不含

#### Scenario: 关闭不含指路句

- **WHEN** 未以 `--feedback` 启动后拉取 `tools/list`
- **THEN** 两条 description 不含指路句，与改动前逐字一致

#### Scenario: 指路句领域中立

- **WHEN** 检查指路句文本
- **THEN** 不含 `hr`、`leave`、`tickets`、`reports` 等 e2e 夹具示例词
