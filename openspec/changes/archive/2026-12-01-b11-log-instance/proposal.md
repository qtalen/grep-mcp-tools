# Proposal

## Why

B06 的 `seq` 只在进程内单调，B10 的人工修正键 `(startup_seq, seq)` 因此有结构性碰撞：仓库根真实日志 1406 行里 65 条 `startup` 的 `seq` 全是 0，旁挂修正会挂错进程。回放还隐含"同一进程的记录在文件里连续"的假设，多进程共写同一文件时行交错就会归错，而 `call` 记录没有任何字段能自证归属。同进程多会话并发则完全静默：轮次窗口只按时间切，A/B 两个对话的报告会互相吞调用。

B10 已交付并已有首批 3 条真实 `reported` 数据；在继续依赖这些日志判断 O-03 / M2 之前，先把"哪一行属于哪次启动"和"这一轮是否可能交错"变成日志里可核对的事实。

## What Changes

- 调用日志开启时（`--call-log` 或 `--feedback`），`startup` / `session` / `call` 三类记录恒带 `instance`：每次打开日志一个（即每次代理启动一个）、同一次打开内各行同值、跨进程不撞；格式 `<pid>-<YYYYMMDDTHHMMSS>-<6 hex>`。
- 人工修正旁挂键从 `(startup_seq, seq)` 改为 `(instance, seq)`；旧记录由回放编 `legacy:N` 替身号（只作注解查找键，不在卡片标题显示）。
- 离线回放改为双轨分组：有 `instance` 按实例号分组（多进程行交错也能正确归组），无 `instance` 按 `startup` 分界回退；切轮逻辑完全不变。旧日志回放输出逐字不变（验收硬指标）。
- `--feedback` 开启时 `call` 记录增 `concurrent: bool`（本调用开始时另有调用在飞）；回放把含并发调用的轮标「可疑交错」，汇总计 `suspect_interleave`。只标记，不修正——同进程并发无法正确切分（`session` 不是对话边界、协议不提供对话身份）。
- README 补 `instance` / `concurrent` 说明与英文运维约束 `one conversation per proxy process`。
- 非 **BREAKING**：默认产品面（三工具、settings 键表、stdout 零污染）不变；新字段均为并列字段，旧解析不受影响；旧日志回放输出不变。注解键变更需手工改用 `instance` 或 `legacy:N`；回放对旧 `startup_seq` 键打一行提示，不静默丢弃。

## Capabilities

### New Capabilities

（无。本批只扩展既有日志与反馈契约。）

### Modified Capabilities

- `call-log`: 新增 `instance`（日志开启时恒写于 `startup`/`session`/`call`）与 `concurrent`（仅 `--feedback` 开启时写于 `call`）；修订"关闭时记录形状与既有契约一致"的表述，明确 `instance` 是唯一例外。
- `round-feedback`: 人工修正键改 `(instance, seq)`（旧记录 `legacy:N`）；回放按实例号双轨分组；新增 `suspect_interleave` 并发标记（只标记不修正）；轮次窗口语义不变。

## Impact

- 代码：`calllog.py`（构造时生成 `instance`、三类记录附加、`call()` 增 `concurrent`）；`server.py`（`_FeedbackTracker` 在飞计数与 `begin_call`/`end_call`，`_observe` / `_handle_report` 接线）；`tools/feedback_replay.py`（双轨分组、注解键、卡片标记与汇总）。约 80~120 行。
- 测试：`test_calllog.py`、`test_feedback_wiring.py`、`test_feedback_replay.py`（含既有注解用例改写）、`test_g_feedback.py`、`test_readme_feedback.py`；旧日志回放 diff 回归。
- 文档：设计圣经已同步（B11、D-32/D-40 修订、O-10）；README / CHANGELOG 更新。
- 开放项：O-10（多会话/多进程归属，已触发）；O-09 首批真实反馈已到货，对比待做。
