# Design

## Context

- 现状渲染：`src/grep_mcp_tools/search.py` 的 `_render_tool` → `_render_params` 只输出 `params: 名 (类型[, optional]), …` 单行；参数 description 只参与匹配域（整行 JSON），不进入响应文本。
- 现状错误：`server.py:invoke()` 捕获 `MCPError` 后，`connection_closed` 走代理级错误，其余 `_error_kind.set("upstream_error")` 后裸 `raise`；`_observe` 落日志取 `str(exc)`。
- 已实证事实：`mcp` SDK 2.3.0 服务端把工具函数抛出的 `MCPError` 原样转成 JSON-RPC error 下发（code/message/data 全保留）；`MCPError.__str__` 只返回 message。
- 约束：真·grep 匹配域不变；三工具签名、settings 键表、stdout 零污染不变；日志 `response` 截断策略不变（invoke 4000 字符）。
- 既有断言：`tests/e2e/test_b_search.py:356-357` 断言单行 `params:` 文本；`tests/unit/test_search_presentation.py` 为子串断言；`tests/unit/test_invoke.py::test_upstream_mcp_error_is_reraised_as_protocol_error` 断言抛 `MCPError`。

## Goals / Non-Goals

**Goals:**

- 搜索结果让 agent 一次拿到构造合法 invoke 所需的信息（参数名、类型、必填、描述/枚举）。
- 上游协议错误在"最差宿主只显示 message"时仍可自纠；调用日志保留 code/data 诊断力。
- 两处改动均可被确定性测试锁定（单测 + E2E）。

**Non-Goals:**

- 不解析/重写参数描述里的枚举语义（不做结构化约束提取）。
- 不改变匹配域、不改变超量/路标/空关键词分支。
- 不把协议错误转成带内 `is_error` 结果。
- 不改带内错误路径与 SDK schema 拒绝路径的既有行为。

## Decisions

### D1 参数渲染改为多行列表，抽共享截断函数

`_render_params` 输出：

```
  params:
  - type (string) - 搜索类型… 枚举值: 11:沪深京A股;21:基金;…
  - key (string, optional) - 关键字 示例值: 比亚迪
```

- 每个参数一行，保持 `名 (类型[, optional])` 前缀不变（既有子串断言可继续通过），仅在有条目描述时追加 ` - 描述`。
- 描述折叠复用工具描述的同一手法 `" ".join(text.split())`。
- 新增 `_clip(text, limit)`：按 Unicode 码点截断，超长取 `text[:limit-3] + "..."`；仅用于错误 data 摘要（500）。参数描述完整渲染、不截断（见 D2）。
- 备选否决：保持单行 `params: a (t) - desc, b (t) - desc`——长描述下不可读且容易与 `,` 分隔混淆；只渲染 required 参数——约束不总位于必填参数。

### D2 参数描述完整渲染、不设上限

- 用户裁定：参数描述是构造合法参数的唯一依据（枚举/约束原文），截断会切掉合法性信息——因此只做空白折叠，**不做任何截断**；体积由上游 schema 决定，接受。
- 实测（102 工具索引）：参数描述平均 42 码点；计入渲染后平均每工具 +234 字符，2~9 条批次 +0.4~2.1k 字符，仍低于全量定义体积（D-30 底线）。
- 备选否决：每参数按码点截断 240/120（用户否决——会切掉枚举表）；按字节计长（中文被腰斩）；语义提取"枚举/取值范围"另造结构化字段（代理变语义解释者）。

### D3 协议错误富化：重建 MCPError，保 code/data

`invoke()` 的 `MCPError` 非 `connection_closed` 分支：

```python
_error_kind.set("upstream_error")
raise MCPError(exc.code, _enrich_upstream_error(exc), exc.data)
```

`_enrich_upstream_error`：`f"{exc.message} [upstream jsonrpc error: code={exc.code}, data={_clip(data_json, 500)}]"`；`exc.data is None` 时省略 `, data=…` 段。

- 保留 `exc.code` 与 `exc.data` 原值（同一对象），下游仍是 JSON-RPC error，错误形态与错误码不变。
- `data` 序列化：`json.dumps(exc.data, ensure_ascii=False, default=str)`；任何异常降级为 `str(exc.data)`（不因日志/展示序列化失败而改变错误传播）。
- 备选否决：转带内 `CallToolResult(is_error=True)`——实验证明协议层本就完整透传 code/data，转形态会丢 JSON-RPC 错误码语义且改变下游可观察行为；只改日志——模型仍盲；丢弃原 message——丢失上游原始措辞。

### D4 调用日志随 `str(exc)` 自然富化，不加字段

`_observe` 的异常分支已记 `response=str(exc)`；`MCPError.__str__` 返回 message，因此富化自动进入日志，`error_kind: "upstream_error"` 语义不变。避免新增日志字段（破坏 D-32 的固定词表与既有消费者）。

### D5 测试策略

- 单测：`_render_params`/`_clip` 边界（239/240/241、中文、空白折叠、无描述、`params: none`）；`invoke` 富化（含/不含 data、非 JSON 可序列化 data、497/500/501 截断、`connection_closed` 回归、`exc.code`/`exc.data` 保留）；调用日志 `upstream_error` 记录含富化文案。
- E2E：`tests/e2e/demo_servers/itops.py` 新增抛 `MCPError` 的工具（如 `protocol_boom`），`test_c_invoke.py` 断言下游收到 `MCPError` 且 message 含 code/data、属性不变；`test_b_search.py` 两处单行 `params:` 断言改为新格式。
- TDD 顺序：先写失败测试，再实现。

## Risks / Trade-offs

- [搜索结果体积增大，挤压上下文] → 只影响返回列表的 matches/partial 分支；参数描述不设上限、体积由上游 schema 决定，实测平均每工具 +234 字符、2~9 条批次 +0.4~2.1k 字符；D-30 体积指标可持续观测。
- [参数描述是上游不可信文本，注入面扩大] → 与直挂上游同信任模型，代理不净化；已在决策台账"已接受风险"登记。
- [宿主同时显示 error.message 与 error.data 造成信息重复] → 接受；重复不影响正确性，且保证只显示 message 的宿主可用。
- [既有 E2E/单测断言随渲染格式变化] → 批次文档列出必改断言清单，TDD 先跑全量确认。
- [`data` 极大时摘要序列化开销] → `_clip` 在序列化后截断，`json.dumps` 本身对异常结构已有 `default=str` 兜底；上游 `data` 通常很小，可接受。
