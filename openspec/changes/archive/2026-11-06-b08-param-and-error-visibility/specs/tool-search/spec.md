# Spec Delta

## MODIFIED Requirements

### Requirement: 结果格式

结果列表每条 SHALL 含可原样复制调用的 target（`server__tool`）、工具描述、参数及类型描述；每个参数 SHALL 独占一行渲染名称、类型、是否必填与参数描述，参数描述折叠单行后**完整渲染（不截断）**，无描述的参数只显示名称与类型；该渲染规则 SHALL 同时适用于 `matches` 与 `partial`（OR 兜底样品）分支。`annotations.destructiveHint=true` 的条目 SHALL 带 `[destructive]` 标记。代理生成的全部提示/路标/用法文本 SHALL 为英文。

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
