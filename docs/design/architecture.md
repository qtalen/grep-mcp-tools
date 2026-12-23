# 架构

> 产品凭什么做到承诺。黄金律和"结构"节开头的概览是打法，产品所有者读这里；分界线以下（各路径细则、连接模型、稳定契约、技术选型）是执行参考，给开工的会话用。

## 黄金律（5 条，每条防一个死法）

1. **透传**：`invoke_this_tool` 不截断、不设超时、不净化内容（唯一明文例外：调用遇上游 OAuth 需人在浏览器登录时最多挂起等待 180 秒，见 D-44/B14；这是等人的上限，不是等上游的超时）。*防：代理变成语义审查者或性能瓶颈。*
2. **索引透明**：索引是明文 JSONL——一服务一文件、一行一工具。*防：黑盒索引；保住"人可直接打开看、可审计"的性质。*
3. **响应是地图不是倾倒**：每次响应只给当下需要的（命中列表或路标），任何死胡同只回路标（服务名方向、收窄提示），永不全量倾倒信息。*防：上下文爆炸从搜索响应的正门复发。*
4. **配置 fail-fast，上游 fail-soft**：配置错误（非法 JSON、缺 mcpServers 键、重复服务名）启动时大声报错退出；上游故障（连不上、启动崩、握手超时）跳过并记日志，绝不阻塞启动。*防：静默错误与启动阻塞。*
5. **纯 Python 零二进制依赖**：搜索引擎、协议、索引全部只用 Python 标准库 + 官方 SDK，不依赖 rg 等任何外部二进制。*防：平台摩擦（Windows 无可用 wheel，实测）与双引擎语义漂移。*

## 结构（三条路径 + 一个健康通道 + 一个注入面 + 连接模型）

它是夹在 AI 和一堆 MCP 服务中间的一层代理，对调用方只露出三个工具（`--feedback` 开启时另加第四个上报工具，D-40），各让调用方得到一件事：

- **搜**（`search_mcp_tool`）：给几个词，拿到能直接照着构造调用的工具清单；词不准时给一批样品，完全没有就指出该往哪个服务找
- **调**（`invoke_this_tool`）：把调用原样转给上游服务，结果和报错原样带回来
- **看健康**（`check_mcp_status`）：哪些上游活着、哪些死了、死因是什么

索引在启动时建、定时刷新：一个上游连不上就先跳过，恢复后自动补进索引。
"当前有哪些服务、各有多少工具"写进搜索工具的说明里，清单有变就通知调用方重新拉取。

---

以下为执行参考：各路径细则、连接模型、稳定契约、技术选型——给开工的会话用。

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
  AND=0, OR>0 或片段>0       --> 未截断: 整串 OR 样品(按命中词数排序, 标注
                                partial match) + 拆词片段补充(整串池未含的
                                工具, 行尾标 [loose]; 整串池恒在前, 补充池按
                                命中片段数降序、位置序; 样品合计 ≤
                                fallback_sample_size; D-36); 截断: 整串池按
                                样品选择器取样, header 标 spread across
                                keywords; 每条渲染同上; header 后另起一行
                                逐关键词报整串命中数(含 0, D-39)
  AND=0, OR=0, 片段=0        --> 服务名路标(仅 live 服务: 名+工具数; 有死者加
                                一行 "(k unavailable -- run check_mcp_status)")
                                + 用法提示; live=0 --> 警告语气 + 强指针
  命中 > 阈值                --> 返回跨家族样品(上限 min(fallback_sample_size,
                                阈值), header 报 Showing S of T + Families 行,
                                提示收窄; D-41; 样品每条完整定义含参数)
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
     --feedback 开启时: search/invoke description 以独立段落各加一句上报指路 (search 在触发文案后清单前; D-40, 2026-12-02 校准修订)
     --feedback 开启时另有两条指路信道 (对应 D-40 ①③, 命中率校准批 2026-12-02 已落地):
       ① 握手 instructions (initialize / server/discover): 正文为代理静态
          文案 (不含上游内容); 宿主注入 system prompt; 默认面不下发;
          Cherry Studio 实测模型可见, 其他宿主 MAY 忽略
       ② search_mcp_tool 响应末段 (独立段落, 全部分支) 附同一指路句;
          invoke 响应不动 (黄金律 1)

