# B12 sample-and-metrics —— 超量样品与效果账本

> 状态：✅ 已归档 2026-12-02（change `b12-sample-and-metrics`）
> 形态：功能批（范围 A）+ 地基批（范围 B）
> change 名：`b12-sample-and-metrics`

## 验收画面

**范围 A（超量与截断样品）**

- AND 超量（`len(AND) > threshold`）不再返回 0 条：响应头部报 `Showing S of T — a sample, not the full set`，附一行 `Families:` 家族分布，后接 S 条完整条目（含参数行），默认 `S = 10`；`threshold < 10` 时 `S = threshold`，保证 `S < T` 与文案自洽。
- partial 真截断（AND=0 且整串 OR 命中数 > `fallback_sample_size`）时，样品按关键词与家族轮转取样，每个有命中的关键词至少露面 1 条（上限 ≥ 关键词数时）；头部尾部改为 `spread across keywords (best first)`，`Keyword hits` 行保留。
- `matches` 分支、未截断 partial、signpost、empty_keywords 逐字节不变；`kind` / `total_matches` / `outcome.hits` / D-36 补充池 / D-39 计数行口径不变；日志 `targets` 与 `shown_by` 能链回样品。
- F 区 1000 工具超量样品 <200ms（`REJECT_BUDGET_SECONDS=0.2` 保留）。

**范围 B（效果账本）**

- `uv run python tools/log_metrics.py --log call_log.jsonl --baseline-before <部署时间>` 在真实日志上输出指标对比表；与人工复盘口径一致（关键锚点：168 搜、68/168 搜后即调、13/168 硬失败、D-39 时代 5 次可判定截断中 1 次饥饿）；日志在复盘后仍有增长，以首跑输出回写基线。
- `docs/design/metrics.md` 写入第一行部署前基线；`--append [PATH]` 行 schema 固定、键排序确定（缺省 `<日志同目录>/call_log.metrics.jsonl`）。
- 按巡检清单对当前日志首跑一遍，候选问题带 instance / seq 锚点写入 `metrics.md`“首批线索”或登记 O 项。
- 工具不进 wheel / sdist，不调 LLM，纯标准库。

**确定性验收**

- `uv run pytest tests/unit -q` 全绿；`uv run pytest tests/e2e -n 4` 全绿且 ≤150s（D-28）。
- `openspec validate b12-sample-and-metrics --strict`、`openspec validate --specs --strict` 通过。
- 旧 `call_log.jsonl` 回放冒烟不崩（回放不解析响应文本，预期无差异）。

## 边界

**范围 A**

- 不做向量 / 语义检索（D-11 已否决，不重开）。
- 不做同义词 / 关键词扩展（用户裁定否决：服务级 description 已带关键词候选清单，代理侧再做是重复投资）。
- 不改 `matches` 排序、不改触发文案 `SEARCH_TRIGGER_TEXT`、不新增 settings 键。
- 不改变召回定义（D-30）：目标出现在任一次搜索批次即召回，样品计入；不要求精确命中或排名第一。
- 超量样品上限取 `min(fallback_sample_size, threshold)`；partial 截断取 `fallback_sample_size`。
- 同一个选择器覆盖两个入口；不为 AND / OR 分别设计规则。
- 家族启发式只影响多样性、不影响正确性（`get_fund_nav` 会把 `get_fund` 当家族）。

**范围 B**

- 只读日志、离线运行；不启动代理、不调用上游、不调 LLM。
- 只用 `call-log` 契约字段与 D-39 的 `Keyword hits:` 行；不解析其他响应文案。
- `tools/log_metrics.py` 不进包（黄金律 5）。
- AGENTS.md 只改三处（设计圣经清单一行、第 1 步一句、第 8 步一句，原文见下），不扩写。
- 不替代 B04 测试台；真实日志 delta 只作指示性证据。
- 自动化定时任务本批不做（仓库外机制，用户暂缓）。

## 背景（为什么做）

