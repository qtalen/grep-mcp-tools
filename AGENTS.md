# AGENTS.md — grep-mcp-tools

路标文件：这里只有指针，内容都在设计圣经。两处不重复，避免打架。

## 设计圣经（涉及产品决策时必读）

- 愿景与边界：`docs/design/vision.md`
- 架构与黄金律：`docs/design/architecture.md`
- 决策台账（ADR，翻案须走台账纪律）：`docs/design/decisions.md`
- 迭代规划与真实进度：`docs/design/roadmap.md`
- 批次计划（实施某批次前必读该文件）：`docs/design/batches/`
- 效果账本（指标词表、基线行、每批回看目标）：`docs/design/metrics.md`

## 开发流程纪律

### @reviewer 审核纪律

以下情形必须调用 `@reviewer` 子智能体审核相应产出物，并对审核结论分层处置：**第一层问题与 `[assumption]`/`[risk]` 项逐条验证**，确认属实的问题及时修复；第二层与建议只做一次分流——能被同类扫描（grep 同型模式）覆盖或改动 ≤5 行的顺手修，其余不修、不留痕；「遗留」只针对第一层，必须进开放项总账；仅当把握不准、需要用户裁决时才抛给用户：

1. 变更 `docs/design/` 下的设计圣经后——以变更前内容为基线审核本次变更，同时对照用户与 AI 讨论的内容，检查设计圣经是否正确反映了讨论确定的产品实施计划；已被否定的提案不作为审核依据。
2. `/opsx-propose` 的 change 制品生成完毕后——对照设计圣经审核 change 制品。
3. `/opsx-apply` 阶段代码生成并自检完毕后——对照 change 制品审核代码。

设计圣经改动 ≤10 行、且不涉及契约句或口径（仅措辞、指针、记录错字）时，不触发 reviewer，改为主智能体自查 + 同类扫描；涉及契约句/口径的改动不适用本豁免。

### 审核-修复闭环

1. 第一层问题修复必须带：能复现的失败测试 + 同类扫描（grep 同型模式）；修复「测试缺口」类发现时，新增测试须对着被否决的实现（或最可能的错误实现）跑红一次再还原（变异检查）；回复用「已修（附证据）/ 拒绝（理由）/ 遗留（进开放项总账）」三栏逐条对应。
2. 判分器、词表、正则、启发式规则的改动：必须用真实语料重判并核对翻转样本（如 `--judge-only`），不能只靠构造用例。
3. reviewer 为纯静态审查（shell 仅 git 只读），动态验证由主智能体补验；审核报告中的「未验证」项补验完毕才能归档。
4. 「遗留」项不得静默丢弃。
5. 不设独立复验环节；第一层修复按本闭环第 1～3 条自查闭环。只有两种例外：① 修复改写了契约句或口径 → 把该句前后文带进下一轮简报，列为「待验证主张」由下一轮顺手核对；② 代码审核后做了行为级设计修复（非测试缺口）→ 做一次只看该修复的复验，diff 直接贴简报。

### TDD 纪律

`/opsx-apply` 阶段实际写代码之前，必须先写单元测试，覆盖正常情况、异常情况、边缘情况；再按 TDD 规范编写实际业务代码，使测试通过。

### 批次落盘工作流

**执行边界**：本节是一个连续任务——触发后从第 1 步连续执行到第 9 步，步骤之间不停顿、不请示、不等待确认，每步只做简短进度汇报。本工作流的连续性优先于各 `/opsx-*` skill 自带的"产出后停止、等待用户发起下一步"提示：用户要求走流程即视为授权连续执行到第 9 步（仅在本段列出的停下情形才中断）。只在以下情况停下问用户：需要用户裁决的产品/口径决策、缺少凭据或不可逆操作、审核发现把握不准的问题。归档后更正、口径校准、批次返工同样从第 1 步起走本工作流，不因"不是新批次"而中断。

对已经讨论完毕的批次实施计划（含归档后更正/口径校准），用户要求落盘设计圣经时，按以下顺序连续执行到第 9 步：

1. 落盘设计圣经。每批须在 metrics.md 登记回看指标名与目标值（含 1~2 个控制指标）；指标名只能取自词表，新指标先进词表再使用。
2. 对设计圣经进行审核并修复（见 @reviewer 审核纪律第 1 条）；审核修复完成后提交并推送。
3. 调用 `/opsx-propose` 开始写 change 制品。
4. 对照设计圣经对 change 制品进行审核并修复（见第 2 条）；审核修复完成后提交并推送。
5. 调用 `/opsx-apply` 开始实现代码。
6. 对照 change 制品审核代码并修复（见第 3 条）。
7. 调用 `/opsx-archive` 归档。
8. 翻台账（归档回写）：路线图批次登记行翻 ✅、M1 里程碑状态、当前批次指针推进到下一批、批次文档状态头、architecture 的契约标注（记录条目一律写 roadmap 记录区，D-38）；扫开放项总账（按 product-design-bible skill 总账契约：已触发项当场处理/改期/升级）；对照实际实施结果一并回写。跑 `uv run python tools/log_metrics.py --log <路径> --baseline-before <部署时间>` 对比基线行；样本达门槛则回写 delta 到 roadmap 记录，未达则登记/更新 O 项（触发条件 = 日志到货）；按 metrics.md 巡检清单巡检新日志，候选问题登记 O 项。
9. 提交并推送代码。

审核与修复的过程遵循 @reviewer 审核纪律章节：按分层规则处置审核结论（第一层逐条验证并修复，第二层与建议一次分流），把握不准、需要用户裁决时才抛给用户。

<!-- CODEGRAPH_START -->
## CodeGraph

In repositories indexed by CodeGraph (a `.codegraph/` directory exists at the repo root), reach for it BEFORE grep/find or reading files when you need to understand or locate code:

- **MCP tool** (when available): `codegraph_explore` answers most code questions in one call — the relevant symbols' verbatim source plus the call paths between them, including dynamic-dispatch hops grep can't follow. Name a file or symbol in the query to read its current line-numbered source. If it's listed but deferred, load it by name via tool search.
- **Shell** (always works): `codegraph explore "<symbol names or question>"` prints the same output.

If there is no `.codegraph/` directory, skip CodeGraph entirely — indexing is the user's decision.
<!-- CODEGRAPH_END -->