调用日志(可选观测, 默认关, argv --call-log [path]):
  三工具入口(搜索/透传/健康) --> 一行 JSONL(startup/session/call) --> 文件
  每行带 instance(每次打开日志一个, 即每次启动一个; 同次打开内同值); --feedback 时 call 另带 concurrent(在飞标记)
  唯一的过程事件日志(索引 JSONL 与 _status.json 快照是数据产物, 不属此列);
  永不触碰 stdout; 开启时打开失败→fail-fast 退出;
  运行期写盘失败只记一行 stderr, 不影响任何工具调用

反馈上报(可选观测, 默认关, argv --feedback; 隐含开启调用日志):
  第四工具 report_mcp_usage(模型每轮上报) --> call 记录(feedback 核对块)
  核对窗口 = 上一条 `round_status=reported` 的报告之后、空闲间隔≤10分钟; orphan/invalid 不关窗;
  人工修正旁挂 call_log.annotations.jsonl(键 = instance + seq); 离线回放 tools/(不进包)
  同进程多会话并发只能标记(concurrent / suspect_interleave), 不能切分; 运维约束: 一个对话一个代理进程
```

### 连接模型

- 每个上游一条常驻 `Client`（stdio 上游即常驻子进程；Streamable HTTP 与 SSE 上游即常驻连接，SSE 为事件流长连接）。**生命周期归属**：SDK 传输基于 anyio TaskGroup，enter/exit 必须发生在同一任务——每个上游由一条专用任务持有自己的 `AsyncExitStack`（任务内完成 enter → 握手 → 等待关闭 → 退出），其他任务只通过会话发请求。违反此约束会触发 `RuntimeError: Attempted to exit cancel scope in a different task`。
- **loopback 上游绕过环境/系统代理**：`127.0.0.1`/`localhost`/`::1` 的 HTTP/SSE 连接显式禁用 httpx2 的 `trust_env`（远程上游保持代理行为）。实现证据（B01 探针）：下游宿主以受限环境拉起代理（MCP stdio 默认 env 白名单不含 `NO_PROXY`），httpx2 回落到 Windows 系统代理，把死上游的"连接失败"变成 `Server returned an error response`。
- **上游握手跨上游并发执行**（总时长 ≈ 单上游 handshake_timeout 上限，不随上游数线性增长）；急切但有限等待——应答自身 initialize 前完成握手与索引，不因单个上游故障中止启动。
- **同一上游的 invoke 调用串行化**（保守默认：上游服务端实现不一定支持并发请求；不分传输统一串行，将来按传输放宽属优化非修正）；跨上游并发执行。
- 定时刷新复用现有连接重拉 `list_tools`；连接已死则重连（即 fail-soft 自愈）。
- `handshake_timeout` 适用握手与刷新重拉两个阶段（刷新重拉超时按失败处理走同回合自愈，防半死上游挂住整轮刷新）；invoke 路径无代理级超时（黄金律 1；唯一明文例外是上游 OAuth 挂起登录最多 180 秒，见 D-44/B14，不矛盾）。**实现口径**：HTTP/SSE 常驻客户端的读超时置无限（连接/写/池超时保留 30s 防挂死），SDK 默认的 300s 读超时被显式覆盖；stdio 无超时。Streamable HTTP 传输关闭时 `terminate_on_close=False`（不发 DELETE 会话终止；本地/内网场景无收益，且不可达上游会吃满 30s connect 超时拖慢退出，见 D-27）。
- **上游 OAuth 自动登录（B14/D-44）**：HTTP/SSE 上游的 `headers` 不含 `Authorization`（键名大小写不敏感）时自动启用 OAuth（`mcp 2.3.0` 的 `OAuthClientProvider`：发现、动态客户端注册、授权码 + PKCE S256、续期；零新 config 字段、零新 settings 键、零新依赖）；含 `Authorization` 头的上游完全沿用现状（不挂 OAuth、不读写 token 目录、不弹登录），stdio 永不启用。启动握手只静默使用/续期 token（跨进程互斥；SDK 盘载 token 无绝对过期、401 不先续期，包装层须在 token 文件写绝对过期并在 401/403 时取锁重读 + 尝试一次静默续期后再决定是否交互）；需要人登录时立即失败，该上游记 unreachable（reason 自包含，如 `OAuth login required`）、不挡启动、不延长 `handshake_timeout`；启动完成后按 config 顺序后台排队弹系统浏览器（一次只自动打开一个登录页，stderr 一次列出全部待登录链接、任意链接可点；排队期间不计时，轮到该上游起算 180 秒窗口、取锁与等回调全计入；回调监听绑 `127.0.0.1` 临时端口；回调地址变化则丢弃旧客户端登记信息重新动态登记；client metadata 显式 `token_endpoint_auth_method="none"`）。等回调上限 180 秒（3 分钟，常量不进 settings）；每个上游失败的登录尝试后本进程内不再自动弹（重启恢复；成功后允许再触发）。token 与客户端登记信息存 `<config 目录>/oauth_tokens/<服务名>.json`（含绝对过期时间、原子写；损坏按无 token），跨进程锁 `<服务名>.lock` 覆盖登录与刷新（拿锁后重读 token 文件，已有效则跳过；刷新轮换时并发进程不撞旧 refresh_token）；`.gitignore` 含 `oauth_tokens/`。登录成功立即重握手、写索引、翻转注册表并走既有刷新轮尾同步（`_status.json` + roster 签名 diff + 双线 `list_changed`）。调用中 live 上游续期失效（401 / 403 `insufficient_scope`）时挂起弹登录，从调用进入起总计最多 180 秒（含跨进程登录锁等待），成功后 SDK 自动重试本次调用并原样返回；被下游取消/超时掐断不取消登录任务（完成后照常上线）；超时/失败返回 `transport_failure` 且本进程不再自动弹。登录事件只写 stderr（SDK OAuth 异常只出一行原因、不刷 traceback），不入索引/搜索/description/`_status.json`/`check_mcp_status`/调用日志（因登录超时的 invoke 失败仍按既有 call 记录落盘）。
- 下游客户端断开时，代理与其 spawn 的全部 stdio 上游子进程按进程组回收，不留孤儿（Windows 专项处理；B03 已验证）。

## 稳定契约

- **工具签名**：`search_mcp_tool(keywords: string[])`；`invoke_this_tool(target: string, params: object)`；`check_mcp_status()`（无参，返回健康注册表快照，见"健康通道"）。params 为自由 JSON 对象（schema 主体为 `object`；缺省/`null` 在代理内部归一为 `{}`），无参工具可传空对象或缺省；一次只调用一个工具。`--feedback` 开启时追加第四个工具 `report_mcp_usage`（D-40；入参全部可选、代理内部校验，字段见 batches/B10，逐工具评价口径见 batches/B13 与 D-43；默认不注册，默认产品面仍三工具）。
- **target 命名空间**：`server__tool`（如 `hr__get_employee`）。解析规则：**从首个 `__` 切分**——左侧为服务名，右侧整体为工具名；config 校验强制服务名不得含 `__`（fail-fast），工具名可含 `__` 不受影响。搜索结果每条给出可原样复制的 target 串，agent 永远不手工拼。
- **config 格式**：与 Claude Code 的 mcpServers 同形（stdio 型 `command/args/env`；HTTP 型 `url/headers`，其中 `"type": "sse"` 表示旧式 HTTP+SSE 传输，缺省为 Streamable HTTP）。HTTP/SSE 条目的 `headers` 不含 `Authorization`（键名大小写不敏感）时自动启用上游 OAuth 登录（B14/D-44：无新增配置字段，token 目录固定 `<config 目录>/oauth_tokens/`；含 `Authorization` 头则不走 OAuth、行为不变）。**本产品扩展**：服务条目可选 `description`（服务级能力说明，仅注入 `search_mcp_tool` 的 description 清单；非字符串 fail-fast；折叠空白、空串视同未配置）。**fail-fast 校验清单**：非法 JSON / 缺 `mcpServers` 键 / 重复服务名（大小写不敏感——Windows 文件系统下 hr 与 HR 会写同一个索引文件）/ 字段类型错 / 未知 settings 键（拼写保护）；服务名白名单 `^[A-Za-z0-9_-]+$`（路径安全）+ 显式禁止 `__`（白名单字符类允许单个下划线，不覆盖双下划线，实现必须另检）；传输消歧——`command` 与 `url` 并存或全无、`type` 非法值（合法值：缺省 / `http` / `sse` / `stdio`）、`url` 非 `http(s)://`、`"type": "sse"` 配 `command`，均报错；settings 整数键必须 ≥ 1。空配置语义：**缺 `mcpServers` 键 → fail-fast 报错；`mcpServers` 为空对象 `{}` → 合法启动**，description 提示无上游。配置入口为 argv 参数 `--config <path>`；可选观测开关 `--call-log [path]`（见『调用日志』，默认关）与 `--feedback`（D-40，默认关，隐含开启调用日志）；文件按 UTF-8 读取（容忍 BOM）。
- **settings 完整键表**（唯一来源，批次文档只引用不重写）：

