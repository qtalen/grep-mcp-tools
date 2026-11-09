# 路线图（三个账本）

> 行数红线：150 行（触线即减法，见 product-design-bible skill 写作纪律 7）。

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
| O-05 | 召回盲区：AND 排他性表达不了工具间依赖 | B09/D-36 | `matches` 分支（AND 命中 > 0）下，措辞与任务关键词无交集的前置工具（上游生态自带的入口/翻译器类工具，如名称→代码）被排他挡在批次外；拆词补充层只作用于 AND=0，不覆盖。是否成害取决于上游生态，代理不内置"入口工具"语义（中立边界）；处置：先用 B07/D-33 服务级说明通道在部署侧写清前置工具用法，代码层机制（字段加权等）仅在多部署复现且说明通道无效时再议 | 说明通道生效后下一批真实客户端日志 → 验证冷启动是否仍需靠会话记忆；多部署复现且说明通道无效 → 评估立批 | 💤 |
| O-06 | 模板与实例骨架漂移 | skill/templates | templates.md 里程碑表/批次登记表骨架列序与 roadmap 实例不一致（实例 5 列、链接内嵌）；非本次机制升级引入，可能是设计内适配 | 下次收口复盘 → 统一或确认设计内 | 💤 |

### 已关闭项（索引，详见记录/批次文档）

- ✅ 探索性调用判分偏严（B04）→ 裁决 D-29，现行口径见 D-30 / O-03
- ✅ t2 词汇失配（B04）→ 已修订重跑，结论并入 O-03 跨服务探索观察
- ✅ 召回失败归因：超量拒绝 / OR 截断（B04）→ `retrieval_miss`=0，B09 追加缓解
- ✅ B04 判分误判：裸词 `starred`（B04）→ 词表已修 + 否定邻域排除 + 回归测试
- ✅ B01 遗留：startup summary 措辞 / `terminate_on_close` 多等 30s（B01）→ B03 落地 / D-27
- ✅ config.example fallback 与契约默认不一致（B07）→ 2026-11-09 确认不复现

## 记录

> 格式：日期 + 编号(B/D/O，机制类事件可无编号) + 事实 + 关键数字；自足、不引实现工具路径（旧记录不改写）。

