# Design: b12-sample-and-metrics

## Context

- `src/grep_mcp_tools/search.py` 的 `search()` 目前：AND 超量直接返回拒绝文案且 `tools=()`；partial 用 `scored.sort(key=(-匹配词数, server, line_no))` 后切前 `fallback_sample_size` 条；`_render_partial` 固定以 `sorted by match count (best first).` 收尾；`_over_threshold_response` 只拼收窄提示。
- `server.py` 已把 `response.tools` 映射为日志 `targets`，并让 `shown_by` 依据 targets 建立；因此只要 `SearchResponse.tools` 装入样品，日志链接自动成立，`server.py` 不需要改。
- `tools/` 不在 wheel/sdist 白名单（`pyproject.toml` 的 hatch 配置），适合放离线脚本；`tools/feedback_replay.py` 已实现 `split_processes` / `build_cards`（`reported` 关窗、`invalid`/`orphan` 不关窗、600s 空闲分段）与容错读取，可直接复用其轮次口径。
- 真实日志的搜索键为 `outcome.branch` / `outcome.hits` / `args.keywords` / `response`，轮次字段为 `feedback.round_status` / `startup.settings.fallback_sample_size`。

## Goals / Non-Goals

**Goals:**

- 两个入口共用同一确定性选择器；超量返回完整可调用样品，partial 真截断时按关键词/家族轮转。
- 保持 `matches`、未截断 partial、signpost、empty_keywords 的字节级不变。
- 新增离线指标工具，轮次切分与 `feedback_replay` 同源，输出与固定追加 schema 可重复。
- 维持 1000+ 工具 <200ms 预算：选择器只扫描候选行一次并做 O(1) 查表。

**Non-Goals:**

- 同义词/关键词扩展、向量或语义检索（D-11 与用户裁定已否决）。
- 新增 settings 键或改变 `threshold` / `fallback_sample_size` 语义。
- 修改 B04 判分器、`call_log` 记录形状、轮次反馈协议。
- 自动化仪表盘/定时任务（用户暂缓）。

## Decisions

### 1. 选择器的数据结构与流程

对候选池一次性预计算：

```python
info = {id(tool): (hit_set, field_score)}
# hit_set = frozenset(k for k in normalized if k in tool.raw_line.casefold())
# field_score = sum(每词最高命中字段权重)
```

字段权重按 `name 4 / title 3 / description 2 / 其它（仅 schema 或整行）1`；`title`/`description` 为 `None` 时跳过。家族键 = `(tool.server, "_".join(tool.name.split("_")[:2]) or tool.name)`；无下划线时整个 name。

选择流程：

1. **覆盖预取**：按归一化关键词输入顺序，若该词有候选且当前已选行中没有命中该词的行，则从候选里取 `best`（`(-|hit_set|, -field_score, server, line_no)`）加入 reserved。
2. **分层轮转**：把未被预取的候选按 `|hit_set|` 降序分层；层内按关键词输入顺序循环，每词每轮至多取 1 条；同一关键词优先家族不在「命中该词的已露面行家族集合」中的候选，同新鲜度按字段分降序、再 `(server, line_no)`；无新鲜候选时回落到该词任意未选候选（共享家族仍可补位）。
3. **输出顺序**：层降序；同一层内 reserved 行在前（按关键词输入顺序），其余按选择顺序。取满 `L` 即停。

选择器是纯函数，返回值与 `search()` 的其余逻辑解耦，便于单测直接构造行。所有集合遍历都显式排序，不依赖 set 顺序。

### 2. 两个入口的接线

- `over_threshold`：`total = len(and_hits)`，`L = min(ctx.fallback_sample_size, ctx.threshold)`，调用选择器取样品；`SearchResponse(kind="over_threshold", tools=tuple(sample), total_matches=total, text=...)`。`total_matches` 仍为 AND 全集数。
- `partial`：当 `len(scored) > ctx.fallback_sample_size` 时调用选择器取 `L = ctx.fallback_sample_size` 条；此时补充池必为 0。否则完全走现有排序与渲染路径（`truncated=False`），保证逐字节不变。
- `matches` / signpost / empty_keywords 分支不动。

### 3. 响应文本模板

超量（与批次文档/D-41 的文本逐字一致）：

```
Too many matches: {T} tools match [{kw}] (threshold: {threshold}). Showing {S} of {T} — a sample, not the full set.
Narrow the search: add more keywords, or include a connected service name to scope the search.
Families: {server}__{family} ×{n}, ..., ...

{entries joined by blank line}
```

- `Families` 按 AND 全集计数降序、同数按名字升序，最多 8 个，第 9 个起以 `, ...` 结尾；无家族时省略该行。
- 条目复用 `_render_tool`（含 `[destructive]` 与完整参数行），不加 `[loose]`、不加 `Keyword hits:`。

partial 截断：保留现有 header 前缀到 `matching at least one keyword, `，把尾部改为 `spread across keywords (best first).`；`Keyword hits:` 行与条目渲染不变。未截断时尾部仍为 `sorted by match count (best first).`，`plus N loose fragment ...` 逻辑不变。

