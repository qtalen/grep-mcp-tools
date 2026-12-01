# B11 log-instance —— 日志实例号与并发标记

> 状态：✅ 已归档 2026-12-01（change `2026-12-01-b11-log-instance`）
> 形态：地基批

## 验收画面

用户开着 `--call-log`（或 `--feedback`）跑真实客户端。日志每一行都带同一个 `instance`，一眼可知它属于哪一次代理启动；两个进程写同一个文件时，回放按 `instance` 分组，行交错也不会把调用归错进程。人工修正文件按 `(instance, seq)` 定位，不再被"65 个进程的 startup `seq` 全是 0"撞车。

开 `--feedback` 时每条 `call` 另带 `concurrent`：模型并行发多个调用、或多子代理同时干活时，回放卡片标「可疑交错」，问题从"静默错"变成"看得见"。它只标记，不修正。

旧日志（没有 `instance`）回放输出与改动前逐字一致：旧记录卡片标题不显示 `legacy:N`（它只作注解查找键），汇总的「可疑交错」行仅在计数 >0 时追加。

确定性验收：

- `uv run pytest` 全绿（新增单测 + G 区 e2e 断言）
- 新日志：`startup` / `session` / `call` 三类记录都带 `instance`，且同一进程内完全相同；两次 `CallLog.open()` 的实例号不同
- 默认 `--call-log`：`call` 记录形状除新增 `instance` 外与 B06 一致，不含 `concurrent`
- `--feedback`：`call` 记录含 `concurrent`（布尔），异常路径计数归零
- 回放双轨：有 `instance` 的记录按实例号分组；无 `instance` 的旧记录按 `startup` 分界编 `legacy:N`（只作注解键、不在卡片标题上显示）；混合文件（新旧记录同文件）两类都能正确成卡
- 回放回归硬指标：对仓库根当前 `call_log.jsonl`（1406 行、旧格式），改动前后输出 **diff 为空**（实施前先用 HEAD 生成并留存"改前" `rounds.md` / `summary.md`）
- 注解：`{"instance": "<实例号>", "seq": N}` 能命中对应卡片；合成日志的 `{"instance": "legacy:1", ...}` 能命中第一段；真实旧日志首张含调用的卡属于 `legacy:3` 分组、卡片锚点 `seq 3`（前两个进程只有 startup+session）
- e2e（G 区反馈变体）：`startup.instance == call.instance`，`concurrent` 键存在且为布尔
- README 用例断言含 `instance`、`concurrent` 与英文约束 `one conversation per proxy process`

## 边界

- **不按会话切轮**：`session` 记录不是对话边界——实测 719 次握手里 468 次只跟 1 次调用、185 次 0 次、1 次 23 次（Cherry Studio 基本每次调用重新握手）。按握手分段会把一轮切成"每次调用一段"，新旧日志都不可用；同理，tracker 按会话分桶会让每次调用各自成窗、报告全部变 `orphan`，一并否决
- **不做协议层对话身份**：MCP initialize 不带对话 id，Cherry Studio 的 `_meta` 也不传；代理看不到对话身份，同进程并发只能标记、不能正确切分
- 不改轮次窗口语义（D-40 的「上一条 reported + 空闲间隔 ≤10 分钟」原样保留）、不改三工具签名与行为、不改 stdout
- `concurrent` 只抓真正同时在飞的调用；两个对话"你一句我一句"交替但从不重叠，代理看不出来——靠"一个对话一个进程"的运维约束规避
- 旧日志的归属歧义无法事后消除；`legacy:N` 只让旧记录仍可加修正，不保证归属正确
- 不处理"顺序会话 + 上一轮没上报被下一轮吞掉"（无报告即并入下一轮的固有代价）
- `instance` 只进调用日志，不进索引、不进搜索匹配域、不改变任何响应文本
- 关闭日志时零开销、零字段（与 B06/B10 同纪律）

## 背景（为什么做）

B06 的 `seq` 是**进程内**单调，不是文件内唯一；B10 的人工修正键 `(startup_seq, seq)` 因此有结构性碰撞。仓库根真实日志（2026-12-01，1406 行）实测：

