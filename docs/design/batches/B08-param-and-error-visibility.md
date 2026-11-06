# B08 param-and-error-visibility —— 调用自纠信息可见性

> 状态：✅ 已归档 2026-11-06（OpenSpec change：`openspec/changes/archive/2026-11-06-b08-param-and-error-visibility/`；主 specs 同步 `tool-search` / `tool-invoke` / `call-log`）
> 形态：功能批

## 背景（真实客户端日志证据）

2026-11-06 用户以 Cherry Studio 挂载真实上游（`market-cmapi00073260`，阿里云 MaaS 市场行情 MCP，102 工具）产出的 `call_log.jsonl` 分析（11:51–14:48，76 次调用）暴露两个信息可见性缺口：

1. **搜索结果不带参数描述，模型构造不出合法参数。** 上游 `search` 的 `type` 是**枚举码**（`21`=基金、`11`=沪深京A股…），枚举表只写在 `inputSchema.properties.type.description` 里；代理的 `search_mcp_tool` 渲染只给 `type (string)`。模型只能按直觉传 `"基金"` / `"沪深京A股"` / `"股票"` / `"fund"`，上游对非法 type **静默返回** `{"code":0,"message":"success","totalCount":0,"data":[]}`。日志中 14 次 `search` 调用，**12 次成功但零命中**（另 1 次网关错误、1 次缺 `type` 报 40001）；模型反复缩短关键词重试（`工银新兴制造混合A → 工银新兴制造 → 新兴制造`、`嘉实资源精选 → 嘉实资源 → 资源精选 → 嘉实`），全部无效——错的是 `type` 不是 key。
2. **上游协议错误的 message 无信息量，模型误判并白改参数。** 日志中 4 次 `upstream_error`，代理与下游拿到的都是网关通用文案 `"Server returned an error response"`。复测证实这是**网关瞬时故障**（同参数重放成功，含被模型改掉的 `fundCode` 单数形式）；模型因为看不到 code/data，把瞬时故障当参数错误——14:46:08 失败后把 `fundCode` 改成 `fundCodes`，14:34:08 失败后缩短关键词。

探针实证（2026-11-06，直连上游）：同一 key 换合法枚举码后全部命中——`type="21", key="000218"` → `totalCount=1`（国泰黄金ETF联接A）；`key="黄金ETF联接"` → 16 条；`key="资源精选"` → 24 条；`type="基金"` → 0 条。进程内实验实证（`mcp` SDK 2.3.0）：工具函数抛 `MCPError` 会被服务端**原样**转成 JSON-RPC error 下发，`code`/`message`/`data` 三样全部保留——协议层并未丢失细节，缺的是"宿主只向模型呈现 message"时的自描述能力，以及调用日志里 `str(exc)` 丢掉的 code/data。

## 验收画面

### 参数描述可见

模型搜索后直接拿到参数的合法取值，无需二次探测：

```
market-cmapi00073260__search - 综合标的搜索...
  params:
  - pageSize (integer, optional) - 页长。 最小值:1; 最大值:500; 示例值: 10
  - type (string) - 搜索类型多个用,隔开 枚举值: 11:沪深A股;12:沪深指数;13:ETF基准指数;21:基金;22:ETF;23:LOF;27:基金经理;28:基金公司;29-基金主题;31:港股;71:申万1级行业;72:申万2级行业;81:聚源概念;82:财联社概念 示例值: 11
  - pageNum (integer, optional) - 页码。 最小值:1; 示例值: 1
  - key (string, optional) - 关键字 示例值: 比亚迪
```

