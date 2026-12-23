# 效果账本（指标词表、基线、巡检）

> 位置：设计圣经第四本账本（B12/D-42）。记录条目一律写 `roadmap.md` 记录区（D-38）；本文只放现状与口径。
> 唯一来源：指标名、定义、依赖字段与样本门槛以本文为准；`openspec/specs/log-metrics` 是同一口径的契约副本，批次文档只引用不重写。

## 目的与边界

产品每批能证明「代码按计划改了」（单测 / e2e / spec 校验），但「代理有没有更好用」需要真实日志侧的纵向对照。本账本提供一个零 API 成本的离线度量面：固定指标词表、部署前基线、每批目标与控制指标、日志到货后的巡检清单。它不替代 B04 测试台（受控实验），只提供真实使用中的指示性证据。

边界：

- 只看 `call_log.jsonl` 的稳定字段与 D-39 规范化的 `Keyword hits:` 行；不解析其他响应文案（B13 起的 invoke 结果分类除外：按上游返回形状的启发式，口径见「调用走向与调对」）。
- 客观指标优先；模型自报只看趋势，不当真值。
- 工具 `tools/log_metrics.py` 不进 wheel / sdist（黄金律 5），纯标准库、不调 LLM。
- 样本不足只报数字、不下结论；每批除目标指标外必须登记 1~2 个控制指标。

## 口径

### 实例与轮次

- **实例**：`instance` 字段。缺失 `instance` 的旧记录按 `startup` 边界编 `legacy:N`（首个 `startup` 前为 `legacy:0`），与 `tools/feedback_replay.py` 的 `split_processes` 一致。
- **轮次**：按实例切，与 `tools/feedback_replay.py` 的卡片同源——`report_mcp_usage` 且 `feedback.round_status=reported` 关闭当前轮；`invalid` / `orphan` 不关窗；未关窗的调用按空闲间隔「本次 start − 上次 end > 600s」分段（`FEEDBACK_GAP_SECONDS`）。轮次类指标只在同一实例内计算。
- **调用**：`kind == "call"` 的记录；search / invoke / status / report 按 `tool` 区分。
- **任务调用**：search / invoke。`check_mcp_status` 与 `report_mcp_usage` 在「下一条调用」与重搜链计算中透明——不切断、不计入转移。

### 率与分子分母

- 「下一条调用」= 同一实例内紧随其后的**任务调用**（search 或 invoke），跳过 status / report 与非 call 记录。
- 所有率的分母都是窗口内该类调用的全部数量；没有下一条调用的搜索计入分母、算未命中（保证与 2026-12-02 基线 168 次搜索同口径）。
- 计数类指标（`re_search_chain_count`、`keyword_starvation`）保留计数，配套的率指标另列，避免使用量波动扭曲趋势。
- 重搜链 = 同一实例内连续 search 的极大段（长度 ≥2），status / report 透明。

### 关键词「露面」

`keyword_starvation` 只统计**可判定**的多关键词 partial 响应，须同时满足：

1. 响应含 `Keyword hits:` 行，且该行条目数 ≥2（归一化关键词数 ≥2）；
2. header 匹配 `Showing X of Y` 且 `Y > X`（真截断）；
3. `outcome.hits` 等于 Y，且大于该实例 `startup.settings.fallback_sample_size`（防止不同实例配置混算）。

单词 partial 没有第二个关键词可对照，不构成候选，既不计入判定也不计入 skipped；缺 `args.keywords` 的旧记录按未知处理，仍走响应校验。缺其余条件的响应跳过，计入诊断指标 `keyword_starvation_skipped`（旧日志无 `Keyword hits:` 行时主要落在这里）。

「露面」以模型可见文本为准：先剔除响应末尾的 `--feedback` 指路句（`grep_mcp_tools.feedback.POINTER_TEXT`），再取 `Keyword hits:` 行之后的工具条目区（target + 描述 + 参数行）；关键词大小写不敏感子串出现在任一条目中即算露面。这是可见性代理指标，不重跑索引匹配；仅 schema 命中的词若未出现在渲染文本中，计入饥饿（模型确实看不见）。

