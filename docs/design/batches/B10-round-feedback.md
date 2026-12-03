# B10 round-feedback —— 轮次反馈上报

> 状态：✅ 已归档 2026-12-01（实施与审核记录见归档 change；真实客户端证据 2026-12-01 到货：3 条 `reported`）；2026-12-02 两次归档后校准批已并入（① 指路句独立成段、`client` 读 `_meta` + `session.handshake`、入口工具假阳性剔除、回放 `no_failure`；② 命中率校准：握手 `instructions`、指路句改「写最终回复之前」、search 全分支尾句）
> 形态：地基批
> 2026-12-03 注：`tool_verdicts` 契约由 B13/D-43 修订（增 `partial`、`useful` 改「给全」、按 distinct target 聚合、描述层必填但漏评不判无效、核对块增 `unrated_targets`）；本文件其余内容为 B10 当时口径。

## 验收画面

用户在 Cherry Studio 挂载代理（stdio，args 加 `--feedback`），做一轮真实对话。日志里这一轮的调用序列末尾多出一条 `report_mcp_usage` 记录：用户原话、模型写的意图/背景/自评/每个工具的 verdict，加代理的核对块（这一轮钉到了哪几次 search/invoke、声称的 target 是否都对得上）。跑 `uv run python tools/feedback_replay.py call_log.jsonl` 得到每轮一张卡片和一张汇总表，无需任何口述背景即可回答：用户要什么 → 搜了什么 → 给了什么 → 用了什么、每个工具出了什么 → 模型自认成没成 → 下一轮用户认不认。

不开启 `--feedback` 时行为与现状完全一致：`tools/list` 仍是三个工具、三工具 description 一字不变、不建文件、stderr 无新增。

确定性验收：

- `uv run pytest` 全绿（新增单测 + G 区 e2e 反馈变体）
- 默认关：e2e 断言 `tools/list` 恰为三工具、search/invoke description 不含指路句
- 开启：e2e 拉起代理（`--feedback` 单独给出，隐含开启调用日志到缺省路径），`tools/list` 四工具；search → invoke → report 后逐行解析 JSONL，断言 `feedback` 块各字段、`shown_by`、`loose_targets`、`client`、`startup.feedback=true`
- 校验：无效报告返回纠正文案、记录落盘 `round_status=invalid`、窗口不关；重报后接管同一窗口且 `round_status=reported`
- 窗口：空窗口 → `orphan`；只含 status 调用 → `orphan`；空闲间隔超 10 分钟截断
- 写盘失败 fail-soft：单测注入不可写目标，报告调用仍返回 `Report recorded.`、stderr 一行
- 真实客户端一轮对话的日志作交付证据（同 B06 验收方式）

## 边界

- 不做实时分析、不做人工标注界面（分析是离线脚本的事；人工修正是文本文件）
- 对话原文**只进 `user_message` 一项**（用户最新消息）；模型回答、历史消息不进日志；人工修正仍只存摘要
- 不改三工具签名、不改 settings 键表、不改 stdout；10 分钟间隔是代码常量
- 不验证 `prev_round_verdict`（模型判断，无法核对）、不验证 `irrelevant_targets`、不验证 `tool_verdicts`（仅 `used_targets` 参与核对）
- 不记录上一轮回答的摘要（用户的新消息通常已含纠错内容；字段越多遵守率越低）
- 观测者效应本批不验（登记 O-09，真实数据到货再比）
- `tools/` 离线脚本不进 wheel/sdist（黄金律 5 与 sdist 白名单不受影响）
- 不轮转、不脱敏：报告含用户消息原文与意图摘要，敏感级同 invoke params，仅限测试/诊断开启
- 遵守率不设硬门槛：先测 `unreported` / `orphan` / `invalid` 占比，超过两成再议加码
- 模型中途上报（工具没用完就报）→ 离线可见（同段内两条 reported），不特殊处理
- `shown` / `shown_by` v1 不设上限（离线只取最近 N 条展示）
- e2e 新增进程若顶破 150s 线 → 并入既有 G 区进程（D-28 预算不变）

## 背景（为什么做）

`call_log.jsonl`（B06）只记调用侧事实——搜了什么词、给了哪些 target、调了什么、错了没。它记不到三样东西：① **用户意图与上下文背景**（只能从关键词反推）；② **搜索结果好不好用**（批次给了 30 个 target、模型用了 1 个，是排得好还是噪音大；某个工具调下去是有数据还是空结果）；③ **任务结果**（这轮做成了没、用户认不认）。