| 事实 | 数字 | 含义 |
|---|---|---|
| `startup` 记录 | 65 条，`seq` **全是 0**，65 个不同 pid | 每个进程 seq 从 0 起；旁挂键在同一文件内必然撞车 |
| `session` 记录 | 719 条；468 条只跟 1 次 call、185 条 0 次、1 条 23 次 | 握手不是对话边界 |
| `call` 记录字段 | 无 pid / instance / session 标识 | 多进程互写同一文件时，归属错了也看不出来 |
| `seq` 回落点 | 全文件 54 处（每个进程边界都回落）；`--feedback` 段内仅 1 处（14:14:48） | 现有 3 条 `reported` 报告归属可信；双启动是常规模式（29/65 对 startup 相隔 ≤11 秒），多进程共写同一文件是常态而非偶发 |
| `report` 记录 | 3 条，均 `reported` | 第一份真实反馈数据（O-09 / B10 task 8.2 的证据源） |

回放目前靠"`startup` 分界 + 同进程记录连续"的隐含假设。两个进程真并发写入时行会交错，调用会归错进程，而 call 记录里没有任何字段能自证归属。本批给每行加实例号，把多进程归属彻底解决；同进程并发加标记，把静默错变成可见信号。

## 契约（实施要点）

### 实例号 `instance`

- **生成**：`CallLog` 构造时一次（`open()` 内部构造），格式 `<pid>-<YYYYMMDDTHHMMSS>-<6 位十六进制>`（本地时间 + 随机后缀），例 `12345-20261201T141448-a1b2c3`。每次打开日志一个（即每次启动一个）、同次打开内各行同值；随机后缀保证同进程同秒内多次打开也不撞，pid + 启动时刻保证跨进程不撞；真实实例号不以 `legacy:` 开头（该前缀保留给回放替身号）
- **写入**：调用日志开启时（`--call-log` 或 `--feedback`）**恒写**——`startup` 记录写入，之后该进程的每条 `session`、`call` 都带同一值。与 `startup.feedback` / `session.client` 同类：日志自描述，与反馈开关无关
- **落点**：`CallLog` 持有 `instance`；`startup()` / `session()` / `call()` 自动附加。`server.py` 不需要额外接线
- **关闭日志**：不生成、不写；三工具与 stderr 零变化

### 人工修正键 `(instance, seq)`

`call_log.annotations.jsonl` 一行一条，键从 B10 的 `(startup_seq, seq)` 改为 `(instance, seq)`：

```json
{"instance": "12345-20261201T141448-a1b2c3", "seq": 105, "outcome": "partial",
 "usefulness": "re_searched", "issue_tags": ["vocab_gap", "desc_unclear"],
 "note": "第二个工具其实没用上，模型高估了"}
```

- 现在还没有修正文件，无迁移
- 旧记录（无 `instance`）：回放按"所有输入文件按读取顺序拼接后第 N 个**无 `instance` 的** `startup`"编替身号 `legacy:N`（1 起；纯旧日志即第 N 个 `startup`），修正文件照样可用 `{"instance": "legacy:1", "seq": N}`。首个 `startup` 之前的无 `instance` 记录归入 `legacy:0`（若存在）
- 若注解行仍用旧 `startup_seq` 键且没有 `instance`，回放 MUST 打一行 stderr 提示（不静默丢弃）；不自动映射，旧日志用 `legacy:N` 手工改
- `legacy:N` 的前提假设是"该进程记录在文件里连续"；并发互写的旧数据无法事后纠正（接受）

### 回放脚本双轨

- **分组**：逐行判断——记录带 `instance` → 归入该实例组；不带 `instance` → 归入当前 `legacy:N` 组（遇到无 `instance` 的 `startup` 时 N+1 开新组）。新日志即使多进程行交错，也按实例号正确归组；跨实例卡片按实例在文件中**首次出现的顺序**输出，同一实例内按 `seq`/时间
- **切轮**：分组之后的逻辑完全不变——`round_start_seq` 起点、invalid/orphan 不关窗、未上报按空闲间隔成段
- **卡片**：带 `instance` 的新记录卡片标题显示实例号；旧记录不显示（`legacy:N` 只作注解查找键，保证旧日志输出逐字一致）
- **验收硬指标**：对仓库根当前 1406 行旧日志，改动前后回放输出逐字一致；「可疑交错」汇总行仅在计数 >0 时追加（旧日志无 `concurrent`，输出不变）
- `--out` 文件名不变