### 调用走向与调对（B13/D-43）

- **轮内 invoke 序列**：轮次按上节卡片口径（`reported` / `unreported` 且含调用）；取轮内按 `seq` 排序的 invoke，search / status / report 透明（不切断、不计入）。「下一条 invoke」= 序列中的下一个，没有则 `end`；target 相同记 `same`、不同记 `switch`。
- **invoke 结果分类**（启发式，只住 `tools/`；依赖上游返回形状，非日志契约）：

```
is_error = true                          → error
response 为空串                           → unknown
response_chars > len(response)           → data     # 日志截断（>4000），体积即证据
JSON 解析失败 / 顶层不是对象                → unknown
顶层 "data" 存在且 ∈ {[], null, {}}       → empty
data 为对象且 list/rows/items/records
  任一存在且为空                           → empty
data.totalCount == 0 或顶层 totalCount == 0 → empty
其余                                      → data
```

已知误判面：返回体超过 4000 字且 `data` 为空（靠超长字段说明撑大）会被判成 `data`；基线日志 `unknown` 为 0，截断且 `data` 为空的情况未出现。上游若不返回 `data` 键（形状漂移），响应会整体落 `data` 而 `*_after_unknown` 保持 0，需对照卡片抽查。

- **调对判定**：

| 轮内情况 | 判定 | 证据 |
|---|---|---|
| 整轮只调过一个工具，且它至少一次 invoke 结果为 `data` | 调对 | 客观 |
| 最先调用的工具在 `tool_verdicts` 里评 `useful` | 调对 | 自报 |
| 换工具时，前一个工具评 `partial` / `empty` / `error` / `wrong_tool` | 前一个没调够，后一个在补 | 自报 |
| 换工具时，前一次 invoke 结果为空或错 | 没调够 | 客观（启发式），与上一行交叉验证 |
| 同工具紧接着再调 | 不算切换：前一次有数据 = 翻页/分批；前一次空/错 = 参数重试 | 客观（启发式） |
| 最先调用的工具没有评价 | 判不了，计入漏评 | 核对块 |

「最先调用」「换工具」均按 distinct target 算，同服务换工具与跨服务换工具一视同仁；同一工具的所有调用合起来评一次，翻页 / 多只代码分批不改变评价。同一 target 若被评了多条，按 distinct target 聚合、取最后一条（`tool_verdict_dist` / `wrong_tool_rate` 分母按 distinct target 计）。

- **漏评取用规则**（回放与指标工具共用）：记录带 `feedback.unrated_targets` 键时直接用；旧记录没有该键时，用 `feedback.invokes` 的 target 减 `args.tool_verdicts` 的 target 离线补算。

## 指标词表

基线窗口 = 2026-12-02 B12 部署前，`call_log.jsonl` 的首跑快照（168 次搜索 / 471 次调用 / 39 轮，卡片口径；人工复盘旧快照为 469 次调用 / 34 轮）。日志在复盘后仍有增长，以首跑输出为准。

