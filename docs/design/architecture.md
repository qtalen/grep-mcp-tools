# 架构

## 黄金律（5 条，每条防一个死法）

1. **透传**：`invoke_this_tool` 不截断、不设超时、不净化内容。*防：代理变成语义审查者或性能瓶颈。*
2. **索引透明**：索引是明文 JSONL——一服务一文件、一行一工具。*防：黑盒索引；保住"人可直接打开看、可审计"的性质。*
3. **响应是地图不是倾倒**：每次响应只给当下需要的（命中列表或路标），任何死胡同只回路标（服务名方向、收窄提示），永不全量倾倒信息。*防：上下文爆炸从搜索响应的正门复发。*
4. **配置 fail-fast，上游 fail-soft**：配置错误（非法 JSON、缺 mcpServers 键、重复服务名）启动时大声报错退出；上游故障（连不上、启动崩、握手超时）跳过并记日志，绝不阻塞启动。*防：静默错误与启动阻塞。*
5. **纯 Python 零二进制依赖**：搜索引擎、协议、索引全部只用 Python 标准库 + 官方 SDK，不依赖 rg 等任何外部二进制。*防：平台摩擦（Windows 无可用 wheel，实测）与双引擎语义漂移。*

## 结构（三条路径 + 一个健康通道 + 一个注入面 + 连接模型）

```
写路径（启动时 + 定时刷新）:
config.json --fail-fast 校验--> 逐上游握手(stdio/Streamable HTTP/SSE) --fail-soft-->
tools_index/<server>.jsonl（tmp+rename 原子替换, 强制 UTF-8, 一行一工具）
                                ^ 定时刷新(默认600s,可配)顺便自愈
                                  启动时挂掉的上游,恢复后自动补进索引
索引目录基准: 默认 = config 文件同目录下的 tools_index/,
              settings.index_dir 可覆盖(防不同 cwd 产生两套索引)
健康注册表: server -> live N 工具 / live 0 工具 / unreachable+原因
            (握手循环副产品; B01 为启动快照, B02 刷新翻转状态;
             "本轮"=最近一次握手尝试轮: B01 即启动轮, B02 起含每次刷新轮,
             中途死亡在下一轮握手前仍按本轮成功计——仍可搜, invoke 报错)
            驱动: 路标与 description 后缀(计数) / check_mcp_status(详情) /
                  invoke 错误文案 / stderr 启动摘要一行 /
                  tools_index/_status.json(人类侧持久快照)
            _status.json 最小字段: {servers: {<name>: {state, tools,
                  reason, updated_at}}}; 与 jsonl 同纪律:
                  tmp+rename 原子写, UTF-8
            一致性规则: 搜索只加载本轮握手成功服务的索引文件(陈旧索引隔离)

读路径:
search_mcp_tool(keywords) -->
  AND 全命中 1..阈值(默认30) --> 返回完整定义列表(每条含可复制 target;
                                destructiveHint=true 条目带 [destructive] 标记;
                                参数逐行列出 名+类型+参数描述,描述折叠单行、
                                完整渲染不截断——枚举/取值范围等约束随描述
                                可见,一次搜索即可构造合法 invoke, D-34)
  AND=0, OR>0 或片段>0       --> 整串 OR 样品(按命中词数排序, 标注 partial
                                match) + 拆词片段补充(整串池未含的工具, 行尾
                                标 [loose]; 整串池恒在前, 补充池按命中片段数
                                降序、位置序; 样品合计 ≤ fallback_sample_size;
                                D-36); 每条渲染同上
  AND=0, OR=0, 片段=0        --> 服务名路标(仅 live 服务: 名+工具数; 有死者加
                                一行 "(k unavailable -- run check_mcp_status)")
                                + 用法提示; live=0 --> 警告语气 + 强指针
  命中 > 阈值                --> 不返回列表, 提示收窄(报命中数 N, 建议加词
                                或带已连接服务名收窄)
  空关键词                    --> 用法提示 + 服务方向(live 名单 + 不可达计数行)

健康通道:
check_mcp_status() --> 健康注册表快照(不主动探测重连):
  有死者 --> 逐服务状态+原因 + 强提示(agent 须提醒用户不可用服务及原因)
  全健康 --> 安静清单; 空配置 --> "no upstream services configured"
  惯例: 被动信道(路标/description)只给计数与指针, 主动信道给详情

透传路径:
invoke_this_tool(target, params) --> target 解析(见契约) -->
  索引命中且上游活着 --> 参数原样透传, 返回值/错误原样透传; 上游 JSON-RPC
                        错误(connection_closed 除外)重抛时 message 末尾追加
                        "[upstream jsonrpc error: code=<code>, data=<json 摘要
                        ≤500 码点>]"、code/data 原样保留——最差宿主只显示
                        message 时也能自纠 (D-35)
  target 不存在/格式坏/服务不在 config --> 代理级错误(与上游错误可区分)
  服务在 config 但不可达/上游已挂     --> 代理级错误, 自包含原因(注册表)

注入面:
下游 tools/list 时动态生成 search_mcp_tool 的 description:
  静态触发文案(何时该搜; 领域中立, 不写死示例服务/领域) + 服务清单
  (每行一个服务: 名+工具数, 可选服务级说明; 说明取 config 条目
  description, 缺省用上游 initialize.instructions, 折叠单行并按码点
  截断为总长 ≤500 (超出取前 497 码点 + "...")——说明是用户/上游内容,
  可为非英文; 超上限按服务名字典序取前 N
  并加 "(of M)" 后缀——选取定死, 防跨重启抖动触发假 list_changed;
  死服务不计入清单, 有死者加 (k unavailable) 计数后缀);
  定时刷新后清单或说明若有变(签名含最终说明文本), 向下游发 MCP
  list_changed 通知触发重拉:
    旧代协议(initialize 握手) 经 middleware 捕获的 session 调
      send_tool_list_changed(); 新代协议(2026-07-28) 向注入的
      SubscriptionBus publish ToolsListChanged (D-25)。
    通知为尽力而为: 宿主不响应时 description 停在启动快照,
    由搜索路标 / check_mcp_status 兜底

调用日志(可选观测, 默认关, argv --call-log [path]):
  三工具入口(搜索/透传/健康) --> 一行 JSONL(startup/session/call) --> 文件
  唯一的过程事件日志(索引 JSONL 与 _status.json 快照是数据产物, 不属此列);
  永不触碰 stdout; 开启时打开失败→fail-fast 退出;
  运行期写盘失败只记一行 stderr, 不影响任何工具调用
```