真实客户端日志 `call_log.jsonl`（2026-12-02 复盘旧快照：168 次 search / 469 次 invoke / 34 轮）复盘：

| 指标 | 数字 | 含义 |
|---|---|---|
| 搜索分支分布 | matches 90（54%）/ partial 65（39%）/ over_threshold 9（5%）/ signpost 4（2%） | 硬失败 13 次 ≈ 7.7% |
| over_threshold 关键词 | 单词 `基金` ×6、`fund` ×1、`基金 列表`、`列 股票` | 7/9 是单词；宽泛词被拒绝后模型只能猜词 |
| 连续重搜段 | 46 段（长度 2 占 27），45/46 以 invoke 结束 | 没卡死，但多付往返 |
| partial 多关键词 | 56 次，可判定真截断 5 次（带 `Keyword hits:` 行的 D-39 时代），**有词命中但零条露面 1 次**（`基金净值=3 / 历史=24`，10 条全是历史） | 两词同分=1，退化为位置序 |
| 反馈报告（旧快照） | 5 条：4 hit / 1 re_searched / 0 miss | 模型自认首搜基本够用，代价是重搜 |

两条根因：① AND 超量时**拒绝返回任何条目**，模型看不到目录词表；② OR 兜底截断时**按命中词数排序在两词场景失效**（全体命中 1 个词），位置序决定谁露面。

一个流程缺口：每批只验证「代码按计划改了」，几乎没有机制验证「代理变得更好用了」；效果回看散落在各批“待用户执行”项里，本对话已手写三次一次性脚本分析日志，定义只活在聊天里。范围 B 补这个闭环。

## 范围 A：样品选择器

### 记号

对候选行 `r` 与归一化关键词列表 `K`（输入顺序、去重、casefold）：

- `hit_set(r)` = `{k ∈ K : k in r.raw_line.casefold()}`（与现有匹配口径一致）。
- `field_score(r)` = Σ<sub>k ∈ hit_set(r)</sub> w(k, r)；w 取该关键词命中的最高字段权重：`name` 4 / `title` 3 / `description` 2 / 仅 schema、annotations 或其它 1。
- `family(r)` = `(server, "_".join(name.split("_")[:2]))`；`name` 无 `_` 时用整个 `name`。渲染为 `server__prefix`（如 `fleet_gen__region_east`）。
- `L` = 样品上限：over_threshold 为 `min(fallback_sample_size, threshold)`，partial 截断为 `fallback_sample_size`。

### 两个入口

| | over_threshold | partial 截断 |
|---|---|---|
| 触发 | `len(AND) > threshold`（不变） | AND=0 且整串 OR 命中总数 > `L` |
| 候选集 | AND 全集 | 整串 OR 命中池（`scored`） |
| 命中集特点 | 全部 = `K`，层与关键词轮转自动退化为家族轮转 | 各不相同，层与关键词轮转真正起作用 |
| `L` | `min(fallback_sample_size, threshold)` | `fallback_sample_size` |
| `kind` / `total_matches` | 不变 / AND 总数 | 不变 / OR 总数 |
| `tools`（日志 `targets`、`shown_by`） | 装样品（原先恒空） | 装样品（形状不变，选法变） |
| 补充池 | 不走（不变） | 整串池 ≥ `L` 时为 0 条（不变） |

### 算法（覆盖预取 + 分层轮转，全部确定性）

```
0. 覆盖预取：每个有候选且尚未被已选行覆盖的关键词，保底取 1 条
   （最佳 = 层大 → 字段分高 → (server, line_no)）；一条 {A,B} 行同时覆盖 A 和 B；
   保底行占名额，输出时放回自己所在层的开头；关键词数 > L 时按输入顺序取到 L 为止
1. 按 |hit_set| 分层，层大的先
2. 层内按关键词输入顺序轮流，每轮每个词各取 1 条：
3.   该词的候选里，优先「命中该词的已露面行尚未出现的家族」
     （over_threshold 所有行命中所有词，此定义自然退化为整层家族轮转）
4.     同为新鲜 / 同为旧家族 → field_score 高的先
5.       同分 → (server, line_no)
   取满 L 停；一轮没进展 → 下一层
输出：每层 = 该层保底行（按关键词顺序）+ 该层轮取行；层大的在前
```

