# round-feedback Specification

## Purpose
让模型在每轮工具使用结束后主动上报用户意图、上下文背景与工具使用体验；代理把报告钉到本进程的真实调用上并核对，为离线分析提供带标签的真实客户端数据。默认关闭，关闭时不改变任何可见行为。

## Requirements

### Requirement: 开关与工具注册

代理 SHALL 接受 argv 参数 `--feedback`（默认关）。开启时 SHALL 隐含开启调用日志（未提供 `--call-log` 时使用缺省路径）、在 stderr 输出 `feedback enabled: report_mcp_usage`（位于 `call log enabled` 行之后），并向 `tools/list` 注册第四个工具 `report_mcp_usage`。关闭时 MUST NOT 注册该工具、MUST NOT 创建日志文件、MUST NOT 改变三工具 description 或任何工具行为。开关在进程生命周期内静态，SHALL NOT 触发 list_changed 通知。

#### Scenario: 默认关闭零变化

- **WHEN** 启动代理时未提供 `--feedback`
- **THEN** `tools/list` 恰为三个工具，不创建日志文件，stderr 不含 `feedback enabled` 行

#### Scenario: 开启注册第四工具

- **WHEN** 以 `--feedback`（未给 `--call-log`）启动
- **THEN** `tools/list` 含 `report_mcp_usage` 共四个工具；config 同目录产生 `call_log.jsonl`；stderr 依次输出 `call log enabled: <path>` 与 `feedback enabled: report_mcp_usage`

#### Scenario: 沿用显式日志路径

- **WHEN** 以 `--feedback --call-log logs/call.jsonl` 启动
- **THEN** 日志写入 config 同目录下的 `logs/call.jsonl`，不另建缺省文件

#### Scenario: 只开调用日志不注册

- **WHEN** 以 `--call-log`（无 `--feedback`）启动
- **THEN** `tools/list` 仍为三个工具

### Requirement: 上报入参的必填字段与宽松签名

`report_mcp_usage` 的入参 SHALL 全部声明为不限类型（如 `Any`）、不设默认必填，协议层 MUST NOT 因缺少字段或类型不符拒绝调用；必填与类型校验全部由代理内部完成。必填字段：`user_message`（用户最新消息原文，≤2000 字符）、`intent`（≤400）、`used_targets`（≤30，可为空）、`outcome`（`done`/`partial`/`failed`/`no_tool_needed`）、`usefulness`（`hit`/`re_searched`/`miss`）。`used_targets` 的参数说明 SHALL 明确其只列上游 `server__tool` target、不列代理自身工具名（`search_mcp_tool` / `invoke_this_tool` / `check_mcp_status` / `report_mcp_usage`）。

#### Scenario: 全部必填有效

- **WHEN** 模型提交全部必填字段且取值合法
- **THEN** 工具返回固定文本 `Report recorded.`

#### Scenario: 只搜不调

- **WHEN** 本轮只调用过 `search_mcp_tool`、未调用任何上游工具
- **THEN** 以 `used_targets: []` 上报仍为有效报告

#### Scenario: 协议层不设必填

- **WHEN** 下游拉取 `tools/list` 查看 `report_mcp_usage` 的 inputSchema
- **THEN** schema 不把任何参数标记为 required

#### Scenario: 类型不符也进入工具

- **WHEN** 下游经协议把 `used_targets` 传成字符串 `"not-a-list"`（而非数组）
- **THEN** 协议层不拒绝该调用，代理判为 invalid 并返回 `Report rejected:` 纠正文案，日志留下 invalid 记录

#### Scenario: 参数说明排除入口工具

- **WHEN** 下游拉取 `tools/list` 查看 `report_mcp_usage` 的 `used_targets` 说明
- **THEN** 说明要求只列上游 `server__tool` target，并明确不列 `search_mcp_tool` / `invoke_this_tool` / `check_mcp_status` / `report_mcp_usage`

### Requirement: 上报入参的可选字段

