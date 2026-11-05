# Tasks

## 1. 任务定义扩展

- [x] 1.1 在 `tests/agent/tasks/tasks.py` 的 `TaskSpec` 增加 `recall_targets`（`None` = 缺省等于 expected，空元组 = 不设召回 gate）与 `final_contains`，为 6 个任务填值（t4 只要求 `hr__get_leave_balance` 被召回，t5 显式 `()`）；先写 `test_tasks.py` 断言字段与取值，验证测试先红、实现后绿
- [x] 1.2 把 t2 文本改为"审计日志要保留多久？合规检查要写进报告"，设 `final_contains=("400",)`；先用测试钉死新文本与完成条件，验证测试先红、实现后绿

## 2. 判分三层

- [x] 2.1 先写失败测试覆盖：目标首次搜索命中、第三次搜索才命中、从未命中、a 臂从未搜索（`search_calls=0` → `retrieval_miss`）、直挂臂不适用、负样本不适用（失败归 `negative_fail`）、t6 双目标一命中一未命中 → `recall_hit=False`、破坏性行 `target [destructive] - ` 与裸 `target` 行的召回匹配、`search_chars` 取最大搜索返回长度、归因次序（gave_up > retrieval_miss > selection_error）、t2 回答含 400；验证这些测试先红
- [x] 2.2 实现 `Verdict` 新字段（`recall_hit` / `search_chars` / `search_calls` / `failure_kind`）、召回判定（按行首 `target - ` 匹配）、体积统计与归因；验证 `uv run pytest tests/agent/test_judge.py -q` 全绿
- [x] 2.3 让旧 verdict（缺新字段）可继续载入并按"不可评估"处理；验证 `tests/agent/test_transcript.py` 与新增兼容用例通过

## 3. 指标派生

- [x] 3.1 先写 `test_metrics.py` 失败用例：a 臂非负样本总体召回率、逐任务召回率、单次最大/中位/累计搜索体积、失败归因分布、a 臂召回成功样本上的选择通过率（`selection_rate_on_recalled`，仅报告不 gate）；验证测试先红
- [x] 3.2 在 `metrics.derive_metrics` 实现 `recall_rate` / `recall_per_task` / `search_volume` / `failure_kinds` / `selection_rate_on_recalled`；验证 `uv run pytest tests/agent/test_metrics.py -q` 全绿

## 4. 报告与 M2

- [x] 4.1 先写 `test_report.py` 失败用例：M2 四条判据、选择成功率差用 a/b 全样本分母（预算 −3）、`selection_rate_on_recalled` 仅报告、主表逐任务召回率与搜索体积列、归因表（含 `negative_fail`）、体积基准优先读 `resident["full_index_chars"]` 且双缺时回退并标注、D-29 与严格口径对照仍在；验证测试先红
- [x] 4.2 实现 M2 四条判据与报告结构；`run_experiment` 在临时目录存活时把 `tools_index/*.jsonl` 行总字符数写入 `resident["full_index_chars"]`，报告优先读该值、双缺才回退 `resident["b"]["tools_chars"]` 并标注"口径回退"；验证 `uv run pytest tests/agent/test_report.py -q` 全绿
- [x] 4.3 验证报告渲染包含四条判据、归因分布与 t2 完成条件，且不出现旧"三条判据"文案

## 5. 强制重跑

- [x] 5.1 先写 `test_run.py` 失败用例：已有完整 transcript 时 `--tasks <id> --force` 仍发起重跑并覆盖；`--judge-only` 不受 `--force` 影响；验证测试先红
- [x] 5.2 在 `run.py` 实现 `--force`；验证 `uv run pytest tests/agent/test_run.py -q` 全绿
- [x] 5.3 更新 `tests/agent/README.md`，写明 `--force` 与重跑 t2 的标准命令；验证 README 中的命令与 `build_parser()` 实际旗标一致

## 6. 重判与 t2 重跑

- [x] 6.1 运行 `uv run python tests/agent/run.py --judge-only` 重判全部 120 份 transcript（t2 的 20 份旧数据随后被 6.2 覆盖）；抽查 3 份 verdict 确认新字段已落盘
- [x] 6.2 运行 `uv run python tests/agent/run.py --tasks t2_vocab --force` 重跑四臂各 5 遍；验证 20 份 t2 transcript 的首条 user prompt 均为新文本
- [x] 6.3 运行 `uv run python tests/agent/run.py --report-only` 出报告；确认 M2 四条、逐任务召回/体积、归因分布、D-29 与严格口径对照齐全

## 7. 文档回写

- [x] 7.1 在 `docs/design/batches/B04-agent-harness.md` 写入实施结果（M2 四项、逐任务召回/选择、归因分布、t2 新数据），与报告数字逐项核对一致
- [x] 7.2 在 `docs/design/roadmap.md` 回写 M2 状态、记录与开放项（`retrieval_miss` 归因结论），与报告一致
- [x] 7.3 在 `docs/design/architecture.md` 记录条目同步判分实现与体积基准

## 8. 审核与验证

- [x] 8.1 调用 `@reviewer` 对照本 change 的 proposal/design/tasks 审核代码，逐条验证并修复；审核报告附证据
- [x] 8.2 运行 `uv run pytest tests/agent -q`，全部通过

## Workflow follow-up

- 归档 change（`/opsx-archive`）。
- 翻台账：roadmap 的 M2 里程碑、开放项与记录（B04 登记行已是 ✅、当前批次指针已指向 B05，均不再改动）；批次文档状态头；architecture 记录。
- 提交并推送代码与文档。
