# B13 tool-choice-sufficiency —— 调对判定与逐工具评价

> 状态：✅ 已归档 2026-12-03（change `b13-tool-choice-sufficiency`；主 specs 已同步）
> 形态：地基批
> change 名：`b13-tool-choice-sufficiency`

## 验收画面

用户在 Cherry Studio 挂两个功能重叠的上游服务（`--feedback` 开启）正常使用。日志里每份报告多一层"逐工具评价"：模型对每个调过的工具说一句，它是把想要的信息给全了、只给了一部分、还是没给出来。翻页、多只代码分几次调，按同一个工具评一次。

隔一段时间跑离线工具，不用口述背景就能回答：

- 最先调的工具里，多少评了"全"（调对）；多少评了"部分 / 没有"（没调够）。
- 每次换工具，是因为前一个给了数据但任务要的是另一种信息，还是前一个没给出来必须补。
- 整轮只调一个工具的比例，以及其中空手收场的次数。
- 有多少调过的工具漏了评价。

确定性验收：

- `uv run pytest` 全绿；`uv run pytest tests/e2e -n 4` 全绿且 ≤150s（D-28）。
- `--feedback` 的报告记录带 `feedback.unrated_targets`（有效报告恒写，全评为 `[]`）；invalid 记录不带该键。
- `tools/log_metrics.py` 对真实 `call_log.jsonl` 首跑的 5 个新指标与本文「指标与口径」基线列一致。
- `tools/feedback_replay.py` 对真实日志出全卡片，除新增行与既有 invoke 行尾的 `result=` 字段外逐字不变。
- `openspec validate b13-tool-choice-sufficiency --strict`、`openspec validate --specs --strict` 通过。
- 默认关零变化：`tools/list` 恰三工具、三工具 description 与响应逐字不变、不建文件。

## 边界

- 不加新的报告字段（并列新字段会让模型回答两遍同一个问题，已否决）。
- 不改三工具签名、不改默认关的任何可见行为、不新增 settings 键。
- 不因漏评判无效或打回；只在核对块里记录漏了哪些。
- 代理侧不解析上游响应内容（"空结果"识别只住 `tools/`，按上游返回形状启发式）。
- 不做人工标注界面、实时分析、趋势图、定时任务。
- 不改 B04 判分器与 D-30 映射列；本批是模型自评 + 代理核对，不是判分器。
- 用户消息原文等敏感字段纪律不变（仅 `--feedback`、本地日志、gitignore）。

## 背景（为什么做）

代理新挂了第二个服务，两个服务功能大量重叠。关注点从"有没有调到能拿数据的工具"转为"有没有调到对的工具"。用户的真值定义：最先调的工具把想要的信息给全了就是调对；没给全（给 0 也算）就得换别的工具去拿同一种信息，前面那个工具算没调够。同一工具为了翻页再调不属于这种情况——第一次选中它时就已经调对了。

现有 `call_log.jsonl`（471 次 invoke / 38 个有调用的轮次 / 6 份有效报告）按这个定义手算：

| 看什么 | 数字 | 含义 |
|---|---|---|
| 整轮只调一个工具、至少一次拿到数据 | 9 / 38 = 23.7% | 按定义调对，日志自己能判 |
| 整轮换过工具 | 29 轮，共 168 次切换 | 需要知道"为什么换" |
| └ 前一次返回空或报错后换 | 22 次 | 能确定是没调够 |
| └ 前一次有数据后换 | 146 次 | "各要一种信息"还是"数据不对所以补"，现在判不了 |
| 同一工具紧接着再调 | 265 次（26 次紧跟空/错） | 翻页、多只代码分批，或改参数重试 |
| 成功但空数据（`code:0, data:[]`） | 42 次 invoke | `is_error=false`，`invoke_error_rate` 看不见；空结果也带 364~3797 字字段说明，不能靠长度判断 |
| `tool_verdicts` 填写情况 | 6 份报告里 4 份填了、2 份没填；18 个调过的工具里 6 个没评（33%） | 描述里写的是可选 |
| 跨服务切换 | 4 次（新服务共 6 次 invoke，全在 2026-12-02） | 样本太薄，尚无跨服务选错的证据 |