- 每个参数一行：`- 名 (类型[, optional]) - 描述`；无描述的参数只到 `(类型[, optional])`。
- 描述折叠为单行（连续空白归一为单个空格），**完整渲染、不截断**——枚举/约束原文必须完整可见。
- 只影响 `matches` 与 `partial` 分支（这两个分支返回工具列表）；`over_threshold` / `signpost` / `empty_keywords` 本就只给提示，渲染不变。
- 体积实测（真实 102 工具索引）：`基金+净值` 9 条 3293→5401 字符、`股票+股本` 4 条 1471→2612、`基金+经理` 2 条 553→920；平均每工具 +234 字符（平均描述 42 码点）、30 条满批约 +7k 字符。参数描述不截断，体积由上游 schema 决定；上述批次仍远小于全量工具定义体积（D-30 体积底线）。

### 错误自描述

上游网关瞬时故障时，模型看到的错误从一句通用文案变为可自纠的信息（若宿主显示 JSON-RPC error 的 data，则本来就可见；本改动保证"最差宿主"只看 message 也够用）：

```
Server returned an error response [upstream jsonrpc error: code=-32000, data={"httpStatus": 502, "requestId": "..."}]
```

- `MCPError` 的 `code` 与 `data` **原样保留**（仍是协议级 JSON-RPC error，形态不变）；只把 `message` 变自描述。
- `data` 为 `null` 时只追加 `code`：`... [upstream jsonrpc error: code=-32000]`。
- `data` 摘要按 Unicode 码点截 500（超出取前 497 + `...`），防日志/上下文膨胀。
- `connection_closed` 分支（代理级自包含错误）不变。
- 调用日志的 `upstream_error` 记录随 `str(exc)` 自动带上富化文案（含 code 与 data 摘要），无需新增日志字段。

确定性验收：

- `uv run pytest` 全绿。
- 单测覆盖：参数描述渲染（枚举表完整可见、折叠空白、超长描述完整渲染不截断、无描述参数原样、`params: none` 不变、over_threshold 不含参数行）；MCPError 富化（message 含 code/data、`exc.code`/`exc.data` 不变、无 data 只带 code、data 非 JSON 可序列化时降级为 `str`、data 摘要 497/500/501 截断边界、connection_closed 回归）；调用日志 `upstream_error` 记录含富化文案。
- **更新既有断言**：`tests/e2e/test_b_search.py:356-357` 两处单行 `params: …` 格式断言随多行渲染同步改写；`tests/unit/test_search_presentation.py` 的子串断言与 `params: none` 断言应保持通过（不改语义）；`tests/unit/test_invoke.py::test_upstream_mcp_error_is_reraised_as_protocol_error` 仍成立，另补富化断言。连跑前先跑一遍全量确认无其他隐藏断言。
- E2E 新增协议错误用例：demo 上游工具抛 `MCPError`，经代理 invoke 后下游收到 `MCPError`，message 含 code/data 摘要且 code/data 属性不变（既有 `itops__boom` 是 RuntimeError→带内错误路径，不覆盖此形态）。

## 边界

- 不改变搜索匹配域：参数描述本来就在索引行原文里参与整行匹配（D-22），本批只改**渲染**。
- 不做语义提取：不解析描述里的"枚举值/最小值"另造结构化约束，原文折叠照录（防代理变成语义解释者，黄金律 1 的职责边界）。
- 不把参数描述注入 `search_mcp_tool` 的 description（那会随工具数增长，破坏 D-13 的"按服务数增长"口径）。
- 不改 `over_threshold` / `signpost` / `empty_keywords` 分支文案与体积。
- 不改三工具签名、不改 `_status.json`、不改 stdout、不新增 settings 键（500 是错误摘要渲染常量；参数描述不设上限）。
- 不改带内错误路径（上游 `CallToolResult(is_error=True)` 原样透传，现状已完整）。
- 不改变协议错误的下发形态：仍是 JSON-RPC error（不转成带内 `is_error` 结果——那会丢错误码语义，见 D-35 被否备选）。
- 说明与错误原文是上游内容、可为非英文；代理追加的包裹文案用英文（D-18）。

## 实施要点

