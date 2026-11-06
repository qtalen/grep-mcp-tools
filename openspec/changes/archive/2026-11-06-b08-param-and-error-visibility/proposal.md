# Proposal

## Why

真实客户端（Cherry Studio 挂载阿里云市场行情 MCP）的调用日志暴露两个"调用自纠信息不可见"缺口：

1. **搜索结果不带参数描述**：上游 `search` 的 `type` 是枚举码（`21`=基金），枚举表只在参数 description 里；代理只渲染"名+类型"，模型 14 次调用中 12 次传非法标签，得到"成功但零命中"且无纠错信号，反复缩短关键词空转。
2. **上游协议错误只有通用文案**：网关瞬时故障的 message 恒为 `"Server returned an error response"`，code/data 未进入模型视野与调用日志；模型误判为参数错误并白改参数重试（同参数重放实际成功）。

两处都让"按需检索"停在"搜得到"却"调不对"，D-05 的"拿到即可直接构造 invoke"意图未达成。

## What Changes

- `search_mcp_tool` 的 `matches` / `partial` 分支为每个参数逐行渲染 `名 (类型[, optional]) - 描述`；描述折叠单行、**完整渲染（不截断）**。`over_threshold` / `signpost` / `empty_keywords` 分支不变。
- `invoke_this_tool` 捕获上游 JSON-RPC 错误（`MCPError`，`connection_closed` 除外）后，重抛同 code/data 的 `MCPError`，message 末尾追加 `[upstream jsonrpc error: code=<code>, data=<json 摘要 ≤500 码点>]`（data 为 null 时省略 data 段）。错误形态与错误码不变。
- 调用日志 `upstream_error` 记录的 `response` 随之携带富化文案（含 code 与 data 摘要），不新增日志字段。
- 主 specs 的"错误原样透传"表述修订为"错误码与数据原样、message 富化"。

## Capabilities

### New Capabilities

（无）

### Modified Capabilities

- `tool-search`: 结果格式 requirement 明确参数描述的渲染（折叠单行、完整渲染不截断、无描述参数只显示名与类型），并覆盖 `matches`/`partial` 两分支。
- `tool-invoke`: 透传黄金律 requirement 修订——上游 JSON-RPC 错误保留 code/data 与错误形态，message 追加自描述摘要（D-35）；带内错误路径不变。
- `call-log`: 上游错误两通道 requirement 修订——`upstream_error` 的 `response` 记富化后的 `str(exc)`（含 code/data 摘要）。

## Impact

- 代码：`src/grep_mcp_tools/search.py`（参数渲染与共享截断函数）、`src/grep_mcp_tools/server.py`（`invoke` 的 `MCPError` 分支）。
- 测试：`tests/unit/test_search_presentation.py`、`tests/unit/test_invoke.py`、`tests/unit/test_call_log_wiring.py`、`tests/e2e/test_b_search.py`（两处单行 `params:` 断言）、`tests/e2e/test_c_invoke.py` + 新建独立变体 `tests/e2e/demo_servers/itops_protocol.py`（不动共享 `itops.py` 的工具数与既有断言）。
- 体积：单次搜索响应平均每工具 +234 字符（实测 102 工具索引）；参数描述不截断，体积由上游 schema 决定，仍低于全量定义体积（D-30 底线）。
- 契约：三工具签名、settings 键表、`_status.json`、stdout 零污染均不变；不改搜索匹配域、不改带内错误路径。
