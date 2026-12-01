# Design

## Context

动机见 `proposal.md - Why`；行为契约见 `specs/round-feedback`、`specs/call-log`、`specs/tool-description`。现状约束（B06 实现）：`CallLog` 用 `asyncio.Lock` 分配 `seq` 并 append；三工具以 closure 包装在 `_observe` 里计时、落盘、原样传播；`_SessionCapture` 中间件能看见 initialize 的 `ctx.params`（已从中取 `protocolVersion`）；`SearchResponse.tools` 已包含 `[loose]` 补充条目（`search.py` partial 分支）。

## Goals / Non-Goals

**Goals：**
- 让报告能钉到本进程的真实调用上（核对块），而不是又一份孤立文本
- 默认关时对三工具、settings、stdout 零影响
- 校验失败的报告也留下证据（invalid 记录），且不破坏后续轮的切分

**Non-Goals：**
- 代理不做语义判断（不评价报告内容、不比对任务期望工具）
- 不做实时分析、不做人工标注界面；离线脚本不进包

## Decisions

1. **第四个工具，而非给三工具加参数**。加参数会改变被测模型的行为（观测者效应）并让模型自报成为必填路径；独立工具 + `--feedback` 默认关把影响限制在显式测试部署（同 D-31 的开关纪律）。默认产品面仍三工具。
2. **签名全可选、校验在代理内部**。SDK 严格类型（`Literal`/必填）会在入口拒绝坏报告——按 B06：被 schema 拒绝的调用不进日志，等于标签静默丢失。宽松签名 + `validate_report` 让坏报告也落盘（`invalid`）并可重报。备选：严格 schema + 接受丢失（不可观测，否决）。
3. **窗口状态放代理内存，seq 来自 `CallLog.call()` 返回值（`int | None`，序列化失败路径不分配 seq 时返回 None，tracker 跳过喂入），写盘与喂入同一把反馈锁**。报告关闭一轮后清空已消费事件（批次文档「history 裁剪到窗口起点」）；invalid/orphan 不清空，保证重报能接管同窗。备选：预分配 seq（改变 B06 的 seq=写盘顺序语义）；`_observe` 写盘后无锁喂入（报告可插在两者之间造成 seq 真空带，否决）。
4. **空闲间隔用「下一次开始 − 上一次结束」**（开始 = `ts − duration_ms`）。用记录 `ts` 的间隔会把一个跑 12 分钟的 invoke 劈成两轮；end→start 只量真正的空闲。阈值 10 分钟为代码常量（观测参数不进 settings，D-31 精神），离线脚本可覆盖。
5. **invalid 不关窗**。invalid 是“模型没报对”，不是“这轮结束”；若关窗，重报会把本轮调用错切成 `unreported`。窗口只在 `round_status=reported` 时推进；orphan（校验通过但窗口无 search/invoke）同样不推进。
6. **字段写入策略按“是否服务核对”分**：`startup.feedback` 与 `session.client` 恒写（日志自描述、与开关无关）；`loose_targets` / `shown_by` / `feedback` 块仅在 `--feedback` 开启时写（它们服务核对与反馈分析，且 `shown_by` 需要 tracker 内存）。`--call-log` 单独使用时 call 记录形状与 B06 一致。
7. **report 的 `args` 归一化 + 20000 上限**。归一化保证 `unverified_claims` 与入库的 `used_targets` 同源；20000 上限独立于三工具的 8000，避免字段一多就触发整条截断（各字段仍由源头上限约束）。invalid 记原始参数，保留模型真实输入。
8. **指路句在 `_register_search_tool` 内追加**。该函数是 `search_mcp_tool` 的唯一注册入口（构造时 `_register_tools` 与刷新后 `sync_after_refresh` 都经它），因此指路句不会在重注册后丢失；`invoke_this_tool` 只注册一次，在 `_register_tools` 内拼接。不改签名计算（签名基于服务清单与说明，不含该句），不触发额外 list_changed。备选：在 `_register_tools` 内拼接（重注册后丢失，否决）；并入 `_render_search_description`（与刷新重注册耦合、无收益，否决）。
9. **clientInfo 在 middleware 侧取**：`_SessionCapture` 已处理 initialize/`server/discover`，顺手从 `ctx.params.clientInfo` 取 `{name, version}`，取不到写 null、不阻塞握手。
10. **离线脚本独立于产品**：`tools/feedback_replay.py` 纯读日志 + 可选旁挂 annotations；只读导入产品常量（`FEEDBACK_GAP_SECONDS` / `REPORT_TOOL_NAME`）以保持与代理同口径，不引入额外第三方依赖；测试用 `importlib` 按路径加载（`tools/` 不是包）。

## Risks / Trade-offs

- **观测者效应**（第四工具改变搜索/调用行为）→ 本批不验，O-09 以真实日志对比 11-30 基线。
- **遵守率**（弱模型不报/晚报/空报）→ 第一个指标看 `unreported`/`orphan`/`invalid` 占比；超两成再议加码。
- **自报偏差**（`outcome` 是自评）→ `prev_round_verdict` 回看 + `user_message` 对照 + 旁挂人工修正。
- **隐私**（报告含用户消息原文）→ 默认关、本地日志、gitignore、README 醒目警告；与 invoke params 同敏感级。
- **同进程多话题交错**（可能混轮）→ `topic` 标签供离线索引，不改变切分。
- **进程重启**（窗口与 `shown_by` 清零）→ 接受；跨轮靠日志离线拼。
- **`shown_by` 增长**（热门 target 累积）→ v1 不设上限，离线只取最近 N 条展示；膨胀再议。
- **报告体积**（字段多、上限放宽）→ 每轮多几百输出 token，仅开启时产生；实测回写 vision 价值账。
- **e2e 预算**（新增一次进程拉起 +6~7s）→ `-n 4` 守 150s；默认关的“恰三工具”断言复用既有无 feedback 变体、不新增拉起，开启态固定只加一条进程，超线时压缩该进程内的调用序列而不再加第二条。

## Migration Plan

无迁移：默认关（`--feedback` 与 `--call-log` 都未提供）时行为与 v0.1.0 完全一致；`--call-log` 单独使用时 `startup` / `session` 各多一个并列字段（`feedback` / `client`），属加法、非破坏。启用反馈只需部署侧 argv 加 `--feedback`，不涉及配置格式变更；回滚即移除该参数。README 与设计圣经同步标注“仅限测试/诊断、日志含用户消息原文”。

## Open Questions

无。
