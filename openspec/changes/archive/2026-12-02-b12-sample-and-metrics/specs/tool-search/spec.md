# Spec Delta: tool-search

## MODIFIED Requirements

### Requirement: AND 优先与超量拒绝

多关键词 SHALL AND 优先：全部关键词命中才计入 AND 集。AND 集大小在 1..`settings.threshold`（默认 30）内 SHALL 返回完整结果列表；超过阈值 SHALL 返回跨家族样品（上限 `min(settings.fallback_sample_size, settings.threshold)`）并提示收窄；当样品上限大于 0 时 MUST NOT 只返回 0 条。样品选择 SHALL 遵循「样品选择器」「样品上限」与「响应文案」。

#### Scenario: AND 命中返回

- **WHEN** 搜索 ["hr", "leave"] 且两词同时命中的工具有 2 个
- **THEN** 返回 2 条完整结果

#### Scenario: off-by-one 边界

- **WHEN** AND 命中数恰为阈值 T
- **THEN** 返回完整列表
- **WHEN** AND 命中数为 T+1
- **THEN** 返回 `min(fallback_sample_size, T)` 条样品与收窄提示，不返回 0 条

#### Scenario: 阈值可配

- **WHEN** 测试 config 设 `settings.threshold` 高于命中数
- **THEN** 原本按超量取样的搜索返回完整列表

#### Scenario: 超量返回可调用样品

- **WHEN** AND 命中数超过阈值且样品上限大于 0
- **THEN** 响应列出完整可复制的 `server__tool` 条目（含参数行），并非空列表

### Requirement: OR 兜底与排序定死

AND=0 且（OR>0 或片段命中>0）时 SHALL 按 OR 兜底：整串命中工具按 `settings.fallback_sample_size`（默认 10）取样，并在其后追加拆词片段补充（见"拆词片段补充层"）。整串命中数不超过样品上限时，排序 SHALL 为命中词数降序、同分按（服务文件名, 行号）；整串命中数超过样品上限（真截断）时，整串池 SHALL 按「样品选择器」取样。补充池恒在整串池之后、按命中片段数降序、同分按（服务文件名, 行号）；两池合计 SHALL NOT 超过 `settings.fallback_sample_size`。响应 SHALL 标注 partial match；`total_matches`（及调用日志 `outcome.hits`）SHALL 维持整串命中总数口径，不因补充变化，补充条数只在响应文本另报。

#### Scenario: OR 兜底样品与标注

- **WHEN** 搜索 ["kubernetes", "deploy"]，无工具同时含两词，含 "deploy" 的工具有 15 个
- **THEN** 返回按选择器取样的样品（默认 10 条），响应含 partial match 标注

#### Scenario: OR 排序确定性

- **WHEN** 同一 OR 搜索执行两次
- **THEN** 两次结果顺序完全一致（未截断时命中词数降序、同分按服务文件名与行号；截断时按选择器规则）

#### Scenario: AND 排序确定性

- **WHEN** 同一 AND 搜索执行两次
- **THEN** 两次结果顺序完全一致（纯位置序）

#### Scenario: 补充池部分填充

- **WHEN** 整串命中数小于 `fallback_sample_size` 且片段命中数足以填满剩余配额
- **THEN** 补充条目填满至两池合计等于上限，补充池按命中片段数降序、同分按服务文件名与行号

#### Scenario: 补充排序确定性

- **WHEN** 同一 AND=0 搜索（含拆词补充）执行两次
- **THEN** 两次补充条目顺序完全一致（命中片段数降序，同分按服务文件名与行号）

#### Scenario: 未截断排序不变

- **WHEN** 整串 OR 命中数不超过 `fallback_sample_size`
- **THEN** 条目顺序与 B12 前逐字节一致（命中词数降序，同分按服务文件名与行号）

### Requirement: 结果格式

结果列表每条 SHALL 含可原样复制调用的 target（`server__tool`）、工具描述、参数及类型描述；每个参数 SHALL 独占一行渲染名称、类型、是否必填与参数描述，参数描述折叠单行后**完整渲染（不截断）**，无描述的参数只显示名称与类型；该渲染规则 SHALL 同时适用于 `matches`、`partial`（OR 兜底样品）与超量样品分支。`annotations.destructiveHint=true` 的条目 SHALL 带 `[destructive]` 标记；拆词片段补充条目 SHALL 在行尾带 `[loose]` 标记（标记不拼入 target，target 保持可原样复制）。代理生成的全部提示/路标/用法文本 SHALL 为英文。

#### Scenario: target 可原样复制

- **WHEN** 从搜索结果复制某条 target 直接调用 invoke_this_tool
- **THEN** 透传成功，无需手工加工

#### Scenario: destructive 标记

- **WHEN** 某命中工具 `annotations.destructiveHint=true`
- **THEN** 该条目带 `[destructive]` 标记

#### Scenario: 参数描述可见

- **WHEN** 某命中工具的参数在 `inputSchema` 中带 description（如枚举表 `11:沪深京A股;21:基金;22:ETF`）
- **THEN** 该参数行包含这段描述，agent 无需二次查询即可构造合法参数值

#### Scenario: 参数描述折叠且完整

- **WHEN** 参数描述含换行/连续空白，或长度任意
- **THEN** 响应中该描述为单行（连续空白归一为单个空格）且完整保留原文（不截断、不加省略号），按 Unicode 码点原样呈现

#### Scenario: 无描述参数

- **WHEN** 某参数没有 description
- **THEN** 该参数行只显示名称与类型（必填标记保留），不输出空占位

#### Scenario: 超量分支不含参数行