| 名 | 组 | 定义 | 依赖字段 | 基线 | 角色与批次目标 |
|---|---|---|---|---|---|
| `search_to_invoke_rate` | 搜索质量 | 同实例内 search 的下一条任务调用为 invoke 的比例 | `tool` / `instance` | 68/168 = 40.5% | 目标：升 |
| `hard_fail_rate` | 搜索质量（旧口径） | `outcome.branch` ∈ {`over_threshold`, `signpost`} 的搜索占比 | `outcome.branch` | 13/168 = 7.7% | 参考；B12 后 `over_threshold` 不再等于无结果 |
| `over_threshold_invoke_rate` | 搜索质量 | `over_threshold` 搜索的下一条任务调用为 invoke 的比例；无下一条算未命中 | `outcome.branch` / `tool` | 0/9 = 0% | **目标 >0**，且错调不升 |
| `re_search_chain_count` | 搜索质量 | 同实例内连续 search（status/report 透明）且长度 ≥2 的极大段数 | `tool` / `instance` | 45 | **目标：降** |
| `re_search_chain_long_share` | 搜索质量 | 上述段中长度 ≥3 的占比 | `tool` / `instance` | 42.2% | **目标：降** |
| `keyword_starvation` | 搜索质量 | 可判定 partial 中，存在 `Keyword hits: k=n>0` 的 k 在可见条目区零露面的次数 | `args.keywords` / `outcome.hits` / `response` / `startup.settings` | 1 | **目标：0** |
| `keyword_starvation_rate` | 搜索质量 | 上项次数 / 可判定的真截断多关键词 partial 数；分母为 0 记 null | 同上 | 1/5 = 20% | **目标：0** |
| `keyword_starvation_skipped` | 搜索质量（诊断） | 多关键词（或关键词未知的旧记录）partial 但缺 `Keyword hits:` 行或 header / `outcome.hits` 无法校验、未计入判定的响应数；单词 partial 不计入 | `args.keywords` / `outcome.hits` / `response` | 51（65 次 partial 中 9 次单词） | 诊断，不参与率 |
| `signpost_rate` | 控制 | signpost 搜索 / 全部搜索 | `outcome.branch` | 4/168 = 2.4% | **不该动** |
| `matches_research_rate` | 观察 | `matches` 搜索的下一条任务调用仍为 search 的比例 | `outcome.branch` / `tool` | 48/90 = 53.3%（旧快照 49/90） | 观察（巡检固定项 3） |
| `long_round_share` | 观察 | 搜索数 ≥10 的轮次 / 全部轮次（轮次按上节卡片口径） | `tool` / 轮次 | 6/39 = 15.4% | 观察（巡检固定项 4） |
| `report_coverage` | 轮次（自报） | 反馈实例（`startup.feedback=true`）内有 search / invoke 的轮次中，含 `round_status=reported` 报告的比例 | `tool` / `feedback` / `startup.feedback` | 100%（反馈实例内可判定轮次） | 提醒批回看 ≥80% |
| `usefulness_dist` | 轮次（自报） | 报告 `args.usefulness` 计数（hit / re_searched / miss） | `args.usefulness` | 5 / 1 / 0 | 趋势 |
| `outcome_dist` | 轮次（自报） | 报告 `args.outcome` 计数（done / partial / failed / no_tool_needed） | `args.outcome` | 6 / 0 / 0 / 0 | 趋势 |
| `issue_tags` | 轮次（自报） | 报告 `args.issue_tags` 各标签计数 | `args.issue_tags` | `entry_tool_blind_spot` 1 / `other` 2 / `tool_useless` 1 | `vocab_gap` 应降 |
| `prev_round_wrong_rate` | 轮次（自报） | `prev_round_verdict=wrong` / 取值为 ok 或 wrong 的报告数 | `args.prev_round_verdict` | 0% | 目标：降 |
| `wrong_tool_rate` | 轮次（自报） | 报告 `args.tool_verdicts` 中 `verdict=wrong_tool` 的 target 数 / 有 verdict 的 target 数 | `args.tool_verdicts` | 0% | O-12 控制：不升 |
| `never_shown_invoke_rate` | 选择（客观） | 反馈实例内 `shown_by` 为空的 invoke / 该实例全部 invoke | `shown_by` / `startup.feedback` | 0% | 控制：不升 |
| `single_tool_round_share` | 选择充分性（客观） | 有 invoke 的轮次中，整轮只有一个 distinct target 且至少一次 invoke 结果为 `data` 的占比 | `tool` / `args.target` / `is_error` / `response` / `response_chars` | 9/38 = 23.7% | 观察（软判据：不降；不作硬目标） |
| `invoke_next_dist` | 选择充分性（客观） | 每个 invoke 的「下一条 invoke」分布：`end` / `same_after_data` / `same_after_miss` / `same_after_unknown` / `switch_after_data` / `switch_after_miss` / `switch_after_unknown`（`miss` = `empty` ∪ `error`） | 同上 | end 38 / same 239+26+0 / switch 146+22+0 | 观察（软判据：`switch_after_miss` 不升） |
| `first_tool_useful_rate` | 选择充分性（自报） | reported 且含 invoke 的轮中，最先调用的 target 评 `useful` 的占比；最先工具漏评计入分母、算未命中 | `args.tool_verdicts` / `feedback.invokes` | 3/5 = 60%（另 2 轮漏评；旧口径） | 观察（软判据：升；受漏评率混淆，不作硬目标） |
| `tool_verdict_dist` | 选择充分性（自报） | reported 报告的 `tool_verdicts` 按值计数，另加 `unrated`（各报告 `unrated_targets` 条数之和） | `args.tool_verdicts` / `feedback.unrated_targets` | useful 11 / partial 0 / empty 1 / error 0 / wrong_tool 0 / unrated 6 | 趋势；非 useful 应降 |
| `unrated_target_rate` | 选择充分性（诊断） | reported 轮内调用过的 distinct target 中无评价的占比 | `feedback.unrated_targets` / `feedback.invokes` | 6/18 = 33.3%（旧口径：描述写的是可选） | **诊断：≤20%** |
| `invoke_error_rate` | 控制 | `is_error=true` 的 invoke / 全部 invoke | `is_error` | 7/471 = 1.5% | 不该动 |
| `response_chars_by_branch` | 成本 | 按 `outcome.branch` 统计 `response_chars` 的 n / 均值 / 最大值 | `response_chars` / `outcome.branch` | matches 90/2731/10904、over_threshold 9/174/177、partial 65/4558/11479、signpost 4/175.5/181 | over_threshold 体积升、其余不变 |
| `duration_ms_p50` | 成本 | 按工具分组的 `duration_ms` 中位数 | `duration_ms` / `tool` | search 6ms、invoke 327ms、status 0ms、report 0ms | 观察 |

