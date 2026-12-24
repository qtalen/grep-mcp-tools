# B14 oauth-upstream —— 上游 OAuth 自动登录

> 状态：✅ 已归档 2026-12-24（真 Tavily M1–M4 / tasks 1.3、6.3 由用户稍后自行执行，登记 O-17 跟踪）
> 形态：功能批
> change 名：`b14-oauth-upstream`

## 验收画面

用户在 config 里只给一个使用 OAuth 的 HTTP 上游写地址、不写 `Authorization` 头（形如 `"tavily": {"url": "https://mcp.tavily.com/mcp/"}`），用 harness 拉起代理：

- 首次启动：代理照常起来（不被未登录的上游卡住），stderr 给出该上游的登录链接，系统浏览器自动打开登录页；用户登录完成后，该上游的工具自动进入索引并通知下游刷新，`search_mcp_tool` 能搜到、`invoke_this_tool` 能调通；之后重启代理不再弹登录（已有 token 或静默续期）。
- 多个 OAuth 上游同时未登录：一次只自动打开一个登录页，stderr 列出全部待登录链接（点任意链接可打乱顺序）；登完一个自动打开下一个。只登其中一个后关掉页面：已登的上游可用，其余的在各自轮到并等满上限后放弃。
- 平时 token 过期走静默续期，无感；续期凭证失效时，下一次调用挂起并弹登录（上限 180 秒），登录完成后这次调用自动成功，不用重新发起。
- config 里的 HTTP/SSE 上游写了 `Authorization` 头：行为与现在完全一致，不走 OAuth、不弹登录、不读写 token 目录。
- 登录事件（开始 / 成功 / 超时 / 失败）只写 stderr；token、登录链接不进索引、搜索响应、`_meta`/description、`_status.json`、`check_mcp_status` 响应与调用日志。

确定性验收：

- `uv run pytest` 全绿；`uv run pytest tests/e2e -n 4` 全绿且 ≤150s（D-28）。
- OAuth 单元与端到端用例（假 OAuth 上游）覆盖：无头握手标记需登录且不挡启动、登录后自动上线并通知、已有 token 不弹登录、token 跨重启静默续期、401 后先重读/续期、续期失败时调用挂起并登录成功、登录超时放弃、多上游排队、写了 `Authorization` 头不启用。e2e 新增代理进程拉起 ≤2 次（共用同一假 OAuth 上游进程），纳入 150s 热跑预算；若实测仍击穿，记录并向用户提出 D-28 修订，不静默超标。
- `openspec validate b14-oauth-upstream --strict`、`openspec validate --specs --strict` 通过。
- 真实端点人工联调：对着 Tavily（`https://mcp.tavily.com/mcp/`）跑通「发现 → 动态登记 → 浏览器登录 → 换 token → 工具上线 → 调一次搜索」；需要用户在浏览器登录一次。TDD 完成首个切片（发现 → 登记 → 浏览器登录 → 换 token）后立即真端点联调，再继续其余切片；若浏览器无法从 harness 拉起的子进程打开，或 Tavily 不接受 `127.0.0.1` 回环回调，停下来找用户调整方案。

## 怎么验证（验证清单）

> 每项写清：**验证什么 → 怎么验证 → 通过判据（证据）**。自动项进 `tests/` 先红后绿；人工项由主智能体执行用户在场验收并把结果写入 roadmap 记录区。

### A. 自动验证（正常路径）