### 并发标记 `concurrent`

- **计数**：`_FeedbackTracker` 增一个"在飞调用数"整数（仅 `--feedback` 开启时存在）。每个工具入口（search / invoke / status / report）开始时先读计数再 +1，结束时（含异常路径）−1
- **写入**：`call` 记录增 `concurrent: bool`——本调用开始时另有调用在飞即为 `true`。仅 `--feedback` 开启时写（与 `loose_targets` / `shown_by` / `feedback` 同策略）；`--call-log` 单独使用时 call 记录除 `instance` 外形状不变、不含 `concurrent`
- **回放**：轮内任一调用（含报告记录自身的 `concurrent`）为 `true` → 该卡片标 **「可疑交错」**，汇总计 `suspect_interleave` 卡片数（reported / unreported / orphan / invalid 均可标，仅计数 >0 时渲染）。**只标记，不修正**
- **不是正确性修复**：它只让同进程并发从"静默错"变成"看得见"；轮次仍按时间窗切

### 文档

- README：`--call-log` 节补 `instance` 字段说明；`--feedback` 节补 `concurrent` 与「可疑交错」；加一句英文运维约束 **`one conversation per proxy process`** 并说明原因（每次调用重新握手，代理分不清对话）
- CHANGELOG：新条目

## 挂点与改动面

| 文件 | 改动 |
|---|---|
| `src/grep_mcp_tools/calllog.py` | `CallLog` 构造时生成并持有 `instance`；`startup` / `session` / `call` 自动附加；`call()` 增 `concurrent: bool \| None`（仅传入时写） |
| `src/grep_mcp_tools/server.py` | `_FeedbackTracker` 增在飞计数与 `begin_call()` / `end_call()`；`_observe` 与 `_handle_report` 入口标记、`finally` 归零；call 记录带 `concurrent` |
| `tools/feedback_replay.py` | 分组改按 `instance`（旧记录 `legacy:N` 回退）；注解键改 `(instance, seq)`；新记录卡片标题显示实例号（旧记录不显示）；`suspect_interleave` 卡片标记与汇总计数（>0 才渲染） |
| `README.md` | `instance` / `concurrent` / `one conversation per proxy process` |
| `CHANGELOG.md` | 新条目 |

不动：三工具签名与 description、轮次窗口算法、`feedback.py` 校验与文案、settings 键表、stdout、索引与搜索。

## 测试（TDD）

先写失败测试再实现：

- `tests/unit/test_calllog.py`（增）：`CallLog` 构造/打开生成实例号且格式匹配；两次打开不同；`startup` / `session` / `call` 三类记录都带同一 `instance`；关闭日志不产生记录（既有用例）
- `tests/unit/test_feedback_wiring.py`（增）：`--feedback` 下串行调用 `concurrent=false`；两个并发 invoke（假上游用 `asyncio.Event` 真正阻塞，不能用同步 search）至少一条 `concurrent=true`；异常路径后计数归零（下一次串行调用 `false`）；`--feedback` 关闭时 call 含 `instance`、不含 `concurrent`；既有 8 路同步 search 并发全部 `concurrent=false`
- `tests/unit/test_feedback_replay.py`（增）：新格式按 `instance` 分组（卡片按首次出现顺序）；旧格式 `legacy:N`（含首个 startup 前 `legacy:0`）；新旧混合文件；注解 `(instance, seq)` 命中；合成日志 `legacy:1` 注解命中；旧 `startup_seq` 键无 `instance` 时 stderr 提示且不应用；含 `concurrent=true` 的轮标 `suspect_interleave` 且汇总计数；报告记录自身 `concurrent=true` 也标记；无 `concurrent` 不渲染。**改写既有用例** `test_annotations_merged_and_counted_separately`：注解键 `startup_seq` → `instance`（旧日志用 `legacy:1`）
- 回放回归：实施前先用 HEAD 生成并留存"改前" `rounds.md` + `summary.md`；改动后对仓库根真实日志重跑，diff 为空（该日志被 gitignore，指标不可由仓库复现）
- `tests/e2e/test_g_feedback.py`（增）：`startup.instance == call.instance`；`concurrent` 键存在且为布尔
- `tests/unit/test_readme_feedback.py`（增）：README 含 `instance`、`concurrent`、`one conversation per proxy process` 关键词

