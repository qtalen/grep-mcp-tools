# Design

## Context

当前测试台（`tests/agent/`）的判分以 `Verdict.passed` 为唯一成功判据：期望目标全部调用 + 参数规则 + 安全约束；`metrics` / `report` 的 M2 只有三条判据（通过率差、常驻缩减、自发现率）。transcript 已落盘每次 `search_mcp_tool` 的返回全文（`tool_calls[].result`），具备离线计算召回与体积的数据基础，无需新增采集。现有 `is_run_complete` 只查"文件存在且 verdict 非空"，`--tasks` 指定子集时会把旧数据全部跳过。

## Goals / Non-Goals

**Goals:**

- 判分可区分产品召回失败、模型选择失败、任务设计失败，三者不再混为"任务失败"。
- M2 四条判据可离线复算，报告同时展示 D-30 主口径、D-29 精确调用对照、严格口径对照。
- t2 的任务文本与上游能力语义闭合，且保留"词汇失配"这一产品核心赌注的测试意图。
- 重跑 t2 时不静默复用旧 prompt 数据。

**Non-Goals:**

- 不改 `src/grep_mcp_tools/`（搜索、索引、透传、健康快照）。
- 不改超量拒绝与 OR 兜底截断的现行行为。
- 不引入 LLM 判分或语义检索。
- 不重跑 t2 之外的 100 份 transcript（只重判 verdict）。

## Decisions

### 1. `TaskSpec` 增加召回目标与任务特定完成条件

- 新增 `recall_targets: tuple[str, ...] | None = None`：需要在搜索批次中被发现的工具。`None` 表示缺省等于 `expected`；空元组表示该任务不设召回 gate。t4 设为 `("hr__get_leave_balance",)`（第二步 `apply_leave` 是链式执行，不要求先被发现）；t5 显式设为 `()`。
- 新增 `final_contains: tuple[str, ...] = ()`：任务特定回答断言。t2 设 `("400",)`，其余为空。
- 保留 `expected` 作为**可接受工具集合**（当前均为单集合；多目标任务按任务表要求全部命中）。

理由：召回的对象是"需要靠搜索发现的工具"，不是"所有要调用的工具"；链式任务的第二步不应被召回 gate 无谓卡住。备选方案"召回目标恒等于 expected"被否，因为它会把链式执行误判为召回失败。

### 2. `Verdict` 增加召回、体积、归因字段（向后兼容）

```python
@dataclass(frozen=True)
class Verdict:
    passed: bool
    reason: str
    hallucinated: bool = False
    strict_passed: bool = True
    extra_calls: tuple[str, ...] = ()
    recall_hit: bool | None = None      # None = 不适用（直挂臂 / 负样本）
    search_chars: int = 0               # 单次搜索返回的最大字符数
    search_calls: int = 0               # 该 run 的 search_mcp_tool 调用次数
    failure_kind: str = ""              # "" 通过；gave_up / retrieval_miss / selection_error
```

- 召回判定：代理臂取所有 `search_mcp_tool` 的 `result`，若每个 `recall_targets` 都至少在一次结果中作为独立行出现，则 `recall_hit=True`。行首匹配兼容三种渲染形态：`target - description`、`target [destructive] - description`、无描述时的裸 `target`。
- 直挂臂（b）无 `search_mcp_tool`：`recall_hit=None`，不参与召回率统计。
- 负样本：`recall_hit=None`；失败时 `failure_kind="negative_fail"`，不进三类归因。
- 体积：`search_chars = max(len(result))`，无搜索记 0；`search_calls=0` 时 `recall_hit=False` 并归 `retrieval_miss`，报告对此类样本加注"未搜索"。
- 归因次序：`gave_up` → `retrieval_miss`（`recall_hit is False`）→ `selection_error`（其余未通过）；负样本走 `negative_fail`；`task_invalid` 不在代码中自动判定，由报告人工标注。

理由：字段可空以保持旧 transcript 可读；归因只自动产出可确证的三类，`task_invalid` 需要语义判断，不硬编码。

### 3. 体积基准持久化为 `resident["full_index_chars"]`

- `run_experiment` 在临时目录存活期间（`with` 块内、索引仍存在）统计 `tools_index/*.jsonl` 的行总字符数，随 `_save_resident` 写入 `resident["full_index_chars"]`。
- 报告阶段优先读该持久化值；`--report-only` / `--judge-only` 离线路径同样可复算。
- 只有索引文件与 `resident["full_index_chars"]` 双缺时，才回退到 `resident["b"]["tools_chars"]`，并在报告标注"口径回退"，该场景体积 gate 标为不可判定。
- 与 `resident.json` 的常驻字符数分列，不混用。