### 连接模型

- 每个上游一条常驻 `Client`（stdio 上游即常驻子进程；Streamable HTTP 与 SSE 上游即常驻连接，SSE 为事件流长连接）。**生命周期归属**：SDK 传输基于 anyio TaskGroup，enter/exit 必须发生在同一任务——每个上游由一条专用任务持有自己的 `AsyncExitStack`（任务内完成 enter → 握手 → 等待关闭 → 退出），其他任务只通过会话发请求。违反此约束会触发 `RuntimeError: Attempted to exit cancel scope in a different task`。
- **loopback 上游绕过环境/系统代理**：`127.0.0.1`/`localhost`/`::1` 的 HTTP/SSE 连接显式禁用 httpx2 的 `trust_env`（远程上游保持代理行为）。实现证据（B01 探针）：下游宿主以受限环境拉起代理（MCP stdio 默认 env 白名单不含 `NO_PROXY`），httpx2 回落到 Windows 系统代理，把死上游的"连接失败"变成 `Server returned an error response`。
- **上游握手跨上游并发执行**（总时长 ≈ 单上游 handshake_timeout 上限，不随上游数线性增长）；急切但有限等待——应答自身 initialize 前完成握手与索引，不因单个上游故障中止启动。
- **同一上游的 invoke 调用串行化**（保守默认：上游服务端实现不一定支持并发请求；不分传输统一串行，将来按传输放宽属优化非修正）；跨上游并发执行。
- 定时刷新复用现有连接重拉 `list_tools`；连接已死则重连（即 fail-soft 自愈）。
- `handshake_timeout` 适用握手与刷新重拉两个阶段（刷新重拉超时按失败处理走同回合自愈，防半死上游挂住整轮刷新）；invoke 路径无代理级超时（黄金律 1，不矛盾）。**实现口径**：HTTP/SSE 常驻客户端的读超时置无限（连接/写/池超时保留 30s 防挂死），SDK 默认的 300s 读超时被显式覆盖；stdio 无超时。Streamable HTTP 传输关闭时 `terminate_on_close=False`（不发 DELETE 会话终止；本地/内网场景无收益，且不可达上游会吃满 30s connect 超时拖慢退出，见 D-27）。
- 下游客户端断开时，代理与其 spawn 的全部 stdio 上游子进程按进程组回收，不留孤儿（Windows 专项处理；B03 已验证）。