后果在账上：M2 选择差"不可由单臂、无标签日志判定"，O-03（跨服务只读探索判分）自 2026-11-06 挂着等真实客户端标签；B08/B09/D-39 三次"看日志→改机制"的复盘每次都是人肉算（被调工具 363/363 曾出现在批次里——仓库里没有脚本）。

结构事实：MCP `tools/call` 只带工具名 + 参数（`_meta` 客户端只放进度令牌）。对话在客户端里，**代理永远看不到用户说了什么**。意图、结果必须由代理之外的某一方提供。模型是唯一同时知道「轮次边界、用户意图、搜索批次有没有用、每个工具调下去的结果如何」的一方——用户通常看不到批次，反而判不了第三件；Cherry Studio 每次调用重新握手（本地日志快照 628 条 session / 63 进程，截至 2026-12-01），代理自己也切不出轮次。软肋是"最终结果"只能自评——用 `prev_round_verdict`（下一轮报告回看上一轮）零人工补上。

**设计原则（用户裁定）**：日志的最终消费者是 AI 分析方，字段取舍以"上限内信息够不够用"为准，不按"给人看、省着点"收。

## 契约（实施要点）

### 开关与注册

argv 新增 `--feedback`（store_true，默认关）。开启时：

- 隐含开启调用日志：若未给 `--call-log`，按缺省路径（config 同目录 `call_log.jsonl`）；若给了，沿用该路径
- stderr 多一行 `feedback enabled: report_mcp_usage`（在 `call log enabled` 之后）
- `ProxyServer` 构造时注册第四个工具 `report_mcp_usage`，并在 `search_mcp_tool` / `invoke_this_tool` 的 description 以独立段落各加一句指路（2026-12-02 校准修订）；命中率校准批（2026-12-02）追加握手 `instructions` 与 `search_mcp_tool` 响应尾句
- 开关在进程生命周期内静态，不触发 `list_changed`

不复用 `--call-log` 的理由：今天开着 `--call-log` 的人升级后不能悄悄多出一个工具、行为变了却不知情。

### 上报工具 `report_mcp_usage`

description 草案（英文、领域中立、不用夹具示例——D-13/D-18 约束；`test_copy_no_fixtures.py` 会扫）：

```
Report how the MCP tools worked in this turn. Call ONCE per assistant turn, after
you have finished using search_mcp_tool / invoke_this_tool and BEFORE writing your
final answer; skip it in turns where you used neither. Quote the user's latest
message verbatim and copy used_targets exactly from the targets you invoked. The
report goes to a local diagnostic log; it is not shown to the user and does not
change any result.
```

（该草案已被命中率校准批 ② 取代：首句改「写最终回复之前」规则句、跳过条款降为句尾括注；现行口径见 D-40 修订段）

指路句（开关开启时以独立段落注入：`invoke_this_tool` 在工具说明之后、`search_mcp_tool` 在触发文案之后且服务清单之前；2026-12-02 校准修订；命中率校准批同日改口径如下）：

```
Before you write your final reply in any turn where you called search_mcp_tool or invoke_this_tool, call report_mcp_usage once.
```

（原文为 `After you finish using tools for this user turn, call report_mcp_usage once to describe what the user needed and how the search and calls went.` 见本文件「记录」与 D-40 修订段）

### 握手 `instructions` 与 search 响应尾句（命中率校准批，2026-12-02）

`--feedback` 开启时 `MCPServer(instructions=...)` 下发以下静态文案（`initialize` / `server/discover` 握手返回；默认关不下发；其他客户端可能忽略，靠 description 与 search 尾句兜底；正文以指路句原文嵌入，前后各接一句上下文/补充）：

```
This proxy runs with usage feedback enabled. Before you write your final reply in any turn where you called search_mcp_tool or invoke_this_tool, call report_mcp_usage once. This still applies when you used other tools in between (for example python, file parsing or web search) or when the tools turned out not to help. The report takes the user's latest message, a short intent, and how the turn went.
```

`search_mcp_tool` 的每条响应（全部分支）末尾以独立段落附同一指路句；调用日志 `response` 如实记录含尾句的文本。`invoke_this_tool` 响应不变（黄金律 1）。

入参（签名里全部可选 + 宽松类型；必填与枚举在代理内部校验——SDK 严格类型拒绝的调用根本不进日志，标签丢了还看不见，B06 已知盲区）：