| # | 验证什么 | 怎么验证 | 通过判据（证据） |
|---|---|---|---|
| V1 | 零配置触发判定正确 | 单测：HTTP/SSE 条目 `headers` 无 `Authorization`（含键名大小写变体）→ 启用 OAuth；有 → 不启用；stdio → 永不启用；对比 `config.py` 改动 | 四种判定与预期一致；`config.py` 无新增字段/校验；settings 键表不变 |
| V2 | 启动握手只静默、不等人 | e2e（假 OAuth 上游，无 token 启动）：代理在 `handshake_timeout` 内起来；上游记 unreachable 且 reason 自包含；未打开浏览器、无 token 文件；其他上游正常 | 代理启动耗时 ≈ 单个握手超时上限；`_status.json`/stderr 有 `OAuth login required` 类原因；其余索引正常写入 |
| V3 | 后台登录后自动上线并通知下游 | e2e：V2 之后完成回调（测试点登录链接）→ 该上游自动 live、索引落盘、`search_mcp_tool` 命中、`invoke_this_tool` 调通；下游收到 `list_changed` 且 description 服务清单更新 | 无需重启代理；搜索能返回该上游工具；双线通知（旧代 session + 新代 bus）至少旧代被观测到 |
| V4 | token 落盘与复用 | e2e/单测：登录成功后 `<config 目录>/oauth_tokens/<name>.json` 存在且包 token + 客户端登记信息；第二次启动不弹登录、握手成功可搜可调；cwd 不同不漂移；文件损坏按无 token 走重登录 | 第二次启动零弹窗、握手在超时内完成；token 文件路径符合约定；损坏文件不崩 |
| V5 | 静默续期（含跨重启与 401 先续期） | 单测/假上游三种情形：① 跨重启——盘上 token 的绝对过期时间已过、refresh_token 有效（新 provider 实例，不依赖进程内过期时间）→ 握手/调用自动续期成功；② 401 被拒但盘上 token 未过期（另一进程已刷新）→ 取锁重读文件用新 token，不再发 refresh、不弹登录；③ 401 且盘上未过期无新 token → 先锁内尝试一次静默续期，成功则不弹登录；续期失败才进交互 | 上游收到 refresh 请求且调用成功；`redirect_handler` 调用 0 次、无登录链接输出；token 文件与新过期时间更新 |
| V6 | 跨进程刷新互斥 | 单测（两存储实例 + 文件锁，假授权服务器拒绝重复使用的旧 refresh_token）：进程 A 取锁刷新后，进程 B 取锁重读发现已有效、不再发续期请求；锁只在刷新期间持有 | 两进程都成功且没有第二次 refresh 请求撞旧令牌；锁文件在非刷新/调用期间不被占用 |
| V7 | 多上游排队、轮到才计时、点链接打乱顺序 | 单测/假上游两个 OAuth 上游：stderr 一次列出两条链接；浏览器打开顺序按 config；先点第二条回调 → 该上游先上线；队列跳过已完成项，前一个完成后自动开下一个；第一个登录超过 180 秒超时 → 第二个在轮到它时才获得完整 180 秒窗口（排队期间不计时、不提前超时） | 同一时刻只自动打开一个登录页；点任意链接均能完成对应上游；排队中的上游不因前一个慢而超时；stderr 链接带服务名 |
| V8 | 调用中续期失效 → 挂起登录 → 本次调用成功 | e2e/假上游：已 live 上游的 access token 失效且 refresh 失败 → invoke 打开浏览器并等待；回调成功后同一次 invoke 返回成功结果（无需重新调用） | invoke 返回上游结果原文；上游保持 live；仅登录成功这一次弹窗 |
| V9 | 续期成功/登录成功后，后续失效可再触发 | 单测：登录成功一次后 token 再次失效且续期失败 → 允许再弹一次并成功 | 第二次登录被触发且成功；成功后状态复位 |
| V10 | 退出时序不被 180 秒拖住 | e2e：启动后处于等待登录状态（未回调）即断开下游 → 代理在有限时间内退出；回调端口释放、锁释放、无残留任务/进程 | 退出耗时远小于 180 秒（与既有退出预算同量级）；端口可再绑定；锁文件可再获取 |
| V11 | 兼容：写了 `Authorization` 头的上游完全不变 | 新增专用用例（不依赖不存在的既有夹具）：单测 `client_for(含 Authorization 的 entry)` 产出的 httpx client 不挂 auth；e2e 用同一个假 OAuth 上游以 `headers.Authorization` 接入——握手成功、stderr 无登录链接、假授权服务器零登记请求、不产生 `oauth_tokens/`；既有 87+ 用例全绿 | 有 `Authorization` 头的 HTTP/SSE 上游不挂 OAuth、不读写 `oauth_tokens/`、不弹登录；既有行为零差异；三工具 stdout 零污染 |
| V12 | 密钥与登录链接边界 | 单测/静态：登录事件（链接/成功/超时/失败）只出现在 stderr；token、Authorization、登录 URL 不出现在索引 JSONL、搜索响应、description、`_status.json`、`check_mcp_status`、调用日志 JSONL、stdout；stderr 除登录链接外不出现 token/Authorization 值；`.gitignore` 含 `oauth_tokens/` | 上述位置 grep 断言零命中（测试夹具用可识别占位 token，stderr 允许出现登录链接）；`git status` 不出现 `oauth_tokens/` |

### B. 自动验证（负例与边界）

