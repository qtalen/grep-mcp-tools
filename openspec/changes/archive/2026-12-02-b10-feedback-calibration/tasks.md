# Tasks

## 0. 改前回放基线（必须先于任何代码改动）

- [x] 0.1 用当前 HEAD 代码对真实日志跑一次回放并留存基线：`.\\.venv\\Scripts\\python.exe tools\\feedback_replay.py call_log.jsonl --out "$env:TEMP\\opencode\\replay-baseline"`，保留 `rounds.md` 与 `summary.md` 供 5.3 逐字比对（回放脚本 import `grep_mcp_tools.feedback`，代码改完后无法再现基线，必须最先做）。

## 1. 指路句独立成段（search + invoke）

- [x] 1.1 先写测试：`tests/unit/test_search_description.py` 覆盖 `render_search_description(pointer_text=…)` 的四个返回形态（live 清单 / 超上限 / 全挂 / 空配置）与 `pointer_text=None` 输出与改动前逐字一致；`tests/unit/test_feedback_wiring.py:140/404` 改位置断言（search = 触发文案 + `\n\n` + 指路句 + `\n\n` + 清单）、`:141` 改 `endswith("\n\n" + POINTER_TEXT)`；`tests/e2e/test_g_feedback.py:62` 同步位置断言。运行对应用例确认先红。
- [x] 1.2 实现：`search.py` 的 `render_search_description` 增 `pointer_text` 并统一 `head`；`server.py` 的 `_render_search_description` 按 `self.feedback` 传入、删除 `_register_search_tool` 的拼接、invoke 改 `\n\n`。运行 1.1 用例转绿。
- [x] 1.3 验证：`pytest tests/unit/test_search_description.py tests/unit/test_feedback_wiring.py tests/e2e/test_g_feedback.py -q` 全绿；`tools/list` 人工核对 search 的指路句位于 `Connected services:` 之前、invoke 位于末段。

## 2. `client` 读新协议 `_meta` + `session.handshake`

- [x] 2.1 先写测试：`_client_info` 五例（旧路径命中 / `_meta` 命中 / 都缺 → None / name 非字符串 → None / 新旧同时存在以旧为准）；接线用例经 `_SessionCapture`（method=`server/discover`，`_meta` 带 clientInfo）断言 `session` 记录的 `client` 与 `handshake`；常量用例钉 `CLIENT_INFO_META_KEY == "io.modelcontextprotocol/clientInfo"`；`tests/unit/test_calllog.py:297` 旁补 `session(handshake=…)` 恒写断言。
- [x] 2.2 实现：`calllog.session` 增 `handshake` 并恒写；`server._SessionCapture` 传 `ctx.method`；`server._client_info` 增 `_meta` 回退（常量从 `mcp_types` 导入）。
- [x] 2.3 验证：2.1 用例全绿；在 `tests/e2e/test_g_call_log.py:81` 旁增断言 `session` 含 `handshake: initialize`、`client` 仍为 `{name:"e2e",version:"0"}`，并跑该文件。

## 3. 入口工具不算未验证声称 + `used_targets` 说明

- [x] 3.1 先写测试：`tests/unit/test_feedback_window.py` 覆盖 `used_targets` 含 `search_mcp_tool` / `market-x__search_mcp_tool` → 不进 `unverified_claims`、`args.used_targets` 不剔除该条目；含真实未调上游 target → 仍进；`invokes[].claimed` 与 `unclaimed_invokes` 不受影响；`tests/unit/test_feedback_replay.py` 用带旧假阳性的 `feedback` 块断言卡片不渲染该条；`ENTRY_TOOL_NAMES` 与 `tools/list` 注册名集合一致。
- [x] 3.2 实现：`feedback.py` 增 `ENTRY_TOOL_NAMES` / `is_entry_tool_claim`，`link_report` 只减 `unverified_claims`；`feedback_replay.py` 在 `_process_cards` 归一化旧日志；`feedback.py` 换 `used_targets` 参数说明。
- [x] 3.3 文档同步：README 参数表 `used_targets` 行按新文案改写并加断言（比照 B11 先例，在 `tests/unit/test_readme_feedback.py` 钉关键短语）；CHANGELOG 一条覆盖本批 5 项无破坏变更（指路句版式、`_meta` + `handshake`、`unverified_claims` 剔除、`used_targets` 说明、`no_failure`）。运行 `pytest tests/unit/test_readme_feedback.py tests/unit/test_copy_no_fixtures.py -q` 全绿。

## 4. 回放残余桶改名 `no_failure`

- [x] 4.1 先写测试：`tests/unit/test_feedback_replay.py` 中 `unmapped` 断言改 `no_failure`；`_d30_bucket` 的 `no_tool_needed` 直测已有，本任务补 `summarize` 级断言（`done` 与 `no_tool_needed` 都计入 `no_failure`、不出现 `unmapped`）。
- [x] 4.2 实现：`feedback_replay.py` 的 `_d30_bucket` 末支与 `summarize` 的 Counter 初始化；运行 4.1 转绿。

## 5. 集成验证

- [x] 5.1 全量 `pytest -q` 全绿：755 passed / 4 deselected（603.32s，含审核修复后新增 2 例）。
- [x] 5.2 `pytest tests/e2e -n 4 -q` 全绿：87 passed（162.64s；HEAD 同口径基线 158.25s，环境漂移、非本批回归）。
- [x] 5.3 旧日志回放验收：用 0.1 留存的基线逐字比对，仅允许两类有意差异（`unmapped=` → `no_failure=`、入口工具假阳性行消失），其余一致。
- [x] 5.4 `openspec validate b10-feedback-calibration --strict` 与 `openspec validate --specs --strict` 通过。

## Workflow follow-up

- 对照 change 制品审核代码（@reviewer），逐条验证并修复。
- 归档 change，同步主 specs；翻台账（roadmap 记录区、B10 批次文档、D-40/D-32 定稿、O-03/O-10 状态）。
- 提交并推送 `dev`。
- 部署到 Cherry Studio 后发一次调用，核对新 `session` 记录的 `client` 是否非 null（`_meta` 假设的实测验证）。