现有 `tool_verdicts`（`useful` / `empty` / `error` / `wrong_tool`）语义最接近，但缺两样：没有"给了一部分"这一档；没说同一工具多次调用怎么算。另有一类情况代理客观上看不见：调了拿到了数据、但数据不是想要的——只能模型回答。

## 契约（实施要点）

### 判定规则

| 轮内情况 | 判定 | 证据 |
|---|---|---|
| 整轮只调过一个工具，且它至少一次 invoke 结果为 `data`（全空 / 全错 = 空手，不算） | 调对 | 日志（客观） |
| 最先调用的工具评 `useful` | 调对 | 模型自报 |
| 换工具时，前一个工具评 `partial` / `empty` / `error` / `wrong_tool` | 前一个没调够，后一个在补 | 模型自报 |
| 换工具时，前一次 invoke 结果为空或错 | 没调够 | 日志（客观，启发式）；与上一行交叉验证 |
| 同工具紧接着再调 | 不算切换。前一次有数据 = 翻页/分批；前一次空/错 = 改参数重试（参数问题，单独看） | 日志（客观，启发式） |
| 最先调用的工具没有评价 | 判不了，计入漏评 | 代理核对块 |

"最先调用"与"换工具"都按 distinct target 算：同一服务的两个工具之间换、与跨服务换，一视同仁。

### 逐工具评价（`tool_verdicts` 扩档）

**枚举**：`useful` / `partial` / `empty` / `error` / `wrong_tool`（新增 `partial`）。

**粒度**：每个 distinct target 一条，同一工具的所有调用合起来评一次；翻页、多只代码分批不改变评价。

**参数说明原文**（替换 `REPORT_PARAM_DESCRIPTIONS["tool_verdicts"]`；领域中立、过夹具词扫描）：

```
Required whenever you invoked a tool this turn. One entry per distinct tool you
invoked, judged across all its calls together: {target, verdict}. useful = you got
everything you asked this tool for — if the request needed several tools and each
gave its own part, every one of them is useful, and so is a tool that took several
calls (paging, several codes); partial = you asked this tool for something and it
gave only some of that; empty = it returned nothing usable; error = it failed;
wrong_tool = it was not the right tool for the job. Max 30.
```

**工具描述**：`REPORT_DESCRIPTION` 中 `Optionally add per-tool verdicts, friction, issue tags, and a follow-up verdict on the previous turn.` 改为 `Rate every tool you invoked. Optionally add friction, issue tags, and a follow-up verdict on the previous turn.`。首句规则句不动。

**语义**（写死，防误读）：

- `useful` 问的是"我问这个工具要的东西给全了没有"，不是"它占整个任务多大一块"。一个意图本身需要三个工具、各给一块信息时，三个都评 `useful`。
- `partial` 只用于：问这个工具要某样东西，它只给了一部分、剩下给不了。
- 同工具参数填错返回空、改参数后拿齐：该工具整体仍评 `useful`；参数问题另走客观诊断。
- 已有 6 份报告里的 11 个 `useful` 是按旧说明（只列了枚举，未定义 `useful`）打的，属旧口径。

**校验**（`validate_report`）：

- `partial` 为合法值；条目缺 `target` / `verdict` 不在枚举 / 类型错 → 仍判 invalid（既有规则不变）。
- 调过的工具没有评价条目 → **不产生 issue**，报告有效。这是"描述层必填、校验层不强制"字段，规格里单列这个类别。
- 评了但本轮没调过的 target → 不处理（`args.tool_verdicts` 原样可见）。
- 同一 target 出现多条评价 → 报告仍有效；离线工具按 distinct target 聚合、取最后一条（`tool_verdict_dist` / `wrong_tool_rate` 分母按 distinct target 计）。
- 列表上限 30 不变；超 30 条截断并记 `truncated`（已知边界：单轮 distinct target >30 时，被截掉的评价会显示为漏评）。

### 核对块 `unrated_targets`

`link_report` 在有效报告的 `feedback` 块新增 `unrated_targets: [str]`：窗口内 invoke 过的 distinct target 中没有评价条目的，按首次被调用顺序排列；全评了为 `[]`；恒写。invalid 记录的块仍只有 `{round_status, issues}`。

