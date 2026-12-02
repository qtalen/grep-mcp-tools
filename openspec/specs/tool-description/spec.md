# tool-description Specification

## Purpose

定义下游注入面：`search_mcp_tool` 的 description 随上游健康与工具集动态生成，并在服务清单变化时经新旧两代协议通知下游重拉。让 agent 无需盲搜即可看见可用能力边界。

## Requirements

### Requirement: description 动态生成

`search_mcp_tool` 的 description SHALL 由领域中立的静态触发文案（英文，"何时该搜"的行为触发措辞，不得写死示例服务名或 e2e 夹具领域）与服务清单动态拼接。清单按服务名字典序，每行一个 live 服务：`- 服务名 (N tools)`；该服务有服务级说明时追加 `: 说明`；unreachable 服务 SHALL NOT 出现在清单中。

#### Scenario: tools/list 含服务清单

- **WHEN** 代理以 4 个 live 上游（hr 8 工具、itops 12 工具、fleet_gen 42 工具、docs 6 工具）启动，下游拉取 tools/list
- **THEN** `search_mcp_tool` 的 description 含按字典序排列的全部 4 个服务名与各自工具数，每个服务一行

#### Scenario: 静态触发文案不含夹具示例

- **WHEN** 下游拉取 `search_mcp_tool` 的 description
- **THEN** 静态触发文案不出现 `hr`、`leave`、`records`、`operations`、`deployments`、`tickets`、`audits`、`reports` 等 e2e 示例词

#### Scenario: 刷新后清单随之变化

- **WHEN** 某上游中途死亡且一轮刷新将其翻为 unreachable 后，下游重新拉取 tools/list
- **THEN** description 的服务清单不再含该服务，且出现不可达计数后缀

### Requirement: 清单上限降级

live 服务数超过 `settings.description_max_servers` 时，清单 SHALL 只显示字典序前 N 个服务并以 `(of M)` 形态标明 live 服务总数 M；N 的选取 SHALL 确定（字典序），不得跨轮抖动。

#### Scenario: 超上限部分显示

- **WHEN** live 服务为 3 个而 `description_max_servers` 为 2
- **THEN** description 只含字典序前 2 个服务，且清单头部含 `(of 3)` 形态的 live 总数标注

#### Scenario: 选取跨轮不抖动

- **WHEN** 连续两轮刷新 live 服务集与工具数均未变化
- **THEN** 降级清单展示的服务集合保持不变

### Requirement: 死者计数后缀与全挂文案

清单存在不可达服务时，description SHALL 追加 `(k unavailable)` 形态的计数后缀并给出 check_mcp_status 指针；死服务名与原因 SHALL NOT 出现在 description 中。全部配置服务不可达时 description SHALL 含 `no upstream services currently connected (k unavailable). Run check_mcp_status for details.`；空配置时 SHALL 含 `no upstream services configured`（两文案可区分"没配"与"配了但全挂"）。

#### Scenario: 有死者加计数后缀

- **WHEN** 4 个 live、1 个 unreachable，下游拉取 tools/list
- **THEN** description 清单后含 `(1 unavailable)` 计数后缀与 check_mcp_status 指针，不含死服务名与原因

#### Scenario: 全挂文案

- **WHEN** 全部 5 个配置上游握手失败，下游拉取 tools/list
- **THEN** description 含 `no upstream services currently connected (5 unavailable). Run check_mcp_status for details.`

#### Scenario: 空配置文案

- **WHEN** mcpServers 为空启动，下游拉取 tools/list
- **THEN** description 含 `no upstream services configured`，无服务清单与计数后缀

### Requirement: 仅签名变化时重注册

代理 SHALL 以服务清单签名判断 description 是否变化，签名为决定 description 文本的可见集合：可见服务的 `sorted{(server, tool_count, 最终服务级说明文本)}`、live 服务总数、不可达计数三者的组合（未超上限时可见集合即 live 全集）。签名不变时 SHALL NOT 重注册工具、SHALL NOT 发 list_changed 通知；签名变化时 SHALL 以更新后的 description 重注册 `search_mcp_tool`。

#### Scenario: 同签名两轮安静