| 键 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `threshold` | int | 30 | 搜索结果返回上限；AND 命中超过则返回跨家族样品（样品上限 = min(`fallback_sample_size`, 本键)）并提示收窄 |
| `refresh_interval` | int | 600 | 定时刷新间隔（秒） |
| `fallback_sample_size` | int | 10 | AND=0 时 OR 兜底/拆词补充的样品条数；同时封顶超量样品（超量实际上限 = min(本键, `threshold`)） |
| `description_max_servers` | int | 15 | description 注入服务清单上限，超出降级为部分+总数 |
| `handshake_timeout` | int | 10 | 上游握手超时（秒），适用握手与刷新重拉两阶段（重拉超时按失败走同回合自愈） |
| `index_dir` | str | null | 索引目录；null = config 同目录下 `tools_index/`；相对路径按 config 文件同目录解析（防不同 cwd 产生两套索引） |

- **JSONL 记录字段**：`server`、`name`、`title`、`description`、`inputSchema`、`annotations`（readOnlyHint/destructiveHint 等破坏性提示必须保留，下游靠它判断工具能否随便调）。`server` 字段兼职搜索的作用域关键词：服务名可与其他关键词组合，搜索即收窄到该服务内（不设独立作用域模式）。
- **匹配域**：索引行**原始 JSON 整行文本**（真·grep；覆盖 server/name/title/description/inputSchema 参数名与参数描述等全部字段值）。服务名关键词只是"恰好命中 server 字段"，不设独立作用域模式。已知噪音：字段名与 schema 结构词（如 "string"、"name"）命中一切——接受（D-22）。
- **匹配语义**：大小写不敏感、子串、非正则（正则元字符按字面处理）；多关键词 AND 优先，AND=0 时 OR 兜底排序（标注 partial match）；排序定死——**`matches` 分支按（服务文件名, 行号）位置序；OR 兜底整串池在**被截断时**按命中词数分层，层内按关键词轮转、家族多样性与字段分取样，同分按（服务文件名, 行号）兜底，未截断时仍为命中词数降序、同分按位置（见下条「样品选择器」）**——保证确定性。
- **样品选择器（B12/D-41，2026-12-02 已实施）**：两个入口共用。① **AND 超量**（`len(AND) > threshold`）：候选为 AND 全集，样品上限 `min(fallback_sample_size, threshold)`，头部 `Showing S of T — a sample, not the full set` + `Families:` 行（按 AND 全集计数，最多 8 个家族，降序、同数按名字升序），后接 S 条完整条目（含参数行），不加 `Keyword hits`；`kind` 仍为 `over_threshold`，`total_matches` 仍为 AND 总数。② **partial 截断**（AND=0 且整串 OR 命中数 > `fallback_sample_size`）：候选为整串 OR 命中池，样品上限 `fallback_sample_size`，头部尾部换为 `spread across keywords (best first)`，`Keyword hits` 行保留；未截断 partial 逐字节不变。选择算法：覆盖预取（每个有候选且未覆盖的关键词保底 1 条，最佳 = 层大 → 字段分高 → 位置；保底行放回所在层开头）→ 按 `|hit_set|` 分层降序 → 层内按关键词输入顺序轮流各取 1 条 → 优先「命中该词的已露面行尚未出现的家族」→ 字段分降序 → `(server, line_no)`；取满上限停。家族 = `(server, name 按下划线切前两段)`，无下划线用整个 name；字段分 = 每词取最高命中字段权重（name 4 / title 3 / description 2 / 仅 schema 或其它 1）后求和。`SearchResponse.tools` 装样品供日志 `targets` / `shown_by` 链接；`matches`、未截断 partial、signpost、empty_keywords、D-36 补充池、D-39 计数行均不变。
- **拆词补充层（D-36）**：仅 AND=0 路径生效。关键词按 CJK/ASCII 连续段切分后再拆片段——CJK 段（U+4E00–U+9FFF）长度 ≥3 按 2-gram 滑窗（"概念板块"→概念/念板/板块）、长度 1–2 保留整段，ASCII 段按非字母数字边界（空格/`_`/`-`/`.`/`/`）与 camelCase 边界（小写/数字→大写）拆，片段长度 ≥2，全部关键词片段合并去重为集合；片段按大小写不敏感子串匹配索引行。整串命中池优先（未截断时排序不变；被截断时按样品选择器取样）；**补充池 = 片段命中 ∧ 不在整串 OR 命中全集（非样品）**，追加在后、行尾标 `[loose]`；两池合计 ≤ `fallback_sample_size`（整串命中数 ≥ 上限时补充层为 0 条）；补充池排序=命中片段数降序，同分按（服务文件名, 行号）。`total_matches` 与调用日志 `outcome.hits` 维持整串 OR 命中总数口径，补充条数只在响应文本另报。整串与片段皆空才进路标。`over_threshold` 只按 AND 整串命中数判定，不受片段影响；响应 `kind` 仍为 `partial`（D-32 词表不变）。
- **partial 逐关键词命中数（D-39）**：partial 响应的 header 行以句号结尾，紧接一行报告每个归一化关键词的整串命中行数（`Keyword hits: 基金=35, 档案=0`，顺序同 header 关键词列表），其后空行接工具条目；口径与 OR 兜底的整串判定一致（大小写不敏感子串），不含拆词片段命中；仅补充层命中时该行照常出现、各词为 0。`matches`/`over_threshold`/`signpost`/`empty_keywords` 响应不含该行；`total_matches` 与调用日志 `outcome.hits` 为整串 OR 命中总数，不含逐关键词计数。
- **0 工具上游**：握手成功但工具数为 0 → 不生成索引文件（若存在上一轮同名文件须删除），服务保留在清单中（显示 0 tools）。
- **性能预算**：1000+ 工具索引搜索 <200ms；超量样品路径只格式化样品（≤ min(`fallback_sample_size`, `threshold`) 条），不做全量格式化、快速返回（B03 冒烟阈值断言）。
- **日志**：默认只走 stderr。stdout 是 stdio 协议通道，零污染是生死线。唯一例外是 `--call-log` 显式开启的文件日志（见下条，默认关，永不触碰 stdout）。刷新轮纪律（B02）：正常轮零输出；轮内某上游重握手失败记一行（服务名+原因）；单轮异常（含轮尾 `_status.json` 写盘失败）记一行且刷新循环不死。
- **调用日志（可选观测，默认关）**：argv `--call-log [path]` 开启；缺省路径 = config 同目录 `call_log.jsonl`，相对路径按 config 文件同目录解析（与 `index_dir` 同纪律）。append 单文件 JSONL，UTF-8（`ensure_ascii=False`），一行一 JSON 对象，不轮转。三类 `kind`：`startup`（进程启动：`version`/`pid`/`config_path`/`settings`/服务健康快照——日志自描述；**只记 config 路径，config 内容（含 `env`/`headers`）永不入日志**，vision 密钥边界不变）、`session`（下游连接握手——initialize 或新代 `server/discover`——会话分段；`protocolVersion` 尽力取、取不到记 null；`handshake` 记 `initialize` | `server/discover`（恒写，2026-12-02 校准修订））、`call`（工具调用：`seq`/`ts`（ISO 8601 带本地偏移、毫秒）/`tool`/`args`（原始未归一化）/`duration_ms`/`is_error`/`error_kind`/`response_chars`/`response`；`search_mcp_tool` 另带结构化 `outcome`（分支 kind + 命中数）与 `targets`；`--feedback` 开启时 search 的 `response` 含末段指路句，如实记录）。`error_kind` 九值：`invalid_target` / `server_not_configured` / `tool_not_in_index` / `server_unreachable` / `connection_closed` / `transport_failure` / `upstream_error` / `internal`（search/status 等非 invoke 路径的代理内部异常）/ `null`（成功；上游带内错误以 `is_error` 为准）。截断：search/status 响应全文；invoke 响应 4000 字符；三工具 `args` 按 `json.dumps(..., ensure_ascii=False)` 序列化后 8000 字符；`response_chars`/`args_chars` 恒写截断前总长；`args` 不归一化（保留 `null` vs `{}` 等模型行为信号）；`upstream_error` 重抛路径 `response` 记富化后的 `str(exc)`（含 code 与 data 摘要，见 D-35）。写盘语义：开启时初始打开失败按 fail-fast 退出（与 config 错误同级，避免"以为在记实际没记"的假测试）；运行中写盘失败记一行 stderr（去重，不刷屏），绝不影响工具调用。开启时 stderr 一行 `call log enabled: <path>`。不记 tools/list 事件；被 SDK schema 拒绝的调用（未进入工具函数）不在日志内（首版接受）。注意：invoke 的 params/results 为上游业务数据原样落盘，仅限测试/诊断开启。**2026-12-01 修订（B10/D-40）**：`startup` 增 `feedback`；`session` 增 `client`（`{name, version}`，旧代取 `params.clientInfo`、新代取 `params._meta["io.modelcontextprotocol/clientInfo"]`，取不到记 null——2026-12-02 校准修订）；search 增 `loose_targets`；invoke 增 `shown_by`（`[{seq, loose}]`，本进程内、调用时刻之前）；`--feedback` 开启时 report 记录带 `feedback` 核对块（`round_start_seq` / `searches` / `invokes` / `status_calls` / `unverified_claims` / `unclaimed_invokes` / `round_status`=reported|orphan|invalid / `truncated`），报告记录 `args` 上限 20000（三工具仍 8000）；轮次 = 上一条 `round_status=reported` 的报告之后、空闲间隔（下一次调用开始 − 上一次调用结束）≤10 分钟；orphan（校验通过但窗口无 search/invoke）与 invalid 报告都不关窗（reported 报告后清空已消费事件，invalid/orphan 不清空），invalid 可重报；report 记录 `args` 为校验归一化后的报告（原始未归一化的唯一例外），invalid 记录的 `feedback={round_status:"invalid", issues:[...]}`、`args` 为原始收到的参数、`is_error=false`、`error_kind=null`；报告含用户消息原文，敏感级同 invoke params。**2026-12-01 修订（B11）**：调用日志开启时 `startup`/`session`/`call` 恒带 `instance`（`<pid>-<YYYYMMDDTHHMMSS>-<6 hex>`，`CallLog` 构造时生成；每次打开日志一个（即每次启动一个），同次打开内各行同值、跨进程不撞）；`--feedback` 开启时 `call` 增 `concurrent: bool`（本调用开始时另有调用在飞；只标记不修正，回放标 `suspect_interleave`），`--call-log` 单独使用时 call 除 `instance` 外形状不变、不含 `concurrent`；人工修正旁挂键改 `(instance, seq)`，旧记录回放编 `legacy:N`（只作注解键、不显示）；运维约束"一个对话一个代理进程"（`session` 不是对话边界，协议不提供对话身份）。**2026-12-23 修订（B14/D-44）**：上游 OAuth 登录事件（链接/开始/成功/超时/失败）只写 stderr，不写调用日志，记录契约不变；因登录超时导致的 invoke 失败仍按既有 `call` 记录落盘（`transport_failure`）。**2026-12-03 修订（B13/D-43）**：`--feedback` 的 report 核对块增 `unrated_targets`（本轮 invoke 过的 distinct target 中没有 `tool_verdicts` 条目的，按首次调用顺序；有效报告恒写）；`tool_verdicts` 枚举增 `partial`、`useful` 语义改为「想要从它拿的信息给全」、按 distinct target 聚合（翻页/分批算一次）；参数说明写明调过工具即必填，但漏评不判无效（描述层必填、校验层不强制）。
- **离线指标与巡检（B12/D-42，2026-12-02 已实施）**：`tools/log_metrics.py` 读调用日志计算 `docs/design/metrics.md` 词表中的指标；不进 wheel/sdist、零 API、不改变产品运行路径。
- **退出时序**（B02）：先 cancel 刷新循环并等待其结束，再逆序关闭全部上游连接——防刷新重握手与 teardown 竞态留下孤儿 stdio 进程；B14/D-44 起同时取消 OAuth 后台登录任务、关闭回调监听并释放登录锁，不因 180 秒登录等待拖延退出。
- **响应文本语言**：代理生成的所有提示/路标/用法文本用英文（LLM 通用语）；关键词按字面匹配索引原文，匹配逻辑语言无关——但索引内容为英文时，中文关键词不会命中英文描述（模型需自行把中文任务翻译成英文关键词）。服务级说明是用户/上游原文，可为非英文，原样引用、不翻译。
- **召回口径（D-30）**：搜索只负责把候选送进批次，不要求精确命中或排名第一；召回判定 = 目标 `server__tool` 出现在一次 run 的任一次搜索返回中。已知会缩短批次、可能造成 `retrieval_miss` 的截断：超量（AND 命中 > `threshold` 时返回 ≤ min(`fallback_sample_size`, `threshold`) 条样品）与 OR 兜底/拆词补充只列前 `fallback_sample_size` 条（D-36 的两池合计受同一上限约束；B12 起超量样品计入召回，D-30/D-41）。**已知未覆盖的召回盲区**：AND 命中 > 0（`matches` 分支）时，措辞与关键词无交集的前置工具（上游生态自带的入口/翻译器类工具，如名称→代码）会被 AND 排他性挡在批次外，拆词补充层不作用于该分支；该盲区是否成害取决于上游生态，代理不内置"入口工具"语义。处置与触发条件见 roadmap O-05（说明通道验证优先，代码层机制暂不立批）。