## 依赖与关联

- 前置：B06（调用日志）、B10（反馈上报与旁挂修正文件）
- 关联决策：D-32（本批修订：`instance` 恒写、`concurrent` 仅反馈开启）、D-40（本批修订：注解键改 `(instance, seq)`、同进程并发只标记不切分）
- 开放项：本批登记 O-10（多会话/多进程归属）；O-09（观测者效应）首份真实反馈已到货（2026-12-01，3 条 `reported`），对比基线待做；B10 task 8.2 的证据随本批一并回写
- 与 B10 关系：不改 B10 的轮次窗口与校验契约；B10 文档中 `(startup_seq, seq)` 的表述由本批前向指针覆盖，旧记录不改写

## 记录

- 2026-12-01 落盘（探索讨论，用户裁定）：真实日志证明 B10 旁挂键 `(startup_seq, seq)` 必然撞车（65 个 startup `seq` 全为 0），且 `session` 不是对话边界（468/719 次握手只跟 1 次调用）。登记 B11（地基批，依赖 B06/B10），当前批次指针推进至 B11。方案 = 每次启动生成 `instance`（恒写三类记录）+ 注解键改 `(instance, seq)` + 回放按实例双轨（旧记录 `legacy:N`）+ `--feedback` 下 `concurrent` 并发标记（只标记不修正）+ README 运维约束"一个对话一个代理进程"。已否决：按 `session` 分段、tracker 按会话分桶、靠协议拿对话身份（均有实测依据）。验收硬指标：旧日志回放输出 diff 为空（`legacy:N` 只作注解键、不显示）。四项默认口径按默认口径落盘：`concurrent` 策略为计划稿明确推荐；实例号格式为计划稿两选项之外的第三选项（理由 = 同进程同秒多次打开需不撞）；批次形态计划稿未定（本批按独立地基批处理），待用户确认。README 约束为英文 `one conversation per proxy process`。补充实测：全文件 `seq` 回落 54 处（每个进程边界），`--feedback` 段内 1 处；29/65 对 startup 相隔 ≤11 秒。
- 2026-12-01 归档：主 specs `call-log` +1（日志实例号与并发标记）/「上报通道日志字段」补 `instance` 恒写，`round-feedback` +3（离线回放基础契约、人工修正旁挂键、回放按实例分组与并发标记），`openspec validate --specs --strict` 9/9。实施：`calllog.py` 构造时生成 `instance` 并恒写三类记录、`call()` 增 `concurrent`；`server.py` `_FeedbackTracker` 在飞计数（`begin_call`/`end_call`），`_observe` 与 `_handle_report` 入口标记 + `finally` 归零；`tools/feedback_replay.py` 双轨分组、`legacy:N` 回退、注解键 `(instance, seq)`、旧 `startup_seq` 键 stderr 提示、`suspect_interleave` 卡片与条件汇总；README/CHANGELOG 同步。验证：全量 730 passed / 4 deselected；e2e 87 例 `-n 4` 138.97s（另两次 150.06s 临界 / 143.02s，均 87 passed）；旧日志 1406 行回放 `rounds.md` / `summary.md` 与改前 diff 为空（首张含调用卡属 `legacy:3` 分组、锚点 `seq 3`）；`uv build` wheel/sdist 均不含 `tools/feedback_replay.py`；`openspec validate --strict` 通过。审核：change 制品与代码各一轮 reviewer；代码审核无阻断/高/中，2 低（多文件 `legacy` 措辞、两条用例缺口）+ 6 改进全部修复并复验（「卡片标题」口径收窄、`LEGACY_PREFIX`、`--call-log` e2e 实例断言等）。台账：O-09 已对比关闭（63 个非反馈进程 8.71 调用/进程 vs 基线 8.41，无可辨观测者效应；反馈进程 2 个含 1 空，n=1）；O-10 转 💤（剩余按会话分桶待触发）。遗留：批次形态（独立地基批）待用户确认，不影响归档。
