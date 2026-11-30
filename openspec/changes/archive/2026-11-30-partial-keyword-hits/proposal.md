# Proposal

## Why

真实客户端日志（`call_log.jsonl`，2026-11-06→11-30，513 次调用）里 56 次 partial 搜索有 14 次是"单词噪声"：一个关键词命中很多工具、另一个命中 0，兜底样品被那个宽词的泛泛工具占满，而响应头只说 "Showing 10 of 35 tools matching at least one keyword"，不告诉模型哪个词是死的。3 个会话各撞 1 次 `["基金", "档案"]`，每次多花一轮往返才换词——问题每会话重现、不会自愈。把逐关键词命中数写进响应头，模型一眼就知道该换哪个词。

## What Changes

- `search_mcp_tool` 的 partial 响应（AND=0 兜底）在 header 行之后另起一行报告每个关键词的整串命中行数：`Keyword hits: 基金=35, 档案=0`；header 行末尾的冒号改为句号。
- 该行在 partial 分支必出（含仅拆词补充层命中、各词均为 0 的情况）；计数口径与 OR 兜底的整串判定一致，不含拆词片段命中。
- `matches` / `over_threshold` / `signpost` / `empty_keywords` 分支、`total_matches`、调用日志 `outcome` 字段均不变。
- README 搜索分支说明表补半句。
- 无 **BREAKING**：工具签名、settings 键表、stdout 契约、D-32 日志契约全部不动；header 首句原文不变，既有 `startswith` 断言不受影响。

## Capabilities

### New Capabilities

（无）

### Modified Capabilities

- `tool-search`: 新增 requirement「partial 逐关键词命中数」——partial 响应 header 之后报告逐关键词整串命中行数，并锁定其他分支不含该行。

## Impact

- 代码：`src/grep_mcp_tools/search.py` 的 OR 兜底循环（同一次循环顺手累计逐关键词命中数）与 `_render_partial`（新增一行、header 末尾冒号改句号）；约 15 行。`server.py` 不动（`outcome` 仍取 `branch` / `hits`）。
- 测试：新增单测 `tests/unit/test_search_keyword_hits.py`；`tests/e2e/test_b_search.py` 现有 partial 用例加断言。
- 文档：README 搜索分支说明表 partial 一格。设计圣经已同步——D-39 落 `docs/design/decisions.md`，`docs/design/architecture.md` 读路径流程图与契约区各补一条。
- 体积：每次 partial 响应 +20~60 字符；常驻 description 不变。
- 路径：D-37 同款小改，不新增批次行，当前批次指针仍为 B05。