- **渲染**（`src/grep_mcp_tools/search.py`）：`_render_params` 从单行 `params: 名 (类型), …` 改为多行列表；每个参数 `- 名 (类型[, optional]) - 折叠描述`。折叠复用与工具描述一致的 `" ".join(text.split())`；参数描述完整渲染、不截断。`_clip(text, limit)` 仅用于错误 data 摘要（500 码点），两处共用一套码点截断语义。
- **错误富化**（`src/grep_mcp_tools/server.py`）：`invoke()` 的 `MCPError` 非 `connection_closed` 分支由裸 `raise` 改为 `raise MCPError(code, 富化 message, data)`；富化格式 `f"{message} [upstream jsonrpc error: code={code}, data={摘要}]"`（无 data 时省略 `, data=…`）；`data` 摘要 `json.dumps(data, ensure_ascii=False, default=str)` 后截 500。日志侧 `_observe` 的 `str(exc)` 自然携带富化文案。
- **测试义务**：先写失败单测再实现（TDD）；E2E 新建独立 demo 变体 `tests/e2e/demo_servers/itops_protocol.py`（最小工具集 + 抛 `MCPError` 的 `protocol_boom`），按既有变体模式（独立 spawn + 独立 config）接入 `test_c_invoke.py`；**不动共享 `itops.py`**（其工具数 12 被 8+ 处既有断言锁定），净增进程数受控。
- **文档回写**：architecture 读路径与透传路径、调用日志条目；decisions 新增 D-34/D-35；vision 价值账单次搜索体积口径补实测增量；roadmap 登记与指针。
- **spec delta 点名**：`openspec/specs/tool-invoke/spec.md` 的"上游返回值与错误 SHALL 原样透传"与其 Scenario"下游收到的错误为上游错误原样"、`openspec/specs/call-log/spec.md` 的错误"原样传播"表述，需随本批修订为"错误码与数据原样、message 富化（D-35）"——这是对既有 SHALL 的语义修订，`/opsx-propose` 时勿遗漏。

## 依赖与关联

- 前置批次：B02（读路径渲染、注入面）、B06（调用日志）
- 关联决策：D-05（完整定义 → 本批补齐参数描述）、D-18（响应语言）、D-22（匹配域不变）、D-30（体积底线）、D-32（日志格式）、D-33（码点截断先例）
- 与 B05 的关系：本批修的是真实客户端实测暴露的可用性缺口，插在 B05 发布之前
- 与 B04 的关系：参数可见性提升可能改善选择成功率（B04 的 `selection_error` 归因）；可选用 B04 测试台复跑观察，不作 gate

## 记录

- 2026-11-06 落盘：用户提供 Cherry Studio 真实调用日志（`call_log.jsonl`，76 次调用）并要求分析问题；定位两个根因（参数描述不可见导致 12 次搜索零命中；协议错误 message 无信息量导致模型误判瞬时故障）。用户裁定问题 2 采用"错误自描述透传"方案（富化 message、保 code/data）。新增 D-34/D-35，登记 B08（功能批，插在 B05 前）。
- 2026-11-06 实施中裁定（用户）：参数描述**不截断**（原方案每参数限 240 码点作废）——枚举/约束原文必须完整可见，体积由上游 schema 决定。D-34、验收画面、实施要点与 vision 体积口径同步修改；`_clip` 仅保留给错误 data 摘要。
- 2026-11-06 归档：change 归档、主 specs 同步（tool-search / tool-invoke / call-log）。实施：`_render_params` 多行渲染（折叠单行、完整不截断）；`_enrich_upstream_error`（code/data 原样、message 富化、data 摘要 500 码点、序列化失败降级）；新增 `itops_protocol.py` 变体与 E2E 协议错误用例。验证：unit 280 过 / 1 既有失败（`config.example` fallback）、e2e `-n 4` 85 例 126.78s（首跑 2 例既有并发抖动、复跑全绿）、`openspec validate --strict` 通过、真实 102 工具索引冒烟枚举表完整可见。代码审核无第一层问题；第二层（架构记录残留 240、不可序列化用例未命中降级分支、边界覆盖、重复日志测试、docstring 计数）已全部修复。