## 稳定契约

- **工具签名**：`search_mcp_tool(keywords: string[])`；`invoke_this_tool(target: string, params: object)`；`check_mcp_status()`（无参，返回健康注册表快照，见"健康通道"）。params 为自由 JSON 对象（schema 主体为 `object`；缺省/`null` 在代理内部归一为 `{}`），无参工具可传空对象或缺省；一次只调用一个工具。
- **target 命名空间**：`server__tool`（如 `hr__get_employee`）。解析规则：**从首个 `__` 切分**——左侧为服务名，右侧整体为工具名；config 校验强制服务名不得含 `__`（fail-fast），工具名可含 `__` 不受影响。搜索结果每条给出可原样复制的 target 串，agent 永远不手工拼。
- **config 格式**：与 Claude Code 的 mcpServers 同形（stdio 型 `command/args/env`；HTTP 型 `url/headers`，其中 `"type": "sse"` 表示旧式 HTTP+SSE 传输，缺省为 Streamable HTTP）。**本产品扩展**：服务条目可选 `description`（服务级能力说明，仅注入 `search_mcp_tool` 的 description 清单；非字符串 fail-fast；折叠空白、空串视同未配置）。**fail-fast 校验清单**：非法 JSON / 缺 `mcpServers` 键 / 重复服务名（大小写不敏感——Windows 文件系统下 hr 与 HR 会写同一个索引文件）/ 字段类型错 / 未知 settings 键（拼写保护）；服务名白名单 `^[A-Za-z0-9_-]+$`（路径安全）+ 显式禁止 `__`（白名单字符类允许单个下划线，不覆盖双下划线，实现必须另检）；传输消歧——`command` 与 `url` 并存或全无、`type` 非法值（合法值：缺省 / `http` / `sse` / `stdio`）、`url` 非 `http(s)://`、`"type": "sse"` 配 `command`，均报错；settings 整数键必须 ≥ 1。空配置语义：**缺 `mcpServers` 键 → fail-fast 报错；`mcpServers` 为空对象 `{}` → 合法启动**，description 提示无上游。配置入口为 argv 参数 `--config <path>`；可选观测开关 `--call-log [path]`（见『调用日志』，默认关）；文件按 UTF-8 读取（容忍 BOM）。
- **settings 完整键表**（唯一来源，批次文档只引用不重写）：

| 键 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `threshold` | int | 30 | 搜索结果返回上限；超过则拒绝返回列表并提示收窄 |
| `refresh_interval` | int | 600 | 定时刷新间隔（秒） |
| `fallback_sample_size` | int | 10 | AND=0 时 OR 兜底返回的样品条数 |
| `description_max_servers` | int | 15 | description 注入服务清单上限，超出降级为部分+总数 |
| `handshake_timeout` | int | 10 | 上游握手超时（秒），适用握手与刷新重拉两阶段（重拉超时按失败走同回合自愈） |
| `index_dir` | str | null | 索引目录；null = config 同目录下 `tools_index/`；相对路径按 config 文件同目录解析（防不同 cwd 产生两套索引） |

