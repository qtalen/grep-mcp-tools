# Spec Delta

## MODIFIED Requirements

### Requirement: OR 兜底与排序定死

AND=0 且（OR>0 或片段命中>0）时 SHALL 按 OR 兜底：整串命中工具按命中词数降序返回 `settings.fallback_sample_size`（默认 10）条样品，并在其后追加拆词片段补充——关键词 SHALL 先按 CJK/ASCII 连续段切分（CJK 判定 U+4E00–U+9FFF），CJK 段长度 ≥3 按 2-gram 滑窗拆片段（"概念板块"→概念/念板/板块），ASCII 段按非字母数字边界（空格/`_`/`-`/`.`/`/`）与 camelCase 边界拆片段；片段长度 ≥2，全部关键词片段合并去重为集合；片段 SHALL 按大小写不敏感子串匹配索引行。补充池 SHALL 仅含片段命中且不在整串 OR 命中全集（非样品）中的工具，条目行尾 SHALL 标注 `[loose]`。排序 SHALL 定死：整串命中池=命中词数降序、同分按（服务文件名, 行号）；补充池恒在整串池之后、按命中片段数降序、同分按（服务文件名, 行号）；两池合计 SHALL NOT 超过 `settings.fallback_sample_size`（整串命中数 ≥ 上限时补充层为 0 条）。响应 SHALL 标注 partial match；`total_matches`（及调用日志 `outcome.hits`）SHALL 维持整串命中总数口径，不因补充变化，补充条数只在响应文本另报。

#### Scenario: OR 兜底样品与标注

- **WHEN** 搜索 ["kubernetes", "deploy"]，无工具同时含两词，含 "deploy" 的工具有 15 个
- **THEN** 返回按命中词数排序的样品（默认 10 条），响应含 partial match 标注

#### Scenario: OR 排序确定性

- **WHEN** 同一 OR 搜索执行两次
- **THEN** 两次结果顺序完全一致（命中词数降序，同分按服务文件名与行号）

#### Scenario: AND 排序确定性

- **WHEN** 同一 AND 搜索执行两次
- **THEN** 两次结果顺序完全一致（纯位置序）

#### Scenario: 拆词补充召回

- **WHEN** 搜索 ["概念板块", "成分股"]，某目标工具描述只含"概念"不含"板块"，整串 AND=0 且该工具不在整串 OR 命中中
- **THEN** 该工具出现在 partial 响应的补充池，行尾带 `[loose]`，且位于所有整串命中条目之后

#### Scenario: 补充池不含整串命中全集

- **WHEN** 整串 OR 命中数超过 `fallback_sample_size`，某工具被样品上限裁掉但含片段
- **THEN** 该工具 SHALL NOT 以 `[loose]` 回流补充池；整串命中数 ≥ 上限时补充层为 0 条

#### Scenario: 混合串拆分

- **WHEN** 关键词为中英混合（如 "概念board"）
- **THEN** 先按 CJK/ASCII 连续段切分得到"概念"与"board"，各段套各自拆词规则，不整串空转；CJK/ASCII 之外的字符仅作段边界、不生成片段

#### Scenario: 整串零命中但片段命中

- **WHEN** 全部关键词整串均不命中，但拆词片段命中某工具
- **THEN** 响应为 partial（补充池列出该工具并带 `[loose]`），不返回 signpost

#### Scenario: 补充池部分填充

- **WHEN** 整串命中数小于 `fallback_sample_size` 且片段命中数足以填满剩余配额
- **THEN** 补充条目填满至两池合计等于上限，补充池按命中片段数降序、同分按服务文件名与行号

#### Scenario: 补充排序确定性

- **WHEN** 同一 AND=0 搜索（含拆词补充）执行两次
- **THEN** 两次补充条目顺序完全一致（命中片段数降序，同分按服务文件名与行号）

### Requirement: 双零路标

AND=0、OR=0 且片段命中=0 时 SHALL 返回服务名路标：仅 live 服务的名+工具数名单、一行不可达计数与指针（如 `(k unavailable -- run check_mcp_status)`）加用法提示；死服务名与原因 SHALL NOT 出现在搜索响应中。全部上游不可达（live=0）时路标 SHALL 升为警告语气并给出 check_mcp_status 强指针；完全未配置任何服务（空配置）时 SHALL 明确提示无上游服务已配置，不输出"0 个不可达"的自相矛盾计数。

#### Scenario: 双零路标含计数行与指针

- **WHEN** 搜索乱词且 4 个配置上游中 1 个不可达
- **THEN** 响应含 3 个 live 服务名+工具数、一行 `(1 unavailable -- run check_mcp_status)`，不含死服务名与原因

#### Scenario: 全部不可达警告

- **WHEN** 全部配置上游不可达时搜索任意词
- **THEN** 响应为警告语气，指向 check_mcp_status，不含服务详情

#### Scenario: 空配置路标不自相矛盾

- **WHEN** config 未配置任何上游服务时搜索任意词
- **THEN** 响应明确提示无上游服务已配置，不出现"0 个不可达"计数

### Requirement: 结果格式

结果列表每条 SHALL 含可原样复制调用的 target（`server__tool`）、工具描述、参数及类型描述；每个参数 SHALL 独占一行渲染名称、类型、是否必填与参数描述，参数描述折叠单行后**完整渲染（不截断）**，无描述的参数只显示名称与类型；该渲染规则 SHALL 同时适用于 `matches` 与 `partial`（OR 兜底样品）分支。`annotations.destructiveHint=true` 的条目 SHALL 带 `[destructive]` 标记；拆词片段补充条目 SHALL 在行尾带 `[loose]` 标记（标记不拼入 target，target 保持可原样复制）。代理生成的全部提示/路标/用法文本 SHALL 为英文。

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

- **WHEN** AND 命中数超过阈值而拒绝返回列表
- **THEN** 响应不含任何工具条目与参数行（不因参数描述增大拒绝路径体积）

#### Scenario: loose 标记

- **WHEN** 某条目来自拆词片段补充池
- **THEN** 该条目行尾带 `[loose]` 标记，且 target 串本身不含该标记
