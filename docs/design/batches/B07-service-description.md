# B07 service-description —— 服务级说明注入

> 状态：✅ 已归档 2026-11-06（OpenSpec change：`openspec/changes/archive/2026-11-06-b07-service-description/`；主 specs 同步 `tool-description` / `upstream-config`）
> 形态：功能批

## 验收画面

用户在 `config.json` 的某个上游条目里写一句能力说明，下游 `tools/list` 里 `search_mcp_tool` 的 description 随即带上这句说明：

```json
"market-cmapi00073260": {
  "type": "http",
  "url": "https://...",
  "headers": { "Authorization": "Bearer ..." },
  "description": "中国 A 股行情、公司财务与市场数据查询"
}
```

```
Connected services:
- market-cmapi00073260 (102 tools): 中国 A 股行情、公司财务与市场数据查询
- hr (8 tools): Employee records, leave and payroll for the demo HR service.
- itops (12 tools)
(1 unavailable - run check_mcp_status)
```

- 写了 `description` 的服务显示 config 文案；没写的服务用上游 `initialize` 返回的 `instructions` 兜底；两者都没有时只显示名字与工具数。
- config 文案优先于上游 `instructions`。
- 说明折叠成单行，按 Unicode 码点计总长 ≤500；超出时取前 497 码点 + `...`（含省略号总长 500）。
- 服务数超上限时 header 降级为 `Connected services (of M):`，条目仍为多行 bullet；死者计数后缀、空配置/全挂文案、签名变化才重注册并通知的既有行为全部不变。

```
Connected services (of 23):
- audit (3 tools)
- hr (8 tools): Employee records, leave and payroll for the demo HR service.
(2 unavailable - run check_mcp_status)
```


Cherry Studio 复测画面：挂载真实上游后，`search_mcp_tool` 的 description 不再出现 `hr` / `leave` / `records` 等 e2e 夹具示例，而是领域中立的触发文案 + 真实服务名与能力说明。

确定性验收：

- `uv run pytest` 全绿。
- 单测覆盖：config 字段解析与类型 fail-fast、多行渲染、config 优先于 instructions、instructions 读取失败 fail-soft、500 码点截断边界（499/500/501/中文/第 497 码点为空格；归档后更正口径，当批按 160 验收，新边界用例随更正 change 补齐）、签名含说明文本、静态文案无夹具词。
- 更新既有断言：`tests/unit/test_search_description.py` 的单行逗号列表断言、`tests/e2e/test_b_search.py` 的 `(e.g. "hr leave")` 断言随文案改造同步更新。
- E2E D 区新增黑盒用例：config 说明注入、instructions 兜底、config 优先、截断。给共享 fixture `hr.py` 的 `MCPServer(...)` 补 `instructions=`（不新增工具、不改工具数断言），使兜底用例可复用既有共享变体；config 优先/截断用例按需新建小变体，净增进程数受控。

## 边界

- 不把服务说明写入 JSONL 索引，也不让它进入搜索匹配域（服务级词会命中该服务全部工具，容易触发超量拒绝）。
- 服务说明只进 `search_mcp_tool` 的 description（被动信道）；搜索结果里的 `Available services:` 路标仍只有名+工具数。
- 不做 config 热加载：`description` 修改需重启进程；`instructions` 随重连刷新。
- 不新增 settings 键；500 字符是渲染常量，不做配置项。
- 不改三工具签名、不改 `_status.json` 字段、不改 stdout。
- 不保证 `instructions` 存在：大多数上游不提供，缺失时退回“名+工具数”。
- 说明是用户/上游内容，可为非英文；代理生成的包裹文案仍用英文（D-18）。

## 实施要点

