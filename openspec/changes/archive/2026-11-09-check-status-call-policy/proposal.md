# Proposal

## Why

`check_mcp_status` 的 description 目前把"你想知道当前哪些服务在线"也列为调用理由（"you need to know which services are currently connected"），诱导 agent 在不必要时主动调用——白费一轮工具调用；而服务清单本来就常驻在 `search_mcp_tool` 的 description 里，信息并不缺。产品对它的定位是排障通道而非任务路径：平时不调，撞墙（search/invoke 报错）或用户主动询问时才调。

## What Changes

- 改写 `STATUS_DESCRIPTION`（`src/grep_mcp_tools/server.py`）：默认"正常任务不调用"，仅三个合法触发——① `search_mcp_tool` / `invoke_this_tool` 返回错误；② 工具响应或 description 明确写着 run check_mcp_status（被动指针，D-15/D-23 原样保留）；③ 用户主动询问上游状态。删除"想了解哪些服务在线"这层好奇型触发，改指 `search_mcp_tool` 的常驻服务清单。
- 在 `upstream-health` spec 增加契约：`check_mcp_status` 的 description SHALL 声明默认克制策略与三触发；新增单测断言关键短语，防止文案回归时把"默认不调"改丢。
- 决策台账新增 D-37 记录该调用策略（非翻案：D-01/D-15/D-23 均不变，本条目明确被动指针是合法触发）。
- `vision.md` 常驻 token 账如实微调（新版文案略长）。
- 不改：三工具签名、`check_mcp_status` 行为与响应文本、被动指针文案、索引、调用日志。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `upstream-health`: `check_mcp_status` 工具的 description 必须声明"默认不调用 + 三触发"调用策略；工具的响应行为与健康注册表语义不变。

## Impact

- 代码：`src/grep_mcp_tools/server.py` 的 `STATUS_DESCRIPTION` 常量（唯一代码改动）。
- 测试：`tests/unit/` 新增或扩展现有 description 相关单测，断言关键短语在场。
- 契约：主 spec `upstream-health` 同步；设计圣经 `docs/design/decisions.md`（新增 D-37）、`docs/design/vision.md`（token 账一行）同步。
- 无迁移：纯文案 + spec/测试；回滚即改回旧文案。
