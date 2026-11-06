# Tasks

## 1. 拆词纯函数（TDD 先写测试）

- [x] 1.1 新建/扩展单测：`_split_keyword` 的 CJK 3/4/5 字 2-gram、2 字不拆、单字丢弃、CJK 范围边界（U+4E00 / U+9FFF 内外）、ASCII `snake_case`/`kebab-case`/空格/点/斜杠/camelCase、中英混合按连续段切分（"概念board"→概念+board）、emoji、跨关键词片段合并去重；运行确认失败
- [x] 1.2 实现 `search.py` 的 `_split_keyword(keyword) -> tuple[str, ...]`；运行 1.1 至通过

## 2. 补充池与排序（TDD 先写测试）

- [x] 2.1 单测：AND=0 时整串 OR 池 + 片段补充池合并；补充池 = 片段命中 ∧ 不在整串全集；整串命中池恒在前、补充池按命中片段数降序+（server, line_no）；两池合计 ≤ `fallback_sample_size`；整串命中 ≥ 上限时补充层为 0；重复/已含工具不重复
- [x] 2.2 跨关键词片段集合计数正确；`total_matches` 与 `outcome.hits` 维持整串命中总数、header 另报补充条数
- [x] 2.3 分支边界：双零（整串=0 且片段=0）仍 `signpost`；kind 恒为 `partial`；`over_threshold` 与 `matches` 行为不变；原子串 2 字/纯英文场景拆词层不产生意外补充
- [x] 2.4 实现 `search.py` 的 AND=0 分支补充池逻辑与 partial 渲染（`_render_tool` 支持 `[loose]`，不触碰 `_render_params`）；运行 2.1–2.3 至通过

## 3. 渲染与既有断言

- [x] 3.1 partial header 仅在补充条数 K>0 时追加说明（K=0 文案与现状一致）；补充条目标题行尾 `[loose]`、target 串不含标记
- [x] 3.2 更新 `tests/e2e/test_b_search.py` 既有 "Partial match" 断言，并处理 signpost→partial 翻转：`test_regex_metacharacters_treated_as_literals` 的 `["region_.*"]`、`["(leave"]` 改用无片段命中的乱词（如 `["zzz.*"]`）保住"正则按字面"本意，**不得**把断言改成 partial；跑 `uv run pytest tests/e2e/test_b_search.py` 确认
- [x] 3.3 新增 E2E 中文复合词用例（夹具工具描述只含词根、关键词为复合词），断言目标进 partial、带 `[loose]` 且在整串命中之后
- [x] 3.4 新增 E2E「整串零命中但片段命中 → partial 而非 signpost」用例

## 4. 真实语料重放验证

- [x] 4.1 离线重放 `call_log.jsonl` 全部 31 个去重查询：`["概念板块","成分股"]` 必须召回 `list_concept_hold_fund`；其余查询整串返回集合与顺序不变；统计补充池规模（均值/最大值）。并报 2 个设计内 kind 翻转：`["基金档案"]`、`["证券档案","公司资料"]` 由 signpost 变 partial（预期，非回归）
- [x] 4.2 在 `tools_index/market-cmapi00073260.jsonl`（102 工具）上抽查补充池噪音：有效 2-gram（如"板块"）命中数与 `[loose]` 标注正确

## 5. 全量回归与契约校验

- [x] 5.1 运行 `uv run pytest` 全量单测，确认除既有已知失败（`config.example.json` fallback 与契约默认不一致，非本批）外全绿
- [x] 5.2 运行 `uv run pytest tests/e2e -n 4`，确认全绿且耗时 ≤150s（D-28）
- [x] 5.3 运行 `openspec validate b09-split-keyword-recall --strict`，确认通过

## Workflow follow-up

- 对照 change 制品做代码审核并修复（仓库批次工作流第 6 步）。
- **归档前 delta rebase**：B08 先归档时，把本 change 的 `specs/tool-search/spec.md`「结果格式」requirement 重写到 B08 归档后的主 spec 文本之上（保留 B08 的参数描述渲染条款与场景，追加本批 `[loose]` 条款与场景），防 MODIFIED 整体替换吞掉 B08 契约。
- 归档 change（`/opsx-archive`），翻台账（路线图批次行、当前批次指针、批次文档状态、architecture/decisions 记录条目）。
- 提交并推送代码。