### 4. 指标工具的边界与复用

- `tools/log_metrics.py` 通过同目录导入复用 `split_processes` / `build_cards`（脚本运行时 `sys.path[0]` 即 `tools/`；单测用 importlib 加载时显式把 `tools/` 加入 `sys.path`）。轮次定义只有一处；读日志用本脚本自己的容错加载（坏行/非对象行/非 UTF-8 均跳过并计数），不复用 `load_records` 的严格解码。脚本不新增第三方依赖；因 `feedback_replay` 已 `from grep_mcp_tools.feedback import …`，运行前提与本仓库既有离线脚本相同（包已安装/当前 venv 可导入）。
- 指标计算分两层：记录级指标（分支、转移、重搜链、饥饿、调用质量）直接遍历 `kind=="call"`；轮次级指标（`long_round_share`、`report_coverage`）用 `build_cards`。`report_coverage` 只取 `startup.feedback=true` 实例、且轮内含 search/invoke 的卡片。
- 「下一条任务调用」和重搜链都按实例内调用序列计算，`check_mcp_status` / `report_mcp_usage` 透明跳过。
- 饥饿判定按 spec：先限定 `outcome.branch == "partial"`，再要求 `Keyword hits:` 条目数 ≥2、header `Showing X of Y` 且 `Y > X`、`outcome.hits == Y`、`Y > startup.settings.fallback_sample_size`。响应先剔除末尾 `POINTER_TEXT`，再取 `Keyword hits:` 行之后的条目区做子串露面检查。
- 时间过滤在切轮前按 `ts` 执行，但**只过滤 `call` 记录**；`startup` / `session` 记录保留，确保窗口外启动的常驻进程仍能取到 `startup.settings` 与 `startup.feedback`。`--baseline-before` 把同一份记录分成两段分别计算，避免边界记录重复；两段各自保留全部 `startup` / `session`。
- 追加行 schema 以 `docs/design/metrics.md` 为唯一来源：顶层 `generated_at`、`window`（`since` / `until` / `baseline_before`）、`instances`、`n_searches`、`n_invokes`、`n_rounds`、`metrics`；无基线时 `metrics` 为「名 → 值」，有基线时为「名 → {before, after}」。坏行数只在表格/`--json` 输出，不写入追加行；`keyword_starvation_skipped` 是词表指标，写入 `metrics`。JSON 键排序、`ensure_ascii=False`。
- 输出表格按词表顺序列出指标、当前值、基线值、差值；零分母显式 `null`，不伪造 0。

### 5. 打包与测试

- 新增 `tools/log_metrics.py` 与 `tests/unit/test_log_metrics.py`；`tools/` 继续被 hatch 白名单排除。
- 选择器测试直接构造 `IndexedTool`，覆盖层序、关键词轮转、家族新鲜度、字段分、覆盖预取、共享行去重、两次确定性、`L=min(...)` 封顶与未截断快照。
- 现有测试翻转点：`tests/e2e/test_b_search.py` 超量拒绝文案、`tests/e2e/test_f_scale.py` 千工具超量「无 target」、`tests/unit/test_search_performance.py` `tools == ()`、`tests/unit/test_search_presentation.py` 超量「不含 params」。
- 性能测试在翻转后保留 <200ms 断言；选择器预计算保证不因 `hit_set` 重复扫描退化。

## Risks / Trade-offs

- [样品诱发错调] 模型可能直接 invoke 样品中「看着像」的工具 → 头部明确 `a sample, not the full set`；用 `over_threshold_invoke_rate` + `wrong_tool_rate` + `never_shown_invoke_rate` 回看。
- [响应体积上升] 超量从 0 条变 10 条，约 8~11k 字符 → 只在上限内取样、不格式化全集；用 `response_chars_by_branch` 首跑校准 vision 数字。
- [Families 行与 target 同形] `server__family` 可能被模型误当 target invoke → 已按用户裁定保留格式；靠 `invoke_error_rate` / `wrong_tool_rate` 控制指标监测，异常再议 D-41 修订。
- [选择器性能] 每行 `casefold` 与字段分重复计算 → 候选池一次性预计算后查表；只做一次全池扫描。
- [指标口径漂移] 人工复盘与工具切法可能不同 → 轮次复用 `feedback_replay.build_cards`，基线以工具首跑回写 `metrics.md`；差异项登记 O 项。
- [旧日志不可判定] D-39 之前没有 `Keyword hits:` 行 → 跳过并计入 `keyword_starvation_skipped`，率只在可判定样本上计算。
- [配置差异] 各实例 `fallback_sample_size` 不同 → 饥饿判定按该实例 `startup.settings` 取上限，不跨实例混算。

## Migration Plan

1. 先落选择器与响应模板，翻转现有超量/截断测试并新增选择器单测。
2. 再落 `tools/log_metrics.py` 与单测；对仓库内真实 `call_log.jsonl` 冒烟，首跑输出回写 `metrics.md` 基线。
3. 部署后由用户执行真实客户端验收；回滚只需还原 `search.py` 两个入口与新增工具，不影响索引与日志格式。
