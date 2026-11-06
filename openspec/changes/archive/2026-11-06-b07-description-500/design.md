# Design

## Context

B07 已归档：服务级说明由 `search.py::SERVICE_DESCRIPTION_MAX_CHARS` 统一归一化，渲染与签名共用同一函数；主 spec `tool-description` 当前写 160。用户反馈 160 太短，要求 500。参见 `proposal.md - Why` 与 `docs/design/decisions.md` D-33。

## Goals / Non-Goals

**Goals:**

- 把服务级说明上限改为 500 码点，超出时前 497 + `...`。
- 单测/E2E 覆盖 500 边界，主 spec 与设计圣经一致。

**Non-Goals:**

- 不新增 settings 键（仍为渲染常量）。
- 不改说明来源优先级、信道隔离、签名机制。
- 不改 `description_max_servers` 默认值（仍 15）。

## Decisions

### D1. 继续用固定常量，不做可配置项

`SERVICE_DESCRIPTION_MAX_CHARS = 500`。理由：说明长度是产品口径，不是每个部署都需要调的参数；新增 settings 键会扩大配置契约和测试面。备选（`settings.description_max_chars`）否决。

### D2. 截断语义保持不变，只换数字

折叠单行后按 Unicode 码点计；超过 500 → `text[:497] + "..."`，不做 `rstrip`，保证“前 497 码点 + 省略号 = 总长 500”。与 160 版同构，避免引入新的边界语义。

### D3. 体积风险写进口径，不加硬性总上限

默认最多 15 个可见服务，最坏 15×500=7.5k 字符。vision 价值账已标注该最坏值并建议只给需要的服务写说明；本变更不做总预算截断（会引入服务间不公平的截断顺序）。备选（总字符预算）否决。

## Risks / Trade-offs

- **常驻体积显著增加** → 单条硬上限 500；默认服务数上限 15 不变；文档提示按需写说明。说明写满时接近一个小型工具目录，属于用户显式选择。
- **上游 `instructions` 不可信文本变长** → 仍只进被动 description、不进搜索结果；截断上限 500。
- **既有测试断言 160/157** → 单测与 E2E 边界同步改为 499/500/501/497；全量回归确认无其他口径残留。

## Migration Plan

无迁移：只是渲染上限变化，config 无需改动；回滚即把常量改回 160。

## Open Questions

无。
