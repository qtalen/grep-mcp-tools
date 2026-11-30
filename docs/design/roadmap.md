# 路线图（三个账本）

> 行数红线：150 行（触线即减法，见 product-design-bible skill 写作纪律 7）。记录区为全项目唯一流水账（architecture/vision 不设记录内容、仅留指针，D-38）；触线减法可合并压缩历史记录（同事件重复记法压一条，事实不可改写）。

## 里程碑表

| 里程碑 | 定义 | 判据 | 状态 |
|---|---|---|---|
| M1 内部可用 | 代理全行为面 + 确定性质量全绿 | B01-B03 完成；`uv run pytest tests/e2e -n 4` 全绿（Windows 本机热跑 <150s，见 D-28）；probe 可演示 | ✅ 已达成 2026-11-05（B01-B03 全归档；e2e 75 例、`-n 4` 112.9~132.8s；probe 管道冒烟可用） |
| M2 效果已证明 | 四条成功标准由 A/B 实验达标（D-30） | B04 完成：发现率 ≥80%、召回率 ≥80%（a 臂 25 个非负样本总体）、选择成功率差 ≤10pp、常驻省 ≥80% 且单次搜索批次 < 全量 | ❌ 未达成 2026-11-05（D-30 重判：发现 100%、召回 100%、常驻 87.8%、单次批次 1312<20811 三项达标；选择差 a 23/30 vs b 29/30 = **−6**，超出 ≤3/10pp。t2 新任务下 a 1/5 vs b 4/5） |
| M3 公开发布 | PyPI 0.1.0 可安装 | B05 完成：干净环境 `uvx grep-mcp-tools@0.1.0` 拉起可用 | ⬜ |

> **当前批次指针**：下一个开工批次 = **B05**（登记表顺序即执行顺序；此指针随归档更新）。

## 批次登记表（顺序即执行顺序，可重排）

| 批次 | 一句话意图 | 形态 | 状态 | 依赖 |
|---|---|---|---|---|
| [B01 行走骨架](batches/B01-walking-skeleton.md) | 最小代理全链路 + 交互探针 | 功能批 | ✅ 已归档 2026-11-04 | — |
| [B02 行为面补全](batches/B02-full-behavior.md) | 定时刷新、description 注入、fail-soft 自愈全套 | 功能批 | ✅ 已归档 2026-11-05 | B01 |
| [B03 E2E 全矩阵](batches/B03-e2e-matrix.md) | 六区 75 例确定性自动化 | 地基批 | ✅ 已归档 2026-11-05 | B02 |
| [B04 agent 测试台](batches/B04-agent-harness.md) | 真 LLM 量化效果：A/B 基线 + 消融 | 地基批 | ✅ 已归档 2026-11-05 | B03 |
| [B06 调用日志](batches/B06-call-log.md) | 真实客户端（Cherry Studio）调用观测：argv 开关 + JSONL 调用记录 | 地基批 | ✅ 已归档 2026-11-06 | B02（行为面） |
| [B07 服务级说明注入](batches/B07-service-description.md) | config/上游说明里的服务能力摘要注入 `search_mcp_tool` description | 功能批 | ✅ 已归档 2026-11-06 | B02（注入面） |
| [B08 调用自纠信息可见性](batches/B08-param-and-error-visibility.md) | 搜索结果补参数描述（枚举/约束可见）+ 上游协议错误富化（code/data 可见） | 功能批 | ✅ 已归档 2026-11-06 | B02（渲染）/ B06（日志） |
| [B09 拆词召回补充](batches/B09-split-keyword-recall.md) | AND=0 分支补关键词拆片段匹配（中文 2-gram / ASCII 边界），补充条目 `[loose]` 标注 | 功能批 | ✅ 已归档 2026-11-06 | B02（读路径）/ B08（同文件，须先完成） |
| [B05 发布](batches/B05-release-pypi.md) | PyPI 公共包 0.1.0 | 功能批 | ⬜ 未开工 | B03（B04 结果可引述） |

## 开放项与遗留总账（会醒的东西：🔴 已触发 / 💤 睡眠 / ✅ 关闭）

