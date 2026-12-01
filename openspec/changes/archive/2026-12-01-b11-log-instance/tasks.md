# Tasks

## 1. 基线与日志实例号

- [x] 1.1 留存"改前"回放基线：用当前 HEAD 的 `tools/feedback_replay.py` 对仓库根 `call_log.jsonl` 跑 `--out` 到临时目录，确认 `rounds.md` / `summary.md` 已生成且非空（本地 gitignored 制品，不提交）
- [x] 1.2 在 `tests/unit/test_calllog.py` 增失败测试：`CallLog` 构造/打开生成 `instance` 且格式匹配 `<pid>-<YYYYMMDDTHHMMSS>-<6 hex>`；两次打开不同；`startup` / `session` / `call` 三类记录带同一 `instance`；关闭日志零记录沿用既有 wiring/CLI 用例，不重复造平凡断言；运行 `uv run pytest tests/unit/test_calllog.py -q` 确认红
- [x] 1.3 实现 `calllog.py`：构造时生成并持有 `instance`，`startup` / `session` / `call` 自动附加；运行同命令绿并确认既有 B06/B10 用例不回归

## 2. 回放双轨、注解键与并发标记

- [x] 2.1 在 `tests/unit/test_feedback_replay.py` 增/改失败测试：新格式按 `instance` 分组（两实例行交错，卡片按首次出现顺序）；旧格式 `legacy:N`（含首个 startup 前记录归 `legacy:0`）；新旧混合文件；注解 `(instance, seq)` 命中；合成日志 `legacy:1` 命中；旧 `startup_seq` 键无 `instance` 时 stderr 提示；含 `concurrent=true` 的轮标 `suspect_interleave` 且汇总计数；报告记录自身 `concurrent=true` 也标记；无 `concurrent` 不渲染；改写既有 `test_annotations_merged_and_counted_separately` 的键为 `instance`；运行 `uv run pytest tests/unit/test_feedback_replay.py -q` 确认红
- [x] 2.2 实现 `tools/feedback_replay.py`：按 `instance` 分组 + `legacy:N` 回退；注解键改 `(instance, seq)`、旧 `startup_seq` 键打一行 stderr；新记录卡片标题显示实例号、旧记录不显示；`suspect_interleave` 卡片标记（含报告记录自身）与汇总条件渲染；运行同命令绿
- [x] 2.3 回放回归：对仓库根真实日志重跑，与 1.1 基线比较 `rounds.md` / `summary.md`，diff 为空；确认旧日志卡片不出现 `legacy:N`；人工核验首张含调用的卡为 `legacy:3`

## 3. 并发标记接线

- [x] 3.1 在 `tests/unit/test_feedback_wiring.py` 增失败测试：`--feedback` 下串行调用 `concurrent=false`；用 `asyncio.Event` 阻塞两个 invoke（不能用同步 search 造重叠），至少一条 `concurrent=true`；异常路径后计数归零（下一次串行调用为 false）；`--feedback` 关闭时 call 记录含 `instance`、不含 `concurrent`；既有 8 路同步 search 并发用例断言全部 `concurrent=false`。若 `mcp.Client` 串行化请求导致两条都 false，改为直接并发调用 `proxy._observe` 包装的假工具，保留断言。运行 `uv run pytest tests/unit/test_feedback_wiring.py -q` 确认红
- [x] 3.2 实现 `server.py`（`_FeedbackTracker` 在飞计数、`begin_call` / `end_call`、`_observe` 与 `_handle_report` 入口标记 + `finally` 归零）与 `calllog.py` 的 `concurrent` 字段（仅传入时写）；运行同命令绿并确认既有反馈接线用例不回归

## 4. 文档

- [x] 4.1 README 补 `instance` 字段、`concurrent` 与「可疑交错」、英文约束 `one conversation per proxy process` 及其原因（每次调用重新握手，代理分不清对话）、注解键 `(instance, seq)` 与旧日志 `legacy:N` 说明；修正既有 `session: each downstream handshake (session boundaries)` 的 `session boundaries` 括注（`session` 不是对话边界）；`CHANGELOG.md` 增条目；在 `tests/unit/test_readme_feedback.py` 增断言并运行 `uv run pytest tests/unit/test_readme_feedback.py -q` 绿

## 5. E2E 与收口

- [x] 5.1 在 `tests/e2e/test_g_feedback.py` 增断言：`startup.instance == call.instance`、`concurrent` 键存在且为布尔；运行 `uv run pytest tests/e2e/test_g_feedback.py -q` 绿
- [x] 5.2 收口：`uv run pytest` 全量绿；`uv run pytest tests/e2e -n 4` 全绿且 <150s（D-28）；`openspec validate b11-log-instance --strict` 通过；`uv build` 后确认 wheel/sdist 不含 `tools/feedback_replay.py`

## Workflow follow-up

- 代码审核（@reviewer 对照本 change 制品），修复后复验。
- 归档 change；主 specs 同步（`call-log` / `round-feedback` delta 合入）后跑 `openspec validate --specs --strict`。
- 翻台账：B11 登记行翻 ✅、当前批次指针推进/清空、O-10 扫描、O-09 基线对比（用同一 idle-gap 口径对比 11-30 基线 513 次调用 / 61 进程）、roadmap 记录区回写实测数字（e2e 耗时、全量用例数、旧日志 diff 结果）。
- 提交并推送。
