# B06 call-log —— 真实客户端调用观测

> 状态：✅ 已归档 2026-11-06（change `b06-call-log`；主 specs 新增 `call-log` capability）
> 形态：地基批

## 验收画面

用户在 Cherry Studio 挂载代理（stdio，args 加 `--call-log`），做一轮真实对话后，代理旁落出 `call_log.jsonl`：一行 `startup`（版本/配置/健康快照）、若干 `session`（下游 initialize）、每次工具调用一行 `call`（关键词/分支/targets/invoke 参数/错误分类/响应体积与正文）。把该文件交给分析方即可回答"模型的代理使用是否符合预期"——先搜后调、target 是否原样复制、关键词是否有效、参数是否合规、搜索体积是否省——无需任何口述背景。

不开启 `--call-log` 时行为与现状完全一致：不建文件、不写一行、stderr 无新增。

确定性验收：

- `uv run pytest` 全绿（新增单测 + 一条 e2e 黑盒用例）。
- 默认关：e2e 断言代理运行后 config 目录无 `call_log.jsonl`。
- 开启：e2e 拉起代理，search/invoke/status 各一次后逐行解析 JSONL，断言 kind/字段/顺序/error_kind/search 结构化字段。
- 运行期写盘失败 fail-soft：单测注入不可写目标，断言工具调用仍成功、stderr 一行。
- 启动期打开失败 fail-fast：e2e 断言退出码非零 + stderr 指认路径。

## 边界

- 不记 tools/list 事件；不记刷新轮细节（stderr 既有纪律不变）
- 被 SDK schema 拒绝的调用（未进入工具函数）不进日志——首版接受（挂点 closure 级）；需要时改 middleware
- 不改三工具签名、不改 settings 键表、不改 stdout
- 不滚动/不轮转/不脱敏：仅测试/诊断用途；invoke params/results 是上游业务数据原样落盘，文档标注警告；config 内容永不入日志（startup 只记路径）
- 不做实时分析工具（分析是离线读 JSONL 的事）

## 契约与记录

开关：argv `--call-log [path]`；缺省关。缺省路径 = config 同目录 `call_log.jsonl`；相对路径按 config 文件同目录解析（`index_dir` 同纪律）。开启时 stderr 一行 `call log enabled: <path>`。

落盘：append 单文件 JSONL，UTF-8、`ensure_ascii=False`，一行一 JSON 对象，不轮转；话单为**下游可见调用**（schema 校验之后）的原始参数与原始响应。

| kind | 字段 | 说明 |
|---|---|---|
| `startup` | `seq`(0)、`ts`、`version`、`pid`、`config_path`（仅路径，不记内容）、`settings`、`servers`（`{name: {state, tools[, reason]}}`） | 进程启动写一行；append 模式下按进程分段，日志自描述 |
| `session` | `seq`、`ts`、`protocol`（握手协议版本，取不到记 null） | 下游连接握手（initialize 或新代 `server/discover`）；探测客户端"每聊天重启 vs 常驻复用" |
| `call` | `seq`、`ts`、`tool`、`args`、`duration_ms`、`is_error`、`error_kind`、`response_chars`、`response`；search 另带 `outcome`、`targets` | 三工具通用信封 |

`call` 细分：

- `args`：原始收到的参数，不归一化（保留 `params: null` vs `{}`、`["HR","hr "]` 等模型行为信号）；按 `json.dumps(..., ensure_ascii=False)` 序列化后超过 8000 字符截断，`args_chars` 恒记截断前总长（三工具统一）。
- `response`：search/status 全文；invoke 截断至 4000 字符（`response_chars` 恒记截断前总长）；invoke 多内容时文本拼接、非文本以 `[<type>]` 占位；`upstream_error` 重抛路径 `response` 记 `str(exc)`。
- `outcome`（search）：`{branch, hits}`；`branch` 直接取 `SearchResponse.kind`（`matches`/`partial`/`over_threshold`/`signpost`/`empty_keywords`），`hits` 取 `total_matches`。
- `targets`（search）：`SearchResponse.tools` 的 `server__tool` 列表——target 溯源用集合成员检查，不解析响应文本。
- `error_kind`（invoke）：源头结构化，映射 `invoke()` 分支——`invalid_target` / `server_not_configured` / `tool_not_in_index` / `server_unreachable` / `connection_closed` / `transport_failure` / `upstream_error` / `internal`（search/status 等非 invoke 路径的代理内部异常）/ `null`（成功）。`is_error` 另记 upstream 带内错误。

分析映射（验收用途）：

| 预期行为 | 日志证据 |
|---|---|
| 先搜后调 | 同段 `call` 时序：invoke 前是否有 search |
| target 永远复制 | `invoke.args.target ∈ ∪此前 search 的 targets`；失败即违规，且前三种 `error_kind` 为直接证据 |
| 关键词有效 | `outcome.branch` 分布（`signpost`/`over_threshold` 多 = 关键词差）；`args.keywords` 含非 ASCII = 中文词撞英文索引 |
| 参数合规 | `error_kind = upstream_error` 占比 |
| 搜索体积省 | `response_chars` 聚合；词表对齐 D-30 的 `search_calls`/`search_chars` |