| # | 验证什么 | 怎么验证 | 通过判据（证据） |
|---|---|---|---|
| N1 | 登录等待上限 180 秒（含等锁）、常量不入 settings | 单测（缩短/替换常量）：准备失败不弹；回调超时 180 秒后放弃并记 stderr；超时后本进程内不再自动弹；重启后可再弹；两个进程争同一上游登录锁、持有者超时 → 等待者的 invoke 从进入到返回 ≤180 秒（等锁计入）；`settings` 无新键 | 常量值断言 180；超时后上游保持 unreachable；无重复弹窗；等待者总挂起 ≤180 秒；`settings` 键表不变 |
| N1b | 调用挂起被下游取消/超时掐断后的收尾 | 单测/假上游：invoke 触发登录后取消该调用（模拟 harness 工具超时）→ 登录任务不被取消，用户随后完成回调 → token 落盘并重握手/上线；之后调用可用；若窗口耗尽则任务结束并记失败 | 被掐断的请求返回取消/超时；登录仍可在窗口内完成并上线；窗口耗尽后不重弹 |
| N2 | 回调监听健壮性 | 单测：错误 state 被拒（SDK 校验）、缺 code 拒绝、错误路径/无关请求不误判、回调后监听关闭；端口绑定失败（被占用）时清理并记失败原因 | 非法回调不会写 token；异常不崩溃；监听端口在成功/失败/取消后均释放 |
| N3 | 发现 / 动态登记 / 授权服务器异常 | 单测/假上游：PRM 或 AS 元数据缺失/500、登记被拒（含拒绝 `token_endpoint_auth_method="none"`）、token 端点报错、401 无 OAuth 元数据（普通错误鉴权）→ 上游 unreachable 原因自包含，不弹登录循环、不崩；无交互模式与后台登录异常时 stderr 只出一行原因、不刷 SDK traceback | 失败原因进注册表/stderr；无 token 文件残留；本进程不再对该上游自动弹；其他上游不受影响 |
| N4 | 浏览器打不开（无桌面） | 单测（替换打开浏览器函数为返回失败）+ 真实无头环境冒烟：stderr 仍打印完整登录链接，上游保持 unreachable；不崩、不阻塞启动 | stderr 有链接；不重复弹；退出正常（手工登录入口属 O-15，不在本批） |
| N5 | 回调地址变化与旧登记信息 | 单测：已有 client_info 的 `redirect_uris` 与本次临时端口不一致 → 丢弃并使用新回调地址重新动态登记；一致 → 复用 | 不出现 redirect_uri mismatch；新登记写入 token 文件 |
| N6 | 跨进程登录锁 | 单测/假上游：两个进程同时需要同一上游登录登录 → 只有一个发起浏览器登录，另一个等锁；拿到锁后重读 token，已有可用 token 则直接重握手不弹窗；锁持有者超时释放后，等待者拿到锁才重新判定 | 同一上游同一时刻只有一个登录流程；无重复登录页；等待者不读空 token 直接失败 |
| N7 | 已有 token 但 refresh 已被撤销/过期 | 单测/假上游：refresh 返回 400/401 → 清空失效 token → 走重新登录（握手时标 unreachable + 后台弹；调用时挂起弹）；不出现无限刷新重试 | 进入重新登录路径一次；旧 token 不作数；错误自包含 |
| V13 | 回归与质量闸门 | `uv run pytest tests/unit -q`；`uv run pytest tests/e2e -n 4`（D-28 ≤150s）；`openspec validate b14-oauth-upstream --strict` / `--specs --strict`；README/CHANGELOG 检查 | 全绿；e2e ≤150s；校验通过；README 写明零配置、`oauth_tokens/` 与边界；Unreleased 有条目 |

### C. 人工验证（真实端点，用户在场）

| # | 验证什么 | 怎么验证 | 通过判据（证据） |
|---|---|---|---|
| M1 | 真实 Tavily 端点全链路 | TDD 完成发现→登记→换 token 首个切片后立即联调：config 只写 `{"mcpServers":{"tavily":{"url":"https://mcp.tavily.com/mcp/"}}}`；启动代理；用户在桌面浏览器完成登录；随后调一次 Tavily 搜索；记录 `/register` 响应（返回的 `token_endpoint_auth_method`）与 token 文件中的 `expires_in` / 绝对过期字段 | 浏览器自动打开登录页；回调落到 `127.0.0.1` 临时端口；动态登记成功（返回 `none` 或 SDK 可用方法）；`oauth_tokens/tavily.json` 生成；tavily 工具出现在 `search_mcp_tool` 并可 `invoke_this_tool` 调通；stderr 无 token 泄漏 |
| M2 | 真实二次启动与跨重启续期 | 关掉代理再启动（同一 config）：不弹登录、握手直接成功；按 M1 记录的 `expires_in` 等 access token 实际过期后直接重启代理（不重新登录）→ 握手走静默续期成功、不弹登录；过期后再调一次工具 | 无浏览器弹窗；搜索/调用正常；token 文件更新；重启后的 401 被拒场景走锁内重读/续期、不直接弹登录 |
| M3 | 环境前提确认（不成立则停下找用户） | 在 harness 拉起的子进程内实际观察浏览器是否打开；观察 Tavily 是否接受 `127.0.0.1` 回环回调（含临时端口） | 若任一失败：记录现象，停止实施并回报用户调整方案（不回退成静默失败） |
| M4 | 真实多上游/多进程冒烟（条件允许时） | 桌面启动两个代理进程共用同一 config/token 目录：只有一个弹登录；登录后另一个进程直接复用；不出现竞态刷新失败 | 无重复登录页；两进程均可搜索/调用；日志无 refresh 冲突 |

> 证据归档：自动项以测试名 + 运行结果为证；人工项 M1–M4 的实际结果与时间写入 `roadmap.md` 记录区（真实端点联调属用户验收，不阻塞批次归档的前提是 M1 的登录链路已真实跑通）。未验证项不得在记录中写成已通过。

## 边界

