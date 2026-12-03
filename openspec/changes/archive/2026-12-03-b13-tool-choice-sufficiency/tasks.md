# Tasks

## 1. `feedback.py` 契约（TDD，主智能体）

- [x] 1.1 先写用例并跑红：`tests/unit/test_feedback_report.py` 加 `partial` 被接受且原样保留、`partial` 条目类型错仍 invalid、参数说明含 `Required whenever` / `every one of them is useful` / `gave only some of that`、description 含 `Rate every tool you invoked.` 且不含 `Optionally add per-tool verdicts`、同一 target 两条评价仍有效且原样保留；`tests/unit/test_feedback_window.py` 加 `unrated_targets` 六例（全评 `[]`、按首次调用顺序去重、评了没调过忽略、同工具两次评一次不算漏评、窗口无 invoke 为 `[]`、invalid 无该键）；`tests/unit/test_feedback_wiring.py` 加有效报告记录含 `unrated_targets`、invalid 不含；`tests/e2e/test_g_feedback.py` 既有报告加一条 `partial` 并断言 `reported` 记录 `unrated_targets == []`。运行 `.venv\Scripts\python.exe -m pytest tests/unit/test_feedback_report.py tests/unit/test_feedback_window.py tests/unit/test_feedback_wiring.py -q` 确认红。
- [x] 1.2 实现：`VERDICTS` 加 `partial`；替换 `REPORT_PARAM_DESCRIPTIONS["tool_verdicts"]` 与 `REPORT_DESCRIPTION` 的对应句；`link_report` 在返回块新增 `unrated_targets`（窗口 invoke distinct target 按首次顺序，减 `report["tool_verdicts"]` 的 target，恒写）；跑 1.1 测试转绿。
- [x] 1.3 变异检查：移除 `partial` 枚举 → “新增 partial”用例必红；把 `unrated_targets` 算成「评了没调」→ 窗口用例必红；把去重去掉 → 去重用例必红；还原并记录。
- [x] 1.4 新建共享模块 `tools/invoke_results.py`（`classify_invoke_result(record)` 与 `unrated_targets(feedback, args)`），先写 `tests/unit/test_invoke_results.py` 跑红再实现：结果分类九种情形（`data:[]`、截断、非 JSON、空串、顶层非对象、`is_error`、嵌套空列表、`totalCount=0`、有数据）；漏评取用两分支（有 `feedback.unrated_targets` 键直接用；无键时用 `feedback.invokes` − `args.tool_verdicts` 补算、按首次顺序去重）。该模块只住 `tools/`、不进包，先于任务 2/3 落地。

## 2. `tools/feedback_replay.py` 读侧视图（TDD，可委派）

- [x] 2.1 先写用例并跑红（`tests/unit/test_feedback_replay.py`）：新增独立的按 distinct target 的 verdict 表含 `partial` / `unrated`，既有 `## Per-tool verdicts` 表头与行逐字不变；卡片 `first tool` 的 hit / miss / `(unrated)`；未上报卡只出 `first tool: A` 与客观行，整卡不含 `(unrated)`、`→ hit`、`model:`；`switches:` 的 `after data` / `after empty` 与归因，跨服务 `svc1__a → svc2__b` 标 `[cross-service]`；同工具连调压缩；漏评 `unrated tools:`；打架标记（全空评 useful 标，单工具轮也标）与反例（data, data, empty 后换工具不标）；旧记录无 `unrated_targets` 键走补算且不崩；invoke 时间线行以 `result=data` 结尾；旧格式夹具渲染后改前每行按原顺序逐字出现；汇总漏评率、换工具原因分布、first tool 计数只统计 reported 且含 invoke。
- [x] 2.2 实现：verdict 白名单改从 `grep_mcp_tools.feedback.VERDICTS` 导入；invoke 行尾追加 `result=`、漏评取用与结果分类从 `tools/invoke_results.py` 导入；按设计新增卡片行与汇总块；旧行既有文本不变。
- [x] 2.3 变异检查：把打架判定改回「最后一次 invoke」→ 反例必红；去掉补算分支 → 旧记录用例必红；把 `partial` 从白名单漏掉 → verdict 表用例必红；把未上报卡也打 `(unrated)` → 未上报用例必红；去掉 `[cross-service]` → 跨服务用例必红；还原。
- [x] 2.4 对真实 `call_log.jsonl` 冒烟：6 份 reported 卡片出全；其中 5 张含 invoke 的卡出 `first tool` 行（3 hit / 2 `(unrated)`），3 张卡出 `unrated tools:`（分别 3 / 1 / 2 个）；只搜不调的那张既无 first tool 也无漏评行；原有行既有文本不变。

