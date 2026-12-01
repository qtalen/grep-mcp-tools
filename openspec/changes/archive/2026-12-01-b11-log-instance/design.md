# Design

## Context

见 `proposal.md` 的 Why。当前状态：`CallLog` 的 `seq` 每进程从 0 起；回放 `split_processes` 只在 `startup` 处切分，并隐含同进程记录连续；B10 旁挂注解键是 `(startup_seq, seq)`。`_FeedbackTracker` 是进程级、窗口只按时间切，`session` 记录只是握手（Cherry Studio 基本每次调用重新握手），不能当对话边界。

## Goals / Non-Goals

**Goals:**

- 日志行自证所属启动实例，多进程共写同一文件时回放能正确归组。
- 人工修正键在新旧日志上都能定位（旧日志有替身号）。
- 同进程并发从"静默错"变成可见标记，且不改变轮次切分语义。
- 旧日志回放输出逐字不变。

**Non-Goals:**

- 不按会话切轮、不做协议层对话身份（MCP initialize 不带对话 id）。
- 不修正并发混轮，只标记。
- 不改变三工具、轮次窗口算法、报告校验与链接。
- 不消除旧日志的归属歧义。

## Decisions

1. **`instance` 由 `CallLog` 构造时生成，格式 `<pid>-<YYYYMMDDTHHMMSS>-<6 hex>`**。每次打开日志一个（即每次代理启动一个）、同一次打开内各行同值。随机后缀解决"同进程同秒内两次打开"的碰撞（纯 `pid+timestamp` 会让两次 `CallLog.open()` 相同）；pid 解决跨进程碰撞；可读格式便于人工抄进注解。备选：随机 uuid（不可读）、仅 pid+timestamp（同秒碰撞）、只在 startup 写（call 无法自证归属，否决）。

2. **`instance` 在 `startup` / `session` / `call` 三类记录恒写（日志开启时）**。与 `startup.feedback` / `session.client` 同策略：日志自描述，不依赖反馈开关。`--call-log` 单独使用时 call 记录除 `instance` 外形状不变。备选：仅 `--feedback` 时写（多进程归属问题在纯 `--call-log` 下同样存在，否决）。

3. **回放分组：记录带 `instance` 就按实例号归组，不带则回退到 `legacy:N`**。`legacy:N` 在每个无 `instance` 的 `startup` 处 N+1；首个 `startup` 前的无 `instance` 记录归 `legacy:0`。新日志即使两个进程的行交错，也按实例号正确归组；跨实例卡片按实例在拼接输入中首次出现的顺序输出，同一实例内按 `seq`（记录写入顺序）。旧日志行为与 B10 一致。备选：继续按 `startup` 相邻关系切分（多进程交错即错，否决）；按 `session` 分段（468/719 次握手只跟 1 次调用，会把一轮切碎，否决）。

4. **`legacy:N` 只作注解查找键，不在卡片标题上显示**。卡片标题只对新记录显示 `instance`。这样旧日志的 `rounds.md` / `summary.md` 与改动前逐字一致（验收硬指标）；需要给旧记录写注解时，按"所有输入文件拼接后第 N 个无 instance 的 startup"数出 `legacy:N`。

5. **并发标记用进程内在飞计数，放在 `_FeedbackTracker`**。每个工具入口开始时先读计数再 +1，`finally` 中 −1（异常路径也归零）；本调用开始时计数 ≥1 即 `concurrent=true`。`_observe`（search/invoke/status）与 `_handle_report`（report）两个入口接线。仅 `--feedback` 开启时写字段。备选：离线按 start/end 时间重叠推断（看不到调用开始时是否已有在飞，且日志里 report 的窗口语义会混淆）；按 session 分桶（session 不是对话边界，报告会全变 orphan，否决）。

6. **回放的 `suspect_interleave` 只在计数 >0 时渲染**。任一调用（含报告记录自身的 `concurrent`）为 `true` 即标记；reported / unreported / orphan / invalid 卡片均可标。汇总行不出现于旧日志（字段缺失按 false），保证 diff 为空。标记不改变 `round_start_seq`、窗口切分或 `prev_round_verdict` 归属。报告记录自身也计数，是因为"报告到达时仍有 invoke 在飞"正是需要暴露的吞调用场景，而那条在飞 invoke 不在本轮窗口内。

7. **注解键 `(instance, seq)` 取代 `(startup_seq, seq)`**。`instance` 直接取 call 记录；旧记录用 `legacy:N`。当前仓库没有注解文件，无迁移；但用户本地可能有旧键文件，回放遇到只有 `startup_seq` 而没有 `instance` 的行时打一行 stderr 提示，不静默丢弃。备选：同时支持 `startup_seq` 兼容键（会继续撞车，且新日志没有可靠的 startup_seq，否决）。

8. **修订主 spec `call-log` 的「上报通道日志字段」末句**：原文"关闭时 MUST NOT 写这两个字段，其余记录形状与既有契约一致"与 `instance` 恒写冲突，改为"关闭时 MUST NOT 写这两个字段；`instance` 按新要求恒写，其余形状不变"。

## Risks / Trade-offs

- [并发计数漏减导致后续调用全被标 `concurrent`] → `_observe` / `_handle_report` 都在 `finally` 中减计数；补异常路径测试（抛错后下一次串行调用为 false）。
- [`concurrent` 抓不到"交替但不重叠"的对话] → 明确只标记真实在飞；靠 README 的"一个对话一个代理进程"规避。
- [旧日志归属歧义仍在] → `legacy:N` 只让旧记录可加注解，不保证归属正确；文档写明。
- [旧注解文件用 `startup_seq` 键，B11 后静默不命中] → 回放对旧键打一行 stderr 提示；文档写明旧日志用 `legacy:N` 手工改。
- [回放 diff 回归依赖本地 gitignored 日志，仓库无法复现] → 实施前用 HEAD 生成并留存"改前" `rounds.md` / `summary.md`；归档记录注明。
- [实例号随机后缀不便手写] → 从日志复制；格式仍保留 pid 与启动时刻，便于人读与排查。
- [并发测试用同步 search 造不出重叠] → 测试用 `asyncio.Event` 阻塞 invoke 的假上游，确保事件循环让出。

## Migration Plan

纯加法：新字段与 `instance` 不影响旧解析；旧日志回放走 `legacy:N` 回退，输出不变。无需数据迁移。回滚只需回退代码与文档，日志中的新字段可被旧解析忽略。

## Open Questions

- 批次形态（独立 B11 vs 并入下一批）已按独立地基批落盘，待用户确认；只影响 roadmap 登记与收口项，不影响本 change 的实现与 specs。
