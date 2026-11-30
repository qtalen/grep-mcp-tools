# Spec Delta

## ADDED Requirements

### Requirement: partial 逐关键词命中数

AND=0 走 partial 时，响应 SHALL 在 header 行之后另起一行报告每个归一化关键词的整串命中行数，格式 `Keyword hits: <关键词>=<n>, ...`，关键词顺序与 header 列表一致；计数口径 SHALL 与 OR 兜底的整串判定一致（大小写不敏感子串），SHALL NOT 计入拆词片段命中；仅补充层命中（整串全零）时该行 SHALL 照常出现且各关键词为 0；header 行末尾 SHALL 为句号。`matches`/`over_threshold`/`signpost`/`empty_keywords` 响应 SHALL NOT 含该行。

#### Scenario: 单词噪声可见

- **WHEN** 搜索 ["基金", "档案"]，无工具同时含两词，35 个工具含"基金"、没有工具含"档案"
- **THEN** partial 响应 header 行以句号结尾，紧接一行 `Keyword hits: 基金=35, 档案=0`，其后空行接工具条目

#### Scenario: 计数不含拆词片段

- **WHEN** 某工具仅因拆词片段命中进入补充池（整串不命中任何关键词）
- **THEN** 该工具不计入任何关键词的命中数，补充条目仍带 `[loose]`

#### Scenario: 仅补充层命中时全零

- **WHEN** 全部关键词整串零命中、只有拆词片段命中
- **THEN** 响应仍为 partial，含 `Keyword hits:` 行且各关键词均为 0，补充条目照常带 `[loose]`

#### Scenario: 关键词归一化与顺序

- **WHEN** 以 ["Fund", "fund ", "档案"] 搜索且索引行含 "fund"
- **THEN** 该行只列 `fund` 与 `档案` 两项，顺序与 header 列表一致

#### Scenario: 其他分支不含该行

- **WHEN** 搜索命中 AND（matches）、超过阈值（over_threshold）、双零路标（signpost）或关键词为空（empty_keywords）
- **THEN** 响应不含 `Keyword hits:` 行，文案与改动前一致
