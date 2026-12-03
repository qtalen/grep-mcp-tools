# log-metrics Specification

## Purpose
离线读取调用日志，按固定指标词表计算搜索质量、轮次自报与成本指标，并支持与部署前基线对比和追加机器可读结果，使每批效果回看可重复、可纵向比较。

## Requirements

### Requirement: 命令行输入与时间窗口

工具 SHALL 提供离线命令行入口，`--log <path>` 指定 `call_log.jsonl`；`--since <ts>` 与 `--until <ts>` 按记录 `ts` 过滤（`--since` 含、`--until` 不含）；`--baseline-before <ts>` 将日志切为基线窗口（`ts` 早于该时刻）与当前窗口（不早于该时刻）并输出对比；`--json` 输出机器可读结果。缺少 `--log` 或文件不可读时 SHALL 以非零退出并给出可定位的错误信息。

#### Scenario: 窗口过滤

- **WHEN** 提供 `--since` 与 `--until`
- **THEN** 只有 `ts` 落在区间内的记录参与指标计算

#### Scenario: 基线前后对比

- **WHEN** 提供 `--baseline-before <部署时间>`
- **THEN** 输出分别给出基线窗口与当前窗口的指标值及差值

#### Scenario: 缺少日志参数

- **WHEN** 未提供 `--log`
- **THEN** 命令非零退出并说明需要日志路径

### Requirement: 实例与轮次切分

工具 SHALL 按 `instance` 分组；`startup` 之前或缺 `instance` 的旧记录 SHALL 按 `startup` 边界编为 `legacy:N`（首个 `startup` 前为 `legacy:0`）。轮次 SHALL 在实例内切分：`report_mcp_usage` 且 `feedback.round_status=reported` 关闭当前轮；`invalid` / `orphan` 报告不关窗；未关窗的调用按相邻间隔「本次 start − 上次 end > 600s」分段。轮次类指标 SHALL 只使用该切分口径。

#### Scenario: 报告关窗

- **WHEN** 同实例内一次 search、一次 invoke、随后一条 `round_status=reported` 报告
- **THEN** 三者计入同一轮，报告后再次 search 开启新轮

#### Scenario: 无效报告不关窗

- **WHEN** 报告为 `invalid` 或 `orphan`
- **THEN** 该报告不结束当前轮

#### Scenario: 空闲间隔分段

- **WHEN** 同实例内相邻两次调用间隔超过 600 秒且中间无已上报报告
- **THEN** 两次调用分属不同轮次

#### Scenario: 旧日志实例回退

- **WHEN** 日志缺少 `instance` 字段
- **THEN** 记录按 `startup` 边界归入 `legacy:N`，不与其他进程混算

#### Scenario: 窗口外 startup 仍生效

- **WHEN** `--since` 把某实例的 `startup` 记录排除在窗口外，但该实例仍有调用落在窗口内
- **THEN** 工具保留该 `startup` 供 `settings` / `feedback` 查询，不因时间过滤丢失配置

### Requirement: 搜索质量指标定义

工具 SHALL 按 `metrics.md` 词表计算搜索质量指标；分母为零时记 null，计数类指标保留计数。所有转移按「下一条任务调用」规则计算。

#### Scenario: 搜索后即调

- **WHEN** 统计 `search_to_invoke_rate`
- **THEN** 分子为下一条任务调用是 invoke 的搜索数，分母为全部搜索数；无下一条任务调用计为未命中

#### Scenario: 硬失败

- **WHEN** 统计 `hard_fail_rate`
- **THEN** 分子为 `outcome.branch` 属于 `over_threshold` / `signpost` 的搜索数，分母为全部搜索数

#### Scenario: 超量后即调

- **WHEN** 统计 `over_threshold_invoke_rate`
- **THEN** 分子为 `over_threshold` 搜索中下一条任务调用是 invoke 的数量，分母为全部 `over_threshold` 搜索数

#### Scenario: 重搜链

- **WHEN** 统计 `re_search_chain_count` 与 `re_search_chain_long_share`
- **THEN** 链为同实例内连续 search 的极大段且长度 ≥2，`check_mcp_status` / `report_mcp_usage` 透明；长链率为长度 ≥3 的链数 / 全部链数

#### Scenario: 饥饿计数与率

- **WHEN** 统计 `keyword_starvation` / `keyword_starvation_rate` / `keyword_starvation_skipped`
- **THEN** 先限定 `outcome.branch == "partial"` 且满足真截断四条件；饥饿为存在 `Keyword hits: k=n>0` 的词在可见条目区零露面；率的分母为可判定 partial 数；单词 partial 不属于候选、不计入 skipped，多关键词（或关键词未知的旧记录）不满足条件的响应计入 skipped

#### Scenario: 路标与 matches 后续