| 参数 | 签名类型 | 必填 | 给模型看的说明 |
|---|---|---|---|
| `user_message` | `str` | **是** | The user's latest message in this turn, quoted verbatim. Max 2000 chars. |
| `intent` | `str` | **是** | What the user asked for, in one or two sentences, in the user's language. Max 400 chars. |
| `used_targets` | `list[str]` | **是**（可为空） | Upstream targets (server__tool) you invoked via invoke_this_tool this turn, copied exactly. Empty if you only searched. Max 30. Do not list the proxy's own tools (search_mcp_tool, invoke_this_tool, check_mcp_status, report_mcp_usage).（2026-12-02 校准修订） |
| `outcome` | `str` | **是** | Enum: `done` = request fully answered using tool results; `partial` = partly answered; `failed` = tool use did not produce what was needed; `no_tool_needed` = the tools turned out unnecessary for this request. This is your own assessment. |
| `usefulness` | `str` | **是** | Enum: `hit` = the first search already contained a tool you used; `re_searched` = you had to search again with different keywords before finding one; `miss` = no suitable tool found. |
| `tool_verdicts` | `list[dict]` | 否 | One entry per invoked tool: `{"target": "<server__tool>", "verdict": "useful" \| "empty" \| "error" \| "wrong_tool"}` — did it return usable data, nothing useful, an error, or turn out to be the wrong tool for the job. Max 30. |
| `friction` | `str` | 否 | What, if anything, made using the tools harder than it should have been — wording, missing information, errors, too many irrelevant results. Max 800 chars. |
| `context` | `str` | 否 | Background a reviewer needs to understand the request: domain, constraints, what was tried before. Max 800 chars. |
| `issue_tags` | `list[str]` | 否 | Enum, multiple: `vocab_gap` (your keywords did not match the tool wording) / `param_confusion` (unclear or wrongly guessed arguments) / `desc_unclear` (tool or service description misleading) / `upstream_error` (upstream failed) / `tool_useless` (the tool exists but does not do what is needed) / `entry_tool_blind_spot` (a prerequisite tool such as a name-to-code lookup was never offered) / `other`. |
| `irrelevant_targets` | `list[str]` | 否 | Targets in the search results that were clearly irrelevant to the request (noise). Max 30. |
| `topic` | `str` | 否 | A short label for the conversation topic, kept the same across turns of one conversation. Max 40 chars. |
| `is_followup` | `bool` | 否 | True if this turn continues an earlier turn of the same conversation. |
| `prev_round_verdict` | `str` | 否 | Enum: `ok` / `wrong` / `n/a`. If is_followup: judging from the user's latest message, was the previous turn's answer accepted (ok) or rejected or corrected (wrong)? |
| `model` | `str` | 否 | Your model name, if you know it. Max 100 chars. |
| `notes` | `str` | 否 | Anything else worth recording. Max 800 chars. |

返回值：有效 → 固定 `Report recorded.`；无效 → `Report rejected: <issues 分号分隔>. Call report_mcp_usage again with these fixed.`（每条 issue 的回显值截 100 字符；报告记录的 `response` 上限 2000 字符）。不给任何评价或建议（黄金律 1 只约束上游内容透传，这里是代理自己的工具，一句纠正是合法的）。写盘失败 fail-soft、仍返回 `Report recorded.`、stderr 一行（B06 纪律）。

### 触发与轮次定义

- 触发：本轮调过 `search_mcp_tool` 或 `invoke_this_tool` **任一**（含只搜不调）→ 工具用完、写最终回答前上报一次；只调 `check_mcp_status` 不算
- 轮次 = 同一进程实例内 [上一条 `round_status=reported` 的报告记录， 本条报告记录]；窗口内所有代理调用（含 status 调用，作为上下文）都属于这一轮。「有效报告」= 通过校验且 `round_status=reported` 的报告；orphan（校验通过但窗口无 search/invoke）与 invalid（校验未通过）都不关闭窗口
- 无报告的轮次：离线按空闲间隔切分，标 `unreported`
- 时序事实：模型一轮里工具调用必须在最终文本之前，所以报告里的 `outcome` 是"准备写回答时"的自评；真正的裁决由下一轮的 `prev_round_verdict` 带回，离线脚本把它挂到上一轮卡片上

### 校验规则（代理内部，纯函数）

`validate_report(args) -> (normalized, issues, truncated)`：