- **config**：`ServerEntry` 新增可选 `description: str | None`；非字符串 fail-fast；解析时去首尾空白、空串归 None，内部空白与换行在渲染时折叠。仍是 Claude Code `mcpServers` 的超集，不写该字段行为完全不变。
- **instructions 采集**：`UpstreamConnection` 新增 `instructions` 字段；握手成功（含刷新同回合自愈重连）后读取 `Client.instructions`，失败或缺失记 None（说明读取失败绝不影响握手）；`stop()` / 不可达态清空，防止 listing 显示旧说明。
- **生效优先级**：`ProxyServer` 合成 live 服务清单时取 `config.servers[name].description or connection.instructions or None`；config 文案优先。
- **渲染**：`LiveServer` 新增 `description`；服务清单从单行逗号列表改为多行 bullet（`Connected services:` 后每行 `- 名 (N tools): 说明`）。说明在进入清单前折叠单行并按码点截断（总长 ≤500：超出取前 497 码点 + `...`）；无说明时该行只到 `(N tools)`。
- **签名**：`roster_signature` 纳入最终说明文本；说明变化（如重连后 instructions 变化）按既有路径重注册并尽力通知。
- **静态文案去夹具化**：`SEARCH_TRIGGER_TEXT` 删除 `records, HR, operations, deployments, tickets, audits, reports...` 与 `["hr", "leave"]`；`search.py` 的超量收窄提示、双零路标提示、空关键词 Usage 删除 `hr leave` / `leave, hr` 示例，改为引用“已连接服务名 / Connected services”。
- **优先级来源**：说明只用于被动信道；搜索结果里的 `Available services:` 路标维持名+工具数（避免服务级词扩散为搜索命中）。
- **测试义务**：先写失败单测再实现；e2e D 区扩展复用共享 fixture，控制总耗时仍守 D-28 的 `-n 4` 150s 线。

## 依赖与关联

- 前置批次：B02（description 动态注入、签名、list_changed 双线）
- 关联决策：D-09（config 超集扩展）、D-13（2026-11-06 修订）、D-18（响应语言）、D-23（被动信道计数）、D-25（通知尽力而为）、D-33（服务级说明注入）
- 与 B05 的关系：本批为真实客户端反馈驱动的功能补丁，插在 B05 发布之前，避免把无说明的 description 发上 PyPI
- 与 B04 的关系：触发文案消融实验保留旧结论；本批只修文案内容，不改注入机制。B04 消融剥离器按 `\n\nConnected services` 标记剥到结尾，服务清单 bullet 化不影响其逻辑（已核对 `tests/agent/ablate.py`）。

## 记录

- 2026-11-06 落盘：用户在 Cherry Studio 实测发现 `search_mcp_tool` 的静态触发文案仍是 e2e 夹具示例（hr/leave/records 等），且动态清单只有名+工具数、无法表达服务能力。用户裁定：config 每个上游可写 `description`，注入 description；多行 bullet、每条 160 字符；config 优先、上游 `instructions` 兜底。新增 D-33，修订 D-09/D-13，架构与愿景补口径。
- 2026-11-06 设计审核修订：架构读路径收窄提示的 `hr leave` 示例同步去夹具化；记录顺序、160 码点语义（前 157 码点 + `...`、不做 rstrip）、fixture instructions 前提、既有断言必改面、token 账上下界补全；vision Non-Goals 与关键约束的保密口径对齐。
- 2026-11-06 change 审核修订：design D4 去掉 `rstrip` 以对齐“总长恰 160”，D3 伪代码改用 `.get()` 防 KeyError；归一化空值统一返回 None；upstream-config 场景收敛到本 capability 可断言；tasks 补 157 位为空格的边界与路标不含说明断言。
- 2026-11-06 实施（TDD）：新增 `ServerEntry.description`、`UpstreamConnection.instructions`、`LiveServer.description` 与 `_service_description_text`；`ProxyServer._live_servers()` 合成 config → instructions 优先级；服务清单改多行 bullet；签名含最终说明；触发文案与三处搜索提示去夹具化；`hr.py` 共享 fixture 补 `instructions=`。测试：新增 `test_instructions.py`、`test_copy_no_fixtures.py`、E2E D 区 4 例；unit 243 过 / 1 既有失败，e2e 82 例 `-n 4` 115.1s，全量 553 过 / 1 既有失败。
- 2026-11-06 代码审核修订：`render_search_description` docstring 改为多行 bullet；`_read_instructions` 不再重复折叠（保留原文，归一化统一由 search 层共享函数完成）。无第一层问题。
- 2026-11-06 归档：change 归档、主 specs 同步；`openspec validate --specs --strict` 8/8。已知遗留：工作区 `config.example.json` 的 `fallback_sample_size` 仍为 30（契约默认 10），已入开放项总账待用户裁决。
- 2026-11-06 归档后更正（用户裁定）：160 字符写不下完整服务能力说明，上限放宽到 500 码点（超出取前 497 + `...`）；已随 change `b07-description-500` 归档同步 D-13/D-33、架构注入面、愿景 token 账（最坏 +7.5k 字符）与主 spec `tool-description`；代码/测试边界已重写（499/500/501、中文 501、第 497 位空格；E2E 600 码点输入），e2e 82 例 `-n 4` 133.7s。