- 本批只做「账号登录」这一种自动登录：OAuth 2.1 授权码 + PKCE，用 `mcp 2.3.0` 自带的 `OAuthClientProvider`（发现、动态客户端注册、续期都内置）。
- 不做服务账号方式（`client_credentials`，应用自己用 client_id + client_secret 换 token）——用户裁定不做，只记台账被否备选。
- 不做客户端直连公司统一认证中心的上游（换令牌必须带 `client_secret` 且不能落在用户设备上，也没有动态注册）——同样只记被否备选。MCP 服务自己做授权服务器的身份联合上游（如 Text-to-SQL B11：对 agent 只走动态注册、回调只放行本机回环）按 B11 记录的机制推断与本批同路可接（未联调验证，本批不验证；需要时实现后跑 M1 同款步骤确认）。
- 不做没桌面时的手工登录入口（登记 O-15）；不把登录等待上限做成配置项（3 分钟常量，登记 O-16）。
- 不写登录事件到调用日志，不改 D-32/`call-log` 契约（用户裁定）。
- 不新增 config 字段与 settings 键；不改三工具签名、搜索/索引/invoke 透传语义（invoke 挂起等登录的 180 秒上限是黄金律 1 的明文例外，见 D-44）。
- 不改健康注册表三态与 `_status.json` 结构；登录需求以 unreachable 的 reason 呈现，链接只在 stderr。
- 不改默认面 stdout 零污染纪律；不引入新运行时依赖（`mcp` 已带 `pyjwt`、PKCE、OAuth 客户端实现）。

## 背景与实测事实

- 用户目标：与直连 harness 的体验一致——配置里只写 url，用到时浏览器登录，然后正常使用。harness 的自动登录只对它直连的 HTTP MCP 生效（触发点是 HTTP 401）；代理挂在 stdio 上，harness 不会替代理弹登录，只能代理自己打开本机系统浏览器。
- 实测 Tavily 端点（2026-12-22 只读探测，未登录）：`POST https://mcp.tavily.com/mcp/` 的 `initialize` 返回 `401`，头部 `WWW-Authenticate: Bearer scope="openid offline_access", resource_metadata="https://mcp.tavily.com/.well-known/oauth-protected-resource/mcp"`；受保护资源元数据 `resource=https://mcp.tavily.com/mcp`、`authorization_servers=["https://mcp.tavily.com/"]`；授权服务器元数据（`https://mcp.tavily.com/.well-known/oauth-authorization-server`）给出 `authorization_endpoint=/authorize`、`token_endpoint=/token`、`registration_endpoint=/register`、`code_challenge_methods_supported=["S256"]`、`grant_types_supported=["authorization_code","refresh_token"]`、`token_endpoint_auth_methods_supported=["none","private_key_jwt"]`、`client_id_metadata_document_supported=true`。
- 硬事实：**未登录时握手即 401，连工具清单都拿不到**。所以「调用工具时才弹登录」不可行；能搜到工具以先登录并拿到清单为前提。登录时机只能是启动握手（或已上线的上游 token 后续失效时的调用中）。
- SDK 事实（`mcp==2.3.0`，读源码核对）：`mcp.client.auth.OAuthClientProvider` 实现发现、动态客户端注册（或 CIMD）、PKCE S256、换 token、续期、401/403 `insufficient_scope` 重试；`redirect_handler(url)` 与 `callback_handler()` 由调用方提供；等待回调的代码包在 `waiting_on_a_person()` 里（暂停请求自身的超时时钟）；`TokenStorage` 是协议（get/set tokens 与 client_info 四个异步方法），SDK 不提供实现；`mcp.client.auth.extensions.client_credentials` 提供 `ClientCredentialsOAuthProvider`（本批不用）。`sse_client` 接受 `auth=`；Streamable HTTP 的 `streamable_http_client` 不直接收 `auth`，由传入的 `httpx2.AsyncClient`（`http_client_factory` 已接 `auth` 参数）承载。
- SDK 过期语义缺口（读源码核对，实现必须补）：`OAuthToken` 只有 `expires_in`、无绝对过期时间；`_initialize` 从盘加载 token 时**不设** `token_expiry_time`，`is_token_valid()` 对空过期时间恒真；`_auth_flow` 只在本地判过期时才发续期请求，拿到 401 直接进完整授权流程、**不先尝试续期**；`get_tokens` 仅在首次 `_initialize` 读一次（不是每次从盘读）。因此包装层必须：token 文件写入绝对过期时间（发 token 时刻 + `expires_in`），加载时据此判过期；遇 401/403 且本地认为未过期时，先取锁重读 token 文件（别的进程可能已刷新）→ 仍被拒且 `refresh_token` 存在则锁内做一次静默续期并重试 → 仍失败才进交互登录（握手/刷新阶段抛 `OAuthLoginRequired`）。跨进程拿到新 token 只能靠取锁后重读并替换内存状态。
- 关联事实（Text-to-SQL B11）：其 MCP 服务自己做授权服务器，对 agent 段支持动态注册、PKCE S256、回调只放行 `127.0.0.1`/`::1`/`localhost`；刷新令牌每次刷新轮换、旧作废，并发撞上只给几秒宽限。代理做不到「一个对话一个进程」的严格单进程（真实日志出现过 60+ 代理进程），多个进程共享同一份 token 时若同时用旧刷新令牌去续期会被拒并弹登录——所以刷新必须跨进程互斥（本批必做）。