> 基线备注：人工复盘为 56 次多关键词 partial，其中仅 5 次带 `Keyword hits:` 行且真截断（D-39 时代），1 次饥饿；旧日志缺该行，不可判定，计入 `keyword_starvation_skipped`。率按可判定截断分母计为 1/5。`hard_fail_rate` 在 B12 后仅作历史口径对照，不作为成功判据。

## 每批回看登记

规则：指标名只能取自上表；新指标先补进词表再使用。每批至少登记 1 个目标指标与 1~2 个控制指标。

| 批次 | 日期 | 目标指标 | 控制指标 | 结果 |
|---|---|---|---|---|
| B12 | 2026-12-02 | `over_threshold_invoke_rate` ↑；`re_search_chain_count` ↓；`re_search_chain_long_share` ↓；`keyword_starvation` → 0；`search_to_invoke_rate` ↑ | `signpost_rate`；`invoke_error_rate`；`never_shown_invoke_rate`；`wrong_tool_rate` | 按「样本门槛」逐项回看；未达门槛项只报数字并登记/更新 O 项 |
| B13 | 2026-12-03 | `unrated_target_rate` ≤20%（报告 ≥10 份） | `report_coverage` 不降；`invoke_error_rate` 不该动 | 工具与基线已交付（2026-12-03）；已部署 2026-12-03 11:51，报告 3/10 份 <10 门槛，只报数字不判定（过程记录见 roadmap O-13）；其余四项为观察项，首跑定基线，软判据（**不作达标判定**）：`single_tool_round_share` 不降、`switch_after_miss` 不升、`first_tool_useful_rate` 升 |
| B14 | 2026-12-23 | `search_to_invoke_rate` 不降（接入 OAuth 上游后搜索→调用主链路仍可用；本批不改搜索/调用语义，登录事件只写 stderr、不入调用日志，无新增指标；功能正确性由批次验证清单 V/M 项覆盖） | `signpost_rate` 不该升（新上游工具进索引后不应推高路标）；`invoke_error_rate` 不该动 | 部署后按新日志巡检，未达样本门槛只报数字不判定 |

## 基线记录