- **WHEN** 统计 `signpost_rate` 与 `matches_research_rate`
- **THEN** 前者为 signpost 搜索 / 全部搜索；后者为 `matches` 搜索中下一条任务调用仍为 search 的数量 / 全部 `matches` 搜索数

### Requirement: 轮次自报指标定义

工具 SHALL 按 `metrics.md` 词表计算轮次自报指标。自报分布与判断只统计 `feedback.round_status=reported` 的报告；`invalid` / `orphan` 不计入分母。`wrong_tool_rate` 的分母 SHALL 为有 verdict 的 distinct target 数（含 `partial` 等其他 verdict），同一 target 多条评价取最后一条、只计一次。

#### Scenario: 长轮占比

- **WHEN** 统计 `long_round_share`
- **THEN** 分子为搜索数 ≥10 的轮次，分母为全部轮次；轮次只计含调用的 reported / unreported 卡片，invalid / orphan 卡片不计

#### Scenario: 报告覆盖率

- **WHEN** 统计 `report_coverage`
- **THEN** 分母为 `startup.feedback=true` 实例内含 search 或 invoke 的轮次，分子为其中 `round_status=reported` 的轮次

#### Scenario: 自报分布

- **WHEN** 统计 `usefulness_dist` / `outcome_dist` / `issue_tags`
- **THEN** 分别对 reported 报告的 `args.usefulness` / `args.outcome` / `args.issue_tags` 计数

#### Scenario: 上一轮与错调

- **WHEN** 统计 `prev_round_wrong_rate` 与 `wrong_tool_rate`
- **THEN** 前者为 `prev_round_verdict=wrong` 数 / 取值为 ok 或 wrong 的报告数；后者为 `tool_verdicts.verdict=wrong_tool` 的 distinct target 数 / 有 verdict 的 distinct target 数

#### Scenario: 分母包含 partial

- **WHEN** 报告对 A 评 `partial`、对 B 评 `wrong_tool`
- **THEN** `wrong_tool_rate` 分母为 2（A、B），分子为 1（B）

#### Scenario: 同 target 多条取最后一条

- **WHEN** 同一 target 先写 `wrong_tool` 再写 `partial`
- **THEN** 该 target 按 `partial` 计，`wrong_tool_rate` 分子不因第一条而加一

### Requirement: 选择与成本指标定义

工具 SHALL 按 `metrics.md` 词表计算选择与成本指标；所有率的分母为窗口内该类记录。

#### Scenario: 未露面调用

- **WHEN** 统计 `never_shown_invoke_rate`
- **THEN** 分母为 `startup.feedback=true` 实例的全部 invoke，分子为 `shown_by` 为空或缺省的 invoke

#### Scenario: 调用错误

- **WHEN** 统计 `invoke_error_rate`
- **THEN** 分子为 `is_error=true` 的 invoke，分母为全部 invoke

#### Scenario: 响应体积与耗时

- **WHEN** 统计 `response_chars_by_branch` 与 `duration_ms_p50`
- **THEN** 前者按 search 的 `outcome.branch` 分组输出 n / 均值 / 最大值；后者按工具分组输出 `duration_ms` 中位数

### Requirement: 结果输出与追加行

默认输出 SHALL 为人类可读的指标表（指标值、基线值、差值或方向）；`--json` SHALL 输出稳定键名的结构化结果。`--append [PATH]` SHALL 追加一行 JSON（UTF-8、`ensure_ascii=False`、键排序固定），顶层键为 `generated_at`、`window`、`instances`、`n_searches`、`n_invokes`、`n_rounds`、`metrics`；无 `--baseline-before` 时 `metrics` 为「指标名 → 值」，有基线时为「指标名 → {before, after}」。坏行数只在表格 / `--json` 输出，不写入追加行；`keyword_starvation_skipped` 是词表指标，写入 `metrics`。省略 PATH 时 SHALL 追加到日志同目录下的 `call_log.metrics.jsonl`。追加 MUST NOT 修改或重写已有日志行。

#### Scenario: 默认追加路径

- **WHEN** 日志为 `/data/call_log.jsonl` 且 `--append` 未给路径
- **THEN** 结果追加到 `/data/call_log.metrics.jsonl`

#### Scenario: 追加不破坏历史

- **WHEN** 目标文件已有若干行，再次执行 `--append`
- **THEN** 旧行逐字节保留，新行追加在末尾且为单个 JSON 对象

#### Scenario: JSON 输出稳定

- **WHEN** 同一窗口执行两次 `--json`
- **THEN** 两次结构化结果的指标键与数值一致（除生成时间等显式时间字段）

### Requirement: 离线与容错

工具 SHALL 只读本地日志，不新增第三方依赖，MUST NOT 调用网络或 LLM，MUST NOT 改变代理运行时行为。空日志、缺失可选字段、损坏行 SHALL NOT 导致崩溃：可跳过坏行并在诊断输出中计数；分母为 0 的率 SHALL 记为 null。

