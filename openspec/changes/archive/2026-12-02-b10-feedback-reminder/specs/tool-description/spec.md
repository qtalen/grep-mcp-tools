# Spec Delta

## MODIFIED Requirements

### Requirement: 反馈指路句注入

`--feedback` 开启时，`search_mcp_tool` 与 `invoke_this_tool` 的 description SHALL 各含一句固定的英文指路文案，且 SHALL 以独立段落放置（以空行与前一段落分隔）：`invoke_this_tool` 在工具说明之后（末段）；`search_mcp_tool` 在触发文案之后、服务清单（含无服务文案）之前，清单文本逐字不变；刷新重注册后位置不变。文案要求模型在本轮调用过 `search_mcp_tool` 或 `invoke_this_tool` 时、写最终回复之前调用 `report_mcp_usage` 一次（即不得留到下一轮或用户追问后补报）；SHALL 领域中立、不含 e2e 夹具示例词，且不改变签名或 list_changed 逻辑。关闭时两者 MUST NOT 含该指路句，description 与既有实现逐字一致。

#### Scenario: 开启含指路句

- **WHEN** 以 `--feedback` 启动后拉取 `tools/list`
- **THEN** `invoke_this_tool` 的 description 以「工具说明 + 空行 + 指路句」结尾；`search_mcp_tool` 的 description 以「触发文案 + 空行 + 指路句 + 空行」开头、其后为服务清单；`check_mcp_status` 不含指路句

#### Scenario: 关闭不含指路句

- **WHEN** 未以 `--feedback` 启动后拉取 `tools/list`
- **THEN** 两条 description 不含指路句，与改动前逐字一致

#### Scenario: 指路句领域中立

- **WHEN** 检查指路句文本
- **THEN** 不含 `hr`、`leave`、`tickets`、`reports` 等 e2e 夹具示例词

#### Scenario: 时机与触发工具明确

- **WHEN** 检查指路句文本
- **THEN** 明确「写最终回复之前」的时机，并写明触发工具 `search_mcp_tool` 与 `invoke_this_tool`

#### Scenario: 无服务时指路句位置

- **WHEN** `--feedback` 开启且无可用上游服务，拉取 `tools/list`
- **THEN** `search_mcp_tool` 的 description 仍为「触发文案 + 空行 + 指路句 + 空行 + 无服务文案」，与有服务时的版式一致

#### Scenario: 刷新重注册后位置不变

- **WHEN** 服务清单变化触发 `search_mcp_tool` 重注册后再次拉取 `tools/list`
- **THEN** 指路句仍位于触发文案之后、新服务清单之前，且只出现一次