| 情形 | 处理 | 记录 |
|---|---|---|
| 必填项（`user_message` / `intent` / `used_targets` / `outcome` / `usefulness`）缺失 | issue `missing: <field>` | `round_status=invalid` |
| 必填文本为空白串（`user_message` / `intent` 去空白后为空） | 同缺失：issue `missing: <field>`（空原话等于丢掉意图真值） | `invalid` |
| `outcome` / `usefulness` / `prev_round_verdict` 不在枚举 | issue `bad enum: <field>=<value>` | `invalid` |
| `issue_tags` 含未知值 | issue `unknown tag: <value>`，原值保留 | `invalid` |
| `tool_verdicts` 非列表、条目缺 `target`、`verdict` 不在枚举 | issue `bad tool_verdicts: <index>` | `invalid` |
| 类型错（如 `used_targets` 不是字符串列表） | issue `bad type: <field>` | `invalid` |
| `user_message` 超 2000、`intent` 超 400、`context`/`friction`/`notes` 超 800、`topic` 超 40、`model` 超 100（字符） | 源头截到上限 | `truncated: ["<field>"]`，**不** invalid |
| `used_targets` / `irrelevant_targets` / `tool_verdicts` 超 30 条 | 截到 30 | `truncated`，不 invalid |
| 有任一 issue | 返回纠正文案；**窗口不关**（`last_valid_report_seq` 不动），重报接管同一窗口 | 记录只落 `issues`，不做链接 |

各文本字段与列表条数由代理在源头执行上限；整条 `args` 另受 20000 截断兜底（报告记录专用，D-32 修订），不与三工具的 8000 共用。

### 核对窗口（代理内存，仅开关开启时维护）

状态（每进程实例一份，`asyncio.Lock` 内操作，与 `CallLog` 同锁序）：

```
history:  deque[CallEvent]        # 每次 search/invoke/status 调用一条
                                     # {seq, tool, target?, end_ts, duration_ms, is_error}
shown:    dict[target, list[{search_seq, loose}]]   # 本进程内曾出现在哪些批次
last_valid_report_seq: int | None
```

- search 记录落盘时：对 `targets` 每项追加到 `shown[target]`（`loose` = 该项 ∈ `loose_targets`）
- invoke 记录落盘时：`shown_by = shown.get(target, [])` 的快照（调用时刻之前；本进程内）
- report 到达：

```
issues = validate_report(args)
if issues: 落 invalid 记录; 返回纠正文案; 窗口不动; 结束

window = []
for ev in reversed(history):
    if last_valid_report_seq is not None and ev.seq < last_valid_report_seq: break
    if window and idle_gap(window[0], ev) > GAP: break       # 空闲间隔 = 后者开始 − 前者结束
    window.prepend(ev)                                        # 开始 = end_ts − duration_ms
invokes  = [ev in window if ev.tool == invoke]
claimed  = set(used_targets)
entry_tool_shaped = {t in claimed if is_entry_tool_claim(t)}   # 代理自身工具名，可带服务名前缀
feedback = {
  round_start_seq: window[0].seq if window else None,
  searches:        [ev.seq for search in window],
  invokes:         [{seq, target, claimed: target in claimed}],
  status_calls:    [ev.seq for status in window],
  unverified_claims: sorted((claimed − {ev.target}) − entry_tool_shaped),  # claimed 原样；只影响本字段（2026-12-02 校准修订）
  unclaimed_invokes: [ev.seq for ev in invokes if ev.target not in claimed],
  round_status:    "reported" if window 含 ≥1 search/invoke else "orphan",
  truncated:       [...],
}
落 report 记录（args=normalized, feedback=feedback, args_limit=20000）
if round_status == "reported": last_valid_report_seq = 本记录 seq
history 裁剪到 window 起点（更早的不再需要）
返回 "Report recorded."
```

- `GAP = 10 分钟`，模块常量 `FEEDBACK_GAP_SECONDS`；离线脚本可命令行覆盖
- 空窗口或只含 status → `orphan`（内容照样落盘）
- 重复报告：各自关闭各自窗口；第二条若窗口为空即 `orphan`，无需特殊处理
- 进程重启：状态清零（接受）
- 并发：search/invoke 的日志写入与 tracker 喂入在同一把反馈锁内完成（`--feedback` 开启时），`CallLog.call()` 返回写入的 `seq`——避免报告在两者之间插入造成 seq 真空带
- `shown` / `shown_by` v1 不设上限；离线只取最近 N 条展示

### 日志契约（D-32 加日期修订：只增不改旧字段）