代理 SHALL 接受以下可选字段并按各自上限校验：`tool_verdicts`（≤30 条，每条 `{target, verdict}`，verdict 取 `useful`/`partial`/`empty`/`error`/`wrong_tool`）、`friction`（≤800）、`context`（≤800）、`issue_tags`（`vocab_gap`/`param_confusion`/`desc_unclear`/`upstream_error`/`tool_useless`/`entry_tool_blind_spot`/`other`）、`irrelevant_targets`（≤30）、`topic`（≤40）、`is_followup`（bool）、`prev_round_verdict`（`ok`/`wrong`/`n/a`）、`model`（≤100）、`notes`（≤800）。

#### Scenario: 可选字段全缺

- **WHEN** 只提交五个必填字段
- **THEN** 报告有效，记录中不出现缺失的可选字段

#### Scenario: 逐工具 verdict

- **WHEN** 一轮调用过两个上游工具并分别给出 `useful` 与 `empty`
- **THEN** `tool_verdicts` 保留两条 `{target, verdict}`，顺序不限

### Requirement: 逐工具评价的聚合与必填程度

`tool_verdicts` SHALL 按 distinct target 聚合：每个本轮调用过的工具一条，同一工具的所有调用合起来评一次，翻页 / 多只代码分批不改变评价。`useful` = 想要从它拿的信息都拿到了（多工具各给一块时每个都算 `useful`）；`partial` = 只给了一部分、剩下给不了；`empty` / `error` / `wrong_tool` 沿用原义。该字段描述层必填、校验层不强制：漏评 MUST NOT 判无效，由 `unrated_targets` 记录；同一 target 多条评价取最后一条。参数说明 SHALL 含 `Required whenever` / `every one of them is useful` / `gave only some of that`，description SHALL 以 `Rate every tool you invoked.` 开头。

#### Scenario: 新增 partial

- **WHEN** 一轮对一个上游工具给出 `verdict: "partial"`
- **THEN** 报告有效且该条 `{target, "partial"}` 原样保留

#### Scenario: 同一工具多次调用评一次

- **WHEN** 一轮对同一 target 先后翻页调用 3 次，`tool_verdicts` 只给它一条 `useful`
- **THEN** 报告有效，该 target 不算漏评；不会因 3 次调用要求 3 条评价

#### Scenario: 漏评不判无效

- **WHEN** 本轮调用过两个上游工具，但 `tool_verdicts` 只评价了其中一个
- **THEN** 报告仍有效（`Report recorded.`），缺失的评价由 `feedback.unrated_targets` 记录

#### Scenario: 参数说明锁住口径

- **WHEN** 下游拉取 `tools/list` 查看 `tool_verdicts` 的参数说明与 `report_mcp_usage` 的 description
- **THEN** 说明含 `Required whenever`、`every one of them is useful`、`gave only some of that`，description 含 `Rate every tool you invoked.`

#### Scenario: verdict 类型错仍无效

- **WHEN** `tool_verdicts` 某条的 `verdict` 是列表（不可哈希）或缺 `target`
- **THEN** 报告判为 invalid，`issues` 含 `bad tool_verdicts: <index>`

### Requirement: 报告校验与重报

校验未通过的调用 SHALL 仍产生一条 call 记录（`round_status=invalid`），MUST NOT 关闭轮次窗口，并 SHALL 返回一句含问题清单的纠正文案供模型重报（每条 issue 的回显值截断至 100 字符）。必填缺失、枚举值非法、类型错误、未知 `issue_tags` 值、`tool_verdicts` 条目非法 SHALL 判为无效；文本字段或列表条数超上限 SHALL 截断并记入 `truncated`，MUST NOT 判为无效。invalid 记录的 `feedback` 块 SHALL 为 `{"round_status": "invalid", "issues": [...]}`（`issues` 为按上述判据生成的字符串列表，形如 `missing: intent` / `bad enum: outcome=x` / `bad type: used_targets`），`args` SHALL 为原始收到的参数。重报的有效报告 SHALL 接管同一窗口。

#### Scenario: 缺必填

- **WHEN** 报告缺少 `intent`
- **THEN** 记录 `round_status=invalid` 且 `feedback.issues` 含 `missing: intent`；工具返回 `Report rejected:` 开头的纠正文案；窗口起点不变

#### Scenario: 未知标签

- **WHEN** `issue_tags` 含 `not-a-tag`
- **THEN** 判为 invalid，`issues` 含未知值，原值在归一化结果中保留