## 实施要点

### 触发与 config（零新增字段）

- 判定规则：HTTP/SSE 上游条目的 `headers` **不含** `Authorization`（键名大小写不敏感）→ 启用 OAuth；含则完全沿用现状（不挂 OAuth provider、不读不写 token 文件、不弹登录）。stdio 上游永不启用。无新 config 字段、无新 settings 键；`url` 照旧。上游不需要认证且无 `Authorization` 头时，OAuth provider 不附 token，请求照常成功。
- token 目录：`<config 文件所在目录>/oauth_tokens/`（相对 config 目录解析，与 `index_dir`/调用日志同纪律；不新增 settings 覆盖键）。每上游两个文件：`<服务名>.json`（token + 客户端登记信息 + 绝对过期时间，JSON、UTF-8、tmp+rename 原子写；文件损坏按无 token 处理，走重新登录、不崩）与 `<服务名>.lock`（跨进程锁）。文件名校验沿用服务名白名单（`^[A-Za-z0-9_-]+$`，无 `__`）。`.gitignore` 增加 `oauth_tokens/`。密钥边界：token 只落这里；不进索引 JSONL、搜索结果/description、`_status.json`、`check_mcp_status`、stderr（链接除外）与调用日志。

### 启动握手：只静默，不等人

- 握手阶段（含连接建立与 `list_tools`）OAuth provider 处于「无交互」模式（用上下文标记区分）：有有效 token 就用；盘上 token 已过绝对过期时间（含跨重启）或续期失败/401 被拒则先静默续期（按上面 SDK 缺口补丁：锁内重读 + 一次续期，网络请求在 `handshake_timeout` 内）；需要人在浏览器登录时立即抛 `OAuthLoginRequired`，不打开浏览器、不等回调。
- 握手拿到 `OAuthLoginRequired`（或续期失败后需要重登录）→ 该上游记 unreachable，reason 自包含（可读，如 `OAuth login required`，不含链接与 token）；不阻塞启动、不拖其他上游、不延长 `handshake_timeout`。启动摘要、`_status.json`、`check_mcp_status` 按既有通道呈现该 reason。
- 启动完成后，为「需要登录」的上游按 config 顺序启动后台登录任务（见下）。已有可用 token 或能静默续期的上游不弹窗、正常上线。

### 后台登录：排队、一次一个、3 分钟

- 每个待登录上游一个后台任务，分两段：① 准备——发现受保护资源/授权服务器元数据、动态登记客户端（client metadata 显式 `token_endpoint_auth_method="none"`、`grant_types=["authorization_code","refresh_token"]`，对齐 Tavily 元数据 `token_endpoint_auth_methods_supported=["none","private_key_jwt"]`；若已存登记信息的 `redirect_uris` 与本次回调地址不一致则丢弃重新登记）、生成 PKCE/state/授权 URL，并在 `127.0.0.1` 上绑定临时端口的本地回调监听（redirect_uri 形如 `http://127.0.0.1:<port>/oauth/callback`）；② 轮到后等待——等回调最多 180 秒（常量，不进 settings）。
- stderr 在链接就绪阶段把这一批**全部**待登录链接列出（每上游一行，带服务名）；链接任意一条都可以直接点（各上游回调监听都已就绪、按自己的 state 校验），点后面的可打乱排队顺序，回调到达即完成并跳过队列。
- 排队只控「自动打开浏览器」：按 config 顺序一次只自动打开一个登录页；当前一个成功、超时或失败后，轮到下一个未完成的（已通过点链接提前完成的跳过）。
- **180 秒窗口的起算**：排队期间不计时（排队中的上游不会因前一个慢而提前超时，链接监听保持就绪）；轮到该上游时开始 180 秒窗口（取跨进程登录锁 + 打开浏览器 + 等回调全计入）。只点了链接但未登完的，等轮到它时再打开浏览器并从那时起算窗口。窗口耗尽仍未完成 → 本次尝试失败、关闭监听并释放锁。
- 每个上游每个进程内的自动弹窗约束：失败的登录尝试（准备失败 / 回调超时 / 回调失败 / 等锁耗尽窗口）之后，本进程内不再对该上游自动弹窗（定时刷新与握手失败不会每 10 分钟重弹）；重启代理恢复。登录成功的上游之后若续期失效，允许再次触发一次新的登录。
- 登录成功：token 已由存储写入磁盘；关闭该上游回调监听；不等下一轮刷新，立即对该上游重握手，成功后写索引、更新注册表、走既有刷新轮尾同步（写 `_status.json`、roster 签名 diff、双线 `list_changed` 通知下游）。多上游登录互不影响。
- 跨进程登录互斥：每个上游一把登录锁（`<服务名>.lock`）。拿到锁才发起交互登录；拿不到锁的进程等待（等锁计入它的 180 秒窗口），拿到后先重读 token 文件——已有可用 token（或可续期）则不弹登录、直接重握手；仍不可用且窗口还有剩余才自己发起登录，窗口已耗尽则直接失败（不再弹，避免多进程每 3 分钟轮流弹窗）。
- 进程退出/下游断开时：取消所有后台登录任务、关闭回调监听、释放锁，不因 180 秒等待拖延退出（退出时序与刷新任务同纪律，先于关闭上游连接）。

