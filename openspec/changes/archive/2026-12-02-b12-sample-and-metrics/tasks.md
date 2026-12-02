# Tasks

## 1. 样品选择器（TDD）

- [x] 1.1 新建 `tests/unit/test_search_sample_selector.py`，先写用例：分层降序、层内关键词轮转、覆盖预取（跨层词保底 1 条）、家族新鲜度按命中当前词的已露面行、字段分优先、位置兜底、一条 `{A,B}` 行同时覆盖两词时输出无重复且 S 正确、输出顺序为「层降序 + 保底行在本层开头」、预取 `best` 层优先于字段分、单家族、无下划线名、两次结果逐字相同；运行 `.venv\Scripts\python.exe -m pytest tests/unit/test_search_sample_selector.py -q` 确认红（实现缺失或断言失败）。
- [x] 1.2 在 `src/grep_mcp_tools/search.py` 实现候选行预计算（`hit_set` / `field_score`）与选择器纯函数（覆盖预取 → 分层 → 关键词轮转 → 家族新鲜度 → 字段分 → `(server, line_no)`），运行 1.1 的测试转绿。
- [x] 1.3 变异检查：临时把输出改成 `shown` 顺序、去掉覆盖判断、预取只按字段分、选择器回退纯位置序，分别确认 1.1 对应用例变红后还原；把结果记入批次文档验证节。

## 2. 两个入口接线与响应文本（TDD）

- [x] 2.1 在改动 `_render_partial` 前，先把当前未截断 partial 的完整响应文本采集为快照测试（含 `plus N loose fragment` 变体），运行该快照测试通过，锁定「未截断逐字节不变」基线。
- [x] 2.2 先翻转/新增预期并跑红：翻转 `tests/e2e/test_b_search.py` 超量拒绝文案、`tests/e2e/test_f_scale.py` 千工具超量断言、`tests/unit/test_search_performance.py` `tools == ()`、`tests/unit/test_search_presentation.py` 超量不含 params、`tests/unit/test_search_selection.py` 与 `tests/unit/test_copy_no_fixtures.py` 文案子串；新增经 `search()` 的判别用例（重复家族 `a_1,a_2,a_3,b_1,c_1` 断言取到 `b_1,c_1` 而非 `a_2,a_3`；两词 24/3 行断言第二词 3 条全露面且 header 为 `spread across keywords`）；运行这些文件确认红。
- [x] 2.3 实现 `over_threshold` 分支：`L = min(fallback_sample_size, threshold)`、`tools` 装样品、文本为 `Too many matches: {T} tools match [{kw}] (threshold: {threshold}). Showing {S} of {T} — a sample, not the full set.` + 收窄提示 + `Families:`（≤8、计数降序、名字升序）+ S 条完整条目；实现 `partial` 真截断分支：仅 `len(scored) > fallback_sample_size` 时走选择器，header 尾部换 `spread across keywords (best first)`，保留 `Keyword hits:`；运行 2.1/2.2 测试全部转绿。
- [x] 2.4 在 `tests/unit/test_feedback_wiring.py` 增加「从超量样品 invoke 时 `shown_by` 链回该 search」用例；运行该文件通过，确认 `server.py` 无需改动。

## 3. 指标工具（TDD）

- [x] 3.1 新建 `tests/unit/test_log_metrics.py`，先写用例：每个指标一正一反、窗口过滤、`--baseline-before` 前后对比、legacy 回退、reported 关窗 / invalid 不关窗 / 600s 分段、窗口外 `startup` 仍提供 settings/feedback、任务调用跳过 status/report、饥饿判定的四个条件与 skipped 计数、空日志、损坏行、文件不可读非零退出且信息可定位、零分母 null、`--append` 缺省路径与固定 schema / 键排序；运行 `.venv\Scripts\python.exe -m pytest tests/unit/test_log_metrics.py -q` 确认红。
- [x] 3.2 实现 `tools/log_metrics.py`：复用 `feedback_replay` 的 `split_processes` / `build_cards`（读日志自带容错，不复用 `load_records`），时间过滤保留 `startup` / `session`，实现 CLI（`--log` / `--since` / `--until` / `--baseline-before` / `--append [PATH]` / `--json`）、指标表、基线对比与 `metrics.md` 固定 schema 追加行；运行 3.1 测试转绿。
- [x] 3.3 对仓库真实日志冒烟：`.venv\Scripts\python.exe tools/log_metrics.py --log call_log.jsonl` 与 `--baseline-before <部署前时间>`；核对锚点（搜索总数、搜后即调、硬失败、可判定截断中的饥饿），未达一致则修正口径并补测试。
- [x] 3.4 指标变异检查：临时把某个率的分母改成「全部调用」或把饥饿分母改成「全部 partial」，确认 3.1 对应用例变红后还原。
- [x] 3.5 验证追加行为：`--append` 无路径写入 `<日志同目录>/call_log.metrics.jsonl`，顶层键与 `metrics.md` 一致，已有行逐字节不变；运行相关测试并手工检查一行输出。

## 4. 文档与契约同步

- [x] 4.1 更新用户文档：`README.md` 设置表 `threshold` / `fallback_sample_size` 两行、行为表超量行、`call_log.jsonl` 小节补 `tools/log_metrics.py` 用法与 `--append` 缺省路径；`CHANGELOG.md` Unreleased 增加 B12 的 Changed（超量行为）与 Added（效果账本/工具）；`tests/e2e/probe.py:106` 注释改词；确认命令按文档可执行。
- [x] 4.2 核对实现与 `docs/design/batches/B12-sample-and-metrics.md` / `architecture.md` 的文本模板、上限、字段分是否一致；有偏差改文档或改代码，并在批次文档「记录」追加实施结果。
- [x] 4.3 运行 `openspec validate b12-sample-and-metrics --strict` 与 `openspec validate --specs --strict`，确认无警告。

## 5. 集成验证

- [x] 5.1 运行 `.venv\Scripts\python.exe -m pytest tests/unit -q`，全部通过。
- [x] 5.2 运行 `.venv\Scripts\python.exe -m pytest tests/e2e/test_b_search.py tests/e2e/test_f_scale.py -q`，确认超量样品与千工具预算通过。
- [x] 5.3 运行 `.venv\Scripts\python.exe -m pytest -q`（全量）并记录耗时与失败/跳过列表尾部，作为审核简报的测试输出。

## Workflow follow-up

- 按仓库纪律调用 `reviewer` 审核代码变更（基准 `origin/dev..HEAD`），第一层问题修复并复验。
- 归档 change 并同步主 specs；归档时把 `tool-search` 的旧标题「AND 优先与超量拒绝」改为「AND 优先与超量样品」、把性能场景标题「拒绝路径快速」改为「样品路径快速」（正文已按 B12 改写），再翻 roadmap / decisions / metrics / architecture / vision 台账。
- 跑 `tools/log_metrics.py` 首跑指标，按样本门槛回写 `metrics.md` 与 roadmap 记录；未达门槛登记/更新 O 项。
- 提交并推送 `dev`；部署后由用户执行真实客户端 5 轮验收，并从客户端删除 `canary-instructions`。
