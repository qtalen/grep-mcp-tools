# Tasks

## 1. 文案常量与上报工具描述（TDD）

- [x] 1.1 先改测试：`tests/unit/test_search_description.py` 与 `tests/unit/test_feedback_wiring.py` 断言新口径（指路句含 `Before you write your final reply` 与 `search_mcp_tool`/`invoke_this_tool` 两个工具名；`REPORT_DESCRIPTION` 首句为规则句、不存在独立的 `Skip it` 句）；`tests/unit/test_copy_no_fixtures.py` 把 `FEEDBACK_INSTRUCTIONS` 也纳入夹具词扫描（追加 `assert_no_fixture_words(FEEDBACK_INSTRUCTIONS)`）；运行并确认按预期变红
- [x] 1.2 改 `src/grep_mcp_tools/feedback.py`：`POINTER_TEXT` 换新口径、`REPORT_DESCRIPTION` 首句改规则句且跳过条款降为句尾括注、新增 `FEEDBACK_INSTRUCTIONS = "This proxy runs with usage feedback enabled. " + POINTER_TEXT + " " + <补充句>`（正文与 `docs/design/batches/B10-round-feedback.md`「握手 `instructions` 与 search 响应尾句」节逐字一致）；运行 `uv run pytest tests/unit/test_search_description.py tests/unit/test_feedback_wiring.py tests/unit/test_copy_no_fixtures.py -q` 全绿

## 2. 握手 `instructions` 信道

- [x] 2.1 先写测试：`tests/unit/test_feedback_wiring.py` 增三组断言——① 开 → `proxy.mcp.instructions == FEEDBACK_INSTRUCTIONS`；关 → `None`；② 正文覆盖两种情形（`"other tools" in FEEDBACK_INSTRUCTIONS` 且 `"not to help" in FEEDBACK_INSTRUCTIONS`），并含指路句原文（`POINTER_TEXT in FEEDBACK_INSTRUCTIONS`）；③ `server/discover` 线路：`async with Client(proxy.mcp) as client: assert client.protocol_version >= "2026-07-28"; assert client.instructions == FEEDBACK_INSTRUCTIONS`（`Client` 默认 `auto` 走 discover），确认变红
- [x] 2.2 改 `src/grep_mcp_tools/server.py` 的 `ProxyServer.__init__`：`MCPServer("grep-mcp-tools", instructions=FEEDBACK_INSTRUCTIONS if self.feedback else None, …)`；运行 `uv run pytest tests/unit/test_feedback_wiring.py -q` 全绿；顺带确认 `server.py` 未新增对 stdout 的输出

## 3. `search_mcp_tool` 响应尾句与日志保真

- [x] 3.1 先写测试：`tests/unit/test_feedback_wiring.py` 增五分支（`matches`/`partial`/`over_threshold`/`signpost`/`empty_keywords`）尾句断言（开 → 以 `\n\n` + `POINTER_TEXT` 结尾；关 → 不含）、`invoke`/`check_mcp_status` 响应不含、该次 `call.response` 与下发文本逐字相等，确认变红
- [x] 3.2 改 `src/grep_mcp_tools/server.py` 的 `_register_search_tool`：`--feedback` 时用 `dataclasses.replace(response, text=…+ "\n\n" + POINTER_TEXT)` 包装后再交给 `_observe`（先追加后落盘）；`search.py` 保持纯函数不动；运行 `uv run pytest tests/unit/test_feedback_wiring.py -q` 全绿

## 4. E2E 覆盖与旧断言更新

- [x] 4.1 更新 `tests/e2e/test_g_feedback.py` 的旧指路句字面量断言（含位置序），新增：e2e 走 `initialize` 握手（断言 `session.handshake_result.get("instructions")` 非空，默认关为空）；`server/discover` 线路由 2.1 的 `Client(proxy.mcp)` 单测覆盖；search 响应以尾句结尾；日志 `call.response` 含尾句且与下发文本逐字相等；invoke 响应不含；运行 `uv run pytest tests/e2e/test_g_feedback.py -n 4 -q` 全绿

## 5. 文档同步

- [x] 5.1 `README.md` 的 `--feedback` 节补三层指路（握手 `instructions`、description、search 尾句）与默认面零变化；`CHANGELOG.md` 增条目；对照 `openspec show round-feedback` / `tool-description` / `call-log` 的最终 spec 文本核对无出入

## 6. 集成验证

- [x] 6.1 `uv run pytest tests/unit -q` 全绿；`uv run pytest tests/e2e -n 4` 全绿且 ≤150s（D-28）；`openspec validate --strict` 与 `openspec validate --specs --strict` 通过
- [ ] 6.2 `[用户执行]` 部署后在 Cherry Studio 跑 5 轮含 search/invoke 的对话（至少 1 轮大结果落盘解析），核对每轮末尾有 `report_mcp_usage`、日志 `search` 记录的 `response` 含尾句；记录漏报占比（目标 ≥4/5）并注明系统提示词手写规则为仓库外混淆变量

## Workflow follow-up

- Archive the change after the review requirements are satisfied.
- 归档回写：roadmap 记录区、批次文档状态头、architecture 契约标注、开放项总账（O-11）、主线 specs 同步、`vision.md` token 账（实测 instructions 段与 search 尾句增量）。
- 提交并推送代码。
