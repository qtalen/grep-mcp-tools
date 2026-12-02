# Design

## Context

- `feedback.py` 持有全部反馈文案常量：`POINTER_TEXT`（指路句，注入 search/invoke description）、`REPORT_DESCRIPTION`（第四工具描述）、`ACK_TEXT` 等。
- `server.py` 的 `ProxyServer.__init__` 构造 `MCPServer("grep-mcp-tools", middleware=…, subscriptions=…)`，未传 `instructions`；`_register_tools` 在 `--feedback` 时把 `POINTER_TEXT` 以独立段落追加到 `invoke_this_tool` 描述末尾，并经 `_render_search_description(pointer_text=…)` 插到 search 描述触发文案之后。
- `_register_search_tool` 返回 `response.text`；`_observe` → `_search_fields` 把 `response.text` 落进日志 `call.response`。
- `search.py` 是纯函数层（无 IO、无开关感知），`SearchResponse` 为 frozen dataclass（`kind`/`tools`/`total_matches`/`text`/`loose_tools`）。
- SDK 2.3.0：`MCPServer(..., instructions=)` 可用；低层 `create_initialization_options()`（`initialize`）与 `_handle_discover`（`server/discover`）都返回 `self.instructions`；`Client.instructions` 可读。

## Goals / Non-Goals

**Goals:**

- 三条指路信道（握手 `instructions`、description、search 响应尾句）文案同源，口径统一为「写最终回复之前」。
- 日志如实记录模型实际看到的 search 响应（含尾句）。
- `--feedback` 关闭时，四类可见面（握手 `instructions`、三工具 description、search/invoke 响应）与改动前逐字一致。

**Non-Goals:**

- 不改 `used_targets` 必填、轮次窗口算法、报告校验与回放切分。
- 不给 `invoke_this_tool` 响应追加任何内容（黄金律 1）。
- 不做阻断式门禁、不做 `report_delay_s` 延迟标记（用户裁定，登记 O-11）。

## Decisions

### 1. `instructions` 由 `ProxyServer` 构造时按开关注入

`MCPServer(..., instructions=FEEDBACK_INSTRUCTIONS if self.feedback else None)`。`None` 与改动前等价，默认面零变化。两代握手自动携带，无需自定义 `server/discover` handler（避免依赖私有 handler 覆盖）。

- 备选：自定义 `server/discover` 处理器——只在开关注入一个静态值，收益为零，反而多一处 SDK 私有面。
- 备选：把 instructions 挂到 config/settings——引入第二配置通道，且宿主不可控，违背 D-31 同源口径。

### 2. 指路句单源，`instructions` 正文内嵌它

`FEEDBACK_INSTRUCTIONS = "This proxy runs with usage feedback enabled. " + POINTER_TEXT + " " + <补充句>`，补充句覆盖「中间用过其他工具」「工具没帮上忙」两种情形。指路句原文逐字嵌入，三处（description、search 尾句、instructions）不会各写一套；`test_copy_no_fixtures.py` 同时扫描 `POINTER_TEXT`、`REPORT_DESCRIPTION` 与 `FEEDBACK_INSTRUCTIONS`。

### 3. search 尾句在接线层追加，且先追加后落盘

在 `_register_search_tool` 里把 `self.search(keywords)` 包一层：`--feedback` 时返回 `dataclasses.replace(response, text=f"{response.text}\n\n{POINTER_TEXT}")`，再交给 `_observe`。这样 `_search_fields` 记录的 `response` 就是模型实际看到的文本，日志与下发文本同源，无需在日志层再加分支。

- 备选：在 `_observe` 之后拼返回值——日志会记成「无尾句」，违背契约。
- 备选：在 `search.py` 内拼——纯函数层被开关污染，搜索引擎测试被迫感知反馈开关。

### 4. `REPORT_DESCRIPTION` 改为规则句开头、跳过条款降为括注

首句：在调用过 `search_mcp_tool` / `invoke_this_tool` 的轮次、写最终回复之前调用一次；原先独立的 `Skip it in turns where you used neither tool.` 改为句尾括注，不再给模型一个显眼的跳过出口。

## Risks / Trade-offs

- [宿主不注入 instructions（MCP 规范为 MAY）] → description 与 search 尾句两层兜底；文档注明仅 Cherry Studio 实测可见。
- [每次 search 响应多约 25 token] → 仅 `--feedback` 诊断部署存在；vision token 账已计入。
- [尾句与 D-39「不放响应末尾当脚注」的张力] → 尾句是单句祈使、非待解析数据；且主要救「只搜不调」场景（最后一次代理响应就是 search），大结果解析场景靠 `instructions` 与 description。
- [旧日志回放差异] → 回放不解析 `response` 文本（用 `outcome`/`targets`），旧日志输出不变。
- [文案改动使既有断言变红] → 按 TDD 先改单测断言再改实现；`test_g_feedback.py` 的旧句断言在 1.2 改 `POINTER_TEXT` 后预期变红，于 4.1 更新。

## Migration Plan

无数据迁移。合并后重启 `--feedback` 部署即生效；回滚为还原代码。部署后按 roadmap 效果回看线跑 5 轮真实对话，记录漏报占比，并注明用户已在 Cherry Studio 手写同类规则（仓库外混淆变量）。
