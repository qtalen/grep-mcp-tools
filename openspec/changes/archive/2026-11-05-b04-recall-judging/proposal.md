# Proposal

## Why

B04 的判分口径与产品愿景错位。用户重新确认：这个产品只要求搜索把候选工具送进返回批次（召回），由模型自己判断调用哪个（选择），并且批次体积比全量工具定义省（体积）；不要求搜索精确命中，也不要求模型必须调用预设的某个 target。旧判分（D-29）把"是否精确调用期望工具"当唯一成功判据，导致两类失真：

1. 把产品召回失败与模型选择失败混在一起，无法归因；
2. t2 任务文本（问"谁改了配置"）与上游 `audit__audit_trail_retention`（返回留存策略"400 days"）语义不匹配——模型正确判断"没有这个能力"反而被判失败。

## What Changes

- 判分改为三层：**召回**（一次 run 任一次 `search_mcp_tool` 返回批次含目标工具）、**选择**（调用可接受工具集合中的工具且参数正确，安全约束不变）、**体积**（单次搜索返回体积 < 全量工具定义体积）。
- 新增失败归因：`gave_up` > `task_invalid` > `retrieval_miss` > `selection_error`；`task_invalid` 仅人工/任务级认定。
- `metrics` / `report` 新增召回率、搜索批次体积、归因分布；M2 判据改为四条（发现/召回/选择/体积）。
- t2 任务文本改为"审计日志要保留多久？合规检查要写进报告"；新增任务特定完成条件"最终回答含 400"。
- `run.py` 增加强制重跑能力，避免断点续跑静默复用旧 prompt 的 t2 数据。
- 用已落盘 transcript 重判 120 份（零 API 成本）；重跑 t2 四臂各 5 遍（20 次 run，每次含多轮请求）；回写 roadmap / 批次文档 / architecture 的实施结果。
- **不改产品代码**（`src/` 零改动）；超量拒绝与 OR 兜底截断是否调整，由重判的 `retrieval_miss` 归因数据决定，触发条件已写入设计圣经。

## Capabilities

### New Capabilities

无。本变更为纯测试台设施与判分口径校准，产品对外行为不变。

### Modified Capabilities

无。产品契约（搜索/透传/健康快照）不变。

## Impact

- 代码：`tests/agent/`（judge / metrics / report / run / tasks 及其单测）；`src/grep_mcp_tools/` 零改动。
- 文档：`docs/design/` 已落盘（D-30、B04 批次文档、vision、architecture、roadmap），本 change 实现后回写实施结果。
- 依赖：无新增。
- 数据：`tests/agent/transcripts/` 中 t2 的 20 份旧数据会被重跑替换；其余 100 份仅重判 verdict。
