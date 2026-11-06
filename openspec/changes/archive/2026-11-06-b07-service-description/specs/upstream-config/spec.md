# Spec Delta

## MODIFIED Requirements

### Requirement: config 入口与条目格式

代理 SHALL 通过 argv 参数 `--config <path>` 读取 JSON 配置文件。文件按 UTF-8 读取并容忍 BOM（Windows 编辑器常见）。格式与 Claude Code 的 mcpServers 同形：`mcpServers` 映射表 + 可选 `settings` 块。stdio 型条目含 `command`/`args`/`env`；HTTP 型条目含 `url`/`headers`，其中 `"type": "sse"` 表示旧式 HTTP+SSE 传输，缺省为 Streamable HTTP。服务条目 MAY 含可选 `description`（服务级能力说明，仅用于注入 `search_mcp_tool` 的 description；不落 JSONL 索引、不进搜索匹配域）。

#### Scenario: stdio 条目解析

- **WHEN** config 中某服务条目含 `command` 与 `args`
- **THEN** 该服务按 stdio 传输解析，启动时以子进程形态握手

#### Scenario: HTTP 条目缺省为 Streamable HTTP

- **WHEN** 某服务条目含 `url` 且无 `type` 键
- **THEN** 该服务按 Streamable HTTP 传输解析

#### Scenario: SSE 条目解析

- **WHEN** 某服务条目含 `url` 与 `"type": "sse"`
- **THEN** 该服务按旧式 HTTP+SSE 传输解析

#### Scenario: 带 BOM 的 config 可读

- **WHEN** config 文件以 UTF-8 BOM 开头
- **THEN** 代理正常解析并启动

#### Scenario: 服务级 description 可解析

- **WHEN** 某服务条目含字符串 `description`
- **THEN** 该条目解析后的 `ServerEntry.description` 等于该字符串（首尾空白已去除）

#### Scenario: description 非字符串 fail-fast

- **WHEN** 某服务条目的 `description` 值为数字、对象或数组
- **THEN** 启动报错退出，错误信息指认该服务条目与 `description` 字段

#### Scenario: description 空白视同未配置

- **WHEN** 某服务条目的 `description` 为空串或纯空白
- **THEN** 该服务按未配置 `description` 处理，启动不报错
