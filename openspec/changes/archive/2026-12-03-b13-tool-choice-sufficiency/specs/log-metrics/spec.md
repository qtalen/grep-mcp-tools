# Spec Delta: log-metrics

## MODIFIED Requirements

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

## ADDED Requirements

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