### 调用中续期失效：挂起登录，180 秒上限

- 已上线（live）的 OAuth 上游在 invoke 时遇到 token 失效且静默续期失败（上游 401 / 403 `insufficient_scope`，按 SDK 缺口补丁先取锁重读 + 尝试一次续期）：在这次调用内打开系统浏览器并等回调，**从调用进入等待起总计不超过 180 秒**（常量；含跨进程登录锁等待、准备与等回调）。登录完成 → SDK 自动用新 token 重试本次请求，调用结果原样返回；上游保持 live。登录超时/失败/窗口耗尽 → invoke 返回代理级错误（既有 `transport_failure` 错误类，文案自包含：OAuth 登录未在 180 秒内完成），不弹第二次；后续该进程内该上游不再自动弹登录（握手/刷新照旧标 unreachable 等）。
- 调用中触发的登录在独立后台登录任务内完成（调用请求只等待其结果）：下游取消调用或 harness 工具超时掐断请求时，不取消该登录任务——用户随后完成登录仍会写 token、重握手上线（窗口沿用剩余时间），下一次调用即可用；窗口耗尽才结束并记失败。
- 调用中触发的登录立即打开该上游的登录页（不受启动后台队列里其他上游的排队阻塞），仍受该上游的跨进程登录锁约束且等锁计入 180 秒窗口；拿到锁后先重读 token 文件，已有可用 token 则不再弹窗直接用。
- 刷新轮（`list_tools` 重拉）与握手一样走无交互模式：需要登录 → 标 unreachable + 后台登录任务（受「失败后本进程不再弹」约束），不挂起刷新轮。
- `handshake_timeout` 只管握手/刷新阶段；等人的 180 秒是另一条独立的钟，互不套用。黄金律 1 的例外只此一条：调用挂起等 OAuth 登录最多 180 秒。

### 跨进程刷新互斥

- 所有 token 刷新（握手、调用、后台登录后的重握手）在 `<服务名>.lock` 内进行：取锁 → 重读 token 文件（别的进程可能已刷新）→ 仍过期才真正发续期请求并写盘 → 放锁。锁只在刷新网络请求期间持有，不包住普通上游调用与长连接。刷新轮换（旧的作废）时第二个进程不会拿旧 refresh_token 去撞。
- 实现方式：子类化/包装 SDK `OAuthClientProvider`（`mcp==2.3.0` 钉死，内部 `_auth_flow` 可读可测）或自定义 `httpx2.Auth` 组合，保证对外仍是 SDK provider 行为；跨进程锁用标准库（Windows `msvcrt` / POSIX `fcntl`），不引第三方锁库。
- 持久化：`TokenStorage` 四方法读写 `<服务名>.json`；`get_tokens` 每次从盘读（保证跨进程拿到最新），`set_tokens`/`set_client_info` 原子写。

### 错误与可观察性

- 登录事件（链接就绪、开始/成功/超时/失败、锁等待）只写 stderr（`grep-mcp-tools:` 前缀，含服务名与原因，不含 token）；不写调用日志、不进 `_status.json`/`check_mcp_status`/搜索响应；不改 `call-log` 契约。因登录超时导致的 invoke 失败仍按既有 `call` 记录如实落盘（`is_error=true`、`error_kind=transport_failure`、response 为代理错误文本）。SDK 的 OAuth logger 在未配置 logging 时会把异常 traceback 打到 stderr；无交互模式与后台登录的异常由本层捕获、只输出一行原因（不刷堆栈，符合刷新轮一行纪律）。

### 真实端点验证（Tavily，用户在场）

- TDD 完成首个切片（发现 → 动态登记 → 浏览器登录 → 换 token）后立即联调：用实现的 OAuth 模块对 `https://mcp.tavily.com/mcp/` 真跑一遍「发现 → 动态登记 → 打开浏览器（用户登录）→ 换 token → 拉工具清单 → 调一次搜索」。浏览器需用户在桌面完成登录；消耗少量 Tavily 额度。记录 `/register` 响应（含 `token_endpoint_auth_method`）与 token 文件里的 `expires_in` / 绝对过期字段，回写 change 的 design.md 与 roadmap 记录。
- 两处只能到实现时确认、不成立则停下来找用户：从 harness 拉起的 Python 子进程里 `webbrowser.open` 能否正常打开系统浏览器；Tavily 是否接受 `127.0.0.1` 回环回调地址（含临时端口）。另：真实端点跑通后记录实际回调地址形态与 token 文件字段到 change 的 design.md。

