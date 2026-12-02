# Proposal: b12-sample-and-metrics

## Why

真实客户端日志（2026-12-02 复盘旧快照：168 次搜索 / 469 次调用 / 34 轮）暴露两处搜索机制缺陷：AND 超量时直接拒绝返回 0 条，13 次硬失败中 9 次为超量、7 次是单词宽泛词，模型只能猜词；OR 截断按纯位置序取前 N，56 次多词 partial 中 5 次可判定截断、1 次有词命中却零条露面。同时，每批效果回看散落在各批「待用户执行」项里，指标定义只活在聊天中，无法纵向比较。

本批用一个统一选择器修复两个搜索入口的可见性，并把效果账本固化为第四本设计账本与离线指标工具，使后续每批都能低成本回看。

## What Changes

- **BREAKING**：AND 超量（`len(AND) > threshold`）不再拒绝返回 0 条，改为返回 `min(fallback_sample_size, threshold)` 条跨家族完整样品：保留 `Too many matches: T tools match [kw] (threshold: N).` 前缀，紧接 `Showing S of T — a sample, not the full set.`，随后收窄提示与 `Families:` 行。
- AND 超量与 partial 截断共用同一选择器：覆盖预取（每个有命中关键词保底 1 条）→ 按 `|hit_set|` 分层降序 → 层内关键词轮转 → 优先未露面家族 → 字段分（name 4 / title 3 / description 2 / 仅 schema 1）→ `(server, line_no)` 兜底。
- partial 仅在真截断时把头部尾部换成 `spread across keywords (best first)`；`Keyword hits:` 行保留。未截断 partial、`matches`、signpost、empty_keywords、`kind`、`total_matches`、`outcome.hits`、D-36 补充池、D-39 计数行不变。
- `SearchResponse.tools` 装样品，使调用日志 `targets` / `shown_by` 能链接到样品。
- 新增效果账本 `docs/design/metrics.md`：指标词表、部署前基线、每批目标与控制指标、按指标分母的样本门槛、巡检清单、追加行 schema。
- 新增离线工具 `tools/log_metrics.py`：纯标准库、不进 wheel/sdist、零 API；按实例切轮（`reported` 报告关窗 + 600s 空闲分段），支持 `--since` / `--until` / `--baseline-before` / `--append [PATH]` / `--json`；输出基线 vs 当前对比并追加固定 schema 行。
- AGENTS.md 第 1 步登记回看指标、第 8 步跑工具对比基线的纪律各加一句。

## Capabilities

### New Capabilities

- `log-metrics`: 离线读取 `call_log.jsonl`，按固定指标词表计算搜索质量、轮次自报与成本指标，支持窗口过滤、基线对比与固定 schema 追加。

### Modified Capabilities

- `tool-search`: AND 超量从拒绝改为返回样品；截断 partial 的排序改为统一选择器；结果格式覆盖超量样品；性能预算改为样品路径快速返回。
- `call-log`: 明确超量搜索的 `targets` 为返回样品列表，可与 `shown_by` 链接。

## Impact

- 代码：`src/grep_mcp_tools/search.py`（选择器与两入口渲染）、`tools/log_metrics.py`（新增）。
- 测试：`tests/unit/test_search_sample_selector.py`（新增）、`tests/unit/test_log_metrics.py`（新增），以及现有超量/截断/性能/演示测试的预期翻转。
- 文档与契约：`docs/design/metrics.md`（新增）、批次文档、roadmap/decisions/architecture/vision、`openspec/specs/tool-search`、`openspec/specs/call-log`。
- 下游可见行为：超量响应由「无结果 + 收窄提示」变为「样品 + 收窄提示」；检索体积与 token 成本上升，属预期成本。
- 依赖：无新增第三方依赖；指标工具复用仓库既有离线脚本与包内常量。