样例（一轮两次 invoke、只评了一个）：

```json
{"feedback": {"round_start_seq": 101, "searches": [101],
  "invokes": [{"seq": 102, "target": "svc__a", "claimed": true},
              {"seq": 104, "target": "svc__b", "claimed": true}],
  "status_calls": [], "unverified_claims": [], "unclaimed_invokes": [],
  "round_status": "reported", "truncated": [], "unrated_targets": ["svc__b"]}}
```

### 离线回放（`tools/feedback_replay.py`）

- verdict 白名单改为从 `grep_mcp_tools.feedback.VERDICTS` 导入（现在脚本硬编码四值）。
- 调用时间线的 invoke 行追加 `result=empty|error|data|unknown`。
- 卡片新增行（reported 与 unreported 都出客观部分）：
  - `tool verdicts: A=useful (3 calls) | B=partial (1 call) | C=(unrated, 2 calls)`
  - `first tool: A=useful → hit` / `→ miss` / `(unrated)`；未上报轮只写 `first tool: A`（无评价）。
  - `switches:` 每次换工具一行，形如 `A→B after data (model: useful → another piece)`、`B→C after empty (model: partial → filling a gap)`、跨服务标 `[cross-service]`；未上报轮只写客观部分。
  - 同工具连调压成一行：`A ×5 (4 after data, 1 retry after empty)`。
  - 漏评非空时 `unrated tools: C, D`。
  - 自报与日志打架时标 `[self-report disagrees with log]`：模型给 A 评 `useful`，但 A 在本轮**没有任何一次** invoke 结果为 `data`（全空 / 全错 / unknown）。翻页末页为空再换工具不触发（此前某次拿到过数据即可）。
- 汇总新增：一张独立的按 distinct target 的 verdict 表（含 `partial` 与 `unrated`），既有 per-tool 表不动；`first tool` 计数；换工具原因分布（前一次有数据/空错 × 模型: 另一块/补齐/漏评 × 同服务/跨服务）；漏评率一行。
- **漏评取用规则**（回放与指标工具共用）：记录带 `feedback.unrated_targets` 键时直接用；旧记录没有该键时，用 `feedback.invokes` 的 target 减 `args.tool_verdicts` 的 target 离线补算。
- 旧日志输出只增不改：原有行的既有文本不变，仅在既有 invoke 行尾追加 `result=` 字段；其余新增内容为新行。

### 指标与口径（先登记进 `metrics.md` 词表，再使用）

新增组「选择充分性」，5 行：

| 名 | 组 | 定义 | 依赖字段 | 基线（2026-12-03 手算，首跑回写） | 角色 |
|---|---|---|---|---|---|
| `single_tool_round_share` | 选择充分性（客观） | 有 invoke 的轮次中，整轮只有一个 distinct target 且至少一次 invoke 结果为 `data` 的占比 | `tool` / `args.target` / `is_error` / `response` / `response_chars` | 9/38 = 23.7% | 观察（软判据：不降） |
| `invoke_next_dist` | 选择充分性（客观） | 每个 invoke 的"下一条 invoke"分布：`end` / `same_after_data` / `same_after_miss` / `same_after_unknown` / `switch_after_data` / `switch_after_miss` / `switch_after_unknown`（`miss` = `empty` ∪ `error`） | 同上 | end 38 / same 239+26+0 / switch 146+22+0 | 观察（软判据：`switch_after_miss` 不升） |
| `first_tool_useful_rate` | 选择充分性（自报） | reported 且含 invoke 的轮中，最先调用的 target 评 `useful` 的占比；最先工具漏评计入分母、算未命中（沿用"无下一条算未命中"约定） | `args.tool_verdicts` / `feedback.invokes` | 3/5 = 60%（另 2 轮漏评；旧口径） | 观察（软判据：升；受漏评率混淆） |
| `tool_verdict_dist` | 选择充分性（自报） | reported 报告的 `tool_verdicts` 按值计数，另加 `unrated`（各报告 `unrated_targets` 条数之和） | `args.tool_verdicts` / `feedback.unrated_targets` | useful 11 / partial 0 / empty 1 / error 0 / wrong_tool 0 / unrated 6 | 趋势；非 useful 应降 |
| `unrated_target_rate` | 选择充分性（诊断） | reported 轮内调用过的 distinct target 中无评价的占比 | `feedback.unrated_targets` / `feedback.invokes` | 6/18 = 33.3%（旧口径：描述写的是可选） | **诊断：≤20%** |