### 测试（TDD，先红后绿）

- 单元测试（新增 `tests/unit/test_oauth_*.py`）：
  - 触发判定：HTTP/SSE 无 `Authorization` 头启用；有（含小写/混合大小写键名）不启用；stdio 永不启用；`client_for(含 Authorization 的 entry)` 产出的 httpx client 不挂 auth（接线级，不只手测决策函数）。
  - 存储：路径 `<config 目录>/oauth_tokens/<name>.json`（相对路径按 config 目录、cwd 不同不漂移）；原子写；损坏 JSON/缺字段按无 token；token、client_info 与绝对过期时间往返。
  - 无交互握手（含盘载过期与 401 缺口）：有有效 token 附 Bearer 成功；**新 provider 实例加载已过绝对过期时间的盘上 token + 有效 refresh_token → 握手静默续期一次成功、`redirect_handler` 0 次**；401 被拒但盘上未过期（另一进程已刷新）→ 取锁重读用新 token、不再 refresh；401 且盘上未过期无新 token → 锁内尝试一次静默续期成功；无 token / 续期失败 / 401 → `OAuthLoginRequired`，握手组内不打开浏览器、不等待，上游记 unreachable 且 reason 自包含。
  - 跨进程刷新互斥：两个进程/两个存储实例共享同一文件，第一个刷新后第二个取锁重读发现已有效、不再发续期请求（模拟轮换旧令牌会被拒的服务端，第二个必须不撞）；锁只在刷新期间持有。
  - 交互登录：回调监听返回 code/state、错误 state 被拒（SDK 校验）、缺 code 拒绝、回调后关闭；180 秒超时常量（测试缩短）超时失败且不重弹；失败后本进程不再自动弹、成功后可再触发；准备失败不弹；回调地址变化时旧 client_info 被丢弃重新登记；client metadata 显式 `token_endpoint_auth_method="none"`。
  - 多上游队列：stderr 一次列出全部链接；自动打开顺序按 config；点后面的链接提前完成后队列跳过它；前一个超时后自动弹出下一个且第二个获得完整 180 秒窗口；排队中的上游不提前超时。
  - invoke 挂起：live 上游 token 失效续期失败 → 打开浏览器并等回调，回调成功后本次调用自动重试成功；超时返回 `transport_failure` 且文案含 OAuth 登录信息；等锁计入 180 秒（两进程争锁时等待者总挂起 ≤180 秒）；调用被取消后登录任务继续、完成后上线；登录成功后再失效可再次触发；跨进程登录锁等待后重读 token。
  - 无交互/后台异常时 stderr 只有一行原因、无 SDK traceback；token 不进 stderr（链接除外）。
- 端到端（假 OAuth 上游 fixture，实现最小受保护资源元数据 + 授权服务器（元数据/登记/授权页/令牌）+ MCP Streamable HTTP 端点，需 401 与 bearer 校验；`tests/e2e/` 新增代理进程拉起 ≤2 次、共用同一假 OAuth 上游进程，禁止真实弹浏览器——测试注入打开器替身或子进程设 `BROWSER` 环境变量）：
  - 拉起一：未登录启动（代理起来、stderr 有登录链接、上游 unreachable）→ 完成登录回调 → 上游自动 live、索引落盘、搜索命中、调通；随后二次启动复用 token 不弹登录、可搜可调；续期成功静默换 token（无登录页）。
  - 拉起二：续期失败时 invoke → 登录页 → 回调 → 本次调用成功；关闭认证后写入 `Authorization` 头经同一假 OAuth 上游接入 → 不弹登录、零登记请求、不产生 `oauth_tokens/`、可搜可调。
  - 既有全部用例绿；热跑 `-n 4` ≤150s（若新增用例导致超出，记录并向用户提出 D-28 修订，不静默超标）。
- 回归：README 写明 OAuth 零配置（HTTP 上游不写 `Authorization` 头即启用）、`oauth_tokens/` 目录与密钥边界；`tests/unit/test_readme_feedback.py` 同款 README 断言按需补；`test_copy_no_fixtures.py` 保证新文案不含夹具词；`git status` 中 `oauth_tokens/` 不出现。

### 改动面（预估）

