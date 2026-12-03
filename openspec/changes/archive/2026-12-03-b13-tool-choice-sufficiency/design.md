# Design: b13-tool-choice-sufficiency

## Context

- 两个上游服务功能重叠；现有侧只能回答「有没有调到能拿数据的工具」，不能回答「有没有第一次就调对」。
- `src/grep_mcp_tools/feedback.py`：`VERDICTS` 为四值（`useful`/`empty`/`error`/`wrong_tool`）；`REPORT_PARAM_DESCRIPTIONS["tool_verdicts"]` 只说「每个调过的工具一条」，未定义 `useful` 语义、未说多工具任务怎么评；`link_report` 产出的 `feedback` 块没有漏评字段。
- `tools/feedback_replay.py` 硬编码四值 verdict 白名单（`_new_verdict_row` 与 `summarize` 各一处），invoke 时间线不标结果；`tools/log_metrics.py` 的 `wrong_tool_rate` 按 verdict 条目计数，未处理同 target 多条。
- 真实日志（471 invoke / 38 个有调用轮次 / 6 份有效报告）里 42 次成功但 `data:[]` 的 invoke `is_error=false`，空结果对现有 `invoke_error_rate` 不可见；空响应体带 364~3797 字字段说明，不能靠长度判断。
- 轮次切分与卡片构建已在 `tools/feedback_replay.py` 的 `split_processes` / `build_cards` 落地，`log_metrics.py` 已复用；本批继续复用，不另造轮次口径。
- 设计圣经已落盘：`docs/design/batches/B13-tool-choice-sufficiency.md`、`docs/design/metrics.md`、D-43。

## Goals / Non-Goals

**Goals:**

- 模型对每个调过的工具回答一句「想要从它拿的信息给全了没有」，枚举五值（新增 `partial`），按 distinct target 聚合。
- 代理在核对块记录漏评（`unrated_targets`），但漏评不判报告无效；报告 ≥10 份后漏评 >20% 再议打回。
- 离线工具能按固定口径算出 5 个选择充分性指标，并与回放共用漏评取用与 invoke 结果分类。
- 默认关零变化；`--feedback` 面只增字段与新行，旧日志回放原有文本不变。

**Non-Goals:**

- 不加并列的新报告字段（会让模型回答两遍同一个问题）。
- 不因漏评打回报告；不做人工标注界面、实时分析、趋势图、定时任务。
- 代理侧不解析上游响应内容；空结果识别只住 `tools/`，标注为启发式。
- 不改三工具签名、默认关可见行为、settings 键表、B04 判分器与 D-30 映射列。

## Decisions

### 1. 评价语义与聚合

`useful` 问的是「我问这个工具要的东西给全了没有」，不是「它占整个任务多大一块」。一个意图本身需要三个工具、各给一块信息时，三个都评 `useful`；同一工具翻页 5 次拿齐，也只评一次 `useful`。`partial` 只给「问它要某样东西，它只给了一部分、剩下给不了」。同工具参数填错返回空、改参数后拿齐，整体仍评 `useful`，参数问题走客观诊断。

同一 target 若被评了多条，报告仍有效；离线按 distinct target 聚合、取最后一条，`tool_verdict_dist` / `wrong_tool_rate` 分母按 distinct target 计，避免重复条目虚高。

### 2. 描述层必填、校验层不强制

参数说明写「本轮调用过工具即须填写」，但 `validate_report` 不新增漏评 issue。这是本批唯一的「描述层必填、校验层不强制」字段，规格里单列。代理只在 `link_report` 里记录 `unrated_targets`：窗口内 invoke 过的 distinct target 中没有 `tool_verdicts` 条目的，按首次调用顺序；全评为 `[]`；有效报告恒写；invalid 记录块形状不变。

### 3. 离线回放