#### Scenario: 超长截断不判无效

- **WHEN** `intent` 写 500 字符
- **THEN** 截断至 400 并记 `truncated: ["intent"]`，报告仍有效

#### Scenario: 重报接管窗口

- **WHEN** 一次 invalid 报告之后，同一轮再提交有效报告
- **THEN** 有效报告 `round_status=reported` 且窗口包含 invalid 之前的调用

### Requirement: 轮次窗口与调用链接

代理 SHALL 以上一条 `round_status=reported` 报告之后、相邻调用空闲间隔 ≤10 分钟确定本轮窗口；窗口含至少一条 search/invoke 时记为 `reported` 并推进起点，否则 `orphan` 不推进。窗口内全部代理调用（含 `check_mcp_status`）归属该轮。`feedback` 块 SHALL 含 `round_start_seq`、`searches`、`invokes`（含 `seq`/`target`/`claimed`）、`status_calls`、`unverified_claims`、`unclaimed_invokes`、`round_status`、`truncated`、`unrated_targets`。`unverified_claims` SHALL 在 `claimed − invoked` 后剔除代理自身工具名（可带 `服务名__` 前缀）；`invokes[].claimed` 与 `unclaimed_invokes` SHALL 仍按原始 `used_targets` 计算。

#### Scenario: 正常链接

- **WHEN** 一轮内依次发生 search、invoke、search、invoke，随后提交声称调用过这两个 target 的报告
- **THEN** `feedback.searches` 含两条 search 的 seq，`invokes` 两条且 `claimed=true`，`unverified_claims` 与 `unclaimed_invokes` 为空，`round_status=reported`，`unrated_targets` 按报告实际评价计算

#### Scenario: 声称未实际调用

- **WHEN** 报告声称调用过某上游 target，但窗口内没有该 target 的 invoke（形如代理自身工具名的条目见下条）
- **THEN** 该 target 进入 `unverified_claims`

#### Scenario: 入口工具不算未验证

- **WHEN** 报告把 `search_mcp_tool` 或 `服务名__search_mcp_tool` 列入 `used_targets`，窗口内没有对应 invoke
- **THEN** 该条目 MUST NOT 进入 `unverified_claims`；`args.used_targets` 中该条目仍保留（不因本规则剔除，仅按既有归一化去首尾空白）

#### Scenario: 实际调用未声称

- **WHEN** 窗口内有 invoke 但报告的 `used_targets` 未列出
- **THEN** 该 invoke 的 seq 进入 `unclaimed_invokes` 且 `claimed=false`

#### Scenario: 空窗口为 orphan

- **WHEN** 报告之前本进程没有任何调用记录
- **THEN** `round_status=orphan`，`round_start_seq` 为 null，窗口起点不推进

#### Scenario: 只有 status 调用也是 orphan

- **WHEN** 报告之前窗口内只有 `check_mcp_status` 调用
- **THEN** `round_status=orphan`，`round_start_seq` 为该 status 调用的 seq，窗口起点不推进

#### Scenario: 重复报告为 orphan

- **WHEN** 同一轮内已有一条 `round_status=reported` 的报告之后没有新调用，又提交一条报告
- **THEN** 第二条记为 `orphan`，不推进窗口起点

#### Scenario: 空闲超时截断窗口

- **WHEN** 相邻调用的空闲间隔超过 10 分钟
- **THEN** 窗口在间隔处截断，更早的调用不计入本轮

#### Scenario: 长调用不劈轮

- **WHEN** 单次 invoke 执行耗时 12 分钟，随后立即提交报告
- **THEN** 该 invoke 仍属于本轮（空闲间隔按调用结束到下一次开始计算）

### Requirement: 漏评目标记录与 invalid 块形状

`unrated_targets` SHALL 为窗口内 invoke 过的 distinct target 中没有 `tool_verdicts` 条目的 target，按首次被调用顺序排列；全评了为 `[]`，有效报告恒写。invalid 记录的 `feedback` 块 SHALL 仍只含 `{round_status, issues}`，不含 `unrated_targets`。

#### Scenario: 漏评目标按首次调用顺序

