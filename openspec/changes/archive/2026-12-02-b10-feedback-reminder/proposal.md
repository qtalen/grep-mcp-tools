# Proposal

## Why

`--feedback` 的诊断数据依赖模型在每轮工具使用后主动调用 `report_mcp_usage`。真实客户端 4 轮中 2 轮漏报、均靠用户指出后才补报；补报在日志里与及时上报同为 `reported`，其中一条还带错了 `user_message`（填成补报轮原话而非被补轮）。推断根因：指路句只活在工具描述里，模型离开工具调用链（落盘 Python 解析 7~10 万字符结果、只搜不调自行作答）后，描述里的提醒已不在近期上下文。

## What Changes

- `--feedback` 开启时，服务端在 `initialize` / `server/discover` 握手返回一段静态 `instructions`（系统提示词信道；默认关不下发，其他客户端可能忽略，靠另外两层兜底）。
- 指路句口径由「用完工具之后」改为「写最终回复之前」，并写明触发工具名 `search_mcp_tool` / `invoke_this_tool`。
- `report_mcp_usage` 的 description 首句改为同一规则句，「跳过」条款降为句尾括注。
- `--feedback` 开启时，`search_mcp_tool` 每条响应（全部分支）末尾以独立段落附同一指路句；调用日志 `response` 如实记录含尾句的文本。`invoke_this_tool` 响应不变（黄金律 1 透传）。
- 不做：`used_targets` 改可选/服务端代填；报告延迟标记（`report_delay_s`，登记 O-11）；阻断式门禁；`invoke_this_tool` 响应加提醒。

## Capabilities

### New Capabilities

- （无）

### Modified Capabilities

- `tool-description`: 「反馈指路句注入」的文案口径由「使用结束后」改为「写最终回复之前」，并写明触发工具名。
- `round-feedback`: 新增两条指路信道（握手 `instructions`、`search_mcp_tool` 响应尾句），以及上报工具 description 的首句/跳过条款口径。
- `call-log`: `--feedback` 时 `search_mcp_tool` 响应尾句如实进入 `response` 字段。

## Impact

- 代码：`feedback.py`（指路句与 instructions 正文常量、`REPORT_DESCRIPTION`）、`server.py`（`MCPServer(instructions=)`、search 响应尾句、上报工具 description）；`__main__` 与三工具签名不变。
- 契约：D-40 命中率校准修订段、D-13、`architecture.md` 注入面与日志契约、`vision.md` token 账、`B10-round-feedback.md`。
- 测试：单测 `test_feedback_wiring.py` / `test_search_description.py` / `test_copy_no_fixtures.py`；e2e `test_g_feedback.py`。
- 默认面零变化：`--feedback` 关闭时 `instructions` 为 `None`、三工具 description 与响应逐字不变。
