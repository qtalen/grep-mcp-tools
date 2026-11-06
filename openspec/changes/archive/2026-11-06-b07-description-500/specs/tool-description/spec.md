# Spec Delta

## MODIFIED Requirements

### Requirement: 服务级说明来源与长度

每个 live 服务的说明 SHALL 按优先级取 config 条目 `description`、上游 `initialize.instructions`；两者皆无时只显示名+工具数。`instructions` 在握手或重连成功时采集，连接不可达时 SHALL NOT 显示旧说明；读取失败按无说明处理且 MUST NOT 导致握手失败。说明 SHALL 折叠为单行，按 Unicode 码点计总长 ≤500（超出取前 497 码点 + `...`）；说明为用户/上游原文，可为非英文。说明 MUST NOT 写入 JSONL 索引或参与搜索匹配。

#### Scenario: config description 优先

- **WHEN** 某 live 服务同时有 config `description` 与上游 `instructions`
- **THEN** description 清单显示 config `description`

#### Scenario: instructions 兜底

- **WHEN** 某 live 服务无 config `description`，但上游握手返回 `instructions`
- **THEN** description 清单显示该 `instructions` 文本

#### Scenario: 两者皆无只显示名与工具数

- **WHEN** 某 live 服务既无 config `description` 也无上游 `instructions`
- **THEN** 清单行只含服务名与工具数，不含说明分隔符

#### Scenario: 说明过长按码点截断

- **WHEN** 生效说明折叠单行后超过 500 个 Unicode 码点（含中文）
- **THEN** 显示前 497 个码点加 `...`，总长恰为 500 个码点

#### Scenario: 不可达不显示旧说明

- **WHEN** 曾 live 且有说明的上游变为 unreachable
- **THEN** description 清单不含该服务，也不显示其旧说明

#### Scenario: instructions 读取失败不影响握手

- **WHEN** 上游握手成功但读取 `instructions` 抛错
- **THEN** 该服务仍记为 live、工具可搜索，说明按未配置处理

#### Scenario: 说明不参与搜索匹配

- **WHEN** 搜索关键词只出现在某服务的 config `description` 中，索引行内不含该词
- **THEN** 不返回该服务的任何工具

#### Scenario: 非英文说明原样显示

- **WHEN** config `description` 为中文
- **THEN** 注入的清单原样显示中文，不做翻译或转义