- **JSONL 记录字段**：`server`、`name`、`title`、`description`、`inputSchema`、`annotations`（readOnlyHint/destructiveHint 等破坏性提示必须保留，下游靠它判断工具能否随便调）。`server` 字段兼职搜索的作用域关键词：服务名可与其他关键词组合，搜索即收窄到该服务内（不设独立作用域模式）。
- **匹配域**：索引行**原始 JSON 整行文本**（真·grep；覆盖 server/name/title/description/inputSchema 参数名与参数描述等全部字段值）。服务名关键词只是"恰好命中 server 字段"，不设独立作用域模式。已知噪音：字段名与 schema 结构词（如 "string"、"name"）命中一切——接受（D-22）。
- **匹配语义**：大小写不敏感、子串、非正则（正则元字符按字面处理）；多关键词 AND 优先，AND=0 时 OR 兜底排序（标注 partial match）；排序定死——**OR 主键=命中词数降序，同分并列按（服务文件名, 行号）；AND 下命中词数为常数 N，退化为纯（服务文件名, 行号）位置序**——保证确定性。
- **拆词补充层（D-36）**：仅 AND=0 路径生效。关键词按 CJK/ASCII 连续段切分后再拆片段——CJK 段（U+4E00–U+9FFF）长度 ≥3 按 2-gram 滑窗（"概念板块"→概念/念板/板块）、长度 1–2 保留整段，ASCII 段按非字母数字边界（空格/`_`/`-`/`.`/`/`）与 camelCase 边界（小写/数字→大写）拆，片段长度 ≥2，全部关键词片段合并去重为集合；片段按大小写不敏感子串匹配索引行。整串命中池优先且排序不变；**补充池 = 片段命中 ∧ 不在整串 OR 命中全集（非样品）**，追加在后、行尾标 `[loose]`；两池合计 ≤ `fallback_sample_size`（整串命中数 ≥ 上限时补充层为 0 条）；补充池排序=命中片段数降序，同分按（服务文件名, 行号）。`total_matches` 与调用日志 `outcome.hits` 维持整串 OR 命中总数口径，补充条数只在响应文本另报。整串与片段皆空才进路标。`over_threshold` 只按 AND 整串命中数判定，不受片段影响；响应 `kind` 仍为 `partial`（D-32 词表不变）。
- **0 工具上游**：握手成功但工具数为 0 → 不生成索引文件（若存在上一轮同名文件须删除），服务保留在清单中（显示 0 tools）。
- **性能预算**：1000+ 工具索引搜索 <200ms；超量拒绝路径不做全量格式化、快速返回（B03 冒烟阈值断言）。
- **日志**：默认只走 stderr。stdout 是 stdio 协议通道，零污染是生死线。唯一例外是 `--call-log` 显式开启的文件日志（见下条，默认关，永不触碰 stdout）。刷新轮纪律（B02）：正常轮零输出；轮内某上游重握手失败记一行（服务名+原因）；单轮异常（含轮尾 `_status.json` 写盘失败）记一行且刷新循环不死。
- **调用日志（可选观测，默认关）**：argv `--call-log [path]` 开启；缺省路径 = config 同目录 `call_log.jsonl`，相对路径按 config 文件同目录解析（与 `index_dir` 同纪律）。append 单文件 JSONL，UTF-8（`ensure_ascii=False`），一行一 JSON 对象，不轮转。三类 `kind`：`startup`（进程启动：`version`/`pid`/`config_path`/`settings`/服务健康快照——日志自描述；**只记 config 路径，config 内容（含 `env`/`headers`）永不入日志**，vision 密钥边界不变）、`session`（下游连接握手——initialize 或新代 `server/discover`——会话分段；`protocolVersion` 尽力取、取不到记 null）、`call`（工具调用：`seq`/`ts`（ISO 8601 带本地偏移、毫秒）/`tool`/`args`（原始未归一化）/`duration_ms`/`is_error`/`error_kind`/`response_chars`/`response`；`search_mcp_tool` 另带结构化 `outcome`（分支 kind + 命中数）与 `targets`）。`error_kind` 九值：`invalid_target` / `server_not_configured` / `tool_not_in_index` / `server_unreachable` / `connection_closed` / `transport_failure` / `upstream_error` / `internal`（search/status 等非 invoke 路径的代理内部异常）/ `null`（成功；上游带内错误以 `is_error` 为准）。截断：search/status 响应全文；invoke 响应 4000 字符；三工具 `args` 按 `json.dumps(..., ensure_ascii=False)` 序列化后 8000 字符；`response_chars`/`args_chars` 恒写截断前总长；`args` 不归一化（保留 `null` vs `{}` 等模型行为信号）；`upstream_error` 重抛路径 `response` 记富化后的 `str(exc)`（含 code 与 data 摘要，见 D-35）。写盘语义：开启时初始打开失败按 fail-fast 退出（与 config 错误同级，避免"以为在记实际没记"的假测试）；运行中写盘失败记一行 stderr（去重，不刷屏），绝不影响工具调用。开启时 stderr 一行 `call log enabled: <path>`。不记 tools/list 事件；被 SDK schema 拒绝的调用（未进入工具函数）不在日志内（首版接受）。注意：invoke 的 params/results 为上游业务数据原样落盘，仅限测试/诊断开启。
- **退出时序**（B02）：先 cancel 刷新循环并等待其结束，再逆序关闭全部上游连接——防刷新重握手与 teardown 竞态留下孤儿 stdio 进程。
- **响应文本语言**：代理生成的所有提示/路标/用法文本用英文（LLM 通用语）；关键词按字面匹配索引原文，匹配逻辑语言无关——但索引内容为英文时，中文关键词不会命中英文描述（模型需自行把中文任务翻译成英文关键词）。服务级说明是用户/上游原文，可为非英文，原样引用、不翻译。
- **召回口径（D-30）**：搜索只负责把候选送进批次，不要求精确命中或排名第一；召回判定 = 目标 `server__tool` 出现在一次 run 的任一次搜索返回中。已知会缩短批次、可能造成 `retrieval_miss` 的截断：超量拒绝（AND 命中 > `threshold` 时返回 0 条）与 OR 兜底/拆词补充只列前 `fallback_sample_size` 条（D-36 的两池合计受同一上限约束）。**已知未覆盖的召回盲区**：AND 命中 > 0（`matches` 分支）时，措辞与关键词无交集的前置工具（上游生态自带的入口/翻译器类工具，如名称→代码）会被 AND 排他性挡在批次外，拆词补充层不作用于该分支；该盲区是否成害取决于上游生态，代理不内置"入口工具"语义。处置与触发条件见 roadmap O-05（说明通道验证优先，代码层机制暂不立批）。