## 挂点与语义

- `__main__.py`：argparse 加 `--call-log`（`nargs="?"`，无值用缺省路径；`default=None` 表示关闭），路径解析后构造记录器并传给 `run_proxy`。
- `server.py`：三工具 closure 包装（计时 → 调用 → 记录，异常也记录后按原语义传播）；`ProxyServer.search()` 内部改为返回 `SearchResponse` 对象（closure 取 `.text` 渲染给下游——内部签名变化，非契约）；`invoke()` 在每条代理级错误分支标注 `error_kind`，`MCPError` 重抛前标 `upstream_error`。
- `calllog.py`（新）：`CallLog` 记录器；`asyncio.Lock` 内分配 `seq` 并 append；同步写 + flush；失败计数并在首次失败时记一行 stderr（不刷屏）；startup/session 事件由 `run_proxy` 与 middleware 侧调用。
- 启动期打开文件失败 → 与 config 错误同级 fail-fast（退出 2）。
- session 事件：复用 `_SessionCapture` middleware 对 initialize 的可见性，尽力取 `protocolVersion`，取不到不阻塞。

## 测试（TDD）

先写失败测试再实现：

- `tests/unit/test_calllog.py`：`seq` 单调、字段完整、截断（4000/8000 + `*_chars`）、append 语义、并发下 `seq` 唯一、运行期写盘失败 fail-soft、`ensure_ascii=False`（中文原样）、invoke 非文本内容占位。
- `tests/unit/test_call_log_wiring.py`：三工具各产生一条记录；search 记录 `outcome`/`targets`；invoke 各类代理错误 `error_kind` 正确；默认关不建文件；失败记录后异常/错误结果原样传播。
- `tests/e2e/test_g_call_log.py`（黑盒）：默认关断言复用既有 e2e 变体（零新增拉起）；开启/fail-fast 各一条新进程，净增约 +6~7s，`-n 4` 仍守 150s 线。

## 依赖与关联

- 前置：B02 行为面（middleware/刷新）；B01-B04 均已归档。可独立于 B05 执行（本批排在 B05 之前，因用户真实客户端测试需要）
- 关联决策：D-01（三工具签名不变）、D-30（体积词表对齐）、D-31（开关挂 argv）、D-32（记录格式）
- 与测试台关系：`tests/agent` transcript 观测"模型消息 + 自驱调用"；本批观测"真实客户端下的调用侧行为"，共享 `search_calls`/`search_chars` 词表，可对照
- 真实客户端日志可为开放项"跨服务只读探索判分"提供现实证据（不自动改 M2 口径）

## 记录

- 2026-11-06 落盘（探索定案）：开关定为 argv `--call-log`（否决工具参数/环境变量/settings 键，D-31）；记录格式定为 JSONL 三 kind + 九值 `error_kind`（含 `internal`）+ invoke response 截 4000、args 截 8000（D-32）；不记 tools/list、接受 schema 拒绝盲区；启动打开失败 fail-fast、运行写盘失败 fail-soft。
- 2026-11-06 审核修订：startup 的 `config` 改为 `config_path`（只记路径，守 vision 密钥边界）；args 截断统一为三工具序列化后 8000，`args_chars` 恒写；`error_kind` 补 `internal` 覆盖 search/status 异常路径；`upstream_error` 重抛路径 `response` 记 `str(exc)`；依赖列改为 B02。
- 2026-11-06 实施（TDD）：新增 `calllog.py`；`__main__` 增 `--call-log`（`nargs="?"` + `const` 哨兵，相对路径按 config 目录）；`ProxyServer.search()` 内部返回 `SearchResponse`，三工具 closure 观测包装，`invoke()` 分支经 contextvar 标注 `error_kind`（不用实例属性，防并发串号）；session 记录同时覆盖 initialize 与 server/discover（SDK 2.3 Client 走后者）。测试：新增 3 个单测文件 33 例 + e2e G 区 3 例；`uv run pytest tests/e2e -n 4` 复跑 78 例 115.9s（≤150s）；全量 516 过 / 1 失败——唯一失败为工作区未提交的 `config.example.json` fallback 10→30 与契约默认值不一致（非本批引入，未改动用户工作区）。字段样例：
  `{"seq":3,"kind":"call","ts":"2026-11-06T15:02:11.417+08:00","tool":"search_mcp_tool","args":{"keywords":["leave"]},"args_chars":27,"duration_ms":2,"is_error":false,"error_kind":null,"response_chars":1312,"response":"1 tool(s) matched [leave]: ...","outcome":{"branch":"matches","hits":1},"targets":["hr__get_leave_balance"]}`
- 2026-11-06 归档：change `b06-call-log` 归档至 `openspec/changes/archive/2026-11-06-b06-call-log/`；主 specs 新增 `call-log`（9 requirements，`openspec validate --specs` 8/8 通过）；roadmap 批次行翻 ✅、指针回 B05。审核修复两轮：设计圣经（3 条第一层）与代码（search/status 误截断、边界测试缺位）均已修并复验。观察：`test_all_healthy_status_has_no_warning` 在 `-n 4` 下偶发一次握手竞争失败（单独跑通过、复跑全绿），已入开放项。