算法伪代码（可读性优先；实际实现先对候选行预计算 `hit_set` / `field_score` 查表，避免重复扫描）：

```python
def select_sample(rows, keywords, limit):
    shown = []

    def seen_families(k):                      # 只看命中当前词的已露面行
        return {family(r) for r in shown if k in hit_set(r)}

    def best(cands):                           # 层降 → 分降 → 位置
        return min(cands, key=lambda r: (-len(hit_set(r)), -field_score(r), r.server, r.line_no))

    reserved = []                              # 0) 覆盖预取
    for k in keywords:
        if len(shown) >= limit:
            break
        cands = [r for r in rows if k in hit_set(r)]
        if cands and not any(k in hit_set(r) for r in shown):
            pick = best(cands)
            reserved.append(pick)
            shown.append(pick)

    picks = {}                                 # 层 → 本层按轮取到的行
    for layer in sorted({len(hit_set(r)) for r in rows}, reverse=True):
        pool = sorted(
            (r for r in rows if len(hit_set(r)) == layer and r not in reserved),
            key=lambda r: (-field_score(r), r.server, r.line_no),
        )
        while pool and len(shown) < limit:
            progressed = False
            for k in keywords:
                if len(shown) >= limit:
                    break
                cands = [r for r in pool if k in hit_set(r)]
                if not cands:
                    continue
                seen = seen_families(k)
                pick = ([r for r in cands if family(r) not in seen] or cands)[0]
                pool.remove(pick)
                shown.append(pick)
                picks.setdefault(layer, []).append(pick)
                progressed = True
            if not progressed:
                break

    layers = sorted(picks.keys() | {len(hit_set(r)) for r in reserved}, reverse=True)
    return [
        r
        for layer in layers
        for r in [x for x in reserved if len(hit_set(x)) == layer] + picks.get(layer, [])
    ]
```

### 响应文本

**over_threshold**（替换现有拒绝文本）：

```
Too many matches: {T} tools match [{kw}] (threshold: {threshold}). Showing {S} of {T} — a sample, not the full set.
Narrow the search: add more keywords, or include a connected service name to scope the search.
Families: {server__family} ×{n}, {server__family} ×{n}, ...
```

- 后接 S 条完整条目（复用 `_render_tool`，含参数行）。
- `Families` 行按家族计数降序、名字升序，最多 8 个；超出加 `, ...`；计数基于 AND 全集（不是样品）。
- 因 `L ≤ threshold < T`，`S < T` 恒成立，“not the full set” 恒可写。
- 不加 `Keyword hits` 行（D-39 口径不变）。
- `kind` 仍为 `over_threshold`，`total_matches` 仍为 AND 总数，日志 `outcome.branch` / `outcome.hits` 不变。

**partial 截断**（仅 `len(scored) > L` 时换头部，其余不动）：

```
Partial match: no tool matched all keywords [{kw}]. Showing {S} of {T} tools matching at least one keyword, spread across keywords (best first).
Keyword hits: {k}={n}, ...
```

- 未截断 partial 的头部与条目逐字节不变（日志里 51/56 的 partial 不受影响）。
- 截断时补充池为 0 条（`remaining = L - len(shown) = 0`），不出现 `plus N loose fragment matches`。

### 走例