## 技术选型

| 项 | 选择 | 备注 |
|---|---|---|
| 语言/运行时 | Python 3.11+ + uv | |
| MCP 库 | 官方 `mcp` SDK 2.x（`MCPServer` 服务端 + 高层 `Client` 连上游；钉 2.3.0） | 上游传输三种：stdio、Streamable HTTP、SSE；v2 API 词汇（`MCPServer`=旧 FastMCP、`Client`=旧 ClientSession 上层、协议类型 snake_case、HTTP 栈 httpx2） |
| 搜索引擎 | 纯 Python 行扫描 | 索引仅数 MB，毫秒级；rg 已被否（D-12） |
| 分发 | PyPI 公共包 `grep-mcp-tools`（2026-11 核实未占用，发布前复检） | tag → GitHub Actions → trusted publishing |
| 部署 | 公司内网 `uv tool install grep-mcp-tools==<版本>` | 内网不通 GitHub、通 PyPI（或镜像源，B05 需公司主机实测）；console script 拉起；config.json 留部署机本地 |
| 测试台模型 | deepseek-flash，reasoning_effort=low | 独立 DeepSeek 服务（项目根 `.env` 经 python-dotenv 读取、只认该文件不读进程环境变量），与 opencode 无关；模型名与参数已文档侧核实，开工前最小请求复验（D-21） |

## 记录