- **WHEN** 窗口内依次调用 `A`、`B`、`A`（`A` 调两次），报告只评价了 `A`
- **THEN** `unrated_targets` 为 `["B"]`（去重、按首次调用顺序，不重复列 `A`）

#### Scenario: 全评目标为空列表

- **WHEN** 窗口内调用过的每个 distinct target 都有评价条目
- **THEN** `unrated_targets` 为 `[]`，键仍存在

#### Scenario: 评了没调过的目标被忽略

- **WHEN** `tool_verdicts` 含一个未在本轮窗口 invoke 过的 target
- **THEN** 该条目不影响 `unrated_targets`（按实际调用集合计算）

#### Scenario: 无调用的有效报告

- **WHEN** 只搜不调、窗口内没有任何 invoke，报告有效
- **THEN** `unrated_targets` 为 `[]`

#### Scenario: invalid 块形状不变

- **WHEN** 报告判为 invalid
- **THEN** 记录的 `feedback` 块只含 `round_status` 与 `issues`，不含 `unrated_targets`

### Requirement: 报告记录的参数与响应

有效报告的 call 记录 `args` SHALL 为校验归一化后的报告，是「call 记录参数原始未归一化」规则唯一的例外；invalid 报告的 `args` SHALL 为原始收到的参数。报告记录 `args` 截断上限 SHALL 为 20000 字符、`response` 上限 SHALL 为 2000 字符，`args_chars`/`response_chars` SHALL 恒记截断前总长。报告记录 `is_error` SHALL 为 false、`error_kind` SHALL 为 null。写盘失败 SHALL NOT 改变工具返回值。

#### Scenario: 有效报告归一化

- **WHEN** 报告含重复空白与超长字段并校验通过
- **THEN** 记录的 `args` 为归一化后的报告，`truncated` 列出被截断字段

#### Scenario: 无效报告保留原始参数

- **WHEN** 报告因枚举非法被判 invalid
- **THEN** 记录的 `args` 为模型原始提交的参数，`feedback.round_status=invalid`

#### Scenario: 超过三工具上限不截断

- **WHEN** 报告序列化后为 12000 字符（低于 20000、高于三工具的 8000）
- **THEN** 记录 `args` 不截断，`args_chars` 为实际总长

#### Scenario: 写盘失败不影响返回

- **WHEN** 日志在运行中不可写，报告通过校验
- **THEN** 工具仍返回 `Report recorded.`，影响仅为 stderr 一行提示

### Requirement: 离线回放基础契约

仓库内离线脚本 `tools/feedback_replay.py` SHALL 读取一个或多个 `call_log.jsonl`，输出轮次卡片与汇总：默认写 stdout，提供 `--out DIR` 时写 `DIR/rounds.md` 与 `DIR/summary.md`。脚本 MUST 纯读日志、不启动代理、不修改日志，且 MUST NOT 进入 wheel/sdist。汇总的 D-30 映射残余桶标签 SHALL 为 `no_failure`（覆盖 `outcome` 为 `done` 或 `no_tool_needed` 的非失败轮）；回放 SHALL 在读取既有日志时对每张轮次卡片的 `feedback.unverified_claims` 剔除形如代理自身工具名（可带 `服务名__` 前缀）的条目，卡片与汇总同源，且 MUST NOT 改动 `args.used_targets`。

#### Scenario: 默认输出到 stdout

- **WHEN** 运行 `tools/feedback_replay.py call_log.jsonl`
- **THEN** stdout 出现轮次卡片与汇总，日志文件不被修改

#### Scenario: 输出到目录

- **WHEN** 运行时提供 `--out report/`
- **THEN** 生成 `report/rounds.md` 与 `report/summary.md`

#### Scenario: 不进安装包

- **WHEN** 构建 wheel 与 sdist
- **THEN** 两个产物都不含 `tools/feedback_replay.py`

#### Scenario: 残余桶标签为 no_failure

- **WHEN** 回放一条 `usefulness=hit` 且 `outcome=done`（或 `outcome=no_tool_needed`）的报告
- **THEN** 汇总的 D-30 映射列为 `no_failure=<n>`，MUST NOT 出现 `unmapped=`

#### Scenario: 旧日志假阳性在回放中剔除

