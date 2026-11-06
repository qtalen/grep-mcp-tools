# Proposal

## Why

B07 把服务级说明上限定为 160 个 Unicode 码点。真实客户端使用后用户反馈：160 字符写不下一个完整的能力说明（尤其是中文），说明经常被截在半句话上。用户裁定放宽到 500 个字符。

## What Changes

- 服务级说明上限从 160 个 Unicode 码点改为 500；超出时取前 497 码点 + `...`（含省略号总长 500）。
- 同步更新 `docs/design` 契约（D-13/D-33、架构注入面、vision 价值账、B07 批次文档）与主 spec `tool-description`。
- 单测边界改为 499/500/501/中文/第 497 码点为空格；E2E 截断用例改为 600 码点输入、断言前 497 + `...`。
- 不新增 settings 键，不改三工具签名、索引、日志、stdout。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `tool-description`: 服务级说明长度上限由 160 码点改为 500 码点（截断前缀 157→497）。

## Impact

- 代码：`src/grep_mcp_tools/search.py` 的 `SERVICE_DESCRIPTION_MAX_CHARS` 与 docstring。
- 测试：`tests/unit/test_search_description.py`、`tests/e2e/test_d_description.py` 的边界与截断用例。
- 契约：主 spec `tool-description` 同步；设计圣经已按第 1 步更新。
- 体积：默认最多 15 个可见服务，说明写满时最坏约 +7.5k 字符；vision 价值账已如实标注并建议只给需要的服务写说明。