| 记录 | 新字段 | 说明 |
|---|---|---|
| `startup` | `feedback: bool` | 开关状态，日志自描述 |
| `session` | `client: {name, version} \| null`；`handshake: "initialize" \| "server/discover"` | `client` 旧代取 `params.clientInfo`、新代取 `params._meta["io.modelcontextprotocol/clientInfo"]`，取不到记 null；`handshake` 恒写（2026-12-02 校准修订） |
| `call`(search) | `loose_targets: [str]` | 批次里 `[loose]` 补充条目（`targets` 已含它们；并列新字段，旧解析不断） |
| `call`(invoke) | `shown_by: [{seq, loose}]` | 调用时刻之前本进程内该 target 出现过的 search 记录 |
| `call`(report) | `feedback: {...}` | 核对块；`args` = 校验归一化后的报告（原始未归一化的唯一例外） |
| `call`(report, invalid) | `feedback: {round_status: "invalid", issues: [...]}` | 校验未通过的记录；`args` = 原始收到的参数、`is_error=false`、`error_kind=null`、`response` = 纠正文案；不推进窗口 |

报告记录的 `args` 截断上限 = 20000（常量 `REPORT_ARGS_LIMIT`，`args_chars` 恒写截断前总长）；三工具仍为 8000。

样例记录（一轮内两次搜索两次调用）：

```json
{"seq":105,"kind":"call","ts":"2026-12-05T14:02:19.517+08:00","tool":"report_mcp_usage",
 "args":{"user_message":"帮我看看 110011 这只基金现在都配了哪些行业，前十大重仓股是啥",
         "intent":"查询基金 110011 的行业配置和前十大重仓股","used_targets":["market__fund_industry","market__fund_holdings"],
         "outcome":"done","usefulness":"re_searched",
         "tool_verdicts":[{"target":"market__fund_industry","verdict":"useful"},
                          {"target":"market__fund_holdings","verdict":"useful"}],
         "friction":"搜\"行业配置\"没结果，改成\"行业\"才出来；说明里没写参数 type 要传代码",
         "issue_tags":["vocab_gap","param_confusion"],"topic":"基金 110011 持仓查询",
         "is_followup":false,"prev_round_verdict":"n/a","model":"<self-reported>"},
 "args_chars":689,"duration_ms":3,"is_error":false,"error_kind":null,
 "response_chars":16,"response":"Report recorded.",
 "feedback":{"round_start_seq":101,"searches":[101,103],
   "invokes":[{"seq":102,"target":"market__fund_industry","claimed":true},
              {"seq":104,"target":"market__fund_holdings","claimed":true}],
   "status_calls":[],"unverified_claims":[],"unclaimed_invokes":[],
   "round_status":"reported","truncated":[]}}
```

分析映射（验收与离线脚本共用口径）：

| 预期行为 / 分析问题 | 日志证据 |
|---|---|
| 报告钉得住 | `feedback.unverified_claims` / `unclaimed_invokes` 皆空 |
| 搜到的用上了 | `invokes[].claimed=true` 且 target ∈ 同轮 `searches` 的 `targets` |
| 搜索批次有用 | `usefulness` 分布；`miss` 轮次的 `args.keywords` → 词汇失配清单 |
| 某个工具好不好用 | `tool_verdicts` 按 target 聚合；`empty` 多 → 结合 invoke `args` 看是参数问题还是上游问题；`error` 与 invoke 记录 `is_error` 交叉核对 |
| 代理哪里难用 | `friction` 原文 + `issue_tags` |
| 入口工具盲区（O-05） | `shown_by=[]` 的 invoke（从未给出就直调）+ `issue_tags` 含 `entry_tool_blind_spot` |
| 拆词补充层价值（D-36） | `shown_by[].loose=true` 且被 claimed 的比例 |
| 上报通道可信度 | `reported` / `unreported` / `orphan` / `invalid` 占比 |
| 意图真值 | `user_message` 原文 vs 模型写的 `intent` |
| 任务真的成了 | 下一轮 `prev_round_verdict=wrong` 的比例（挂到上一轮，可对照 `user_message` 里的纠错原文） |

### 人工修正旁挂文件

`call_log.annotations.jsonl`（与日志同目录，用户手写），一行一条：

```json
{"startup_seq": 0, "seq": 105, "outcome": "partial", "usefulness": "re_searched",
 "issue_tags": ["vocab_gap", "desc_unclear"], "note": "第二个工具其实没用上，模型高估了"}
```

- 键 = `startup_seq` + `seq`（`startup` 记录的 `seq` 在文件内唯一标识进程实例；pid 会被复用）。**B11 起改为 `(instance, seq)`**（实测 65 个 startup `seq` 全为 0，原键必然撞车；旧记录由回放编 `legacy:N`），见 B11 批次文档。
- 只存修正值/摘要，不存对话原文；字段可只写要改的
- 离线脚本 `--annotations PATH` 时合并：卡片同时显示模型原报与人工修正，汇总分别计数
- 加入 `.gitignore`

### 离线脚本 `tools/feedback_replay.py`