- **WHEN** 回放含 `feedback.unverified_claims: ["服务名__search_mcp_tool"]` 的改前日志
- **THEN** 该卡片与汇总都不再显示该条未验证声称，`args.used_targets` 内容不变

### Requirement: 人工修正旁挂键

`call_log.annotations.jsonl` SHALL 以 `(instance, seq)` 为键定位卡片：`instance` 取对应 `call` 记录的字段，`seq` 为报告或首条被计入调用的 seq。无 `instance` 的旧记录，回放 SHALL 按所有输入文件按读取顺序拼接后第 N 个无 `instance` 的 `startup` 编 `legacy:N`（1 起；首个 `startup` 之前的记录为 `legacy:0`），并允许 `{"instance": "legacy:N", "seq": ...}` 命中。`legacy:N` MUST NOT 显示在卡片标题上，以保证旧日志回放输出不变。注解行仍用旧 `startup_seq` 键且无 `instance` 时，回放 MUST 输出一行 stderr 提示，MUST NOT 静默丢弃。

#### Scenario: 新记录按实例号命中

- **WHEN** 注解行写 `{"instance": "12345-20261201T141448-a1b2c3", "seq": 3, "note": "..."}`，对应 call 记录带同一 `instance` 与 seq
- **THEN** 该注解合并到对应卡片，汇总分别计数模型原报与人工修正

#### Scenario: 旧记录按 legacy 号命中

- **WHEN** 旧日志无 `instance`，注解行写 `{"instance": "legacy:1", "seq": 3, ...}`
- **THEN** 注解合并到所有输入文件拼接后第一个无 `instance` 的 `startup` 所开分组的对应卡片

#### Scenario: legacy 号不显示

- **WHEN** 回放旧格式日志
- **THEN** 卡片标题不含 `legacy:N`，输出与改动前逐字一致

#### Scenario: 旧键提示

- **WHEN** 注解行只有 `{"startup_seq": 0, "seq": 3, ...}` 而没有 `instance`
- **THEN** 回放向 stderr 输出一行提示，说明该键已改为 `instance`（旧日志用 `legacy:N`），且不应用该注解（不自动映射到 `legacy:N`）

### Requirement: 回放按实例分组与并发标记

回放 SHALL 优先按记录的 `instance` 分组（多进程行交错时仍正确归组），无 `instance` 的记录 SHALL 回退到 `startup` 分界分组；跨实例卡片 SHALL 按实例在拼接输入中首次出现的顺序输出。分组后的切轮逻辑 MUST 保持不变。带 `instance` 的卡片标题 SHALL 显示该实例号；`legacy:N` MUST NOT 显示在卡片标题上。任一调用（含报告记录自身的 `concurrent`）为 `true` 时，卡片 SHALL 标「可疑交错」，汇总 SHALL 计 `suspect_interleave` 卡片数（reported / unreported / orphan / invalid 均可标，仅计数 >0 时渲染）；该标记 MUST NOT 改变轮次切分或报告链接。

#### Scenario: 新日志行交错仍按实例归组

- **WHEN** 两个 `instance` 的 startup/call 记录在同一文件里交错出现
- **THEN** 回放按 `instance` 把各自的调用归入各自分组，不按文件相邻关系误并；卡片按实例首次出现顺序输出

#### Scenario: 新旧混合文件

- **WHEN** 同一文件先有旧格式记录（无 `instance`），后有带 `instance` 的新记录
- **THEN** 旧段按 `startup` 分界成组、新段按实例号成组，两类都能正确成卡

#### Scenario: 旧日志回退分组

- **WHEN** 日志记录都没有 `instance`
- **THEN** 回放按 `startup` 分界分组，切轮结果与 B10 一致

#### Scenario: 新记录卡片显示实例号

- **WHEN** 卡片所属记录带 `instance`
- **THEN** 卡片标题显示该实例号

#### Scenario: 报告记录自身并发也标记

- **WHEN** 报告到达时仍有 invoke 在飞，报告记录的 `concurrent=true`
- **THEN** 该报告所属卡片标「可疑交错」，即使该在飞 invoke 不在本轮窗口内

#### Scenario: 并发轮标可疑交错