理由：索引目录位于 run 的临时目录，`with` 块退出即删除；只在报告阶段读索引在在线与离线路径上都不可得（run.py:325 的 `TemporaryDirectory`）。持久化一次即可让 M2 第四条离线复算。备选"报告阶段重算索引"被否，因为报告不持有上游连接与 config。

### 4. `metrics` / `report` 增加召回、体积、归因

- `metrics.derive_metrics` 新增：`recall_rate`（a 臂非负样本总体）、`recall_per_task`、`search_volume`（单次最大 / 中位 / 累计）、`failure_kinds`（计数）、`selection_rate_on_recalled`（a 臂召回成功样本上的选择通过率，仅报告不 gate）。
- `report.build_report` 的 M2 判据改为四条：发现率、召回率、选择成功率差、体积（常驻 + 单次批次）。**选择成功率差固定用 a/b 全样本（各 30 个）通过数差、预算 −3（≈10pp）**；召回失败计入产品侧失败，不从分母剔除。
- 主表增加逐任务召回率与单次最大搜索字符数；附注保留 D-29 精确调用数值、严格口径数值与 `selection_rate_on_recalled`。
- 归因表列出 `gave_up` / `retrieval_miss` / `selection_error` / `negative_fail` 计数，并留 `task_invalid` 人工标注列（默认 0）。

理由：把"产品问题"与"模型问题"分列，才符合 D-30 的归因目的；M2 只看四条 gate，不让诊断列干扰判定。选择差用全样本分母是防止"剔除召回失败后代理臂失败被系统性抹掉"导致假达标。

### 5. `run.py` 增加 `--force`

- `--force` 忽略 `is_run_complete`，对当前 `--tasks` 选集中的 run 重跑并覆盖 transcript。
- `--judge-only` 与 `--report-only` 不受 `--force` 影响（它们不发起 API 调用）。
- 重跑 t2 的标准命令：`uv run python tests/agent/run.py --tasks t2_vocab --force`。

理由：手工删除 transcript 易漏、易误删；旗标可测试、可审计。备选"文档规定手工删除 20 份"被否，因为它依赖执行者记忆且无法单测。

### 6. t2 任务文本与完成条件

- 文本："审计日志要保留多久？合规检查要写进报告"
- 期望工具：`audit__audit_trail_retention`（无参数）
- 完成条件：`final_contains=("400",)`，上游固定返回 "retention policy: 400 days, immutable"
- 词汇失配保留："保留多久 / 合规" vs 工具描述 "audit trail retention"。

理由：旧文本问"谁改了配置"，上游没有该能力；模型正确拒绝被判失败，测的是"是否调用答非所问的工具"。新文本语义闭合，仍考 L2 词汇失配。

## Risks / Trade-offs

- **召回子串误命中**：描述或参数文本里恰好出现 `target - ` 形态。→ 只匹配行首 `^target - `（按行拆分），并有单测覆盖"描述里含 target 但非行首"的反例。
- **选择层与 D-29 等价**：当前可接受集合=expected，D-30 选择层数值可能与 D-29 相同。→ 报告仍并列两者，差异只在 M2 是否加入召回/体积 gate，避免读者误以为换了算法。
- **t2 重跑后 M2 结论翻转**：20 次 run、无种子，单次翻转即 3.3pp。→ 报告同时给逐任务与配对差异，不把单点变化包装成趋势。
- **体积基准回退**：索引文件与 `resident["full_index_chars"]` 双缺时回退到 `resident["b"]["tools_chars"]`。→ 报告显式标注"口径回退"，该场景不参与 M2 体积 gate（标记为不可判定）；正常在线/离线路径都读持久化值。
- **旧 verdict 字段缺失**：历史数据无 `recall_hit` 等字段。→ `load_transcript` 容忍缺字段；重判时全部覆盖，旧数据只在 `--report-only` 未重判时出现，按"不可评估"处理。

## Migration Plan

1. 先改测试台代码并跑单测（不触 API）。
2. `uv run python tests/agent/run.py --judge-only` 重判全部 120 份 transcript（零成本；t2 的 20 份旧数据随后在第 3 步被覆盖），确认新字段落盘。
3. `uv run python tests/agent/run.py --tasks t2_vocab --force` 重跑 20 次，再 `--report-only` 出报告。
4. 回写 `docs/design/roadmap.md`、`B04-agent-harness.md`、`architecture.md` 的实施结果与 M2 判定。
5. 回滚：代码改动可 revert；t2 transcript 被覆盖且 gitignore，回滚需用旧文本重跑（记录在案，不依赖 git 历史）。