- 2026-11-04 探索修订：三工具签名（D-01 修订）；健康注册表与健康通道（D-23）；config 校验清单（含大小写不敏感重名、传输消歧、服务名白名单）；匹配域明确为整行扫描（D-22 补）；排序定死（OR 主键=命中词数、并列位置序）；握手跨上游并发；注入清单字典序选取；`_status.json` 最小契约与原子写；"本轮=最近一次握手尝试轮"定义。
- 2026-11-04 实施回写（B01 开工）：SDK 钉 `mcp==2.3.0`（v2 API，词汇替换 FastMCP→MCPServer、ClientSession→Client）；连接模型补"每上游专用任务持有 AsyncExitStack"（anyio cancel scope 同任务约束，实现证据）与"loopback 上游绕过系统代理"（D-24，探针实测证据）；config 白名单措辞修正（`__` 禁令需显式检查，正则不覆盖）。
- 2026-11-04 审核回写：0 工具上游须删除上一轮索引文件（防幽灵工具与 target 校验失效）；HTTP/SSE invoke 读超时显式置无限（对齐 D-06，覆盖 SDK 默认 300s）；索引写盘失败按 fail-soft 记 unreachable（不得谎报 live）；settings 整数键 ≥1、未知键 fail-fast、相对 `index_dir` 按 config 目录解析；config 读取容忍 BOM；空配置路标改为"no upstream services are configured"。
- 2026-11-04 设计审核回写：注入面补 list_changed 双线机制（D-25，旧代 middleware session / 新代注入 SubscriptionBus）；连接模型补 `terminate_on_close=False`（D-27）与进程组回收的"B03 落地"标注；M2 判据口径见 D-26。
- 2026-11-04 B02 change 审核回写：`handshake_timeout` 适用面扩展至刷新重拉（超时按失败走自愈）；补刷新轮日志纪律与退出时序（cancel 刷新先于 close_all）；旧代能力位 `tools.listChanged=false`（SDK 默认 NotificationOptions 全 False）需 wrap `create_initialization_options` 修正——细则见批次文档与 change design。
- 2026-11-05 B03 归档回写：进程组回收标注由"B03 落地"改为"B03 已验证"（E 区孤儿用例实测达标，SDK Windows Job Object）；性能预算由 F 区冒烟锁定（1000+ 工具搜索实测 18~22ms，阈值断言 200ms）。
- 2026-11-05 B04 归档回写：测试台落地于 `tests/agent/`（四臂：代理 3 工具 / 直挂 71 工具 / 关注入 / 关路标；判分与报告是 transcript 纯函数；常驻 token 用 API `prompt_tokens` 差值隔离测量并落盘 `resident.json`）。测试台模型改为只读项目根 `.env`（不读进程环境变量，`python-dotenv`）。实测（D-29 主口径）：代理 25/30 vs 直挂 26/30（差 −1，M2 达标）、自发现 100%、常驻缩减 87.8%；严格口径对照 21/30 vs 25/30（差 −4）。产品契约无变化（`skip_specs`）。（D-30 修订后 M2 待重判，见下条）
- 2026-11-05 召回口径回写（D-30）：测试台判分改为召回/选择/体积三层，召回判定看 `search_mcp_tool` 返回批次而非"是否精确调用"；失败归因 `retrieval_miss` / `selection_error` / `task_invalid` / `gave_up`。搜索节补召回口径与两处已知截断风险（超量拒绝、OR 兜底 10 条）；中文关键词表述更正为"索引英文时中文词不命中，需模型自行翻译"。产品代码与契约不变。
- 2026-11-05 D-30 实施回写：判分三层落到 `tests/agent/`（`Verdict` 增 `recall_hit`/`search_chars`/`search_calls`/`failure_kind`；metrics 增召回率/搜索体积/归因；report 增 M2 四条与归因表；`run.py` 增 `--force`，`resident.json` 持久化 `full_index_chars`）。实测 M2 未达成：选择差 −6（a 23/30 vs b 29/30），召回 100%、体积达标；t2 失败均为跨服务只读探索。产品契约与 `src/` 无变化。
- 2026-11-06 B06 落盘：新增调用日志可选观测面（argv `--call-log`，默认关；JSONL 三类 kind；error_kind 九值（含 internal）；invoke response 截 4000、args 截 8000；startup 只记 config 路径；启动打开失败 fail-fast、运行写盘失败 fail-soft）。裁决 D-31（开关挂 argv，不挂工具参数）、D-32（记录格式与词表对齐）。三工具签名、settings 键表、stdout 零污染契约均不变。
- 2026-11-06 B06 归档回写：调用日志落地（`calllog.py` + `--call-log`；session 覆盖 initialize/server-discover；search/status 全文、invoke 4000、args 8000；contextvar 源头标注 error_kind）。主 specs 新增 `call-log` capability；e2e 78 例复跑 115.9s、新增单测 33 例全绿（全量 516 过 / 1 失败为工作区未提交的 `config.example.json` 改动，与本批无关）。
- 2026-11-06 B07 落盘：注入面补服务级说明（config `description` 优先 / 上游 `instructions` 兜底，折叠单行、按码点截 160，签名含说明文本）；config 格式补可选 `description`；响应文本语言补"服务说明为用户/上游原文、可为非英文"；读路径收窄提示示例去夹具化（D-13/D-33）。
- 2026-11-06 B07 归档回写：服务清单落地为多行 bullet（`- 名 (N tools): 说明`）；`ServerEntry.description` + `UpstreamConnection.instructions`（握手采集、停止/不可达清空、读失败 fail-soft）；`ProxyServer._live_servers()` config 优先；160 码点截断与签名共源；说明不入索引/搜索匹配域、不显示在 `Available services:` 路标。主 specs 同步 `tool-description` / `upstream-config`；e2e 82 例 `-n 4` 115.1s、全量 553 过 / 1 既有 `config.example` fallback 失败（已入开放项）。
- 2026-11-06 B07 归档后更正（D-33）：服务级说明上限由 160 改为 500 码点（超出取前 497 + `...`）；已随 change `b07-description-500` 归档同步注入面契约、愿景 token 账与主 spec `tool-description`；e2e 82 例 `-n 4` 133.7s、全量单测 243 过 / 1 既有失败。
- 2026-11-06 B08 落盘：读路径补参数描述渲染（逐行、折叠单行、完整渲染不截断——原 240 码点方案实施中作废，D-34）；透传路径补上游协议错误富化（message 追加 code/data 摘要、JSON-RPC 错误形态与错误码不变，D-35）；调用日志 `upstream_error` 条目同步为富化后的 `str(exc)`。三工具签名、settings 键表、stdout 零污染契约不变。
- 2026-11-06 B08 归档回写：参数描述渲染落地为 `_render_params` 多行列表（`  params:` + 逐行 `- 名 (类型[, optional]) - 折叠描述`，不截断）；协议错误富化落地为 `_enrich_upstream_error`（重建同 code/data 的 `MCPError`，message 追加 `[upstream jsonrpc error: code=…, data=…]`，data 摘要截 500 码点）；`_clip` 仅供 data 摘要。主 specs 同步；unit 280 过 / 1 既有失败、e2e `-n 4` 85 例 126.78s。
- 2026-11-06 B09 落盘：读路径 AND=0 分支新增拆词补充层（D-36）——CJK 2-gram / ASCII 边界拆片段、片段子串匹配、整串池优先、补充池 `[loose]` 标注、两池合计 ≤ `fallback_sample_size`、补充池按命中片段数降序；响应 `kind` 仍为 `partial`。真实日志证据：`[概念板块, 成分股]` 目标 `list_concept_hold_fund` 从未被召回（模型绕道行业工具）。AND=0 之外的召回盲区（`matches` 分支入口型工具）记入召回口径待评估项。
- 2026-11-06 B09 归档回写：拆词补充层落地为 `search.py` 的 `_split_keyword` / `_split_camel_segment` / `_split_keywords` + AND=0 补充池；补充池 = 片段命中 ∧ 不在整串命中全集（非样品），`[loose]` 行尾且不进 target；`total_matches` 与调用日志 `outcome.hits` 维持整串口径，K=0 时 partial header 与旧版逐字一致。主 spec `tool-search` 拆为「OR 兜底与排序定死」+「拆词片段补充层」两条 requirement（原合并版超 500 字符校验线）。验证：单测 24 例、E2E 3 例、真实 31 查询重放（目标召回、showing 均值 ≈1.7/最大 10、2 个设计内 signpost→partial 翻转）；`validate --specs --strict` 8/8。
