# Tasks

## 1. 记录器核心 `calllog.py`（TDD）

- [x] 1.1 先写 `tests/unit/test_calllog.py`（失败测试）：seq 单调与并发唯一、三类 kind 字段完整、response 4000 / args 8000 截断与 `*_chars` 截断前总长、append 不覆盖、`ensure_ascii=False` 中文原样、运行期写盘失败 fail-soft（调用方不受影响、stderr 至多一行）、invoke 非文本内容占位；运行 `uv run pytest tests/unit/test_calllog.py` 确认先红。
- [x] 1.2 实现 `src/grep_mcp_tools/calllog.py`（`CallLog`：startup/session/call 写入、`asyncio.Lock` 内分配 seq 并同步 append+flush、失败去重记录）；验证：1.1 测试全绿。
- [x] 1.3 补边界用例（恰好 4000/8000、空 args、`params: null`、空响应）并验证 `uv run pytest tests/unit/test_calllog.py` 绿。

## 2. CLI 开关与路径解析（TDD）

- [x] 2.1 先写 `tests/unit/test_cli_call_log.py`（失败测试）：无参数 = 关闭且 stderr 无 `call log enabled` 行；`--call-log` 无值 = config 同目录 `call_log.jsonl`（`nargs="?"` 配 `const` 哨兵区分“无值”与“未提供”）；相对路径按 config 目录解析；绝对路径原样；启动期不可写路径退出码非零且 stderr 指认路径、开启时 stderr 输出 `call log enabled: <path>`；运行先红。
- [x] 2.2 实现 `__main__.py`：`--call-log`（`nargs="?"` + `const` 哨兵）、路径解析（复用 config 目录基准）、构造 `CallLog` 传给 `run_proxy`（本轮为 `run_proxy` 增加可选 `call_log` 参数，写入逻辑在 3.2）、启动打开失败按 config 错误退出 2；验证：2.1 测试全绿。

## 3. server 观测接线与 error_kind（TDD）

- [x] 3.1 先写 `tests/unit/test_call_log_wiring.py`（失败测试）：三工具各产生一条 call；search 记录 `outcome`/`targets`；invoke 各代理级错误 `error_kind` 正确；成功与上游带内错误（`is_error=true` 结果）均为 null，重抛 `MCPError` 为 `upstream_error` 且 `response = str(exc)`；invoke 意外异常与 search/status 异常记 `internal` 且异常原样传播；session 记录含 `protocol`（取不到为 null）；默认关不建文件；运行先红。
- [x] 3.2 实现 `server.py`：`search()` 内部返回 `SearchResponse`（closure 取 `.text`）；三工具 closure 观测包装；`invoke()` 分支标注 `error_kind`（contextvar 或随返回值携带，不用实例属性）；`run_proxy` 写 startup、middleware 侧写 session（protocol 尽力取）；验证：3.1 测试全绿。
- [x] 3.3 回归既有单测 `uv run pytest tests/unit -n 4` 全绿，确认默认关闭下行为零变化。

## 4. e2e 黑盒

- [x] 4.1 新增 `tests/e2e/test_g_call_log.py`：默认关断言复用既有变体（零新增拉起）无文件；开启后 search/invoke/status 各一次，逐行解析 JSONL 断言 kinds 恰为 `startup` + `session`（含实际 `protocol`）+ `call`×N、字段/error_kind/outcome 正确；启动期不可写路径退出失败；运行 `uv run pytest tests/e2e/test_g_call_log.py -n 4` 绿。
- [x] 4.2 全量回归 `uv run pytest -n 4` 全绿并在记录中报告耗时（D-28 预算 ≤150s）。

## 5. 文档

- [x] 5.1 README 补最小用法：`--config`、`--call-log [path]`（默认关、默认路径、日志内容概要、仅测试/诊断用途）；验证文档命令可照抄执行。
- [x] 5.2 回写 `docs/design/batches/B06-call-log.md` 实施记录（测试数、耗时、实际字段样例），验证与实现一致。

## Workflow follow-up

- 对照 change 制品审核代码并修复（reviewer 审核纪律第 3 条）。
- 归档 change（`/opsx-archive`），翻台账：roadmap 批次行翻 ✅、当前指针回 B05、architecture 记录、批次文档状态头翻 ✅（实施记录已由 5.2 落盘）。
- 提交并推送代码。