- verdict 白名单从 `grep_mcp_tools.feedback.VERDICTS` 导入，消除脚本内两份硬编码。
- invoke 结果分类与漏评取用规则落在只住 `tools/` 的共享模块 `tools/invoke_results.py`（不进包），由 `feedback_replay.py` 与 `log_metrics.py` 共同导入。选独立模块而不是放进 `log_metrics.py`，是因为 `log_metrics.py` 已在顶层 `from feedback_replay import ...`，反向导入会形成循环；独立模块也让回放与指标两个实施单元互不依赖。
- invoke 时间线行尾追加 `result=`；旧行既有文本不变。
- 卡片新增逐工具评价、`first tool`、`switches:`、同工具连调压缩、`unrated tools:`、打架标记。打架标记只按「该工具本轮有没有拿到过 `data`」判，防止翻页末页为空误标。
- 汇总新增一张独立的按 distinct target 的 verdict 表（含 `partial` / `unrated`），既有 `## Per-tool verdicts` 表不动；另增 first tool 计数（只统计 reported 且含 invoke 的轮）、换工具原因分布（客观结果 × 模型归因 × 同服务/跨服务）、漏评率。
- 漏评取用规则两工具共用：有 `feedback.unrated_targets` 键时直接用，否则用 `feedback.invokes` − `args.tool_verdicts` 补算。

### 4. 指标与启发式

新增 5 个指标，口径写在 `docs/design/metrics.md`「调用走向与调对」与词表；规格副本在 `log-metrics`。

- 客观：`single_tool_round_share`、`invoke_next_dist`。
- 自报：`first_tool_useful_rate`、`tool_verdict_dist`。
- 诊断：`unrated_target_rate`（唯一硬目标：≤20%，报告 ≥10 份）。
- 控制：`report_coverage` 不降、`invoke_error_rate` 不该动。

invoke 结果分类优先级：`is_error` → error；响应缺失/空串 → unknown；日志截断（`response_chars > len(response)`）→ data；解析失败/顶层非对象 → unknown；顶层 `data` 为空或 `totalCount==0` → empty；嵌套 `list/rows/items/records` 为空 → empty；其余 → data。`miss` = empty ∪ error。分类与漏评取用函数落在 `tools/invoke_results.py`，两个离线脚本共用。已知误判面：响应 >4000 字且 `data` 为空会被判 data；上游不返回 `data` 键时整体落 data，`*_after_unknown` 不报警，需对照卡片抽查。

### 5. 轮次与序列

轮次按卡片口径（`reported` / `unreported` 且含调用）；search / status / report 在「下一条 invoke」与重搜链里透明。「下一条 invoke」只在同轮内找，没有则 `end`；跨轮不连。无 invoke 的轮不进客观两项分母。

## Risks / Trade-offs

- **自报有偏**：`useful` / `partial` 边界靠模型理解；最可能误读是把「多工具各给一块」评成 `partial`。用参数说明的三个口径短语锁住，`tool_verdict_dist` 的 `partial` 异常占比与卡片抽查兜底。
- **写必填压低上报覆盖率**：用 `report_coverage` 作控制指标；降了就回看是哪一步劝退了模型。
- **按工具聚合抹掉细节**：同一工具一成一败只能评一个值；逐次结果由客观 `result=` 保留。
- **漏评阈值建立在旧口径**：33% 是「描述写可选」时量出来的，不能当部署后预期；部署后重新量。
- **空结果识别依赖上游形状**：换上游会整体退化；`*_after_unknown` 只对解析失败/空响应报警，退化为 data 的方向需抽查。
- **跨服务样本太薄**：新服务只有 6 次 invoke；本批只提供观测，不据此裁决 O-03。

## Migration Plan

1. 先落 `feedback.py`（枚举、文案、`unrated_targets`）与单测 / e2e 夹具，跑绿。
2. 再落共享模块 `tools/invoke_results.py`（分类 + 漏评取用）与其单测，作为 3、4 步的公共前提。
3. 再落 `feedback_replay.py` 与 `log_metrics.py`（可并发），各有单测与真实日志冒烟。
3. 归档后对真实 `call_log.jsonl` 首跑 5 个新指标，回写 `metrics.md` 基线列；与手算基线不一致时以工具为准并记录差异。
4. 部署后由用户开 `--feedback` 正常使用，累计 ≥10 份报告后跑两个离线工具；`unrated_target_rate` >20% 再评估是否改为打回。回滚只需还原 `feedback.py` 两处文案与 `unrated_targets`、两个离线脚本，不影响默认面。
