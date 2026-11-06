# Proposal

## Why

在真实客户端（Cherry Studio）里做集成测试时，代理侧没有任何调用记录：模型的搜索关键词、搜索分支、invoke 的 target/参数、代理级错误类型、响应体积都只存在于客户端 UI，无法导出、无法聚合，也无法据此判断"模型使用是否符合预期"。现有 `tests/agent` transcript 只覆盖自驱测试台的模型消息与调用，不覆盖真实客户端场景。

需要一个人控、默认关闭的调用日志开关：开启时把每次下游工具调用落成结构化 JSONL，交给分析方离线复盘；关闭时产品行为与现在完全一致。

## What Changes

- 新增 argv 开关 `--call-log [path]`（默认关；缺省路径 = config 同目录 `call_log.jsonl`，相对路径按 config 目录解析）。
- 新增 `call_log.jsonl` 记录：`startup`（版本/pid/config 路径/settings/健康快照）、`session`（下游 initialize）、`call`（工具、原始 args、耗时、is_error、error_kind、响应体积与正文；search 另带结构化 outcome 与 targets）。
- `error_kind` 九值源头结构化：`invalid_target` / `server_not_configured` / `tool_not_in_index` / `server_unreachable` / `connection_closed` / `transport_failure` / `upstream_error` / `internal` / `null`。
- 截断策略：search/status 响应全文；invoke 响应 4000 字符；三工具 `args` 序列化后 8000 字符；`response_chars`/`args_chars` 恒写截断前总长。
- 写盘语义：启动期打开失败 fail-fast（退出 2）；运行期写盘失败记一行 stderr、绝不影响工具调用；开启时 stderr 一行 `call log enabled: <path>`。
- 内部调整：`ProxyServer.search()` 返回 `SearchResponse` 对象（closure 取 `.text`）；三工具 closure 加观测包装；`invoke()` 分支标注 `error_kind`。三工具签名、settings 键表、stdout 零污染均不变。

## Capabilities

### New Capabilities

- `call-log`: 真实客户端调用观测——argv 开关、JSONL 记录格式与字段、error_kind 分类、截断与 fail-fast/fail-soft 语义、敏感边界（config 内容永不入日志）。

### Modified Capabilities

（无：三工具签名、config 格式、健康通道、搜索/透传行为均不变。）

## Impact

- 代码：`src/grep_mcp_tools/__main__.py`（新增参数）、`src/grep_mcp_tools/server.py`（观测挂点与 error_kind 标注）、新增 `src/grep_mcp_tools/calllog.py`。
- 测试：新增 `tests/unit/test_calllog.py`、`tests/unit/test_cli_call_log.py`、`tests/unit/test_call_log_wiring.py`、`tests/e2e/test_g_call_log.py`。
- 依赖：无新增（stdlib `json`/`asyncio`/`datetime`）。
- 兼容性：默认关闭，无破坏性变更；不改变 stdout 协议通道与既有 stderr 纪律。
