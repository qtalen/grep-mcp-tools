# Tasks

## 1. 校验与窗口纯函数（`feedback.py`）

- [x] 1.1 新建 `tests/unit/test_feedback_report.py` 与 `tests/unit/test_feedback_window.py`（失败测试）：report 覆盖正常全字段、五个必填各自缺失、枚举非法、未知 tag 原值保留、`tool_verdicts` 条目非法、类型错、各文本字段与列表超长截断 + `truncated`；window 覆盖正常多调用链接、首报/仅 status 为 `orphan`（后者 `round_start_seq` = 该 status 的 seq）、空闲间隔 10 分钟边界（含 12 分钟长 invoke 不劈轮）、上一 reported 之前事件不入窗、invalid 不推进且重报接管、已 reported 后无新调用再报为 `orphan`、`unverified_claims` / `unclaimed_invokes`；运行 `uv run pytest tests/unit/test_feedback_report.py tests/unit/test_feedback_window.py -q` 确认全红
- [x] 1.2 实现 `src/grep_mcp_tools/feedback.py`：`validate_report`、`compute_window`、`link_report`、常量（`FEEDBACK_GAP_SECONDS`、`REPORT_ARGS_LIMIT=20000`、字段上限、枚举）、`REPORT_DESCRIPTION` / 各参数 description / `POINTER_TEXT` / `ACK_TEXT`；运行同命令全绿
- [x] 1.3 补纯函数边界用例并验证：全可选签名下构造 `MCPServer` 注册后 `list_tools` 的 `report_mcp_usage` inputSchema 无 `required`；纠正文案回显值截 100 字符；运行 `uv run pytest tests/unit/test_feedback_report.py -q` 绿

## 2. 日志字段与 SearchResponse

- [x] 2.1 在 `tests/unit/test_calllog.py` 与 `tests/unit/test_search_split_recall.py` 增失败测试：`startup(feedback=…)` 恒写、`session(client=…)` 取不到 null、`call()` 返回 seq（序列化失败路径返回 None）、`args_limit=20000` 下 12000 字符不截断而 `args_chars` 正确、`loose_targets` / `shown_by` 仅传入时写入、旧形状回归；运行 `uv run pytest tests/unit/test_calllog.py tests/unit/test_search_split_recall.py -q` 确认红
- [x] 2.2 实现 `calllog.py`（新字段、`args_limit` 参数、`call()` 返回 seq）与 `search.py`（`SearchResponse.loose_tools`，partial 分支填入）；运行同命令绿

## 3. 接线（server / CLI）

- [x] 3.1 新建 `tests/unit/test_feedback_wiring.py` 与 `tests/unit/test_cli_feedback.py`（失败测试）：开关关 → 三工具/description 无指路句/tracker 不存在；开关开 → search 记录带 `loose_targets`（含 `[loose]` 用例）、invoke 记录带 `shown_by`（含 `loose` 标记；从未出现在任何 search 的 target 记 `shown_by: []` 而非缺键）、report 记录 `feedback` 块正确；`used_targets` 经协议传成字符串 → `Report rejected:` + invalid 记录（协议层不拦）；`sync_after_refresh` 重注册后 description 仍以指路句结尾；invalid → 纠正文案 + invalid 记录 + 窗口未关；写盘失败仍返回 `Report recorded.`；并发两 session `seq` 唯一；CLI：`--feedback` 单独隐含缺省日志 + stderr 两行、`--feedback --call-log PATH` 沿用 PATH、`--call-log` 单独 `feedback=False`、不开不建文件；运行 `uv run pytest tests/unit/test_feedback_wiring.py tests/unit/test_cli_feedback.py -q` 确认红
- [x] 3.2 实现 `server.py`：`_FeedbackTracker`（history/shown/last_valid_report_seq，写盘与喂入同锁）、`ProxyServer(..., feedback=False)` 条件注册（指路句挂在 `_register_search_tool` 与 `_register_tools` 的 invoke 注册处）、`_observe` 接线（`loose_targets`/`shown_by`/`args_limit`/`response_limit`）、`_SessionCapture` 取 clientInfo、`run_proxy` startup 带 `feedback`；实现 `__main__.py` 的 `--feedback` 与隐含日志；同步把 `tests/unit/test_cli_call_log.py:21` 的 `fake_run_proxy` 签名改为 `(config, call_log=None, feedback=False)` 并捕获 `feedback`（否则 5 例 TypeError 全红）；运行同命令绿
- [x] 3.3 回归既有接线：`uv run pytest tests/unit/test_server.py tests/unit/test_description_injection.py tests/unit/test_list_changed.py tests/unit/test_startup_summary.py tests/unit/test_cli_call_log.py tests/unit/test_call_log_wiring.py -q` 全绿

