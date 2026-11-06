# Proposal

## Why

真实客户端（Cherry Studio）使用反馈：`search_mcp_tool` 的静态触发文案仍写着 e2e 假上游的领域示例（hr/leave/records/operations/deployments/tickets/audits/reports），而动态服务清单只有“服务名 + 工具数”，agent 无法从 description 判断某个上游服务能做什么。结果是 L1/L2 仍靠猜：知道有服务，但不知道该不该搜、该搜什么。

配置是用户己方信息，在那里写一句服务能力说明最直接；上游 MCP `initialize` 自带 `instructions` 的服务也应能零配置兜底。两者注入被动 description 信道，不改变搜索/索引语义。

## What Changes

- config 的 `mcpServers.<name>` 条目新增可选 `description` 字符串：非字符串 fail-fast；空白折叠、空串视同未配置；不写则行为完全不变。
- 服务级说明生效优先级：config `description` → 上游 `initialize.instructions` → 不显示。`instructions` 在握手成功/重连恢复时采集，连接不可达时清空；读取失败按“无说明”处理，不影响握手。
- `search_mcp_tool` 的服务清单从单行逗号列表改为多行 bullet：`- 服务名 (N tools): 说明`。说明折叠为单行，按 Unicode 码点计总长 ≤160（超出取前 157 码点 + `...`）。
- roster 签名纳入最终说明文本；说明变化按既有机制重注册并尽力发 list_changed。
- 静态触发文案、超量收窄提示、双零路标提示、空关键词 Usage 删除 e2e 夹具示例，改为引用已连接服务名/`Connected services`。
- 服务说明只进 `tools/list` 的 `search_mcp_tool` description（被动信道），不写入 JSONL 索引、不进入搜索匹配域；搜索结果里的 `Available services:` 路标仍只有名+工具数。
- 不新增 settings 键、不改三工具签名、不改 `_status.json` 字段、不改 stdout。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `upstream-config`: 服务条目格式新增可选 `description` 字段及其校验/归一化规则。
- `tool-description`: description 的服务清单形态改为多行 bullet；新增服务级说明（来源优先级、160 码点截断、不可达清空、签名纳入说明文本）；静态触发文案要求领域中立。

## Impact

- 代码：`src/grep_mcp_tools/config.py`（字段解析）、`index.py`（instructions 采集与清空）、`search.py`（LiveServer/渲染/签名/提示文案）、`server.py`（生效优先级与触发文案）。
- 测试：`tests/unit/`（config、渲染、优先级、截断、签名、文案回归）、`tests/e2e/test_d_description.py`（新增黑盒用例）、既有精确断言更新。
- 交付面：`config.example.json` 增加 `description` 示例；`docs/design/` 与主 specs 同步。
- 不影响：三工具签名、settings 键表、索引 JSONL schema、调用日志格式、stdout 协议纯净性、上游传输与刷新机制。