| ID | 项 | 出处 | 说明 | 触发条件 | 状态 |
|---|---|---|---|---|---|
| O-01 | 公司内部 PyPI 镜像切换 | D-19 | 公司若建 devpi/nexus 镜像，分发从公共 PyPI 切内部源，一行配置 | 公司镜像建成 → 切换 | 💤 |
| O-02 | 多模型矩阵 | D-21 | 强/弱模型各跑一轮 agent 套件，摸清产品赌注的模型边界；B04 已给出弱模型基线 | M2 翻 ✅ → 立项评估 | 💤 |
| O-03 | B04 判分：跨服务只读探索 | B04/D-30 | 目标已正确调用 + 额外跨服务只读探索（如 `docs__search_docs`）是否算选择失败；严格口径 −4~−6 差距主要源于此，压着 M2 重判 | B06 真实客户端日志到货 → 用户裁决 | 🔴 已触发（证据 2026-11-06 到货） |
| O-04 | E2E 并发抖动 | B06/B08 | `test_all_healthy_status_has_no_warning` 等共享 fixture 用例在 `-n 4` 下偶发握手竞争超时，单独复跑通过，未定位 | 再复现一次 → 升定位批；连续 3 批全绿 → 关闭 | 🔴 已触发（B06、B08 两度出现） |
| O-05 | 召回盲区：AND 排他性表达不了工具间依赖 | B09/D-36 | `matches` 分支（AND 命中 > 0）下，措辞与任务关键词无交集的前置工具（上游生态自带的入口/翻译器类工具，如名称→代码）被排他挡在批次外；拆词补充层只作用于 AND=0，不覆盖。是否成害取决于上游生态，代理不内置"入口工具"语义（中立边界）；处置：先用 B07/D-33 服务级说明通道在部署侧写清前置工具用法，代码层机制（字段加权等）仅在多部署复现且说明通道无效时再议；2026-11-30 单部署日志验证未见盲区（数字与口径见记录） | 多部署复现且说明通道无效 → 评估立批 | 💤 |
| O-06 | 模板与实例骨架漂移 | skill/templates | templates.md 里程碑表/批次登记表骨架列序与 roadmap 实例不一致（实例 5 列、链接内嵌）；非本次机制升级引入，可能是设计内适配 | 下次收口复盘 → 统一或确认设计内 | 💤 |

### 已关闭项（索引，详见记录/批次文档）

- ✅ 探索性调用判分偏严（B04）→ 裁决 D-29，现行口径见 D-30 / O-03
- ✅ t2 词汇失配（B04）→ 已修订重跑，结论并入 O-03 跨服务探索观察
- ✅ 召回失败归因：超量拒绝 / OR 截断（B04）→ `retrieval_miss`=0，B09 追加缓解
- ✅ B04 判分误判：裸词 `starred`（B04）→ 词表已修 + 否定邻域排除 + 回归测试
- ✅ B01 遗留：startup summary 措辞 / `terminate_on_close` 多等 30s（B01）→ B03 落地 / D-27
- ✅ config.example fallback 与契约默认不一致（B07）→ 2026-11-09 确认不复现

## 记录

> 格式：日期 + 编号(B/D/O，机制类事件可无编号) + 事实 + 关键数字；自足、不引实现工具路径；事实不改写，同事件重复记法可合并压缩（D-38）。