- **WHEN** 一轮刷新后服务清单签名与上一轮相同
- **THEN** 工具注册不变化，不向下游发 list_changed 通知

#### Scenario: 签名变化重注册

- **WHEN** 某上游工具数从 8 变为 9 且刷新完成
- **THEN** `search_mcp_tool` 以新 description 重注册，此后 tools/list 返回新清单

#### Scenario: 服务说明变化重注册

- **WHEN** 某上游重连后 `instructions` 变化，可见清单与工具数不变
- **THEN** 签名变化，`search_mcp_tool` 以新 description 重注册并发 list_changed 通知

#### Scenario: 被降级隐藏的服务不触发

- **WHEN** live 服务数超过 `description_max_servers`，且某被隐藏服务的工具数或说明发生变化（可见清单、总数、不可达计数均未变）
- **THEN** 不重注册、不发 list_changed 通知（description 文本未变）

### Requirement: list_changed 双线通知

服务清单签名变化时，代理 SHALL 同时经两线尽力通知下游：旧代协议（initialize 握手）向已建立会话推送 `notifications/tools/list_changed`；新代协议（2026-07-28 subscriptions/listen）发布 `ToolsListChanged` 事件。通知为尽力而为增强：下游不响应或无可达会话时，代理行为 SHALL 不受影响（不重试、不报错）。

#### Scenario: 旧代客户端收通知

- **WHEN** 下游以 initialize 握手连接，某上游死亡使清单签名变化且刷新完成
- **THEN** 该会话收到 `notifications/tools/list_changed`，客户端重拉 tools/list 可见新清单

#### Scenario: 新代客户端收事件

- **WHEN** 下游以新代协议开线并订阅 subscriptions/listen，清单签名变化且刷新完成
- **THEN** 订阅流收到 `ToolsListChanged` 事件，客户端重拉 tools/list 可见新清单

#### Scenario: 通知失败不影响代理

- **WHEN** 清单签名变化时无任何已建立会话（或推送失败）
- **THEN** 代理不重试、不报错，刷新与索引行为照常完成

### Requirement: 服务级说明来源与长度

每个 live 服务的说明 SHALL 按优先级取 config 条目 `description`、上游 `initialize.instructions`；两者皆无时只显示名+工具数。`instructions` 在握手或重连成功时采集，连接不可达时 SHALL NOT 显示旧说明；读取失败按无说明处理且 MUST NOT 导致握手失败。说明 SHALL 折叠为单行，按 Unicode 码点计总长 ≤500（超出取前 497 码点 + `...`）；说明为用户/上游原文，可为非英文。说明 MUST NOT 写入 JSONL 索引或参与搜索匹配。

#### Scenario: config description 优先

- **WHEN** 某 live 服务同时有 config `description` 与上游 `instructions`
- **THEN** description 清单显示 config `description`

#### Scenario: instructions 兜底

- **WHEN** 某 live 服务无 config `description`，但上游握手返回 `instructions`
- **THEN** description 清单显示该 `instructions` 文本

#### Scenario: 两者皆无只显示名与工具数

- **WHEN** 某 live 服务既无 config `description` 也无上游 `instructions`
- **THEN** 清单行只含服务名与工具数，不含说明分隔符

#### Scenario: 说明过长按码点截断

- **WHEN** 生效说明折叠单行后超过 500 个 Unicode 码点（含中文）
- **THEN** 显示前 497 个码点加 `...`，总长恰为 500 个码点

#### Scenario: 不可达不显示旧说明

- **WHEN** 曾 live 且有说明的上游变为 unreachable
- **THEN** description 清单不含该服务，也不显示其旧说明

#### Scenario: instructions 读取失败不影响握手

- **WHEN** 上游握手成功但读取 `instructions` 抛错
- **THEN** 该服务仍记为 live、工具可搜索，说明按未配置处理

#### Scenario: 说明不参与搜索匹配

- **WHEN** 搜索关键词只出现在某服务的 config `description` 中，索引行内不含该词
- **THEN** 不返回该服务的任何工具

#### Scenario: 非英文说明原样显示

- **WHEN** config `description` 为中文
- **THEN** 注入的清单原样显示中文，不做翻译或转义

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