- **WHEN** 超量命中且样品上限为 0（防御性边界；正常配置校验不允许 `fallback_sample_size < 1`）
- **THEN** 响应不含任何工具条目与参数行

#### Scenario: 超量样品含参数行

- **WHEN** AND 命中数超过阈值而返回样品
- **THEN** 每条样品含完整参数行，参数描述规则与 `matches` 一致

#### Scenario: loose 标记

- **WHEN** 某条目来自拆词片段补充池
- **THEN** 该条目行尾带 `[loose]` 标记，且 target 串本身不含该标记

### Requirement: 性能预算

1000+ 工具规模下搜索 SHALL 在 200ms 内完成；超量样品路径 SHALL 只格式化样品（≤ `min(fallback_sample_size, threshold)` 条），不做全量格式化。

#### Scenario: 千工具规模

- **WHEN** 索引含 1000+ 工具且执行一次多关键词搜索
- **THEN** 200ms 内返回

#### Scenario: 拒绝路径快速

- **WHEN** AND 超量命中触发样品返回
- **THEN** 只渲染样品条目，不格式化未入选的全部命中行即返回

## ADDED Requirements

### Requirement: 样品选择器

AND 超量与 partial 截断 SHALL 共用同一样品选择器：先为每个有候选且未被已选行覆盖的关键词保底取 1 条（最佳行 = 命中词数多的层优先，其次字段分高，再按位置）；再按命中词数分层降序，层内按关键词输入顺序轮流各取 1 条；同关键词候选 SHALL 优先选择「命中该词且尚未露面的家族」，同新鲜度按字段分降序、再按（服务文件名, 行号）；取满样品上限即停。家族 = `(服务名, name 按下划线切前两段)`，无下划线用整个 name；字段分 = 每个命中词取最高命中字段权重（name 4 / title 3 / description 2 / 仅 schema 或其它 1）后求和。结果 SHALL 确定，不依赖集合迭代顺序。

#### Scenario: 覆盖预取保底

- **WHEN** 三词中两词共享双层行、第三词只有单层行，样品上限大于关键词数
- **THEN** 第三词至少 1 条被选中，且其保底行位于所在层开头

#### Scenario: 层内关键词轮转

- **WHEN** 两个关键词在同一层的候选家族数分别为 10 与 5，样品上限为 10
- **THEN** 两词按输入顺序轮流取样，不会被第一词占满全部名额

#### Scenario: 家族新鲜度按命中词计算

- **WHEN** 已选中的历史行只命中「历史」而不命中「基金净值」
- **THEN** 「基金净值」第一轮仍可选同家族中命中它的最佳行，不因另一关键词的已露面家族而跳过

#### Scenario: 字段分优先

- **WHEN** 两个候选命中词数相同、家族新鲜度相同
- **THEN** 名称命中者排在描述命中者之前，字段分再同分时按（服务文件名, 行号）

#### Scenario: 结果确定

- **WHEN** 同一查询连续执行两次
- **THEN** 两次样品顺序完全一致

#### Scenario: 未截断不走选择器

- **WHEN** partial 的整串命中数不超过 `fallback_sample_size`
- **THEN** 响应逐字节保持 B12 前的排序与文案

### Requirement: 样品上限

`over_threshold` 样品上限 SHALL 为 `min(settings.fallback_sample_size, settings.threshold)`；partial 截断 SHALL 为 `settings.fallback_sample_size`；MUST NOT 新增 settings 键。

#### Scenario: 超量上限

- **WHEN** `threshold=3`、`fallback_sample_size≥3` 且 AND 命中超过 3 条
- **THEN** 样品上限为 3

#### Scenario: partial 上限

- **WHEN** AND=0 且整串 OR 命中数超过 `fallback_sample_size`
- **THEN** 样品上限为 `fallback_sample_size`

#### Scenario: 不新增配置键

- **WHEN** 使用既有 settings 配置启动
- **THEN** 超量与截断样品均由 `fallback_sample_size` / `threshold` 推导，无需新增配置项

### Requirement: 响应文案

超量响应 SHALL 保留 `Too many matches: T tools match [kw] (threshold: N).` 前缀，紧接 `Showing S of T — a sample, not the full set.`，随后为收窄提示与 `Families:` 行；`Families` 按 AND 全集计数，最多 8 个，计数降序、同数按名字升序，超出加 `...`；条目为 S 条完整工具条目，不含 `Keyword hits:`。partial 仅在真截断时把头部尾部换成 `spread across keywords (best first)`，`Keyword hits:` 行保留。`kind`、`total_matches` 与 `outcome.hits` 口径不变。

#### Scenario: 超量上限与头部

- **WHEN** `threshold=3`、AND 命中 4 条、`fallback_sample_size≥3`
- **THEN** 响应显示 `Too many matches: 4 tools match [kw] (threshold: 3). Showing 3 of 4 — a sample, not the full set.`，后接收窄提示、`Families:` 行与 3 条样品

#### Scenario: Families 行格式

- **WHEN** AND 全集跨多个家族
- **THEN** `Families:` 行按计数降序列出 `server__family ×n`，同数按名字升序，最多 8 个，超出以 `...` 结尾

#### Scenario: partial 截断文案

- **WHEN** AND=0 且整串 OR 命中数超过 `fallback_sample_size`
- **THEN** 头部尾部为 `spread across keywords (best first)`，`Keyword hits:` 行照常保留

#### Scenario: 未截断 partial 文案不变

- **WHEN** AND=0 且整串 OR 命中数不超过 `fallback_sample_size`
- **THEN** 头部与条目逐字节不变，不出现 `spread across keywords`