1. `基金` 命中 62，`L=10`：单层单词 → 覆盖预取 1 条 + 家族轮转 9 条 → 覆盖 10 个家族。
2. `基金净值 / 历史`，3 + 24，`L=10`：两词轮转 → 3 条 `基金净值` 全露面 + 7 条 `历史`。
3. 同层 基金 10 家族 / 净值 5 家族，`L=10`：逐轮交替 → 基金 5 + 净值 5；净值不会零条，也不会等基金轮完才开始。
4. 跨词共享家族：历史取了 `fund_nav_history` 后，净值第一轮仍取其最佳行 `fund_nav_latest`（同家族），第二轮起才换家族。
5. 三词 A/B 12 条双层行 + C 3 条单层行，`L=10`：覆盖预取给 C 保底 1 条 → 9 条 {A,B} + 1 条 {C}（排最后），C 不饥饿。
6. 三词、部分行命中两词且各词都有强层行：层 2 先按关键词轮转，取不满 `L` 才下层 1。
7. `fallback_sample_size ≥ threshold`（如 e2e B 区 threshold=3、4 条命中）：`L=3`，`S=3 < T=4`，文案自洽。

### 不变量与边界

- `matches`、未截断 partial、signpost、empty_keywords 逐字节不变。
- 同一查询两次结果逐字相同；不依赖 set 迭代顺序（家族 / 层显式排序）。
- 跨层保底：`L ≥ 关键词数` 时，每个有候选的关键词至少露面 1 条（覆盖预取保证）。
- 关键词数 > `L`：按输入顺序，排前面的词先拿名额（现实 `L=10`、词 ≤5）。
- 单一家族 / 无下划线名：家族轮转退化，仍确定。
- 性能：参考实现先对候选行一次性预计算 `hit_set` 与 `field_score`，后续查表（避免 O(|K|²·|rows|) 重复扫描）；只格式化 `L` 条；1000 工具 <200ms 预算保留。

## 范围 B：效果账本

指标词表、基线、样本门槛、巡检清单与追加行 schema 的唯一来源是 `docs/design/metrics.md`（本批新建）。本批交付：

1. `tools/log_metrics.py`：CLI `--log` / `--since` / `--until` / `--baseline-before` / `--append [PATH]` / `--json`；按 `instance` 分组，`reported` 报告关窗 + 空闲 600s 分段（与回放卡片同源）；输出基线 vs 当前对比表；追加一行固定 schema（缺省 `<日志同目录>/call_log.metrics.jsonl`）。
2. `tests/unit/test_log_metrics.py`：合成日志逐指标锁定——每个指标一正一反、窗口过滤、legacy 回退、空日志、`--append` 行格式与缺省路径、键排序。
3. `docs/design/metrics.md` 第一行基线（第 8 步首跑工具写入；以首跑输出为准，日志在复盘后仍有增长，旧数字只作对照）。
4. AGENTS.md 三处流程纪律（原文见下）。

提醒批遗留的 5 轮验收并入 `report_coverage`（反馈实例内含 search/invoke 的轮次中，reported 报告占比 ≥80%），不再单独记一项。

### AGENTS.md 改动原文

设计圣经清单追加一行：

```
- 效果账本（指标词表、基线行、每批回看目标）：`docs/design/metrics.md`
```

第 1 步「落盘设计圣经」末尾追加：

```
每批须在 metrics.md 登记回看指标名与目标值（含 1~2 个控制指标）；指标名只能取自词表，新指标先进词表再使用。
```

第 8 步「翻台账」末尾追加：

```
跑 `uv run python tools/log_metrics.py --log <路径> --baseline-before <部署时间>` 对比基线行；样本达门槛则回写 delta 到 roadmap 记录，未达则登记/更新 O 项（触发条件 = 日志到货）；按 metrics.md 巡检清单巡检新日志，候选问题登记 O 项。
```

## 影响面

### 代码

- `src/grep_mcp_tools/search.py`：`search()` 的 over_threshold 分支改为 `select_sample(and_hits, …)`；partial 在 `len(scored) > L` 时用选择器替换 `scored[:L]`；新增 `select_sample` / `field_score` / `family`（模块内私有）；`_over_threshold_response` 装样品、新头部、Families 行；`_render_partial` 加 `spread: bool`。
- `src/grep_mcp_tools/server.py` / `config.py` / `feedback.py` / `calllog.py`：不动（已核实 `_search_fields` / `_track_search` 从 `response.tools` / `response.loose_tools` 取值，样品装进去后日志 `targets` 与 `shown_by` 自动跟上）。
- `tools/log_metrics.py`：新增，不进包。
- `tests/e2e/probe.py:106` 注释：「触发超量路径」→「触发超量样品路径」（演示值不变）。

