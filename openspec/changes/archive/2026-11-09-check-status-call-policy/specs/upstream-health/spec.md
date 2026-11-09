# Spec Delta

## ADDED Requirements

### Requirement: check_mcp_status 的调用策略声明

`check_mcp_status` 的 description SHALL 向 agent 声明默认克制策略：正常任务 SHALL NOT 调用本工具（已连接服务清单常驻在 `search_mcp_tool` 的 description 中）；仅三个触发允许调用——① `search_mcp_tool` 或 `invoke_this_tool` 返回错误；② 工具响应或工具 description 中出现 run check_mcp_status 指针；③ 用户主动询问上游服务状态。本策略 MUST NOT 改变工具响应行为，被动信道指针文案（D-15/D-23）保持原样。

#### Scenario: 默认克制声明在场

- **WHEN** 下游拉取 tools/list
- **THEN** `check_mcp_status` 的 description 声明正常任务不调用，并把已连接服务清单指向 `search_mcp_tool` 的 description

#### Scenario: 三个触发齐备

- **WHEN** 下游拉取 tools/list
- **THEN** `check_mcp_status` 的 description 同时列出：search/invoke 返回错误、响应或 description 明确指示 run check_mcp_status、用户主动询问上游状态

#### Scenario: 好奇型调用理由被移除

- **WHEN** 下游拉取 tools/list
- **THEN** `check_mcp_status` 的 description 不再把"想知道当前哪些服务在线/已连接"作为调用理由

#### Scenario: 响应行为不受文案影响

- **WHEN** 存在不可达上游时调用 `check_mcp_status`
- **THEN** 响应仍逐服务列出状态与原因并强提示 agent 提醒用户，与文案改动前一致