| 文件 | 改动 |
|---|---|
| `src/grep_mcp_tools/oauth.py`（新） | OAuth 判定、token 文件存储、跨进程锁、SDK provider 包装（无交互/交互模式、刷新互斥）、回调监听、浏览器打开、登录队列/协调、stderr 文案 |
| `src/grep_mcp_tools/index.py` | `client_for`/`_http_transport`/`UpstreamConnection` 接入 OAuth provider 与无交互握手；需要登录时立即失败并交后台登录；登录成功触发重握手 |
| `src/grep_mcp_tools/server.py` | 构造 OAuth 协调器、启动后台登录任务、登录成功后重握手 + 轮尾同步/通知、退出时取消登录任务与监听 |
| `src/grep_mcp_tools/config.py` | 不改（无新字段/键）；`ServerEntry` 现字段足够 |
| `.gitignore` | 加 `oauth_tokens/` |
| `README.md` / `CHANGELOG.md` | OAuth 零配置说明、`oauth_tokens/` 目录与密钥边界、Unreleased 条目 |
| `tests/unit/test_oauth_*.py`、`tests/e2e/`（假 OAuth 上游 fixture + 用例） | 见上 |
| `docs/design/*`、`openspec/specs/*` | 本批落盘与归档回写 |

## 依赖与关联

- 前置：B01（三传输握手/连接模型）、B02（刷新轮与自愈、双线 list_changed 通知、健康注册表）、B06（调用日志，确认登录事件不写）、D-42（回看登记）。
- 关联决策：D-44（本批新增）；D-06（无代理级超时，本批加唯一例外）、D-08（HTTP/SSE 上游）、D-16（代理自身只 stdio）、D-23（unreachable 原因自包含）、D-25（双线 list_changed）、D-27（`terminate_on_close=False`）、D-32（调用日志契约不变）、D-42（效果账本）。
- 开放项：O-15（没桌面时手工登录，触发：首次真实无桌面部署/需求出现→评估实现入口）；O-16（登录等待上限 3 分钟是否够用，触发：真实使用里出现等满 180 秒被放弃→复盘取值）。回看登记见 `metrics.md` B14 行：目标 `search_to_invoke_rate` 不降；控制指标 `signpost_rate` / `invoke_error_rate` 不该动；登录事件只写 stderr、不入调用日志，无新增指标。
- 与 Text-to-SQL B11 的关系：身份联合型上游（MCP 服务自己做授权服务器）按 B11 记录推断可被本批接入（未联调；需要时实现后用 M1 同款步骤确认）；其刷新令牌轮换/并发宽限事实是本批跨进程刷新互斥的依据。

## 记录

- 2026-12-23 落盘（探索讨论，用户裁定）：Tavily 等远程 HTTP MCP 用 OAuth；用户要「config 只写 url、需要时 harness 弹登录」的直连体验。实测 Tavily 未登录握手即 401（工具清单拿不到），harness 不替 stdio 子进程弹登录 → 代理在自己进程内启动时后台弹系统浏览器；登录成功后自动上线并通知下游。裁决：启动握手只静默，需要登录不挡启动、后台按 config 顺序排队一次弹一个，stderr 列出全部链接可点；排队期间不计时、轮到起算 180 秒窗口（含等锁与等回调）；每个上游失败后本进程不再自动弹，重启恢复；等回调上限 180 秒（3 分钟）为常量不进 settings；调用中续期失效挂起登录从调用进入起总计最多 180 秒（含等锁；黄金律 1 唯一明文例外），被下游掐断后登录转后台继续；token 与锁文件放 `<config 目录>/oauth_tokens/<服务名>.json|.lock`，登录与刷新跨进程互斥，`.gitignore` 加 `oauth_tokens/`；token 与链接不进索引/搜索/状态/日志；登录事件只写 stderr、不写调用日志（用户裁定）；兼容：写了 `Authorization` 头的上游行为不变（专用夹具验证）；只做账号登录（授权码 + PKCE），服务账号（client_credentials）不做、直连统一认证中心的上游不做（被否备选）；没桌面时手工登录与 3 分钟上限是否够用登记 O-15/O-16；首版只做自动弹。TDD 完成首个切片后立即真实端点人工联调（需用户登录一次；浏览器打开或回环回调不成立则停下找用户）。2026-12-23 设计审阅修复：补 SDK 盘载 token 无绝对过期/401 不先续期的缺口（token 文件写绝对过期、401 先取锁重读并静默续期一次）；补 Authorization 兼容专用夹具；明确 180 秒窗口起算与等锁计入；排队不计时；调用被取消后登录转后台；e2e 新增拉起 ≤2 次控预算；动态登记显式 `token_endpoint_auth_method="none"`；SDK OAuth 异常只用一行 stderr；验证清单新增 V5 跨重启/401、V7 排队不计时、V11 专用夹具、N1 等锁、N1b 取消、N3 无 traceback、M1/M2 记录 expires_in。
- 2026-12-24 归档：自动项 V1–V13 / N1–N7 已由单测（全量 600 passed）与 e2e（88 passed，热跑 170.21s，用户裁定维持 D-28 150s 并记录超线）覆盖；审核首轮 5 条 + 缺口 6 及复验 N1 全部修复；真 Tavily M1–M4 与 tasks 1.3/6.3 按用户裁定延后，结果回写 roadmap 记录区前不得写成已通过。
