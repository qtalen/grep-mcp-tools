# Design

## Context

- `ProxyServer`（`server.py`）用三个 closure 注册工具：`search_mcp_tool` → `self.search()`（只返回 `SearchResponse.text`）、`invoke_this_tool` → `self.invoke()`（代理级错误统一返回 is_error 的 `CallToolResult`，上游 `MCPError` 重抛，其余异常转代理级错误）、`check_mcp_status` → `status_text()`。
- `search.py` 的 `SearchResponse` 已带 `kind`（`matches`/`partial`/`over_threshold`/`signpost`/`empty_keywords`）、`tools`、`total_matches`——结构化 outcome/targets 白捡。
- `MCPServer` middleware 已捕获所有入站请求（`_SessionCapture`），可顺带观测 initialize。
- 硬约束：stdout 是 stdio 协议通道；config 内容（`env`/`headers` 密钥）按 vision 永不落 JSONL（D-32 起只记 `config_path`）；三工具签名是稳定契约（D-01）；不改 settings 键表。

## Goals / Non-Goals

**Goals:**

- 人控开关（argv）、默认关、生产零影响；一次真实客户端会话产出可直接离线分析的自描述 JSONL。
- 结构化错误分类（源头标注）与结构化 search outcome/targets，避免依赖文案解析。
- 开启时"打不开就大声失败、运行中写盘失败不伤调用"。

**Non-Goals:**

- 不记 tools/list 事件（首版接受盲区）；不记刷新轮内部细节（stderr 纪律不变）。
- 不做日志轮转、脱敏、实时分析；不做 settings 键（测试开关不进产品契约，D-31）。
- 不改变三工具签名、不改变下游响应内容与体积（截断只在日志侧）。

## Decisions

1. **开关挂 argv（`--call-log [path]`），不挂工具参数**（D-31）。工具参数由被测 LLM 填写，模型不传则日志缺失、偶传则样本有偏；argv 由测试者控制，且与 `--config` 同构。argparse 用 `nargs="?"` 配 `const` 哨兵区分“无值（用缺省路径）”与“未提供（关闭）”，`default=None` 表示关闭。被否：工具参数、settings 键、环境变量、MCP logging 通道。
2. **观测挂点在 closure 层**：包装三工具 closure（开始计时 → 调用 → 记录 → 原样返回/传播）。相比 middleware 单点：拿得到结构化 `error_kind`、`SearchResponse` 与原始 `args`；代价是看不到被 SDK schema 校验拒绝的调用——首版接受（roadmap 开放项）。
3. **`ProxyServer.search()` 内部改返回 `SearchResponse`**，closure 取 `.text` 渲染——只为让观测层拿到 `kind`/`targets`；属内部签名调整，非契约变化。
4. **`error_kind` 在 `invoke()` 分支内标注**：每个代理级错误返回点赋对应枚举，`MCPError` 重抛前标 `upstream_error`，成功为 null；上游带内错误（`is_error=true` 结果、无异常）保持 `error_kind=null`；`search`/`status` 与任何未分类异常在 closure 兜底记 `internal`。传递机制钉死为 contextvar 或随返回值携带，**不用实例属性**——跨上游并发 invoke 的 await 交错会让实例属性串号。被否：离线按 "Proxy error:" 前缀分类（文案微调即折断）。
5. **记录器 `calllog.py`**：`CallLog` 持文件句柄；`asyncio.Lock` 内分配 `seq` 并同步 append + flush（事件循环单线程写，锁保证并发调用下顺序与行完整性）。写失败计数，首次失败记一行 stderr，后续静默；不影响调用返回值。
6. **启动期打开失败 fail-fast（退出 2）**：与 `--config` 错误同级；否则用户以为在记、实际没记，测试结论失真。
7. **截断**：search/status 全文；invoke response 4000；三工具 `args` 按 `json.dumps(..., ensure_ascii=False)` 序列化后 8000；`response_chars`/`args_chars` 恒写截断前总长（无条件字段，便于聚合）。
8. **startup 只记 `config_path`**，不记 config 内容；`servers` 快照取健康注册表（state/tools/reason），不含 env/headers。
9. **session 事件**复用 `_SessionCapture` 的握手可见性（旧代 `initialize` 与新代 `server/discover` 均记）；`protocol` 从 params/`_meta`/`ctx.protocol_version` 尽力取，取不到记 null，不阻塞握手。

## Risks / Trade-offs

- [日志含业务数据] invoke params/results 原样落盘 → 默认关闭；文档与批次边界标注仅测试/诊断；config 内容强制不入日志。
- [运行期磁盘/占用故障] → fail-soft：一行 stderr（去重），调用不受影响。
- [schema 拒绝的坏参数调用看不到] → 接受为已知盲区；需要时改 middleware 挂点（开放项已登记）。
- [并发写交错] → 单事件循环 + `asyncio.Lock` 内同步写一行；`seq` 与行内容同锁分配。
- [e2e 预算] 新增两进程用例 → 复用既有默认关断言，净增约 6~7s，`-n 4` 仍守 150s 线（D-28）。
- [search 内部异常归类] 用 `internal` 而非伪造 `null`，避免把失败谎报成成功。

## Migration Plan

无迁移：默认关闭，行为不变；开启只需在宿主 MCP 服务器 args 中追加 `--call-log`。回滚 = 去掉该参数。

## Open Questions

无（tools/list 与 schema 拒绝盲区已作为已知边界记录，不阻塞本批）。
