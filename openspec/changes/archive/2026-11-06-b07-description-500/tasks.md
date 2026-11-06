# Tasks

## 1. 单测边界改为 500

- [x] 1.1 先改失败单测：`tests/unit/test_search_description.py` 的边界用例改为 499/500/501、中文 501、第 497 码点为空格；运行 `uv run pytest tests/unit/test_search_description.py -q` 确认先红
- [x] 1.2 把 `SERVICE_DESCRIPTION_MAX_CHARS` 改为 500 并更新 docstring；运行 `uv run pytest tests/unit/test_search_description.py -q` 转绿

## 2. E2E 截断用例

- [x] 2.1 更新 `tests/e2e/test_d_description.py` 的长说明用例为 600 码点输入、断言前 497 + `...`；运行 `uv run pytest tests/e2e/test_d_description.py -q` 全绿

## 3. 集成验证

- [x] 3.1 运行 `uv run pytest tests/unit -q`，确认除既有 `config.example` fallback 失败外全绿
- [x] 3.2 运行 `uv run pytest tests/e2e -n 4 -q`，确认耗时 ≤150s 且全绿
- [x] 3.3 运行 `openspec validate "b07-description-500" --strict` 与 `openspec validate --specs --strict`

## Workflow follow-up

- 对照 change 制品完成代码审核并修复第一层问题。
- 归档 change 并同步主 spec `tool-description`。
- 翻台账：roadmap/architecture/B07 批次文档记录更正落地结果。
- 提交并推送代码。