开发侧脚本，不进 wheel/sdist。`uv run python tools/feedback_replay.py <log.jsonl>... [--gap-minutes 10] [--out DIR] [--annotations PATH]`

轮次切分：按 `startup` 记录分进程实例 → 进程内按 `seq` 扫 call 记录；**B11 起优先按 `instance` 分组，无 `instance` 的旧记录回退到 `startup` 分界并编 `legacy:N`**，见 B11 批次文档；`round_status=reported` 的 report 关闭一轮（起点取 `feedback.round_start_seq`；invalid/orphan 不关闭）；未关闭的调用按空闲间隔（`--gap-minutes`，默认 10）成段、标 `unreported`；`orphan` / `invalid` 记录单独成卡。`is_followup=true` 的相邻轮在卡片上标"承接上一轮"；`prev_round_verdict` 挂到上一轮；`topic` 相同的轮次另出一张"按话题"索引（不改变切分）。

轮次卡片（Markdown，每轮一卡）：时间范围、`client`、`topic`、`user_message` 原文、调用时间线（工具 / 关键词 / 分支 / 批次 target 数 / `shown_by` / 错误）、`used_targets` 与 `tool_verdicts`、`usefulness` / `outcome` / `issue_tags`、`friction` / `notes` 原文、核对标记、上一轮裁决、人工修正（如有）。

汇总表：

| 指标 | 口径 |
|---|---|
| 轮数与占比 | `reported` / `unreported` / `orphan` / `invalid` |
| `unverified` 率 | `unverified_claims` 或 `unclaimed_invokes` 非空的 reported 轮 / reported 轮 |
| `usefulness`、`outcome` 分布 | reported 轮计数（人工修正另列） |
| `issue_tags` 直方图 | reported 轮 |
| 按工具 verdict 表 | 每个 target 的 `useful` / `empty` / `error` / `wrong_tool` 计数；并列该 target 在 invoke 记录里 `is_error=true` 的次数作交叉列 |
| miss 关键词清单 | `usefulness=miss` 轮次里全部 search 的 `keywords`（去重计数）——直接喂服务说明措辞 |
| D-30 映射列 | 自报推导：`usefulness=miss` → `retrieval_miss`；`hit`/`re_searched` 且 `outcome∈{failed,partial}` → `selection_error`；其余不映射（汇总标签 `no_failure`；2026-12-02 校准修订）。表头注明"自报推导、非判分器结论" |
| loose 采用率 | `shown_by` 含 `loose=true` 且 claimed 的 invoke / 含 loose 的 invoke |
| `friction` / `notes` 归档 | 按 `issue_tags` 分组列出原文（给 AI 分析方直接读） |
| 话题索引 | `topic` → 轮次列表（含不承接却同标签的轮，用于识别交错） |

默认打到 stdout；`--out DIR` 才落盘（卡片 `rounds.md` + 汇总 `summary.md`）。不做趋势图、不跨日志合并轮次。

## 挂点与改动面

| 文件 | 改动 |
|---|---|
| `src/grep_mcp_tools/feedback.py`（新） | 纯函数：`validate_report`、`compute_window`、`link_report`；常量 `FEEDBACK_GAP_SECONDS`、`REPORT_ARGS_LIMIT=20000`、各字段上限、枚举；`REPORT_DESCRIPTION`、各参数 description、`POINTER_TEXT`、`ACK_TEXT` |
| `src/grep_mcp_tools/calllog.py` | `startup(feedback=…)`、`session(client=…, handshake=…)`、`call(..., loose_targets=, shown_by=, feedback=, args_limit=)`；字段策略：`startup.feedback` 恒写（bool）、`session.client` 恒写（取不到 null）、`session.handshake` 恒写（initialize \| server/discover）；`loose_targets` / `shown_by` / `feedback` 块仅 `--feedback` 开启时写（开关关时 call 记录形状与 B06 一致）；`call()` 返回写入的 `seq`（2026-12-02 校准修订） |
| `src/grep_mcp_tools/search.py` | `SearchResponse` 加 `loose_tools: tuple[IndexedTool, ...] = ()`；partial 分支填入（内部签名，非契约）；`render_search_description(..., pointer_text=None)` 在触发文案后独立成段插入指路句（2026-12-02 校准修订） |
| `src/grep_mcp_tools/server.py` | `_FeedbackTracker`（history / shown / last_valid_report_seq）；`ProxyServer(config, …, feedback=False)`：开启时注册 `report_mcp_usage`、指路句经 `render_search_description(pointer_text=)`（search）与以空行分隔后置于末尾（invoke）注入；`_observe` 落盘后把事件喂给 tracker、invoke 记录带 `shown_by`、search 记录带 `loose_targets`、report 记录用 `args_limit=20000` 与 `response_limit=2000`；`_SessionCapture` 从旧代 initialize `params.clientInfo` 或新代 discover `params._meta["io.modelcontextprotocol/clientInfo"]` 取客户端身份、`session` 记录带 `handshake`（2026-12-02 校准修订）；`run_proxy(config, call_log, feedback=False)` 的 startup 记录带 `feedback` |
| `src/grep_mcp_tools/__main__.py` | `--feedback`；开启且无 `--call-log` 时按缺省路径打开日志；stderr 一行 |
| `tools/feedback_replay.py`（新） | 见上 |
| `.gitignore` | `call_log.annotations.jsonl` |
| `README.md` | `--feedback` 用法、报告字段表、隐私警告（**日志含用户消息原文**与意图摘要，敏感级同 invoke params） |
| `CHANGELOG.md` | 新条目 |