| 日期 | 窗口 | n_searches | n_invokes | n_rounds | 备注 |
|---|---|---|---|---|---|
| 2026-12-02（B12 部署前） | `call_log.jsonl` 首跑快照 | 168 | 471 | 39 | 工具首跑（2026-12-02）；卡片口径与人工复盘旧快照（469 调 / 34 轮）不同；日志仍在增长 |
| 2026-12-03（B13 部署前） | 同一日志，`log_metrics.py` 首跑 | 168 | 471 | 39 | 5 个新指标与手算基线逐项一致：9/38；end 38 / same 239+26+0 / switch 146+22+0；3/5；11/0/1/0/0/6；6/18；现有 6 份报告 <10 门槛 |

工具追加行 schema（`--append [PATH]`，缺省 `<日志同目录>/call_log.metrics.jsonl`；JSONL，UTF-8，`ensure_ascii=False`，键排序固定）：

```json
{
  "generated_at": "<ISO 8601 带本地偏移>",
  "window": {"since": null, "until": null, "baseline_before": "<ISO 或 null>"},
  "instances": 0,
  "n_searches": 0,
  "n_invokes": 0,
  "n_rounds": 0,
  "metrics": {"<指标名>": "<值，或 {before, after}>"}
}
```

无 `--baseline-before` 时 `metrics` 为「名 → 值」；有基线时改为「名 → {before, after}」。缺字段的指标记 `null`，空日志 / 旧格式日志不崩。

## 巡检清单

### 节奏与产出

| 环节 | 触发 | 做什么 | 产出 |
|---|---|---|---|
| 量 | 部署后累计 ≥30 次搜索、且目标指标达各自样本门槛 | `log_metrics.py --baseline-before <部署时间>` | 指标 delta → roadmap 记录 |
| 巡检 | 每次日志到货（或每月） | 按下表逐项过；AI 读回放卡片与自由文本 | 候选问题清单，每条带 instance / seq 锚点 |
| 升级 | 候选同时满足三条 | ① 真实日志频次够（≥3 次或 ≥5% 搜索）；② 是机制问题而非词表问题（词表归服务级 description，B2 裁定）；③ 能用词表指标量目标 | 登记 O 项或立批，带效果回看线 |

### 固定项

| # | 看什么 | 怎么看 | 升级信号 |
|---|---|---|---|
| 1 | 分支走向与转移 | `branch` 分布；相邻 search 的分支转移矩阵 | over_threshold / signpost 占比升；某单一转移 ≥20% |
| 2 | 重搜链 | 连续重搜段数、长度分布、链尾是否 invoke | 链 ≥3 占比升；链尾以放弃收场 |
| 3 | 搜成功却重搜 | `matches_research_rate`；对照 `usefulness` / `friction` 定性 | ≥60% 且 friction 提到结果不满意 |
| 4 | 长探索轮次 | `long_round_share`；≥10 次搜索的轮的 intent 是否单工具任务 | ≥20% 且 intent 显示单工具 |
| 5 | 失败关键词 | over_threshold / signpost 的关键词 top-N；是否宽泛单词、单字、同义词 | 同一关键词反复失败 ≥3 次 |
| 6 | 饥饿与截断 | `keyword_starvation` / `keyword_starvation_rate` / `keyword_starvation_skipped`；`Keyword hits` 行与 targets 对照 | 计数 >0；skipped 占比异常高说明旧日志口径 |
| 7 | 调用质量 | `error_kind` 分布；`wrong_tool_rate`；`tool_verdicts` 的 partial / empty / error target；`never_shown_invoke_rate`；`first_tool_useful_rate`；`invoke_next_dist` 的换工具原因；`unrated_target_rate` | wrong_tool 某 target ≥3 次；never_shown 升；漏评 >20%；`switch_after_miss` 占比升 |
| 8 | 模型自报摩擦 | `issue_tags` 计数；`friction` / `notes` 文本读一遍归类 | vocab_gap / desc_unclear / param_confusion 任一占报告 ≥30% |
| 9 | 用户回看 | `prev_round_wrong_rate`；wrong 轮的 intent + friction | ≥20% |
| 10 | 上报覆盖 | `report_coverage`；漏报轮的调用构成 | <80%（提醒批回看线） |
| 11 | 成本与时延 | `response_chars_by_branch`、`duration_ms_p50` | 某分支体积或时延翻倍 |
| 12 | 并发与会话 | `concurrent` 为真的调用；`suspect_interleave` 轮；每实例的 session 数 | suspect_interleave 出现（O-10 触发） |