### 测试

**翻转**（锁旧行为）：

- `tests/e2e/test_b_search.py:253-255` 拒绝文案 → 样品头部（threshold=3、`L=3` → `Showing 3 of 4`）。
- `tests/e2e/test_f_scale.py:135-161` 「正文不含任何 target」→「恰好 `L` 条 target」+ `<200ms`（1000 个 `region_<id>_report` → 每个前缀一家）。
- `tests/unit/test_search_performance.py:46-54` `tools == ()` → `L` 条。
- `tests/unit/test_search_presentation.py:239-256` 「不含 params」→ 含 `L` 条完整条目。
- `tests/unit/test_search_selection.py:31-34`、`tests/unit/test_copy_no_fixtures.py:53-61` 文案子串。

**必须仍绿**：`test_search_keyword_hits.py:128`（超量无 `Keyword hits` 行）、`test_search_split_recall.py:197`（超量不走拆词池）、`test_search_description.py`（触发文案不变）。

**新增** `tests/unit/test_search_sample_selector.py`：分层 / 关键词轮转 / 家族轮转 / 字段分 / 位置兜底 / 两次结果逐字相同 / 无下划线名 / 单家族 / 封顶 `min(N, threshold)` / 未截断 partial 与改前逐字一致的快照 / Families 行格式（最多 8、省略号）/ 同层多词按轮交替（基金 10 家族 + 净值 5 家族 → 5+5）/ 跨词共享家族不压低最佳行 / 跨层词保底 1 条。另加三条输出不变量：① 输出顺序「层降序，保底行在本层开头」（用例 5 断言 9 条 {A,B} 在前、{C} 在最后）；② 一条 {A,B} 行同时覆盖 A/B 时输出无重复、S 正确；③ 预取 `best()` 层优先于字段分（层 2 低分行胜过层 1 高分行）。
`tests/unit/test_feedback_wiring.py` 加一条：从超量样品 invoke 时 `shown_by` 链回该 search。

**范围 B** `tests/unit/test_log_metrics.py`：见上。

### 契约与文档

| 位置 | 改动 |
|---|---|
| `openspec/specs/tool-search/spec.md` | MODIFIED「AND 优先与超量拒绝」→「AND 优先与超量样品」；MODIFIED「OR 兜底与排序定死」加截断时的选择器；MODIFIED「结果格式」超量场景；MODIFIED「性能预算」；ADDED「样品选择器」 |
| `openspec/specs/call-log/spec.md` | `targets` 说明补「超量分支为样品」+ 1 个场景（形状不变） |
| `openspec/specs/log-metrics/spec.md`（新 capability） | 指标词表与定义；只依赖 call-log 契约字段 + D-39 行；窗口切分；输出与追加格式；零 LLM、不进包 |
| `docs/design/architecture.md` | 读路径示意、settings 表 `threshold` / `fallback_sample_size`、匹配语义、拆词层、新增「样品选择器」条、性能预算、召回口径、日志节指针 |
| `docs/design/decisions.md` | 新增 **D-41 样品选择器**、**D-42 效果账本**；D-03 / D-04 / D-30 / D-34 / D-36 修订注 |
| `docs/design/vision.md` | token 账补超量样品体积；成功画面注明真实日志侧由 metrics.md 承接；召回条注明样品计入 |
| `docs/design/roadmap.md` | 标题「四个账本」、登记 B12 行 + 指针、O-12、已关闭项加注、记录区 |
| `docs/design/batches/B04-agent-harness.md` | 记录区加注：开放条款未触发；t3 设计前提变化、旧基线不可比 |
| `docs/design/batches/B03-e2e-matrix.md` | F 区措辞：拒绝路径 → 超量样品路径 |
| `README.md` / `CHANGELOG.md` | settings 表、行为表、Unreleased 条目（实施阶段） |
| `AGENTS.md` | 三处流程纪律（原文见上） |