## 4. 文案回归

- [x] 4.1 在 `tests/unit/test_copy_no_fixtures.py` 增用例：对 `REPORT_DESCRIPTION`、`POINTER_TEXT` 与各参数 description 调 `assert_no_fixture_words`；运行 `uv run pytest tests/unit/test_copy_no_fixtures.py -q` 绿

## 5. E2E

- [x] 5.1 新建 `tests/e2e/test_g_feedback.py`：默认关复用既有变体断言 `tools/list` 恰三工具；开启一条新进程——`tools/list` 四工具且两条 description 含指路句，search → invoke → invalid report → 有效 report，逐行断言 `startup.feedback=true`、`session.client` 为 `{"name": "e2e", "version": "0"}`、search 记录 `loose_targets` 键存在、`invalid` 记录在前且窗口未关、`reported` 的 `feedback.invokes` 含该 invoke、`shown_by` 指向该 search；运行 `uv run pytest tests/e2e/test_g_feedback.py -q` 绿
- [x] 5.2 跑 `uv run pytest tests/e2e -n 4`：全绿且 <150s（D-28）；超线时只压缩新进程内的调用序列、默认关断言继续复用既有变体，不新增第二条进程；仍超线则记录实测并在批次文档回写

## 6. 离线回放脚本

- [x] 6.1 新建 `tests/unit/test_feedback_replay.py`（失败测试）：用 `importlib` 按路径加载脚本——reported/unreported/orphan/invalid 切分（reported 起点按 `round_start_seq`）、`prev_round_verdict` 挂回最近一张 reported/unreported 卡、miss 关键词计数、按工具 verdict 表（含 `is_error` 交叉列）、D-30 自报推导（`usefulness=miss` → retrieval_miss；`hit`/`re_searched` + `failed`/`partial` → selection_error；其余不映射）、`topic` 索引、`--annotations` 合并与分别计数、旧格式日志与残行/截断 args 稳健；运行 `uv run pytest tests/unit/test_feedback_replay.py -q` 确认红
- [x] 6.2 实现 `tools/feedback_replay.py`（输入多个日志、`--gap-minutes` / `--out DIR` / `--annotations`，卡片 + 汇总，默认 stdout；`--out` 落 `rounds.md` + `summary.md`）；运行同命令绿，并用仓库根 `call_log.jsonl`（B06 时代旧格式、无反馈字段）冒烟一遍确认不崩且能切出卡片
- [x] 6.3 确认 `tools/` 不进 `wheel`/`sdist`：`uv build` 后检查产物清单不含 `tools/feedback_replay.py`

## 7. 文档与收尾物料

- [x] 7.1 README 增 `--feedback` 用法、报告字段表与隐私警告（日志含用户消息原文）；`CHANGELOG.md` 增条目；`.gitignore` 增 `call_log.annotations.jsonl`；验证：`uv run pytest tests/unit/test_readme_feedback.py -q` 新增用例断言 README 含 `--feedback`、`report_mcp_usage`、隐私警告三处关键词（表格渲染由人工过目）

## 8. 收口验证

- [x] 8.1 `uv run pytest` 全量绿；`openspec validate b10-round-feedback --strict` 通过
- [ ] 8.2 [用户执行] 真实客户端验收：Cherry Studio 以 `--feedback` 挂载，做一轮含两次搜索的对话，日志交出并跑一遍 `tools/feedback_replay.py`——轮次卡片与汇总可读，作交付证据。不阻断归档（B06 先例：归档后证据到货），证据到货后回写 roadmap 记录区与 O-09

## Workflow follow-up

- 代码审核（@reviewer 对照本 change 制品），修复后复验。
- 归档 change；主 specs 同步（`round-feedback` 新建，`call-log` / `tool-description` 合入 delta）后跑 `openspec validate --specs --strict`。
- 翻台账：B10 登记行翻 ✅、当前批次指针清空、O-09 扫描、roadmap 记录区回写实测数字（真实日志遵守率、token 增量、e2e 耗时）。
- 提交并推送。