- `wrong_tool_rate` 定义不变（分母"有 verdict 的 target 数"按 distinct target 计，自然包含 `partial`）。
- 回看登记：目标 = `unrated_target_rate` ≤20%（报告 ≥10 份）；控制 = `report_coverage` 不降、`invoke_error_rate` 不该动。其余四项观察，首跑定基线；软判据（**不作达标判定**）：`single_tool_round_share` 不降、`switch_after_miss` 不升、`first_tool_useful_rate` 升。
- 样本门槛：客观两项 → 有 invoke 的轮次 ≥20；自报与诊断三项 → 报告数 ≥10。

**轮内 invoke 序列**：轮次按卡片口径（reported / unreported 且含调用）；取轮内按 `seq` 排序的 invoke，search / status / report 透明（不切断、不计入）。"下一条 invoke" = 序列中的下一个，没有则 `end`。target 相同为 `same`、不同为 `switch`。

**invoke 结果分类**（启发式，只住 `tools/`）：

```
is_error = true                          → error
response 为空串                           → unknown
response_chars > len(response)           → data     # 日志截断（>4000），体积即证据
JSON 解析失败 / 顶层不是对象                → unknown
顶层 "data" 存在且 ∈ {[], null, {}}       → empty
data 为对象且 list/rows/items/records
  任一存在且为空                           → empty
data.totalCount == 0 或顶层 totalCount == 0 → empty
其余                                      → data
```

已知误判面：返回体超过 4000 字且 `data` 为空（靠超长字段说明撑大）会被判成 `data`；基线日志上 `unknown` 为 0，截断且 `data` 为空的情况未出现。上游若不返回 `data` 键，响应会整体落 `data` 而 `*_after_unknown` 保持 0，需对照卡片抽查。

## 测试（TDD）

- `tests/unit/test_feedback_report.py`：`partial` 被接受且原样保留；`partial` 条目类型错仍 invalid；参数说明含 `Required whenever`、`every one of them is useful`、`gave only some of that` 三个关键短语（后两条锁住"多工具各给一块 = 全"的口径）。
- `tests/unit/test_feedback_window.py`：`unrated_targets`——全评为 `[]`；漏评按首次调用顺序、去重；评了没调过的 target 被忽略；同工具调两次评一次不算漏评；窗口无 invoke 为 `[]`。
- `tests/unit/test_feedback_wiring.py`：有效报告记录的 `feedback` 含 `unrated_targets`（列表）；invalid 记录的块不含该键。
- `tests/unit/test_feedback_replay.py`：新增独立的 verdict 表含 `partial` / `unrated`，既有 per-tool 表逐字不变；卡片 first tool（hit / miss / unrated）、未上报只出客观行、switches（含 `[cross-service]`）、连调、漏评、打架标记与反例、`result=` 后缀、旧日志补算、汇总漏评率；`tests/unit/test_invoke_results.py`：分类九种情形与漏评取用两分支。
- `tests/unit/test_log_metrics.py`：5 个指标各一正一反；结果分类九种情形（`data:[]`、截断、非 JSON、空串、顶层非对象、`is_error`、嵌套空列表、`totalCount=0`、有数据）；两次 invoke 中间夹 search 仍算相邻；无 invoke 的轮不进分母；单工具轮三种（全空不计入、末次为空但此前有数据计入、仅一次调用且有数据计入）；同 target 多条评价取最后一条；漏评取用规则两分支；`wrong_tool_rate` 分母含 `partial` 且按 distinct target 计。
- `tests/e2e/test_g_feedback.py`：既有报告里加一条 `partial` 评价，断言 `reported` 记录的 `feedback.unrated_targets` 为 `[]`。不新增拉起进程。
- `tests/unit/test_readme_feedback.py`：README 写明 `partial` 与"调过工具即必填、漏评不打回"。

## 挂点与改动面

