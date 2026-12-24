# Spec Delta

## MODIFIED Requirements

### Requirement: 透传黄金律

参数 SHALL 原样透传给上游（空对象、多余键、深嵌套结构均交上游自行校验，代理不拦截）；上游返回值 SHALL 原样透传给下游——不截断、不设代理级超时、不净化内容（唯一明文例外：上游 OAuth 需人工登录时，调用 SHALL 挂起等待登录，从调用进入等待起总计不超过 180 秒，见 `upstream-oauth`）。上游 JSON-RPC 错误（连接已关闭除外）SHALL 保持错误码与 data 原样、错误形态不变，message 末尾追加自描述摘要 `[upstream jsonrpc error: code=<code>, data=<json 摘要>]`（data 缺失时省略 data 段；摘要按 Unicode 码点截 500，超出取前 497 + `...`）；上游带内错误结果（`is_error=true`）SHALL 原样透传。

#### Scenario: 正常调用透传

- **WHEN** 以合法 target 与参数调用且上游正常返回
- **THEN** 下游收到上游返回值原样

#### Scenario: 上游错误原样

- **WHEN** 上游工具抛错（如 boom 工具）
- **THEN** 下游收到的错误为上游错误原样（带内错误结果不变；协议错误保留 code/data 与错误形态，仅 message 富化），与代理级错误可区分

#### Scenario: 上游协议错误自描述

- **WHEN** 上游以 JSON-RPC 错误拒绝调用（code=-32000、message 为通用文案、data 含诊断信息）
- **THEN** 下游收到的仍是 JSON-RPC 错误且 code/data 与上游一致，message 末尾追加 `[upstream jsonrpc error: code=-32000, data=<摘要>]`，最差宿主只显示 message 时也能判断错误性质

#### Scenario: 协议错误无 data

- **WHEN** 上游 JSON-RPC 错误不带 data
- **THEN** 富化摘要只含 `code=<code>` 段，不输出空 data 占位

#### Scenario: 100KB 大响应不截断

- **WHEN** 上游返回约 100KB 内容（firehose 型工具）
- **THEN** 下游收到完整内容，无截断或净化

#### Scenario: 慢工具不提前掐断

- **WHEN** 上游工具耗时较长（如 sleep 5s）
- **THEN** 代理不因超时提前返回错误

#### Scenario: 多余参数交上游校验

- **WHEN** params 含上游 schema 未定义的键
- **THEN** 代理原样转发，由上游接受或拒绝

#### Scenario: OAuth 登录后本次调用自动重试

- **WHEN** 已上线 OAuth 上游在 invoke 时 token 被拒且续期失败，登录在 180 秒内完成
- **THEN** 同一次调用自动用新 token 重试并原样返回上游结果

#### Scenario: OAuth 登录等待超时

- **WHEN** invoke 触发的 OAuth 登录等待从调用进入起达到 180 秒仍未完成
- **THEN** 返回自包含的 `transport_failure` 代理级错误，不无限挂起
