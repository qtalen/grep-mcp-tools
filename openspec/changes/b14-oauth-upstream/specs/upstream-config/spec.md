# Spec Delta

## ADDED Requirements

### Requirement: HTTP 上游 OAuth 零配置语义

config 格式 MUST 不新增任何 OAuth 专用字段，settings 键表 MUST 保持不变。HTTP/SSE 上游条目的 `headers` 不含 `Authorization`（键名大小写不敏感）时，该条目按启用 OAuth 的上游解析；`headers` 含 `Authorization` 的条目 MUST 保持既有解析与运行行为（不走 OAuth）。OAuth 运行时状态目录固定为 `<config 文件所在目录>/oauth_tokens/`，不提供 settings 覆盖键。

#### Scenario: 仅 url 的条目合法且启用 OAuth

- **WHEN** config 含 `{"mcpServers": {"svc": {"url": "https://example.com/mcp"}}}` 且无其他字段
- **THEN** 配置校验通过，该条目按启用 OAuth 的 HTTP 上游处理，无需填写任何 OAuth 字段

#### Scenario: 带 Authorization 头的条目行为不变

- **WHEN** 某 HTTP 或 SSE 条目的 `headers` 含 `Authorization`
- **THEN** 解析结果与既有实现一致，运行期不挂 OAuth、不读写 `oauth_tokens/`、不弹登录

#### Scenario: 未知 settings 键仍 fail-fast

- **WHEN** config 的 settings 含一个未知键（如拼写错误的 `oauth_dir`）
- **THEN** 启动按结构错误 fail-fast 退出并指认未知键
