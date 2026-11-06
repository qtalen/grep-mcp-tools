# Design

## Context

当前注入面（B02）由 `SEARCH_TRIGGER_TEXT` + `render_search_description()` 拼成单行服务清单；`LiveServer` 只有 `name` / `tool_count`，签名也只含这两项。上游连接由 `UpstreamConnection` 持有，握手成功后可用 `Client.instructions` 读到上游服务级说明；config 条目目前只有传输字段，未知字段被静默忽略。真实客户端反馈见 `proposal.md - Why`。

相关契约：`docs/design/architecture.md`『注入面』『config 格式』，`openspec/specs/tool-description/spec.md`、`upstream-config/spec.md`，决策 D-09/D-13/D-33。

## Goals / Non-Goals

**Goals:**

- config 服务条目可写 `description`，并在 `search_mcp_tool` 的 description 中显示。
- 无 config 说明时，用上游 `initialize.instructions` 零配置兜底；连接不可达时不显示旧说明。
- 服务清单改为多行 bullet，说明单行、按码点截 160，签名覆盖最终说明文本。
- 静态触发文案与搜索提示去掉 e2e 夹具示例，并加回归测试防复活。

**Non-Goals:**

- 不把说明写进 JSONL 索引，不参与关键词匹配（服务级词会扩散到该服务全部工具）。
- 不做 config 热加载、不做说明的富文本/多行/图标/排序配置。
- 不新增 settings 键、不改三工具签名、不改 `_status.json` 与调用日志格式。
- 不改变上游 `instructions` 的语义，只读取并截取展示。

## Decisions

### D1. 字段放在服务条目，而不是 settings

`ServerEntry` 增加 `description: str | None`，与 `command`/`url` 同层。理由：说明天然属于某个服务，跟条目一起增删；不需要在 settings 里维护 `name → 说明` 的第二张表。备选（global `settings.server_descriptions`）会让配置出现两个真相源，否决。

解析规则：`entry.get("description")` 非 `None` 且非 `str` → `ConfigError`；`str.strip()` 后为空 → `None`；其余保留（内部空白在渲染时折叠）。未知服务条目字段维持现状（忽略），不因此扩大校验面。

### D2. `instructions` 存在 `UpstreamConnection`，不进健康注册表

`UpstreamConnection` 增加 `instructions: str | None`：

- `start()` 置 `None`（重连先清旧值）。
- `_run()` 握手成功后，仅当 `entry.description is None` 时读取 `client.instructions`；`try/except` 包住，异常按 `None` 处理，绝不影响 live 状态与索引落盘。
- 索引写盘失败把连接置死的分支一并清 `instructions`。
- `stop()` 清空，维持“非 live 态无旧说明”。

理由：健康注册表只表达健康态；`_status.json` 与调用日志的字段契约不应因展示层扩展而变。`ProxyServer` 本来持有 `connections`，合成 live 清单时可直接取。备选（`HealthEntry.instructions`）会污染健康快照契约，否决。

### D3. 生效优先级在 `ProxyServer` 合成 live 清单时解析

新增 `ProxyServer._live_servers()`：以 `registry.live_servers()` 为骨架，逐个补：

```python
entry = config.servers.get(name)
connection = self.connections.get(name)
description = entry.description if entry is not None else None
if description is None and connection is not None:
    description = getattr(connection, "instructions", None)
```

`_render_search_description()`、`_current_roster_signature()` 与 `ProxyServer.search()` 统一使用它。测试里的 Fake 上游没有 `instructions` 时用 `getattr` 兜底；config 无该服务或 connections 无该键时说明为 `None`。备选（在 `HealthRegistry.live_servers()` 里拼）会让健康层依赖 config/connection，否决。

### D4. 归一化与截断放在 `search.py` 的共享纯函数

新增常量 `SERVICE_DESCRIPTION_MAX_CHARS = 160` 与 `_service_description_text(text)`：

1. `" ".join(text.split())` 折叠单行；
2. 折叠后为空 → 返回 `None`（`None` 与空串统一为“无说明”，避免签名与渲染对空值处理不一致）；
3. `len(text) > 160` → `text[:157] + "..."`（Python `len` 即 Unicode 码点；不做额外 `rstrip`，保证“前 157 码点 + 省略号 = 总长 160”）。

`render_search_description()` 与 `roster_signature()` 共用同一个函数，且 `LiveServer.description` 的渲染/签名取值同源，保证“签名 = 渲染文本的决定因素”，避免两处裁剪不一致导致假 list_changed。备选（在 config 解析/连接层裁剪）会让原始值丢失，且 instructions 路径仍要在渲染层再裁一次。

### D5. 服务清单改为多行 bullet

渲染：

```
Connected services:
- hr (8 tools): Employee records, leave and payroll.
- itops (12 tools)
(1 unavailable - run check_mcp_status)
```

超上限时 header 为 `Connected services (of M):`；空配置/全挂文案维持原样。理由：说明是自然语言，单行逗号列表在多个服务时不可读；多行也让“有说明/无说明”两种行形态自然共存。备选（保持单行追加说明）会让长说明与相邻服务粘连，否决。B04 消融剥离器按 `\n\nConnected services` 标记剥到结尾，bullet 化不影响。

### D6. 说明只进被动信道

`Available services:` 路标、`check_mcp_status`、JSONL 索引均不含服务说明。理由：说明是服务级文本，若进入搜索匹配域会让该服务全部工具命中同一个词，直接推高 `over_threshold`；路标保持紧凑，符合 D-23 的“计数+指针”纪律。

### D7. 静态文案与提示去夹具化，并用测试锁死

`SEARCH_TRIGGER_TEXT` 改成领域中立措辞；`search.py` 三处提示改为引用“已连接服务名 / Connected services”。新增单测用词边界扫描产品文案中的 `hr` / `leave` / `itops` / `audit` / `fleet_gen`，防止后续再复制夹具示例。

## Risks / Trade-offs

- **常驻体积增长** → 每条说明硬上限 160 码点；默认最多 15 个服务，最坏约 +2.4k 字符。vision 价值账已补口径。
- **上游 `instructions` 不可信文本进入 description** → 与直挂上游同信任模型；只截 160 码点、只进被动信道，不进搜索结果（已接受风险同步更新）。
- **SDK 属性可用性** → `mcp==2.3.0` 的 `Client.instructions` 已核实存在；读取失败按无说明处理，不影响握手。
- **e2e fixture 改动影响既有断言** → 给 `hr.py` 只加 `instructions=`，不新增工具、不改工具数；D 区既有断言按新格式更新。
- **工作区既有未提交改动** → `config.example.json` 的 `fallback_sample_size` 已被用户改为 30，与契约默认 10 不一致，`test_config_example` 因此失败；本批只追加 `description` 示例，不擅自回退用户改动，最终验证如实报告该既有失败。

## Migration Plan

无迁移：字段可选，不写行为完全不变；主 specs 归档时同步。回滚只需移除字段读取与说明渲染，配置无需改动。

## Open Questions

无。