## 工作流（仓库 9 步，连续执行）

1. 落盘设计圣经（本文件 + `metrics.md` + 台账/架构/愿景/B04/B03/AGENTS）。
2. reviewer 审核设计圣经（以变更前为基线；第一层逐条修复 + 同类扫描）。
3. `/opsx-propose` `b12-sample-and-metrics`：proposal / specs delta（tool-search 4 MODIFIED + 1 ADDED；call-log 1 MODIFIED；新 capability log-metrics）/ design / tasks。
4. reviewer 审核 change 制品（对照设计圣经）。
5. `/opsx-apply`（TDD，两组）：
   - A 组：先写 `test_search_sample_selector.py` 与翻转断言跑红 → 改 `search.py` 跑绿 → e2e 断言。
   - B 组：先写 `test_log_metrics.py` 跑红 → 写 `tools/log_metrics.py` 跑绿 → 对真实 `call_log.jsonl` 冒烟一次。
   - 文档：README / CHANGELOG / probe 注释 / `metrics.md` 基线行占位。
6. reviewer 审核代码：两份独立简报并发（A：`search.py` + 其测试；B：`tools/log_metrics.py` + 其测试），互不掺和；附测试输出尾部。
7. `/opsx-archive`（主 specs 同步，`openspec validate --specs --strict` 预期 10/10）。
8. 翻台账：roadmap 行翻 ✅、指针清空、记录区、已关闭项加注、批次文档状态头、architecture 契约标注、vision 实测回写；首跑 `log_metrics.py` 写入 `metrics.md` 第一行基线；按巡检清单过一遍当前日志，候选问题带锚点写入「首批线索」或登记 O 项；**提醒批遗留的 5 轮验收并入 `report_coverage`**；O-12 触发条件写死「部署后新日志到货 → 跑工具，按 metrics.md 各指标样本门槛判定，达标项回写、未达项登记」。
9. 提交并推送。

## 验证

- `pytest tests/unit -q` 全绿（含两组新测试）；`pytest tests/e2e -n 4` 全绿且 ≤150s（D-28）。
- F 区 1000 工具超量样品 <200ms（`REJECT_BUDGET_SECONDS=0.2` 保留）。
- `log_metrics.py` 对真实 `call_log.jsonl` 冒烟：输出与人工复盘口径一致（关键锚点：168 搜、68/168 搜后即调、13/168 硬失败、D-39 时代 5 次可判定截断中 1 次饥饿）；日志在复盘后仍有增长，以工具首跑输出回写 `metrics.md` 基线，不要求与旧快照逐字相等。
- 巡检清单首跑：按 `metrics.md` 十二项过一遍，候选问题清单（首批线索 ≥5 条）带锚点写入。
- `openspec validate b12-sample-and-metrics --strict`、`openspec validate --specs --strict` 10/10。
- 变异检查：选择器回退纯位置序 → 关键词 / 家族轮转用例必红；封顶去掉 → B 区用例必红；去掉覆盖预取 → 跨层保底与共享行无重复用例必红；家族作用域改回整层 → 共享家族用例必红；输出顺序改成 `shown` 顺序 → 顺序用例必红；预取只看字段分 → 层优先用例必红；层内轮转改成顺序填满 → 轮转用例红；轮转期家族作用域改全局 → 家族按词用例红；`Families` 去 8 个上限或去名字序 → 格式用例红；指标透明调用 / 超量分母 / `is_error` / 反馈门槛 / 基线表格 / 无时区时间戳 / 非 UTF-8 各改错一处 → 对应用例红。
- 旧 `call_log.jsonl` 回放冒烟不崩（回放不解析响应文本）。

## 风险与回看