不动：`config.py`、`index.py`、`health.py`、`tests/agent/`（开关关 → 测试台四臂零变化）、settings 键表、stdout。

## 测试（TDD）

先写失败测试再实现：

- `tests/unit/test_feedback_report.py`：`validate_report` 全路径——正常（含全部可选字段）；五个必填各自缺失；枚举非法；未知 tag 原值保留 + invalid；`tool_verdicts` 条目缺 `target` / verdict 非法 / 非列表；类型错；各文本字段超长截断 + `truncated`（`user_message` 2000、`intent` 400、`context`/`friction`/`notes` 800、`topic` 40、`model` 100）；三类列表超 30 截断；全可选签名下 SDK 不拒绝缺参（构造 `MCPServer` 注册后 `list_tools` 的 inputSchema 无 `required`）
- `tests/unit/test_feedback_window.py`：`compute_window` / `link_report`——正常多调用；首报无历史 → `orphan`；只含 status → `orphan`；空闲间隔 10 分钟边界（含"长 invoke 不劈轮"：end-to-start 口径）；上一条 reported 报告之前的事件不入窗；invalid 不推进 `last_valid_report_seq`，重报接管同窗；`unverified_claims` / `unclaimed_invokes` 各一例
- `tests/unit/test_calllog.py`（增）：新字段只在非 None 时写入；`client` 取不到记 null；`args_limit=20000` 下 >8000 的 args 不截断而 `args_chars` 正确；旧形状回归
- `tests/unit/test_feedback_wiring.py`：开关关 → 三工具、description 无指路句、tracker 不存在；开关开 → search 记录 `loose_targets`（含 `[loose]` 用例，复用 `cjk_concept` 夹具思路）、invoke 记录 `shown_by` 含 `loose` 标记、report 记录 `feedback` 块；写盘失败仍返回 `Report recorded.`；并发两 session 上报 `seq` 唯一
- `tests/unit/test_cli_feedback.py`：`--feedback` 单独 → 缺省路径开日志 + stderr 两行；`--feedback --call-log PATH` → 沿用 PATH；`--call-log` 单独 → `feedback=False`；不开 → 不建文件
- `tests/unit/test_feedback_replay.py`：用 `importlib` 按路径加载脚本——切分（reported / unreported / orphan / invalid）、`prev_round_verdict` 回挂、miss 关键词清单、按工具 verdict 表（含 `is_error` 交叉列）、D-30 映射、`topic` 索引、`--annotations` 合并
- `tests/unit/test_copy_no_fixtures.py`（增用例：对 `REPORT_DESCRIPTION`、指路句与各参数 description 调 `assert_no_fixture_words`——既有扫描只覆盖搜索文案）

e2e（G 区新增 `tests/e2e/test_g_feedback.py`）：

- 默认关：复用既有变体，断言 `tools/list` 恰三工具（零新增拉起）
- 开启：一条新进程（约 +6~7s，`-n 4` 守 150s 线，D-28）——`tools/list` 四工具且两 description 含指路句；search → invoke → 无效 report → 有效 report，逐行断言 `invalid` 记录在前且窗口未关、`reported` 记录的 `feedback.invokes` 含那条 invoke、`shown_by` 指向那次 search

真实客户端：Cherry Studio 开 `--feedback` 做一轮含两次搜索的对话，日志交回作交付证据（同 B06）。

## 依赖与关联