- **WHEN** 某轮内至少一条 call 记录 `concurrent=true`
- **THEN** 该轮卡片标「可疑交错」，汇总的 `suspect_interleave` 计数加一，轮次边界不变

#### Scenario: 无并发不渲染标记

- **WHEN** 所有 call 与报告记录的 `concurrent` 均为 false 或字段缺失
- **THEN** 卡片不带「可疑交错」标记，汇总不出现 `suspect_interleave` 行

### Requirement: 握手 instructions 指路信道

`--feedback` 开启时，代理 SHALL 在 `initialize` 与 `server/discover` 两种握手的 `instructions` 字段返回同一段固定的英文代理静态文案；关闭时 MUST NOT 下发（`instructions` 为空）。文案正文 SHALL 只含代理自身文案、不含任何上游内容，并明示「调用过 `search_mcp_tool` 或 `invoke_this_tool` 的轮次须在写最终回复前上报」，覆盖「中间用过其他工具」与「工具没帮上忙」两种情形。是否把它注入 system prompt 由宿主决定；本信道 MUST NOT 改变工具签名、响应或 list_changed 逻辑。

#### Scenario: 开启下发

- **WHEN** 以 `--feedback` 启动后完成握手（任一协议）
- **THEN** 握手结果 `instructions` 为固定文案且非空

#### Scenario: 关闭不下发

- **WHEN** 未以 `--feedback` 启动后完成握手
- **THEN** 握手结果 `instructions` 为空

#### Scenario: 两代协议一致

- **WHEN** 分别以 `initialize` 与 `server/discover` 握手
- **THEN** 两者返回的 `instructions` 文本相同

#### Scenario: 不含上游内容

- **WHEN** 某上游服务返回自己的 `instructions`
- **THEN** 代理下发的 `instructions` 不包含该上游文本

#### Scenario: 正文覆盖两种例外情形

- **WHEN** 检查代理下发的 `instructions` 全文
- **THEN** 明示「中间用过其他工具」与「工具没帮上忙」两种情形下仍须上报

### Requirement: search 响应尾句

`--feedback` 开启时，`search_mcp_tool` 的每条响应（全部分支）SHALL 以空行分隔的独立段落末尾附同一指路句；`invoke_this_tool` 与 `check_mcp_status` 的响应 MUST NOT 被追加任何内容。调用日志中该次 search 的 `response` SHALL 与下发文本逐字一致（含尾句）。关闭时响应与改动前逐字一致。

#### Scenario: 全部分支附尾句

- **WHEN** 以 `--feedback` 启动并分别触发 `matches` / `partial` / `over_threshold` / `signpost` / `empty_keywords` 五个响应分支
- **THEN** 每条响应都以「… + 空行 + 指路句」结尾

#### Scenario: 关闭时响应不变

- **WHEN** 未以 `--feedback` 启动
- **THEN** search 响应不含指路句，与改动前逐字一致

#### Scenario: invoke 与 status 不变

- **WHEN** `--feedback` 开启时调用上游工具或 `check_mcp_status`
- **THEN** 返回内容不含任何追加的指路句

#### Scenario: 日志如实记录

- **WHEN** `--feedback` 开启且调用日志开启，执行一次 search
- **THEN** 该 `call.response` 与模型收到的响应文本逐字相等（含尾句）

### Requirement: 上报工具 description 口径

`report_mcp_usage` 的 description SHALL 以规则句开头：在调用过 `search_mcp_tool` 或 `invoke_this_tool` 的轮次、写最终回复之前调用一次；「未使用这两个工具的轮次无需上报」SHALL 只作为句尾括注出现，不得作为独立的跳过指令。

#### Scenario: 规则句在首句

- **WHEN** 下游拉取 `tools/list` 查看 `report_mcp_usage` 的 description
- **THEN** 首句要求「写最终回复之前调用一次」，并写明触发工具名

#### Scenario: 跳过条款降为括注

- **WHEN** 检查该 description 全文
- **THEN** 「未使用这两个工具时无需上报」出现在句尾括注中，且不存在独立的 `Skip it` 指令句

### Requirement: 选择充分性回放卡片