## 技术选型

| 项 | 选择 | 备注 |
|---|---|---|
| 语言/运行时 | Python 3.11+ + uv | |
| MCP 库 | 官方 `mcp` SDK 2.x（`MCPServer` 服务端 + 高层 `Client` 连上游；钉 2.3.0） | 上游传输三种：stdio、Streamable HTTP、SSE；v2 API 词汇（`MCPServer`=旧 FastMCP、`Client`=旧 ClientSession 上层、协议类型 snake_case、HTTP 栈 httpx2） |
| 搜索引擎 | 纯 Python 行扫描 | 索引仅数 MB，毫秒级；rg 已被否（D-12） |
| 分发 | PyPI 公共包 `grep-mcp-tools`（2026-11 核实未占用，发布前复检） | `main` 上打 `v*` tag → GitHub Actions → trusted publishing；版本守卫要求 tag 与 `pyproject.toml` 一致；sdist 白名单五项（hatchling 另强制带 `PKG-INFO` 与根 `.gitignore`） |
| 部署 | 公司内网 `uv tool install grep-mcp-tools==<版本>` | 内网不通 GitHub、通 PyPI（或镜像源，首次内网部署时公司主机实测，见 roadmap O-07）；console script 拉起；config.json 留部署机本地 |
| 测试台模型 | deepseek-flash，reasoning_effort=low | 独立 DeepSeek 服务（项目根 `.env` 经 python-dotenv 读取、只认该文件不读进程环境变量），与 opencode 无关；模型名与参数已文档侧核实，开工前最小请求复验（D-21） |

## 记录

> 记录单点化（D-38）：历史事件一律记入 `roadmap.md` 记录区，本文件只放现状（契约/口径）。
