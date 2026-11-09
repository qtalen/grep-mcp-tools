# Tasks

## 1. 单测先行（红）

- [x] 1.1 在 `tests/unit/test_description_injection.py` 增加 `check_mcp_status` description 断言：① 声明正常任务不调用；② 已连接服务清单指向 `search_mcp_tool` 的 description；③ 三触发齐备（search/invoke 出错、响应或 description 指针、用户主动询问）；④ 不再把"想知道当前哪些服务在线"作为调用理由。运行 `uv run pytest tests/unit/test_description_injection.py -q`，确认新用例先红（现文案不满足）

## 2. 文案与断言转绿

- [x] 2.1 改写 `src/grep_mcp_tools/server.py` 的 `STATUS_DESCRIPTION`：默认克制 + 三触发 + 服务清单 redirect + 服务不可用时提醒用户；运行 `uv run pytest tests/unit/test_description_injection.py -q` 转绿
- [x] 2.2 全仓搜索旧文案残留（`grep "Report upstream service health"`、`grep "currently connected"`）；`no upstream services currently connected` 属 D-15/D-23 被动文案，保留不动；确认无测试/文档依赖旧描述措辞，有则同步并说明

## 3. 集成验证

- [x] 3.1 运行 `uv run pytest tests/unit -q`，确认除既有 `config.example` fallback 失败外全绿
- [x] 3.2 运行 `uv run pytest tests/e2e -n 4 -q`，确认全绿且耗时 ≤150s
- [x] 3.3 运行 `openspec validate "check-status-call-policy" --strict` 与 `openspec validate --specs --strict`

## 4. 设计圣经同步

- [x] 4.1 `docs/design/decisions.md` 新增 D-37（`check_mcp_status` 默认克制调用策略 + 三触发 + 被动指针为合法触发；注明不翻 D-01/D-15/D-23），复读该条与 D-01/D-15/D-23 无冲突
- [x] 4.2 `docs/design/vision.md` 常驻 token 账按新版文案微调（如"三工具接口 ~650"一行），数值与实测方向一致即可

## Workflow follow-up

- 对照 change 制品完成代码审核并修复第一层问题（AGENTS.md @reviewer 纪律）；设计圣经变更（D-37、vision token 账）单独过审。
- 归档 change 并同步主 spec `upstream-health`；顺带在 Purpose 补半句涵盖"check_mcp_status 的调用策略声明"。
- 翻台账：`docs/design/roadmap.md` 记录本变更落地结果（小改，不新增批次行）。
- 提交并推送代码。