- **样品诱发错调**：模型从样品里挑“看着像”的直接 invoke，B04 严格判分算选择失败。头部已写明“不是全集”；部署后用 `over_threshold_invoke_rate` 配 `never_shown_invoke_rate`、`wrong_tool_rate` 一起看。
- **B04 基线不可比**：a 臂行为变了，t3「report 44 命中逼出收窄回路」的设计前提变化（样品可能直接把目标送到）；旧数字只作历史，不与新跑结果对比。`tests/agent/judge.py` 的 `_recall_hit` 按返回文本独立行判召回，样品行天然计入，代码不改。
- **家族启发式**：`get_fund_nav` 会把 `get_fund` 当家族；只影响多样性、不影响正确性，D-41 注明。
- **真实日志不是受控实验**：任务组合、用户自己改的提示词（Cherry Studio 手写规则）都是混淆变量；delta 指示性，受控结论仍靠测试台，且只在搜索机制类批次重跑一次。
- **自报字段有偏**：`usefulness` 等只看趋势。
- **归档耦合**：工具拖后腿会挡住功能归档。工具约 200 行、无外部依赖；真出问题则范围 B 降级为「只交指标词表 + metrics.md + 手工命令」先归档，工具留 O 项。
- **AGENTS.md 是用户流程文件**：只改上文列出的三处，不扩写。

**部署后回看线**（O-12）：硬失败不再是判据（超量分支改变语义）；主看 `over_threshold_invoke_rate` >0、重搜链双降、`keyword_starvation` 归零、`search_to_invoke_rate` 升；控制 `signpost_rate` / `invoke_error_rate` / `never_shown_invoke_rate` / `wrong_tool_rate` 不升。按 `metrics.md` 各指标自身分母判定样本门槛（搜索率 ≥30 搜、over_threshold ≥10、可判定截断 partial ≥5、报告 ≥10、invoke ≥30 等），未达门槛只报数字。

## 关联

- 前置批次：B02（搜索读路径）/ B09（拆词补充层）/ B03（F 区性能预算）/ B06 + B10（调用日志与轮次上报）。
- 关联决策：D-03 / D-04 / D-11 / D-30 / D-34 / D-36 / D-39 / D-40；本批新增 D-41 / D-42。
- 证据：`call_log.jsonl`（2026-12-02 复盘）；`tools/feedback_replay.py`（轮次卡片）。

## 记录

- 2026-12-02 落盘（用户裁定）：范围 A 选择器与范围 B 效果账本合并为同一批；用户已确认 `min(fallback_sample_size, threshold)` 封顶、覆盖预取、家族新鲜度按「命中当前词的已露面行」计算；automation 暂缓。
- 2026-12-02 实施：`search.py` 新增 `_select_sample`（预计算 `hit_set`/`field_score`）并接线两入口；`tools/log_metrics.py` 复用 `feedback_replay` 切轮。TDD 红绿与变异检查通过（输出层序、覆盖预取、预取层优先、回退纯位置序、指标分母各自可红）。单测 480 passed；`test_b_search` + `test_f_scale` 26 passed。真实日志首跑：168 搜 / 471 调 / 39 轮（卡片口径）、`search_to_invoke_rate` 68/168=40.5%、`hard_fail_rate` 13/168=7.7%、重搜链 45 段/长链 42.2%、可判定截断 5 次/饥饿 1 次；日志在人工复盘后仍有增长，第 8 步以首跑输出回写 `metrics.md` 基线。
- 2026-12-02 代码审核修复：基线表格解包 `{before, after}` 显示当前值与差值；无时区时间参数按本机时区补全；坏行加载改为容错解码并跳过非对象行；单词 partial 不计入 `keyword_starvation_skipped`（词表同步注明）；补层内轮转、轮转期家族按词、`Families` 计数/名字/8 个上限、透明调用、超量分母、`is_error`、反馈门槛、基线表格、无时区时间戳、非 UTF-8 等会红的用例。真实日志 `keyword_starvation_skipped` 由 60 校正为 51（65 次 partial 中 9 次单词）。
- 2026-12-02 代码审核复核：补 report 在重搜链透明的断言、缺 `args.keywords` 仍走响应校验的用例、`ts` 不可解析的 call 计坏行并跳过的用例（三处均已对旧实现跑红）；全部单测 493 passed。
