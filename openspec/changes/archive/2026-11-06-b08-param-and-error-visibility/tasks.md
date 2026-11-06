# Tasks

## 1. 参数描述渲染（TDD 先写测试）

- [x] 1.1 在 `tests/unit/test_search_presentation.py` 新增失败测试：参数描述可见（枚举表完整）、换行/连续空白折叠、超长描述完整渲染（300 码点中文/ASCII 均不截断、无省略号）、无描述参数只显示名+类型、`params: none` 不变、`over_threshold` 响应不含参数行、`partial` 分支同样渲染参数描述；运行并确认测试因新格式未实现而失败
- [x] 1.2 实现 `search.py` 的 `_render_params` 多行渲染（`  params:` 换行 + 每参数 `- 名 (类型[, optional]) - 折叠描述`），参数描述完整渲染不截断；运行 1.1 测试至通过
- [x] 1.3 更新 `tests/e2e/test_b_search.py:356-357` 两处单行 `params:` 断言为新格式（按 `hr.py` 实际 required 状态写 `optional`），并运行 `uv run pytest tests/e2e/test_b_search.py` 确认通过

## 2. 协议错误富化（TDD 先写测试）

- [x] 2.1 在 `tests/unit/test_invoke.py` 新增失败测试：`MCPError(code, message, data)` 经 `invoke` 后仍抛 `MCPError`、code/data 属性不变、message 含 `[upstream jsonrpc error: code=…, data=…]`；无 data 时只含 code 段；data 不可 JSON 序列化时降级为 `str` 且不抛新异常；data 摘要 497/500/501 截断边界；`connection_closed` 分支回归（仍返回代理级错误）；运行确认失败
- [x] 2.2 在 `tests/unit/test_search_presentation.py` 为 `_clip` 补边界测试（limit=3/4、空串、恰好等长、Unicode 码点），确认错误 data 摘要的共享截断语义；运行确认失败
- [x] 2.3 在 `tests/unit/test_call_log_wiring.py` 更新/新增断言：`upstream_error` 记录的 `response` 含富化文案与 data 摘要，并覆盖无 data 时只含 code 段；运行确认失败
- [x] 2.4 实现 `_clip`（码点截断、超长取前 `limit-3` + `...`）与 `server.py` 的 `_enrich_upstream_error`（重建 `MCPError`，message 追加 code/data 摘要，data 摘要 500 码点，序列化失败降级 `str`），接入 `invoke` 的 `MCPError` 非 `connection_closed` 分支；运行 2.1/2.2/2.3 测试至通过
- [x] 2.5 新建独立 demo 变体 `tests/e2e/demo_servers/itops_protocol.py`（最小工具集 + 抛 `MCPError` 的工具 `protocol_boom`，不动共享 `itops.py` 及其工具数断言），在 `tests/e2e/test_c_invoke.py` 按既有变体模式（独立 spawn + 独立 config）新增断言：`call_tool` 抛出的 AssertionError 文本含 code/data 摘要（`request()` 会把 JSON-RPC error 完整 dumps）；运行 `uv run pytest tests/e2e/test_c_invoke.py` 确认通过

## 3. 全量回归与契约校验

- [x] 3.1 运行 `uv run pytest` 全量单测，确认除既有已知失败（`config.example.json` fallback 与契约默认不一致，非本批）外全绿
- [x] 3.2 运行 `uv run pytest tests/e2e -n 4`，确认全绿且耗时 ≤150s（D-28）
- [x] 3.3 运行 `openspec validate b08-param-and-error-visibility --strict`，确认通过
- [x] 3.4 用真实上游索引做一次冒烟：`search_mcp_tool(["基金","净值"])` 的响应含完整枚举参数描述（不截断）且体积增量符合预期（约 +2k 字符量级）

## Workflow follow-up

- 对照 change 制品做代码审核并修复（仓库批次工作流第 6 步）。
- 归档 change（`/opsx-archive`），翻台账（路线图批次行、当前批次指针、批次文档状态、architecture/decisions 记录条目）。
- 提交并推送代码。