离线脚本 `tools/feedback_replay.py` SHALL 在既有轮次卡片上增加选择充分性视图：verdict 白名单从 `grep_mcp_tools.feedback.VERDICTS` 导入；invoke 结果分类与 `log-metrics`「选择充分性轮内序列与结果分类」同源。reported 卡片 SHALL 输出逐工具评价、`first tool`、`switches:`、同工具连调压缩、漏评与打架标记；unreported 卡片只输出客观部分，MUST NOT 虚构模型评价。打架标记 SHALL 为：某工具被评 `useful`，但该工具本轮没有任何一次 invoke 结果为 `data`（`empty` / `error` / `unknown` 均算未拿到），与是否换工具无关。

#### Scenario: verdict 表含 partial 与 unrated

- **WHEN** 回放一份报告，其 `tool_verdicts` 含 `useful`、`partial` 与一条漏评
- **THEN** 卡片逐工具评价行显示三者，汇总 verdict 表含 `partial` 与 `unrated` 列

#### Scenario: 最先工具命中

- **WHEN** 一轮最先调用的 target 评 `useful`
- **THEN** 卡片 `first tool` 行为 `→ hit`，汇总 `first tool` 计数加一

#### Scenario: 最先工具漏评算未命中

- **WHEN** 一轮最先调用的 target 没有评价条目
- **THEN** 卡片 `first tool` 行为 `(unrated)`，汇总按未命中计

#### Scenario: 换工具原因

- **WHEN** A 返回数据后换到 B，且模型把 A 评为 `useful`
- **THEN** `switches:` 行显示 `A→B after data` 与 `another piece` 归因，跨服务时标 `[cross-service]`

#### Scenario: 同工具连调压缩

- **WHEN** 同一 target 在轮内连续调用 5 次，其中 4 次前一次有数据、1 次前一次为空
- **THEN** 卡片压成一行并分别显示 `after data` 与 `retry after empty` 计数

#### Scenario: 打架标记只看是否拿到过数据

- **WHEN** A 依次 returns data、data、empty，随后换到 B，模型评 A=useful
- **THEN** 卡片 MUST NOT 标 `[self-report disagrees with log]`（A 本轮拿到过数据）

#### Scenario: 全空却评 useful 才标打架

- **WHEN** A 本轮所有 invoke 都为空、失败或 unknown，模型仍评 A=useful
- **THEN** 卡片标 `[self-report disagrees with log]`，与是否换工具无关

#### Scenario: 未上报只出客观部分

- **WHEN** 回放一段未上报调用
- **THEN** 卡片输出 `first tool: <target>`、`switches:` 与同工具连调等客观行，不出现模型 verdict 归因

### Requirement: 选择充分性回放汇总与旧日志兼容

汇总 SHALL 新增一张独立的按 distinct target 的 verdict 表（含 `partial` / `unrated`），既有 `## Per-tool verdicts` 表及其行 MUST NOT 改动；另增 `first tool` 的 hit/miss/unrated 计数（只统计 reported 且含 invoke 的轮，与 `first_tool_useful_rate` 同口径）、换工具原因分布（前一次 `data`/`miss`/`unknown` × 模型归因 × 同服务/跨服务）与漏评率。漏评取用规则与 `log-metrics`「漏评数据取用规则」共用。旧日志输出 SHALL 只增不改：原有行既有文本不变，仅在既有 invoke 行尾追加 `result=`，其余新增行追加在后。只读、打包与旁挂约束同「离线回放基础契约」。

#### Scenario: 汇总新增块

- **WHEN** 回放含多轮 reported / unreported 的日志
- **THEN** 汇总出现新的 verdict 表（含 `partial` / `unrated`）、`first tool` 计数、换工具原因分布与漏评率，既有 `## Per-tool verdicts` 表头与行逐字不变

#### Scenario: 旧记录补算漏评

- **WHEN** 回放记录没有 `feedback.unrated_targets` 键，但有 `feedback.invokes` 与 `args.tool_verdicts`
- **THEN** 脚本用两者差集补算漏评，不崩溃，卡片照常输出

#### Scenario: 旧输出只增不改

- **WHEN** 回放旧日志
- **THEN** 原有行既有文本不变，仅 invoke 行尾多出 `result=`，其余新增行追加在后