| 文件 | 改动 |
|---|---|
| `src/grep_mcp_tools/feedback.py` | `VERDICTS` 加 `partial`；`REPORT_PARAM_DESCRIPTIONS["tool_verdicts"]` 与 `REPORT_DESCRIPTION` 换文案；`link_report` 加 `unrated_targets` |
| `src/grep_mcp_tools/server.py` | 不动（`_handle_report` 原样透传 `link_report` 结果） |
| `src/grep_mcp_tools/calllog.py` | 不动 |
| `tools/invoke_results.py` | 新增共享模块：invoke 结果分类与漏评取用规则（只住 `tools/`、不进包） |
| `tools/feedback_replay.py` | verdict 白名单改导入；`result=` 标注；卡片/汇总新增；漏评取用与分类从共享模块导入 |
| `tools/log_metrics.py` | `METRIC_ORDER` 加 5；轮内序列纯函数；分类与漏评取用从共享模块导入；计算与诊断 |
| `docs/design/metrics.md` | 口径两小节、词表 +5、回看登记 +B13、固定项 7 扩写、首批线索 +1、样本门槛 +2、局限 +1 |
| `docs/design/decisions.md` | 新增 D-43；D-40 / D-32 修订注 |
| `docs/design/architecture.md` | 核对块字段加 `unrated_targets`；工具签名段指向 B13 修订 |
| `docs/design/roadmap.md` | 登记 B13 行 + 指针；O-13；记录区 |
| `docs/design/batches/B10-round-feedback.md` | 状态头指针：verdict 契约自 B13 起修订 |
| `README.md` / `CHANGELOG.md` | 字段表与 Unreleased 条目 |
| `openspec/specs/round-feedback/spec.md` | MODIFIED「上报入参的可选字段」；MODIFIED「轮次窗口与调用链接」；ADDED「选择充分性回放」 |
| `openspec/specs/log-metrics/spec.md` | ADDED「选择充分性指标定义」；MODIFIED「上一轮与错调」 |

不动：`search.py`、`index.py`、`health.py`、`config.py`、`__main__.py`、`tests/agent/`、settings 键表、默认面 stdout。

## 依赖与关联

- 前置：B10（轮次反馈上报）/ B12（效果账本与离线指标工具）。
- 关联决策：D-43（本批新增）、D-40 / D-32 修订；D-30（判分词表，不参与本批判定）。
- 开放项：O-13（本批效果回看）新登记；O-09（观测者效应）结论需在新数据上复看；O-11（补报不可区分）不受影响；O-03（换工具原因分布，跨服务 × 另要一块/补齐）是本批"换工具原因"指标的直接输入，本批只提供观测、不裁决。
- 与 B04 关系：测试台判分按任务期望工具给结论；本批是"模型自评 + 代理核对"，词表经 D-30 映射列对齐但语义不同，回放表头已注明。

## 记录

- 2026-12-03 落盘（用户裁定）：关注点由"调到能拿数据的工具"转为"调到对的工具"；两个上游服务功能重叠。真值定义 = 最先调的工具把想要的信息给全即调对；没给全（含给 0）须换别的工具补，前一个算没调够；同工具翻页再调不算切换（调对与否在第一次选中时已定）。改法：`tool_verdicts` 加 `partial`、`useful` 改"给全"、按 distinct target 聚合、描述层必填但漏评不判无效（`unrated_targets` 记录，报告 ≥10 份后漏评 >20% 再议打回）；新增 5 个选择充分性指标；空结果识别只住离线工具。已否决：并列新增充分性字段、必填打回、按次评价、代理侧解析上游响应。
- 2026-12-03 归档与审核回写：change 归档为 `2026-12-03-b13-tool-choice-sufficiency`，主 specs `--strict` 10/10（为严格校验把两条超出 500 字符的 MODIFIED 拆成四条，语义不变）。实施与验证见 roadmap 同日记录；代码 reviewer 第一层 7 条全部修复并做变异检查，第二层按分流处理。回放对真实日志只增不改（848 行旧卡片、61 行旧汇总逐字保留）。同工具连调行按用户批准示例（`A ×5 (4 after data, 1 retry after empty)`）维持"段内每条调用自身结果"计数，代码加注释与汇总 `invoke_next_dist` 的"前一条"分桶区分。