- 前置：B02（description 注入面 / middleware）、B06（调用日志）；B01–B09 均已归档，`v0.1.0` 已发布
- 关联决策：D-40（本批新增，取代 D-01 的"无第四个工具"）、D-13/D-18（文案约束）、D-30（判分词表）、D-31（开关挂 argv）、D-32（本批修订）、D-36（loose 条目）
- 开放项：O-03（跨服务只读探索判分）等本批真实标签；O-05（入口工具盲区）由 `shown_by` + 标签提供新证据；本批新登记 O-09（观测者效应）
- 与测试台关系：`tests/agent` 判分是"判分器按任务期望工具给结论"；本批是"模型自评 + 代理核对"，词表经 D-30 映射列对齐但语义不同（表头注明）

## 记录

- 2026-12-01 落盘（探索讨论，用户裁定）：登记 B10（地基批，依赖 B02/B06），当前批次指针推进至 B10。新增 D-40（默认三工具；`--feedback` 开启时追加第四个上报工具 `report_mcp_usage`，取代 D-01 的"无第四个工具"；理由 = 轮次边界/意图/搜索有用性/工具级结果只有模型知道；设计原则 = 日志消费者是 AI 分析方，字段以信息够用为准），D-32 修订（`startup.feedback`、`session.client`、search `loose_targets`、invoke `shown_by`、report `feedback` 块、报告 args 上限 20000）。契约：轮次 = 上一条 `round_status=reported` 的报告之后（空闲间隔 10 分钟兜底，orphan/invalid 不关窗）；报告含用户消息原文、工具级 verdict、摩擦描述；旁挂文件存人工修正；离线脚本住 `tools/` 不进包；观测者效应登记 O-09。三工具签名（默认面）、settings 键表、stdout 零污染不变。探索共识细节：Q14=(a) D-30 映射列；C1 只搜不调也上报；C2 旁挂键 = startup seq + 目标 seq；C3 列表≤30、`loose_targets` 并列字段；C4 无效报告不链接、进程重启重置；信息优先修订（A1 用户原话必填、A2 工具级 verdict/摩擦/模型名、A3 上限放宽、A4 话题标签）。
- 2026-12-02 归档后校准（change `b10-feedback-calibration`，用户裁定，不占新 B 号）：真实 Cherry Studio 日志（pid 24208 段，3 条报告）暴露四处缺陷——① 指路句以单个空格拼在 description 末尾，粘进服务清单/工具说明；② `session.client` 对新协议客户端全 null（83 次握手 `protocol=2026-07-28`；新协议身份在 `params._meta["io.modelcontextprotocol/clientInfo"]`，B10 只读旧 initialize）；③ `used_targets` 列入口工具 `search_mcp_tool` 被算成 `unverified_claims` 假阳性；④ 回放残余桶 `unmapped` 把成功轮读成"归不了类"。改法：① 指路句独立成段（invoke 在工具说明后、search 在触发文案后清单前）；② `_client_info` 兼读 `_meta`，`session` 增 `handshake`；③ `unverified_claims` 计算时剔除代理自身工具名（含 `服务名__` 前缀；`claimed` 原样、不影响 `invokes[].claimed` 与 `unclaimed_invokes`），`args.used_targets` 原样落盘，`used_targets` 参数说明明确只列上游 target；④ `unmapped` → `no_failure`。契约句同步 D-40/D-32 修订段、architecture 日志契约、主 specs（`tool-description` / `call-log` / `round-feedback`）。回放验收线：真实日志仅允许两类有意差异（桶名、假阳性卡片行消失），其余逐字一致。已归档为 `openspec/changes/archive/2026-12-02-b10-feedback-calibration/`；实施与验证数字见 roadmap 记录区 2026-12-02 归档条目。
- 2026-12-02 命中率校准批（change `b10-feedback-reminder`，用户裁定，不占新 B 号）：真实日志 4 轮中 2 轮漏报、均靠用户指出补报，推断根因（指路句只在工具描述里，模型离开工具调用链后提醒失效；只搜不调那轮还误以为「调了上游才要报」）与三层改法见 roadmap 记录与 D-40 修订段。本文件对应改动：① 指路句文案改写（见上）；② `report_mcp_usage` 描述首句改规则句、「跳过」条款降为句尾括注；③ `--feedback` 时握手下发 `instructions`（`initialize` / `server/discover`，默认面不下发，正文见上节）；④ `search_mcp_tool` 全分支响应末尾以独立段落附同一指路句、日志 `response` 如实记录，`invoke_this_tool` 响应不动。已归档为 `openspec/changes/archive/2026-12-02-b10-feedback-reminder/`；验证与审核数字见 roadmap 记录区 2026-12-02 归档条目（unit 449、e2e 87 例 142.16s）。
