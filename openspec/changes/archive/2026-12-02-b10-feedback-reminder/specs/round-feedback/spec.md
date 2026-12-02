# Spec Delta

## ADDED Requirements

### Requirement: 握手 instructions 指路信道

`--feedback` 开启时，代理 SHALL 在 `initialize` 与 `server/discover` 两种握手的 `instructions` 字段返回同一段固定的英文代理静态文案；关闭时 MUST NOT 下发（`instructions` 为空）。文案正文 SHALL 只含代理自身文案、不含任何上游内容，并明示「调用过 `search_mcp_tool` 或 `invoke_this_tool` 的轮次须在写最终回复前上报」，覆盖「中间用过其他工具」与「工具没帮上忙」两种情形。是否把它注入 system prompt 由宿主决定；本信道 MUST NOT 改变工具签名、响应或 list_changed 逻辑。

#### Scenario: 开启下发

- **WHEN** 以 `--feedback` 启动后完成握手（任一协议）
- **THEN** 握手结果 `instructions` 为固定文案且非空

#### Scenario: 关闭不下发

- **WHEN** 未以 `--feedback` 启动后完成握手
- **THEN** 握手结果 `instructions` 为空

#### Scenario: 两代协议一致

- **WHEN** 分别以 `initialize` 与 `server/discover` 握手
- **THEN** 两者返回的 `instructions` 文本相同

#### Scenario: 不含上游内容

- **WHEN** 某上游服务返回自己的 `instructions`
- **THEN** 代理下发的 `instructions` 不包含该上游文本

#### Scenario: 正文覆盖两种例外情形

- **WHEN** 检查代理下发的 `instructions` 全文
- **THEN** 明示「中间用过其他工具」与「工具没帮上忙」两种情形下仍须上报

### Requirement: search 响应尾句

`--feedback` 开启时，`search_mcp_tool` 的每条响应（全部分支）SHALL 以空行分隔的独立段落末尾附同一指路句；`invoke_this_tool` 与 `check_mcp_status` 的响应 MUST NOT 被追加任何内容。调用日志中该次 search 的 `response` SHALL 与下发文本逐字一致（含尾句）。关闭时响应与改动前逐字一致。

#### Scenario: 全部分支附尾句

- **WHEN** 以 `--feedback` 启动并分别触发 `matches` / `partial` / `over_threshold` / `signpost` / `empty_keywords` 五个响应分支
- **THEN** 每条响应都以「… + 空行 + 指路句」结尾

#### Scenario: 关闭时响应不变

- **WHEN** 未以 `--feedback` 启动
- **THEN** search 响应不含指路句，与改动前逐字一致

#### Scenario: invoke 与 status 不变

- **WHEN** `--feedback` 开启时调用上游工具或 `check_mcp_status`
- **THEN** 返回内容不含任何追加的指路句

#### Scenario: 日志如实记录

- **WHEN** `--feedback` 开启且调用日志开启，执行一次 search
- **THEN** 该 `call.response` 与模型收到的响应文本逐字相等（含尾句）

### Requirement: 上报工具 description 口径

`report_mcp_usage` 的 description SHALL 以规则句开头：在调用过 `search_mcp_tool` 或 `invoke_this_tool` 的轮次、写最终回复之前调用一次；「未使用这两个工具的轮次无需上报」SHALL 只作为句尾括注出现，不得作为独立的跳过指令。

#### Scenario: 规则句在首句

- **WHEN** 下游拉取 `tools/list` 查看 `report_mcp_usage` 的 description
- **THEN** 首句要求「写最终回复之前调用一次」，并写明触发工具名

#### Scenario: 跳过条款降为括注

- **WHEN** 检查该 description 全文
- **THEN** 「未使用这两个工具时无需上报」出现在句尾括注中，且不存在独立的 `Skip it` 指令句