- 2026-11-04 探索修订：B02 意图移除"HTTP 上游"（三传输握手提前入 B01）。
- 2026-11-04 B01 归档：登记行翻 ✅ 压索引；M1 里程碑标为进行中（1/3 批次）；当前批次指针推进到 B02；B01 审核遗留（startup summary 措辞、`terminate_on_close` 多等 30s、json 文件内重复键检测）转入开放项总账。B01 契约已回写 architecture（0 工具删旧索引、读超时无限、BOM、settings 校验、相对 index_dir），新裁决 D-24 已入台账。
- 2026-11-04 设计审核回写：开放项表改名（并入 B01 遗留）；startup summary 期望文案定为 `x/y upstreams connected`；`terminate_on_close` 裁决 D-27（`terminate_on_close=False`）；同一 JSON 文件内字面重复键维持"接受现状"，不进 E2E 正文。
- 2026-11-05 B02 归档：登记行翻 ✅ 压索引；M1 里程碑标为进行中（2/3 批次）；当前批次指针推进到 B03。B02 契约已同步主 specs（新建 tool-description capability，tool-index/tool-invoke/upstream-health 合入刷新与通知 requirements）；实施记录（含 SDK 2.3.0 新代协议通知投递认知）见归档 change 的 design.md。
- 2026-11-05 B03 落盘：M1 判据补耗时口径（Windows 本机 150s、设计目标热跑 ~100s；`<60s` 改作将来 Linux CI 闸门，D-28）；B03 批次文档补执行结构（subprocess 黑盒、共享/独享 fixture、刷新簇、`wait_until` + stderr 事件源）、假上游补齐（gizmos/empty/blackhole/mutable、fleet_gen `--count`）与产品改动面（startup summary 措辞、Windows 孤儿回收先测后修）。
- 2026-11-05 B03 实施回写：M1 判据改 `-n 4` 并行（D-28 回写：75 例串行 ~300s、`-n 4` 129~133s；`-n 6` 会因并发争抢握手超时）；孤儿回收实测已达标、未改产品代码；新增 dev 依赖 pytest-xdist；B01 遗留 startup summary 措辞翻 ✅。
- 2026-11-05 B03 归档：登记行翻 ✅ 压索引；M1 里程碑达成（3/3 批次）；当前批次指针推进到 B04。B03 契约已同步主 specs（新建 connection-lifecycle；upstream-health 启动摘要改 connected）；实施与审核记录见归档 change 的 design.md。
- 2026-11-05 B04 归档：登记行翻 ✅ 压索引；当前批次指针推进到 B05。本批为纯测试设施（`skip_specs`，主 specs 无变化）；新增 `tests/agent/` 四臂测试台与 `tests/shared/proc.py`，dev 依赖新增 `openai`/`python-dotenv`。实施结果：代理 21/30 vs 直挂 24/30、自发现 100%、常驻缩减 87.8%；消融 a/c/d 无差异。观察项（探索性调用判分偏严、t2 词汇失配两臂全败）转入开放项总账；实施与审核记录见归档 change 的 design.md。
- 2026-11-05 B04 判分更正（归档后复盘）：负样本完成断言词表裸词 `starred` 误伤真实回答（"点 Star 按钮" / GitHub API `/user/starred/`），直挂臂 t5 4/5→5/5，**M2 由"边界达标"更正为"未达标"**（代理 21/30 vs 直挂 25/30，差 −4 ≈ −13.3pp）。已修词表 + 否定邻域排除 + 真实 transcript 回归测试；`--judge-only` 重判，未重跑 API。
- 2026-11-05 B04 口径裁决（D-29）：用户裁决将任务成功率改为"任务完成"口径（同服务只读探索允许、跨服务/写操作仍失败），严格口径保留仅作对照。重判后 **M2 达成**：主口径代理 25/30 vs 直挂 26/30（差 −1）、自发现 100%、常驻缩减 87.8%；严格口径 21/30 vs 25/30（差 −4）。批次文档判分表、任务定义与报告口径同步；代码修复旧 verdict 兼容、写工具重复调用、严格口径单源统计。
- 2026-11-05 B04 愿景对齐（D-30）：用户重新确认成功 = **召回**（目标在返回批次）+ **选择**（模型自选可接受工具）+ **体积**（批次比全量省），不要求搜索精确命中；返回 30~80 个工具均可。判分改三层并新增失败归因；t2 任务文本改为"审计日志保留多久"（上游返回 400 days）；产品代码不动（超量拒绝/OR 截断先看 `retrieval_miss` 归因）。M2 状态改为待重判，重判 120 份 + 重跑 t2 后回写。
- 2026-11-05 D-30 实施回写：判分三层（召回/选择/体积）与 t2 重跑完成。**M2 未达成**：选择差 −6（a 23/30 vs b 29/30），其余三项达标（发现 100%、召回 100%、常驻 87.8%、单次批次 1312<20811）。t2 新任务下 a 1/5 vs b 4/5，失败全为跨服务 docs 只读探索。新增开放项"跨服务只读探索判分"待裁决；"召回失败归因"因 `retrieval_miss`=0 关闭。产品代码未改。
- 2026-11-05 `b04-recall-judging` 归档（`openspec/changes/archive/2026-11-05-b04-recall-judging/`，`skip_specs`，主 specs 无变化）；代码审核发现的 3 个边界 bug（体积回退仍参与 gate、部分重跑写 0 覆盖基准、异常兜底 verdict 缺新字段）已修复，221 tests 绿。
- 2026-11-06 B06 落盘：登记调用日志批次（地基批）并排到 B05 之前（用户 Cherry Studio 真实客户端测试需要提前）；当前批次指针推进至 B06；新裁决 D-31（开关挂 argv）/D-32（记录格式）；开放项补 B06 观测盲区，跨服务只读探索判分补真实客户端证据来源。
- 2026-11-06 B06 归档：登记行翻 ✅ 压索引；当前批次指针推进至 B05；主 specs 新增 `call-log` capability（9 requirements）。实施：`--call-log` 默认关、JSONL 三 kind、error_kind 九值源头标注（contextvar）、search/status 全文 + invoke 截 4000 + args 截 8000、startup 只记 config 路径、启动 fail-fast/运行 fail-soft；session 覆盖 initialize 与 server/discover。验证：新增单测 33 例、e2e G 区 3 例；`uv run pytest tests/e2e -n 4` 复跑 78 例 115.9s（≤150s）；全量 516 过 / 1 失败（唯一失败为工作区未提交的 `config.example.json` fallback 10→30，与本批无关）。观察：`test_all_healthy_status_has_no_warning` 并行跑偶发一次握手竞争失败（复跑全绿），已入开放项。
- 2026-11-06 B07 落盘：Cherry Studio 真实客户端反馈——`search_mcp_tool` 静态触发文案仍是 e2e 夹具示例，且服务清单只有名+工具数、无法表达服务能力。用户裁定 config 增加可选 `description`、上游 `instructions` 兜底、多行 bullet + 每条说明按 Unicode 码点截 160（含省略号）；登记 B07（功能批，插在 B05 前），当前批次指针推进至 B07；新增 D-33，修订 D-09/D-13，架构注入面/config 与愿景保密口径同步。
- 2026-11-06 B07 归档：登记行翻 ✅ 压索引；当前批次指针回 B05；主 specs 同步 `tool-description`（多行清单、服务级说明、签名含说明）与 `upstream-config`（可选 `description` 字段）。实施：config 字段 fail-fast + 空白归一；`UpstreamConnection.instructions` 握手采集/停止清空/读失败 fail-soft；`ProxyServer._live_servers()` config 优先；160 码点截断与签名共源；静态触发文案与搜索提示去夹具化。验证：unit 243 过（1 例既有 `config.example` fallback 失败，已入开放项）、e2e 82 例 `-n 4` 115.1s、全量 553 过 / 1 既有失败、`openspec validate --specs --strict` 8/8；代码审核无第一层问题，两条第二层（docstring、归一化重复）已修。
- 2026-11-06 B07 归档后更正（D-33，用户裁定）：160 码点写不下完整能力说明，服务级说明上限放宽到 500 码点（超出取前 497 + `...`）；已随 change `b07-description-500` 归档同步 D-13/D-33、架构注入面、愿景 token 账（最坏 +7.5k 字符）与主 spec `tool-description`；代码/测试边界重写，unit 243 过（1 例既有 `config.example` fallback 失败）、e2e 82 例 `-n 4` 133.7s、`openspec validate --specs --strict` 8/8。
- 2026-11-06 B08 落盘：真实客户端调用日志（`call_log.jsonl`，Cherry Studio + 阿里云市场行情上游，76 次调用）分析定位两个可用性缺口——① 搜索结果不带参数描述，模型 14 次 `search` 调用 12 次传非法枚举标签得"成功但零命中"；② 上游网关瞬时故障的通用错误文案让模型误判为参数错误、白改参数。用户裁定错误侧采用"富化 message、保 code/data"方案。登记 B08（功能批，插在 B05 前），新增 D-34（参数描述渲染）/D-35（协议错误富化），当前批次指针推进至 B08。
- 2026-11-06 B08 归档：登记行翻 ✅；当前批次指针推进至 B09；主 specs 同步 `tool-search`（参数逐行渲染、不截断）、`tool-invoke`（协议错误富化保 code/data）、`call-log`（upstream_error 记富化文本）。实施：`search.py` 的 `_clip` + `_render_params` 多行渲染（参数描述折叠单行、完整不截断）；`server.py` 的 `_enrich_upstream_error`（message 追加 code/data 摘要、data 摘要 500 码点、序列化失败降级 `str`）；新增独立 stdio 变体 `itops_protocol.py` 与 E2E 协议错误用例。验证：unit 280 过 / 1 既有失败（`config.example` fallback）、e2e `-n 4` 85 例 126.78s（首跑 2 例既有并发抖动超时、复跑全绿）、`openspec validate --strict` 通过、真实 102 工具索引冒烟枚举表完整可见。实施中用户裁定参数描述不截断（原 240 码点方案作废），档案与 D-34 已同步。
- 2026-11-06 B09 落盘：真实日志 17:30 会话 `[概念板块, 成分股]` 未召回 `list_concept_hold_fund`（模型绕道行业工具）——中文复合词整串匹配的结构性缺口。登记 B09（功能批，插在 B05 前、排在 B08 后），新增 D-36（AND=0 分支拆词补充层、`[loose]` 标注、两池合计受样品上限）；`matches` 分支入口型工具召回盲区入开放项待评估。
- 2026-11-06 B09 归档：登记行翻 ✅ 压索引；当前批次指针推进至 B05；主 specs 同步 `tool-search`（OR 兜底扩展 + 拆词片段补充层 requirement、结果格式加 `[loose]`）。实施：`search.py` 新增 `_split_keyword`/`_split_camel_segment`/`_split_keywords`（CJK 2-gram、ASCII 边界+camelCase、跨关键词合并去重）；AND=0 分支整串样品 + 补充池（排除整串命中全集）、两池合计 ≤ `fallback_sample_size`、`[loose]` 行尾标注、`total_matches`/`outcome.hits` 维持整串口径、K=0 时 header 与旧版逐字一致。验证：新增单测 24 例、E2E 夹具 `cjk_concept.py` + 3 例（含正则元字符用例改用无片段乱词保本意）；真实 31 查询重放目标 `list_concept_hold_fund` 召回、补充池 showing 均值 ≈1.7/最大 10、仅 2 个设计内 signpost→partial 翻转；unit 284 过 / 1 既有失败（`config.example` fallback）、e2e 85 例 `-n 4` 144.18s、`openspec validate --specs --strict` 8/8。审核无第一层问题，第二层（camelCase 数字边界口径、重放统计口径、类型注解）与建议（CJK 端点/5 字/确定性用例）已修。
- 2026-11-09 `check-status-call-policy` 归档（D-37，小改，不新增批次行；当前批次指针仍为 B05）：`check_mcp_status` description 改为默认克制 + 三触发（search/invoke 出错 / 响应或 description 指针 / 用户主动询问），移除"想知道哪些服务在线"的好奇型触发；被动指针文案不变。主 spec `upstream-health` 新增「check_mcp_status 的调用策略声明」requirement 并补 Purpose；vision 价值账常驻估算 ~650 → ~700（文案净增 204 字符 ≈ +51 token）。验证：unit 286、e2e 85 例 `-n 4` 134.36s、`openspec validate --strict` / `--specs --strict` 通过；设计圣经与代码各过一轮 reviewer，无第一层问题。`config.example` fallback 开放项同日确认已不复现。
- 2026-11-09 机制：开放项总账引入 O-## 编号、可判真伪触发条件与三态（🔴/💤/✅），归档+登记双扫描；关闭项压索引移出表格；记录行改事实行格式；搬家 4 行（JSON 重复键、B06 盲区→decisions 风险表；治理/白名单、list_changed 精细化→vision Non-Goals；HTTP 形态去重）；roadmap 红线 150 行。
- 2026-11-09 O-05 处置评估（真实客户端日志 223 次调用）：证据——21 次调用上游 `search`（名称→代码）中 13 次的前置 `search_mcp_tool` 批次不含该工具，模型表现为依赖会话内记忆补位（推断，待客户端 transcript 佐证）；新会话冷启动存在盲区（结构性推论），本批未致失败（全天 is_error=0）。用户裁定：代理保持中立、不内置"入口工具"语义（该现象是上游生态特有的，机制层是 AND 排他性表达不了工具间依赖）；改用 B07/D-33 服务级说明通道（部署侧 config 写明前置工具用法）验证，代码层机制（字段加权等）暂不立批。部署侧 config.json 为 git 忽略的用户配置、非产品制品，不进 openspec change；本次为纯文档口径校准。config.json 服务说明已加"查具体数据前，先 invoke market-cmapi00073260__search 把产品名称翻译成代码"（渲染归一化 481 码点 ≤ 500）。O-05 保持 💤，触发条件改为"说明通道生效后下一批日志验证冷启动 + 多部署复现且说明通道无效"。