- 2026-11-04 探索修订：三工具签名（D-01 修订，新增 `check_mcp_status`）；B02 意图移除"HTTP 上游"（三传输握手提前入 B01）；健康注册表与健康通道（D-23）；config 校验清单（含大小写不敏感重名、传输消歧、服务名白名单）；匹配域明确为整行扫描（D-22 补）；排序定死（OR 主键=命中词数、并列位置序）；握手跨上游并发；注入清单字典序选取；`_status.json` 最小契约与原子写；"本轮=最近一次握手尝试轮"定义；愿景 token 账 ~500→~650、L1 表述同步。
- 2026-11-04 B01 实施与审核回写：SDK 钉 `mcp==2.3.0`（v2 API，词汇替换 FastMCP→MCPServer、ClientSession→Client）；连接模型补"每上游专用任务持有 AsyncExitStack"（anyio cancel scope 同任务约束）与 loopback 上游绕过系统代理（D-24）；config 白名单措辞修正（`__` 禁令需显式检查）；0 工具上游须删除上一轮索引文件；HTTP/SSE invoke 读超时显式置无限（D-06）；索引写盘失败按 fail-soft 记 unreachable；settings 整数键 ≥1、未知键 fail-fast、相对 `index_dir` 按 config 目录解析；config 读取容忍 BOM；空配置路标改为"no upstream services are configured"。
- 2026-11-04 B01 归档与设计审核回写：登记行翻 ✅ 压索引；M1 标为进行中（1/3 批次）；当前批次指针推进到 B02；B01 审核遗留（startup summary 措辞、`terminate_on_close` 多等 30s、json 文件内重复键检测）转入开放项总账；开放项表改名（并入 B01 遗留）；startup summary 期望文案定为 `x/y upstreams connected`；`terminate_on_close` 裁决 D-27（`terminate_on_close=False`）；同一 JSON 文件内字面重复键维持"接受现状"；注入面补 list_changed 双线机制（D-25）；进程组回收标注"B03 落地"；M2 判据口径见 D-26；B01 契约已回写 architecture（0 工具删旧索引、读超时无限、BOM、settings 校验、相对 index_dir），新裁决 D-24 已入台账；愿景补「关键约束」节（三工具与 token 账不变）。
- 2026-11-04 B02 change 审核回写：`handshake_timeout` 适用面扩展至刷新重拉（超时按失败走自愈）；补刷新轮日志纪律与退出时序（cancel 刷新先于 close_all）；旧代能力位 `tools.listChanged=false`（SDK 默认 NotificationOptions 全 False）需 wrap `create_initialization_options` 修正——细则见批次文档与 change design。
- 2026-11-05 B02 归档：登记行翻 ✅ 压索引；M1 标为进行中（2/3 批次）；当前批次指针推进到 B03。B02 契约已同步主 specs（新建 tool-description capability，tool-index/tool-invoke/upstream-health 合入刷新与通知 requirements）；实施记录（含 SDK 2.3.0 新代协议通知投递认知）见归档 change 的 design.md。
- 2026-11-05 B03 落盘与实施回写：M1 判据补耗时口径（Windows 本机 150s、设计目标热跑 ~100s；`<60s` 改作将来 Linux CI 闸门，D-28）；B03 批次文档补执行结构（subprocess 黑盒、共享/独享 fixture、刷新簇、`wait_until` + stderr 事件源）、假上游补齐（gizmos/empty/blackhole/mutable、fleet_gen `--count`）与产品改动面（startup summary 措辞、Windows 孤儿回收先测后修）；判据改 `-n 4` 并行（75 例串行 ~300s、`-n 4` 129~133s；`-n 6` 会因并发争抢握手超时）；孤儿回收实测已达标、未改产品代码；新增 dev 依赖 pytest-xdist；B01 遗留 startup summary 措辞翻 ✅。
- 2026-11-05 B03 归档：登记行翻 ✅ 压索引；M1 里程碑达成（3/3 批次）；当前批次指针推进到 B04。B03 契约已同步主 specs（新建 connection-lifecycle；upstream-health 启动摘要改 connected）；进程组回收标注由"B03 落地"改为"B03 已验证"（E 区孤儿用例实测达标，SDK Windows Job Object）；性能预算由 F 区冒烟锁定（1000+ 工具搜索实测 18~22ms，阈值断言 200ms）；实施与审核记录见归档 change 的 design.md。
- 2026-11-05 B04 归档：登记行翻 ✅ 压索引；当前批次指针推进到 B05。本批为纯测试设施（`skip_specs`，主 specs 无变化）；新增 `tests/agent/` 四臂测试台（代理 3 工具 / 直挂 71 工具 / 关注入 / 关路标；判分与报告是 transcript 纯函数；常驻 token 用 API `prompt_tokens` 差值隔离测量并落盘 `resident.json`）与 `tests/shared/proc.py`，dev 依赖新增 `openai`/`python-dotenv`；测试台模型改为只读项目根 `.env`（`python-dotenv`）。实测（D-29 主口径）：代理 25/30 vs 直挂 26/30（差 −1，M2 达标）、自发现 100%、常驻缩减 87.8%；严格口径对照 21/30 vs 25/30（差 −4）；消融 a/c/d 无差异。观察项（探索性调用判分偏严、t2 词汇失配两臂全败）转入开放项总账；实施与审核记录见归档 change 的 design.md。
- 2026-11-05 B04 判分更正（归档后复盘）：负样本完成断言词表裸词 `starred` 误伤真实回答（"点 Star 按钮" / GitHub API `/user/starred/`），直挂臂 t5 4/5→5/5，**M2 由"边界达标"更正为"未达标"**（代理 21/30 vs 直挂 25/30，差 −4 ≈ −13.3pp）。已修词表 + 否定邻域排除 + 真实 transcript 回归测试；`--judge-only` 重判，未重跑 API。
- 2026-11-05 B04 口径裁决（D-29）：用户裁决将任务成功率改为"任务完成"口径（同服务只读探索允许、跨服务/写操作仍失败），严格口径保留仅作对照。重判后 **M2 达成**：主口径代理 25/30 vs 直挂 26/30（差 −1）、自发现 100%、常驻缩减 87.8%；严格口径 21/30 vs 25/30（差 −4）。批次文档判分表、任务定义与报告口径同步；代码修复旧 verdict 兼容、写工具重复调用、严格口径单源统计。
- 2026-11-05 B04 愿景对齐与召回口径回写（D-30）：用户重新确认成功 = **召回**（目标在返回批次）+ **选择**（模型自选可接受工具）+ **体积**（批次比全量省），不要求搜索精确命中；返回 30~80 个工具均可；成功画面从三条改为四条（发现/召回/选择/节省）。判分改三层并新增失败归因（`retrieval_miss` / `selection_error` / `task_invalid` / `gave_up`），召回判定看 `search_mcp_tool` 返回批次而非"是否精确调用"；搜索节补召回口径与两处已知截断风险（超量拒绝、OR 兜底 10 条）；中文关键词表述更正为"索引英文时中文词不命中，需模型自行翻译"；选择成功率差以全部样本为分母，召回失败计入产品侧；t2 任务文本改为"审计日志保留多久"（上游返回 400 days）；产品代码与契约不变（超量拒绝/OR 截断先看 `retrieval_miss` 归因）。M2 状态改为待重判，重判 120 份 + 重跑 t2 后回写。
- 2026-11-05 D-30 实施回写：判分三层落到 `tests/agent/`（`Verdict` 增 `recall_hit`/`search_chars`/`search_calls`/`failure_kind`；`metrics` 增召回率/搜索体积/归因；`report` 增 M2 四条与归因表；`run.py` 增 `--force`，`resident.json` 持久化 `full_index_chars`）。**M2 未达成**：选择差 −6（a 23/30 vs b 29/30），其余三项达标（发现 100%、召回 100%、常驻 87.8%、单次批次 1312<20811）；t2 新任务下 a 1/5 vs b 4/5，失败全为跨服务 docs 只读探索。新增开放项"跨服务只读探索判分"待裁决；"召回失败归因"因 `retrieval_miss`=0 关闭。产品代码与契约不变。
- 2026-11-05 `b04-recall-judging` 归档（`openspec/changes/archive/2026-11-05-b04-recall-judging/`，`skip_specs`，主 specs 无变化）；代码审核发现的 3 个边界 bug（体积回退仍参与 gate、部分重跑写 0 覆盖基准、异常兜底 verdict 缺新字段）已修复，221 tests 绿。
- 2026-11-06 B06 落盘：登记调用日志批次（地基批）并排到 B05 之前（用户 Cherry Studio 真实客户端测试需要提前）；当前批次指针推进至 B06；新裁决 D-31（开关挂 argv）/D-32（记录格式）；开放项补 B06 观测盲区，跨服务只读探索判分补真实客户端证据来源。契约：`--call-log` 默认关、JSONL 三类 kind、error_kind 九值（含 `internal`）、invoke response 截 4000、args 截 8000、startup 只记 config 路径、启动打开失败 fail-fast / 运行写盘失败 fail-soft；三工具签名、settings 键表、stdout 零污染契约均不变。
- 2026-11-06 B06 归档：登记行翻 ✅ 压索引；当前批次指针推进至 B05；主 specs 新增 `call-log` capability（9 requirements）。实施：`calllog.py` + `--call-log`；session 覆盖 initialize 与 server/discover；search/status 全文、invoke 4000、args 8000；contextvar 源头标注 error_kind。验证：新增单测 33 例、e2e G 区 3 例；`uv run pytest tests/e2e -n 4` 复跑 78 例 115.9s（≤150s）；全量 516 过 / 1 失败（唯一失败为工作区未提交的 `config.example.json` fallback 10→30，与本批无关）。观察：`test_all_healthy_status_has_no_warning` 并行跑偶发一次握手竞争失败（复跑全绿），已入开放项。
- 2026-11-06 B07 落盘：Cherry Studio 真实客户端反馈——`search_mcp_tool` 静态触发文案仍是 e2e 夹具示例，且服务清单只有名+工具数、无法表达服务能力。用户裁定 config 增加可选 `description`、上游 `instructions` 兜底、多行 bullet + 每条说明按 Unicode 码点截 160（含省略号）；登记 B07（功能批，插在 B05 前），当前批次指针推进至 B07；新增 D-33，修订 D-09/D-13。契约：config 格式补可选 `description`；说明折叠单行、签名含说明文本；响应文本语言补"服务说明为用户/上游原文、可为非英文"；读路径收窄提示示例去夹具化。愿景保密口径补例外——用户显式编写的服务 `description` 注入被动 description 信道，其余 config 字段仍不落盘、不进搜索响应。
- 2026-11-06 B07 归档：登记行翻 ✅ 压索引；当前批次指针回 B05；主 specs 同步 `tool-description`（多行清单、服务级说明、签名含说明）与 `upstream-config`（可选 `description` 字段）。实施：config 字段 fail-fast + 空白归一；`ServerEntry.description` + `UpstreamConnection.instructions`（握手采集、停止/不可达清空、读失败 fail-soft）；`ProxyServer._live_servers()` config 优先；160 码点截断与签名共源；说明不入索引/搜索匹配域、不显示在 `Available services:` 路标；静态触发文案与搜索提示去夹具化。验证：unit 243 过（1 例既有 `config.example` fallback 失败，已入开放项）、e2e 82 例 `-n 4` 115.1s、全量 553 过 / 1 既有失败、`openspec validate --specs --strict` 8/8；代码审核无第一层问题，两条第二层（docstring、归一化重复）已修。
- 2026-11-06 B07 归档后更正（D-33，用户裁定）：160 码点写不下完整能力说明，服务级说明上限放宽到 500 码点（超出取前 497 + `...`）；已随 change `b07-description-500` 归档同步 D-13/D-33、注入面契约、愿景 token 账（最坏 +7.5k 字符，说明写满时建议只给需要的服务写）与主 spec `tool-description`；代码/测试边界重写，unit 243 过（1 例既有 `config.example` fallback 失败）、e2e 82 例 `-n 4` 133.7s、`openspec validate --specs --strict` 8/8。
- 2026-11-06 B08 落盘：真实客户端调用日志（`call_log.jsonl`，Cherry Studio + 阿里云市场行情上游，76 次调用）分析定位两个可用性缺口——① 搜索结果不带参数描述，模型 14 次 `search` 调用 12 次传非法枚举标签得"成功但零命中"；② 上游网关瞬时故障的通用错误文案让模型误判为参数错误、白改参数。用户裁定错误侧采用"富化 message、保 code/data"方案。登记 B08（功能批，插在 B05 前），新增 D-34（参数描述渲染）/D-35（协议错误富化），当前批次指针推进至 B08。契约：参数描述逐行渲染、折叠单行、完整不截断（原 240 码点方案实施中作废）；协议错误 message 追加 code/data 摘要、JSON-RPC 错误形态与错误码不变；调用日志 `upstream_error` 条目同步为富化后的 `str(exc)`；三工具签名、settings 键表、stdout 零污染契约不变。愿景价值账补参数描述体积增量（实测 +0.4~2.1k 字符，平均每工具 +234 字符），产品主张不变——从"搜得到"补齐到"调得对"。
- 2026-11-06 B08 归档：登记行翻 ✅；当前批次指针推进至 B09；主 specs 同步 `tool-search`（参数逐行渲染、不截断）、`tool-invoke`（协议错误富化保 code/data）、`call-log`（upstream_error 记富化文本）。实施：`search.py` 的 `_clip` + `_render_params` 多行渲染（参数描述折叠单行、完整不截断）；`server.py` 的 `_enrich_upstream_error`（重建同 code/data 的 `MCPError`，message 追加 `[upstream jsonrpc error: code=…, data=…]`，data 摘要截 500 码点；`_clip` 仅供 data 摘要）；新增独立 stdio 变体 `itops_protocol.py` 与 E2E 协议错误用例。验证：unit 280 过 / 1 既有失败（`config.example` fallback）、e2e `-n 4` 85 例 126.78s（首跑 2 例既有并发抖动超时、复跑全绿）、`openspec validate --strict` 通过、真实 102 工具索引冒烟枚举表完整可见。实施中用户裁定参数描述不截断，档案与 D-34 已同步。
- 2026-11-06 B09 落盘：真实日志 17:30 会话 `[概念板块, 成分股]` 未召回 `list_concept_hold_fund`（模型绕道行业工具）——中文复合词整串匹配的结构性缺口。登记 B09（功能批，插在 B05 前、排在 B08 后），新增 D-36（AND=0 分支拆词补充层、`[loose]` 标注、两池合计受样品上限）；`matches` 分支入口型工具召回盲区入开放项待评估。契约：CJK 2-gram / ASCII 边界拆片段、片段子串匹配、整串池优先、两池合计 ≤ `fallback_sample_size`、补充池按命中片段数降序；响应 `kind` 仍为 `partial`。
- 2026-11-06 B09 归档：登记行翻 ✅ 压索引；当前批次指针推进至 B05；主 specs 同步 `tool-search`（OR 兜底扩展 + 拆词片段补充层 requirement、结果格式加 `[loose]`；拆为「OR 兜底与排序定死」+「拆词片段补充层」两条 requirement，原合并版超 500 字符校验线）。实施：`search.py` 新增 `_split_keyword`/`_split_camel_segment`/`_split_keywords` + AND=0 补充池（片段命中 ∧ 不在整串命中全集，`[loose]` 行尾且不进 target）；`total_matches` 与 `outcome.hits` 维持整串口径，K=0 时 partial header 与旧版逐字一致。验证：新增单测 24 例、E2E 夹具 `cjk_concept.py` + 3 例、真实 31 查询重放（目标召回、showing 均值 ≈1.7/最大 10、2 个设计内 signpost→partial 翻转）；unit 284 过 / 1 既有失败（`config.example` fallback）、e2e 85 例 `-n 4` 144.18s、`openspec validate --specs --strict` 8/8；审核无第一层问题，第二层（camelCase 数字边界口径、重放统计口径、类型注解）与建议（CJK 端点/5 字/确定性用例）已修。
- 2026-11-09 `check-status-call-policy` 归档（D-37，小改，不新增批次行；当前批次指针仍为 B05）：`check_mcp_status` description 改为默认克制 + 三触发（search/invoke 出错 / 响应或 description 指针 / 用户主动询问），移除"想知道哪些服务在线"的好奇型触发；被动指针文案原样保留并明确为合法触发。主 spec `upstream-health` 新增「check_mcp_status 的调用策略声明」requirement 并补 Purpose；愿景价值账常驻估算 ~650 → ~700（文案净增 204 字符 ≈ +51 token）。验证：unit 286、e2e 85 例 `-n 4` 134.36s、`openspec validate --strict` / `--specs --strict` 通过；设计圣经与代码各过一轮 reviewer，无第一层问题。`config.example` fallback 开放项同日确认已不复现。
- 2026-11-09 机制：开放项总账引入 O-## 编号、可判真伪触发条件与三态（🔴/💤/✅），归档+登记双扫描；关闭项压索引移出表格；记录行改事实行格式；搬家 4 行（JSON 重复键、B06 盲区→decisions 风险表；治理/白名单、list_changed 精细化→vision Non-Goals（v2 候选收编范围停车场）；HTTP 团队形态去重（Non-Goals 已有同容行））；roadmap 红线 150 行。
- 2026-11-09 O-05 处置评估（真实客户端日志 223 次调用）：证据——21 次调用上游 `search`（名称→代码）中 13 次的前置 `search_mcp_tool` 批次不含该工具，模型表现为依赖会话内记忆补位（推断，待客户端 transcript 佐证）；新会话冷启动存在盲区（结构性推论），本批未致失败（全天 is_error=0）。用户裁定：代理保持中立、不内置"入口工具"语义（该现象是上游生态特有的，机制层是 AND 排他性表达不了工具间依赖）；改用 B07/D-33 服务级说明通道（部署侧 config 写明前置工具用法）验证，代码层机制（字段加权等）暂不立批。部署侧 config.json 为 git 忽略的用户配置、非产品制品，不进 openspec change；本次为纯文档口径校准。config.json 服务说明已加"查具体数据前，先 invoke market-cmapi00073260__search 把产品名称翻译成代码"（渲染归一化 481 码点 ≤ 500）。O-05 保持 💤，触发条件改为"说明通道生效后下一批日志验证冷启动 + 多部署复现且说明通道无效"。
- 2026-11-10 记录单点化（D-38）：流水账统一住本节，`architecture.md`/`vision.md` 撤销记录内容、仅留指针（只放现状）；历史事件并入本时间线并同事件合并压缩（事实不改写）。skill 文档体系同步防呆（architecture/vision 不设记录区）与纪律 7 补"记录条目允许合并压缩，事实不可改写"；AGENTS.md 批次工作流第 8 步改为"契约标注照旧、记录条目一律写 roadmap"。本次为纯文档口径校准，产品代码与 specs 不变。
- 2026-11-30 O-05 验证与真实客户端日志复盘（11-06→11-30，513 次调用：搜索 146 / 调用 363 / 状态 4；单上游 102 工具、61 进程）：代理侧零缺陷（进程内 seq 零断裂、搜索中位 6ms、7 次硬错误全为上游）；被调工具 363/363 在同进程内均有前置搜索且目标曾出现在某次批次中、0 例从未给出即直调；146 次搜索 93% 返回工具（matches 80 / partial 56 / over_threshold 6 / signpost 4），signpost 4 次均为真阴性（索引无"档案/公司资料/重仓/回撤"措辞），partial 中 14 次为单词噪声（一个关键词命中多、其余为 0）；单次批次均值 2.9k 字符、最大 10.9k，均小于全量 34.6k（102 工具名称+描述+参数说明字符数）；常驻省估算 ≈95% ＝ 1 − 代理常驻约 1.8k（三工具说明 1.3k + 服务清单与服务说明 ≤0.6k）/ 34.6k（字符口径，非 API 实测）；B08/B09/D-37 实战验证均生效（枚举可见前上游 `search` 14 次全部失败：中文枚举标签 12 次、`type=fund` 1 次、缺 `type` 1 次 → 可见后 51 次 0 格式错误；`[loose]` 17 次、11 次整串全零靠拆词救回；D-37 提交当日仍有 1 次 status——502 排障，模型按响应内容异常自行判断、非三触发直接命中——11-10 起 0 次）。O-05 验证（口径：按进程分段，"紧邻上一批"＝该调用前最近一次搜索的批次）：上游 `search` 65 次调用 47 次在紧邻上一批、18 次在同进程更早批次、0 次从未给出；11-09 所记"前置批次不含该工具"的情形全部属于"更早批次"一类，即当时的"记忆补位"来源是同进程更早批次（代理自己的输出）而非代理外信息——此为对 11-09 推断的复核修正；本批日志未观测到冷启动盲区致害，触发条件收窄为"多部署复现且说明通道无效 → 评估立批"。遗留与处置：上游把 502 页面包在 `code=0` 内（11-09，2 个并发查询各 ~16s 撞上、模型换关键字并发重试 2 次再撞，墙钟 ~30s 后调 check_mcp_status 确认在线改走他路）→ 代理按透传律不看内容，部署侧服务说明加提示（加后归一化 511 码点、超 500 上限，待修剪至 ≤500）；partial 响应缺逐关键词命中数 → 按 D-37 同款小改（不新增批次行）另立 change；M2 选择差不可由单臂、无标签日志判定，仍待 O-03 裁决 + 重跑 B04。
- 2026-11-30 `partial-keyword-hits` 归档（D-39，小改，不新增批次行；当前批次指针仍为 B05）：partial 响应 header 末尾 `:` 改 `.`，紧接一行 `Keyword hits: <归一化关键词>=<整串命中行数>, ...`（顺序同 header、大小写不敏感子串、不含拆词片段），仅补充层命中时各词为 0；`matches`/`over_threshold`/`signpost`/`empty_keywords`、`total_matches` 与调用日志 `outcome` 均不变。实施期注记：B09 归档所记「K=0 时 partial header 与旧版逐字一致」自此不再成立（非翻案，旧行不改写）。证据与验收：真实日志 56 次 partial 中 14 次单词噪声（`["基金","档案"]` 3 个会话各撞 1 次，按 `startup` 进程边界计、非日志 `kind: session` 记录）；14 组历史查询对真实 102 工具索引重放全部 partial、逐词数字与独立整串计数一致（`基金=35, 档案=0`）。验证：unit 296、e2e 85 例 `-n 4` 127.84s、`openspec validate --strict` / `--specs --strict` 8/8；代码审核无第一层/第二层问题，3 条建议（索引侧大小写、`total_matches` 分歧、单关键词 partial）已补测。顺手修复基线缺陷 `test_config_example_parses`（b57bdc3 已换示例但测试未同步，经用户裁定本次修），单独提交。