### 首批线索（2026-12-02 日志已露头、未定性）

1. `matches → search` 48 次 vs `matches → invoke` 41 次（另 1 次无后续任务调用）：搜成功却一半接着重搜，需配合自报字段定性（固定项 3）。
2. 7 个轮次搜索数 ≥10（旧快照；首跑校正）：模型在反复搜目录——任务需要，还是目录不可见（固定项 4；D-14 否决过预拉目录，只观察）。
3. 关键词 `列`、`股票`：模型自己把「列表」拆成单字试，D-36 拆词只对 AND=0 生效（固定项 5）。
4. `重仓` 撞路标、描述里是「持仓」：description 已带关键词候选清单但模型没用上——清单不显眼还是模型不读（固定项 5；观察项，不违背 B2 裁定）。
5. `error_kind` 分布与 `tool_verdicts` 的 wrong_tool target 尚未看过（固定项 7）。
6. 146 次「前一次有数据后换工具」原因未知（各要一种信息 vs 数据不对），B13 部署后由逐工具评价定性（固定项 7）。

首跑时补 instance / seq 锚点；能定性的升级为 O 项，不能定性的留在此处观察。

## 样本门槛

样本门槛按**指标自身分母**判定，不按组一刀切；低于门槛只输出数字、不下结论，登记 / 更新 O 项（触发条件 = 日志到货）。

| 指标 | 分母 | 门槛 |
|---|---|---|
| `search_to_invoke_rate` / `hard_fail_rate` / `signpost_rate` / `matches_research_rate` | 全部搜索 | ≥30 |
| `over_threshold_invoke_rate` | `over_threshold` 搜索 | ≥10 |
| `re_search_chain_count` / `re_search_chain_long_share` | 重搜链段数 | ≥10 |
| `keyword_starvation` | 可判定截断多词 partial | 计数可直接看；率需 ≥5 |
| `keyword_starvation_rate` | 可判定截断多词 partial | ≥5 |
| `keyword_starvation_skipped` | — | 诊断，不设门槛 |
| `long_round_share` | 轮次数 | ≥20 |
| `report_coverage` | 反馈实例内含 search/invoke 的轮次 | ≥10 |
| `usefulness_dist` / `outcome_dist` / `issue_tags` / `prev_round_wrong_rate` / `wrong_tool_rate` | 报告数 | ≥10 |
| `never_shown_invoke_rate` | 反馈实例内 invoke | ≥30 |
| `single_tool_round_share` / `invoke_next_dist` | 有 invoke 的轮次 | ≥20 |
| `first_tool_useful_rate` / `tool_verdict_dist` / `unrated_target_rate` | 报告数 | ≥10 |
| `invoke_error_rate` | 全部 invoke | ≥30 |
| `response_chars_by_branch` / `duration_ms_p50` | 每分支 / 每工具调用数 | ≥10（不足只列 n） |

## 局限

- 真实日志不是受控实验：任务组合、用户自己改的提示词（如 Cherry Studio 手写规则）都是混淆变量；delta 只作指示性证据，受控结论仍靠 B04 测试台。
- 自报字段有偏：`usefulness` / `outcome` / `prev_round_verdict` 是模型自评，只看趋势。
- 日志看不见：未上报轮次的意图、最终回答真值、上游数据对错、靠运气蒙对的排序。
- 调对判定依赖模型自评：`useful` / `partial` 的边界靠模型理解；「空结果」识别是按上游返回形状写的启发式，换上游形状会整体退化。`*_after_unknown` 只对"解析失败/空响应"报警；退化成 `data` 的方向不触发它，需对照卡片抽查。
- 轮次按实例 + `reported` 报告关窗 + 空闲间隔切分；并发只能标记（`concurrent` / `suspect_interleave`），同进程多会话不能正确切分，跨实例的报告归属属已知近似。
