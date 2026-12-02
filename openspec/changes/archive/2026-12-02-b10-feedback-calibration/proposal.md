# Proposal

## Why

B10（轮次反馈上报）归档后，首批真实客户端日志（Cherry Studio，3 条 `report_mcp_usage`）暴露了四处缺陷：指路句以单个空格拼在工具 description 末尾、粘进服务清单/工具说明；`session.client` 对新协议客户端全为 null（B10 只读旧代 `initialize` 的 `params.clientInfo`；新代 `server/discover` 的身份若客户端提供则在该请求的 `_meta` 中）；模型把入口工具 `search_mcp_tool` 列进 `used_targets` 后被误算为 `unverified_claims`；回放汇总的残余桶 `unmapped` 把成功轮读成「归不了类」。这些缺陷影响真实反馈数据的可读性与 O-03（真实客户端标签）的可用性，应在下一批功能前校准。

## What Changes

- 指路句以独立段落注入（空行分隔）：`invoke_this_tool` 在工具说明之后（末段）、`search_mcp_tool` 在触发文案之后且服务清单之前；清单文本逐字不变，刷新重注册后位置不变。
- `session.client` 兼读新协议 `server/discover` 的 `params._meta["io.modelcontextprotocol/clientInfo"]`（旧代仍取 `params.clientInfo`，取不到仍记 null）；`session` 记录新增恒写字段 `handshake`（`initialize` | `server/discover`）。
- `unverified_claims` 的计算在 `claimed − invoked` 后剔除形如代理自身工具名（可带 `服务名__` 前缀）的条目；`invokes[].claimed` 与 `unclaimed_invokes` 仍按原始 `used_targets` 计算；`args.used_targets` 不因该规则剔除条目。
- `report_mcp_usage` 的 `used_targets` 参数说明明确「只列上游 target、不列代理自身工具」。
- 回放 D-30 映射列的残余桶标签 `unmapped` → `no_failure`（非失败轮不归因）。
- 空闲线口径在决策台账写明「只在相邻调用间计算（end→start），报告到达时刻不参与」；主 spec 既有表述不变。

默认面（`--call-log` 单独使用、无 `--feedback`）除 `session` 新增 `handshake` 外，输出与既有契约一致；`--feedback` 的 description 版式与核对块语义按上述调整。无 **BREAKING** 变更。

## Capabilities

### New Capabilities

（无）

### Modified Capabilities

- `tool-description`: 「反馈指路句注入」从「两者 description 末尾追加」改为「以独立段落注入：invoke 在说明后、search 在触发文案后清单前」的版式要求。
- `call-log`: 「上报通道日志字段」补充 `client` 的双来源（旧代 `params.clientInfo` / 新代 `params._meta`）与 `session.handshake` 恒写要求。
- `round-feedback`: 「轮次窗口与调用链接」补充 `unverified_claims` 的入口工具剔除规则（且只影响该字段）；「上报入参的必填字段」同步 `used_targets` 的参数说明口径；「离线回放基础契约」补残余桶标签 `no_failure` 与旧日志读侧剔除这两项行为。

## Impact

- 代码：`src/grep_mcp_tools/search.py`（`render_search_description` 增 `pointer_text`）、`server.py`（`_register_search_tool` / `_render_search_description` / `_client_info`）、`calllog.py`（`session(handshake=…)`）、`feedback.py`（`is_entry_tool_claim` / `link_report` / `used_targets` 参数说明）、`tools/feedback_replay.py`（读侧过滤 + `no_failure`）。
- 测试：`tests/unit/test_search_description.py`（`render_search_description`）、`test_feedback_wiring.py`、`test_feedback_window.py`、`test_calllog.py`、`test_feedback_replay.py`、`test_readme_feedback.py`、e2e `tests/e2e/test_g_feedback.py` 与 `test_g_call_log.py`（`session.handshake` 断言）；`test_copy_no_fixtures.py` 需复跑以扫描新文案。
- 文档：README/CHANGELOG；设计圣经已先行落盘（D-40/D-32 修订段、B10 批次文档、roadmap、architecture）。
- 兼容：`--call-log` 单独使用时 `call` 记录形状不变；`session` 只增 `handshake`；`--feedback` 的核对块除 `unverified_claims` 内容外结构不变。