## 3. `tools/log_metrics.py` 选择充分性指标（TDD，可委派）

- [x] 3.1 先写用例并跑红（`tests/unit/test_log_metrics.py`）：5 个指标各一正一反；结果分类九种情形直接覆盖 `invoke_results.classify_invoke_result`（`data:[]`、截断、非 JSON、空串、顶层非对象、`is_error`、嵌套空列表、`totalCount=0`、有数据）；两次 invoke 中间夹 search 仍算相邻；无 invoke 的轮不进分母；单工具轮三种（全空不计入、末次为空但此前有数据计入、仅一次且有数据计入）；同 target 多条取最后一条；漏评取用规则两分支；`wrong_tool_rate` 分母按 distinct target 且含 `partial`；`*_after_unknown` 桶（结果为 unknown 时进 after_unknown，不进 after_miss）；零分母 null。
- [x] 3.2 实现：`METRIC_ORDER` 加 5 项；从 `tools/invoke_results.py` 导入分类与漏评取用，另写「轮内 invoke 序列」纯函数；按词表计算 5 个指标；`wrong_tool_rate` 改按 distinct target、取最后一条；跑 3.1 测试转绿。
- [x] 3.3 对真实日志冒烟（`.venv\Scripts\python.exe tools/log_metrics.py --log call_log.jsonl`）：核对 5 个新指标与 `metrics.md` 基线列一致（9/38；end 38 / same 239+26+0 / switch 146+22+0；3/5；useful 11 / partial 0 / empty 1 / error 0 / wrong_tool 0 / unrated 6；6/18），既有指标逐项不变；不一致时以工具为准并回写差异。
- [x] 3.4 变异检查：把 `data:[]` 判成 `data` → 启发式用例必红；把换工具判定被中间 search 切断 → 相邻用例必红；去掉「至少一次有数据」守卫 → 占比用例必红；漏评不进 `first_tool_useful_rate` 分母 → 该用例必红；还原。

## 4. 文档与契约同步

- [x] 4.1 `README.md` 字段表 `tool_verdicts` 行改写（五值、按工具聚合、调过即必填、漏评不打回），回放段落补 `result=` 与选择充分性卡片；`CHANGELOG.md` Unreleased 增加 Changed（verdict 扩档 / `useful` 语义）与 Added（`unrated_targets`、5 个指标、回放视图）；`tests/unit/test_readme_feedback.py` 加断言。
- [x] 4.2 核对实现与 `docs/design/batches/B13-tool-choice-sufficiency.md` / `metrics.md` / `architecture.md` 的文案、上限、口径一致；有偏差改文档或改代码，并在批次文档「记录」追加实施结果。
- [x] 4.3 运行 `openspec validate b13-tool-choice-sufficiency --strict` 与 `openspec validate --specs --strict`，确认 10/10 无警告。

## 5. 集成验证

- [x] 5.1 运行 `.venv\Scripts\python.exe -m pytest tests/unit -q`，全部通过。
- [x] 5.2 运行 `.venv\Scripts\python.exe -m pytest tests/e2e/test_g_feedback.py -q`，确认 `partial` 与 `unrated_targets` 落盘。
- [x] 5.3 运行 `.venv\Scripts\python.exe -m pytest -q`（全量）与 `tests/e2e -n 4`，e2e 须 ≤150s（D-28），记录耗时与失败/跳过列表尾部，作为审核与归档证据。

## Workflow follow-up

- 按仓库纪律调用 `reviewer` 审核代码变更（基准 `origin/dev..HEAD`），第一层问题逐条修复并复验；第二层按分流处理。
- 归档 change 并同步主 specs；翻 roadmap / decisions / metrics / architecture / B10 指针台账，登记 O-13。
- 跑 `tools/log_metrics.py` 与 `tools/feedback_replay.py` 首跑，按样本门槛回写 `metrics.md` 与 roadmap 记录；未达门槛登记/更新 O 项。
- 提交并推送 `dev`；部署后由用户开 `--feedback` 正常使用，累计 ≥10 份报告后回看。