#### Scenario: 空日志

- **WHEN** 输入为零字节文件
- **THEN** 命令正常结束，样本量为 0，率指标为 null

#### Scenario: 损坏行

- **WHEN** 日志中混入无法解析的 JSON 行
- **THEN** 工具跳过该行并继续计算，诊断中报告坏行数

#### Scenario: 零分母

- **WHEN** 窗口内没有可判定饥饿样本
- **THEN** `keyword_starvation_rate` 输出 null，不输出 0 或除零错误

### Requirement: 选择充分性轮内序列与结果分类

工具 SHALL 取卡片口径下（`reported` / `unreported` 且含调用）该轮按 `seq` 排序的 invoke 构成轮内序列；search / status / report 透明，不切断、不计入。「下一条 invoke」为序列中的下一个，没有则记 `end`；target 相同记 `same`、不同记 `switch`。invoke 结果 SHALL 按上游返回形状启发式分为 `data` / `empty` / `error` / `unknown`，分类逻辑只住离线工具；`miss` SHALL 为 `empty` ∪ `error`（`unknown` 不算 miss）。

#### Scenario: 下一条 invoke 跳过 search

- **WHEN** 轮内依次为 invoke A、search、invoke B
- **THEN** A 的下一条 invoke 是 B，记 `switch`，不被中间的 search 切断

#### Scenario: 结果分类优先级

- **WHEN** 对 invoke 响应分别构造 `data: []`、超 4000 字截断、非 JSON、空串、顶层为数组、`is_error=true`、嵌套空列表、`totalCount=0`、有数据
- **THEN** 依次判为 `empty`、`data`、`unknown`、`unknown`、`unknown`、`error`、`empty`、`empty`、`data`

#### Scenario: 无 invoke 的轮不进分母

- **WHEN** 一轮只有 search 没有 invoke
- **THEN** 不计入选择充分性客观指标的分母，也不产生任何 `next` 桶

#### Scenario: miss 不含 unknown

- **WHEN** 某 invoke 结果分类为 `unknown`
- **THEN** 其「下一条 invoke」桶后缀为 `after_unknown`，不计入任何 `after_miss` 桶

### Requirement: 选择充分性指标定义

工具 SHALL 按 `metrics.md` 词表计算 `single_tool_round_share`、`invoke_next_dist`、`first_tool_useful_rate`、`tool_verdict_dist`、`unrated_target_rate` 五个指标：轮次取卡片口径，评价按 distinct target 取最后一条。无 invoke 的轮次不进客观两项分母；无 reported 报告或零分母时率记 null。

#### Scenario: 单工具轮且有数据

- **WHEN** 一轮只 invoke 过 A 两次，第一次 `data`、第二次 `empty`
- **THEN** 该轮计入 `single_tool_round_share` 分子（至少一次 `data`，不看最后一次）

#### Scenario: 单工具轮全空不计入

- **WHEN** 一轮只 invoke 过 A，所有结果都是 `empty` 或 `error`
- **THEN** 该轮进入分母但不进 `single_tool_round_share` 分子

#### Scenario: 下一条 invoke 分布

- **WHEN** 一轮为 invoke A(data) → invoke A(empty) → invoke B(data)
- **THEN** `invoke_next_dist` 分别记 `same_after_data`、`switch_after_miss`、`end`

#### Scenario: 最先工具漏评算未命中

- **WHEN** 一轮第一条 invoke 的 target 没有评价条目
- **THEN** 该轮进入 `first_tool_useful_rate` 分母，且不计入分子

#### Scenario: 逐工具分布按 distinct target

- **WHEN** 同一 target 先评 `wrong_tool` 再评 `partial`，另一 target 漏评
- **THEN** `tool_verdict_dist` 该 target 按 `partial` 计一次，`unrated` 加一

#### Scenario: 漏评率

- **WHEN** 某 reported 轮调用过 A、B 两个 distinct target，只评价了 A
- **THEN** `unrated_target_rate` 的分子加一、分母加二

#### Scenario: 零分母

- **WHEN** 窗口内没有含 invoke 的轮次或没有 reported 报告
- **THEN** 对应率输出 null，不输出 0 或除零错误

### Requirement: 漏评数据取用规则

漏评数据 SHALL 由回放与指标工具共用同一取用规则：记录带 `feedback.unrated_targets` 键时直接使用；没有该键时用 `feedback.invokes` 的 target 减 `args.tool_verdicts` 的 target 离线补算。

#### Scenario: 两条取用分支一致

- **WHEN** 一份记录带 `feedback.unrated_targets`，另一份旧记录只有 `feedback.invokes` 与 `args.tool_verdicts`，两者实际漏评相同
- **THEN** 直接取字段与差集补算得到同一漏评集合，均不崩溃
