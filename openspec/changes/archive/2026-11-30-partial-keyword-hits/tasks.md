# Tasks

## 1. 单测先行（TDD 红）

- [x] 1.1 新建 `tests/unit/test_search_keyword_hits.py`，用 `tests/unit.search_helpers` 的 `row` / `make_ctx` 写六组用例：单词噪声（`Keyword hits: 基金=3, 档案=0` 紧跟 header 行、header 行以 `.` 结尾、其后空行接条目）、多词各命中（一个工具命中两词时两词各计 1）、计数覆盖整串全集而非样品（15 行含 deploy、`fallback_sample_size=10`，另加一个 0 命中词保证 AND=0 → `deploy=15`）、仅补充层全零（片段命中条目带 `[loose]`、各词均为 0）、计数不含片段（片段命中工具不计入任何关键词）、归一化与顺序（`["Fund", "fund ", "档案"]` 只列 `fund` 与 `档案`）；运行 `uv run pytest tests/unit/test_search_keyword_hits.py -q` 确认六组全部失败（红）
- [x] 1.2 同文件加"其他分支不含该行"用例：matches / over_threshold / signpost / empty_keywords 四种响应文本均不含 `Keyword hits:`，且 matches 的 header 原文不变。这四组是回归守卫、不是红灯用例（改前改后都应绿）；运行同上确认 1.1 六组仍红、1.2 四组绿

## 2. 实现（TDD 绿）

- [x] 2.1 `src/grep_mcp_tools/search.py`：OR 兜底循环改为逐关键词判断并累计 `keyword_hits`（`dict.fromkeys(normalized, 0)`，同一次循环、不另扫索引）；`_render_partial` 增参 `keyword_hits`，header 末尾 `:` 改 `.`，另起一行 `Keyword hits: k=n, ...`（顺序同 header 列表），其后空行接条目；运行 `uv run pytest tests/unit/test_search_keyword_hits.py tests/unit/test_search_selection.py tests/unit/test_search_split_recall.py -q` 全绿
- [x] 2.2 单测回归：`uv run pytest tests/unit -q` 全绿（296 passed；其中顺手修复基线缺陷 `test_config_example_parses` 的旧示例期望，经用户裁定）；既有 partial 断言一字未改，以 `git diff -- tests/unit/test_search_selection.py tests/unit/test_search_split_recall.py` 输出为空为准（已确认为空）

## 3. E2E、文档与真实索引重放

- [x] 3.1 `tests/e2e/test_b_search.py` 的 `test_or_fallback_partial_marked_and_ranked` 加断言：响应第二行为 `Keyword hits: leave=3, ticket=2`，header 行以 `.` 结尾；运行 `uv run pytest tests/e2e/test_b_search.py -q` 通过
- [x] 3.2 README 搜索分支说明表（partial 那一格）补"header 后逐关键词报整串命中数"；`Select-String -Path README.md -Pattern '逐关键词'` 能命中且表格渲染未破坏
- [x] 3.3 真实索引重放：按 `src/grep_mcp_tools/index.py` 的 `load_live_tools` 把 `tools_index/market-cmapi00073260.jsonl` 读成 `IndexedTool`（`raw_line` = 行原文），用生产 settings（threshold 30、fallback_sample_size 10）对日志里 14 组单词噪声关键词调用 `search()`——`基金搜索/基金代码`、`单位净值/净值曰期`、`基金/档案`（×3）、`概念板块/成分股`（×2）、`基金列表/基金档案`、`持有基金/股票`、`基金持股/明细`、`销售/状态`、`基金/回撤/波动率`、`股票/档案`、`fund/net value`；断言每个响应含 `Keyword hits:` 行且每个数字等于独立计算的整串命中数（`k in raw_line.casefold()` 逐行计数），`["基金", "档案"]` 须为 `基金=35, 档案=0`；重放输出摘要写进本任务的勾选说明。**重放摘要**（102 工具，14 组全 partial、数字与独立整串计数一致）：基金搜索=0/基金代码=32；单位净值=2/净值曰期=0；基金=35/档案=0（×3）；概念板块=0/成分股=1（×2）；基金列表=4/基金档案=0；持有基金=0/股票=43；基金持股=0/明细=5；销售=0/状态=15；基金=35/回撤=0/波动率=0；股票=43/档案=0；fund=32/net value=0

## 4. 收口验证

- [x] 4.1 `uv run pytest tests/e2e -n 4` 全绿且 <150s（实测 85 passed / 127.84s）；`openspec validate partial-keyword-hits --strict` 通过；三工具签名与 settings 键表未变由 `tests/unit/test_server.py::test_tools_list_exposes_exactly_three_tools` 与 `tests/unit/test_config_example.py::test_config_example_covers_all_settings_keys` 锁定（已含在 2.2 的单测回归里，确认两例仍绿）

## Workflow follow-up

- 代码审核（@reviewer 对照本 change 制品）→ 归档 → 主 spec `tool-search` 同步后跑 `openspec validate --specs --strict` → roadmap 记录一行（D-39 小改、不新增批次行、当前批次指针仍为 B05；并注明 partial header 末尾 `:`→`.`，B09 归档所记"K=0 时 header 逐字一致"自此不再成立——实施期注记、非翻案；"3 个会话各撞 1 次"按 `startup` 进程边界计，不是日志 `kind: session` 记录）→ 提交推送。
