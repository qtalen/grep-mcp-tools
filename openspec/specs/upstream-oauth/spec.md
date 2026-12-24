# upstream-oauth Specification

## Purpose
定义 HTTP/SSE 上游的自动 OAuth 登录行为：零配置触发、token 持久化与跨进程互斥、启动握手静默模式与续期、后台登录排队与 180 秒窗口、多进程登录互斥、调用中挂起登录与取消续行、密钥与日志边界、退出清理。

## Requirements

### Requirement: OAuth 自动启用条件

HTTP/SSE 上游条目的 `headers` 不含 `Authorization`（键名大小写不敏感）时 SHALL 自动启用 OAuth 授权码 + PKCE 登录流程；含 `Authorization` 时 MUST NOT 启用 OAuth，行为与既有实现一致；stdio 上游 MUST NOT 启用。启用不要求新增 config 字段或 settings 键。

#### Scenario: 只写 url 的 HTTP 上游启用 OAuth

- **WHEN** config 中某 HTTP 上游条目只含 `url`（`headers` 缺省或其中无 `Authorization`）
- **THEN** 该上游启用 OAuth：需要登录时进入登录流程而非直接报普通鉴权错误

#### Scenario: 写了 Authorization 头不启用

- **WHEN** 某 HTTP 或 SSE 上游条目的 `headers` 含 `Authorization`（键名为 `authorization` 等大小写变体同样算）
- **THEN** 该上游不挂 OAuth 流程，不读写 token 目录、不弹登录，请求头按配置原样发送

#### Scenario: stdio 上游永不启用

- **WHEN** 某上游条目为 `command`/`args` 的 stdio 形态
- **THEN** 无论环境如何都不会触发 OAuth 登录或产生 token 文件

### Requirement: 动态客户端登记与公共客户端声明

OAuth 流程 SHALL 支持受保护资源元数据与授权服务器元数据发现、动态客户端注册、授权码 + PKCE S256 与 token 续期；动态登记的 client metadata SHALL 显式声明 `token_endpoint_auth_method="none"` 与 `grant_types=["authorization_code","refresh_token"]`。非交互握手在需要人工登录时 SHALL 先于动态登记立即失败，MUST NOT 用占位回调地址向授权服务器登记；动态登记只在后台/调用登录任务中用本次真实 `127.0.0.1` 回调地址执行。授权服务器不接受登记或元数据缺失时 SHALL 按上游不可达处理且原因自包含。

#### Scenario: 登记显式声明公共客户端

- **WHEN** 后台登录任务首次对需要 OAuth 的上游做登录准备
- **THEN** 动态客户端注册请求携带 `token_endpoint_auth_method="none"` 与授权码/续期 grant types；登记结果先留进程内存，换到 token 后与 token 成对持久化到 token 文件

#### Scenario: 握手期不登记客户端

- **WHEN** 某 OAuth 上游无可用 token 且需要人工登录时启动握手
- **THEN** 握手直接以需要登录失败，不向授权服务器发动态登记请求；登录在后台任务中只以真实回调地址登记一次，token 文件的 `client_info.redirect_uris` 等于实际回调地址

#### Scenario: 登记被拒不改报成功

- **WHEN** 授权服务器拒绝动态登记或返回不可用的 token 端点认证方式
- **THEN** 该上游保持不可达、原因自包含，不进入授权等待，且本进程内不再对该上游自动弹登录

### Requirement: token 持久化路径与格式

每个启用 OAuth 的上游 SHALL 将 token、客户端登记信息与绝对过期时间持久化到 `<config 文件所在目录>/oauth_tokens/<服务名>.json`，UTF-8、tmp+rename 原子写；token 与客户端登记信息 SHALL 由持登录锁完成换 token 的进程成对写入（不保留盘上其他进程的旧客户端信息，避免 token 与 client_id 错配）；文件损坏或字段缺失时 SHALL 视同无 token（走重新登录）而非崩溃。目录与文件名遵循服务名白名单，不新增 settings 覆盖键。

#### Scenario: 登录成功后落盘

- **WHEN** 某 OAuth 上游完成登录并换取 token
- **THEN** `<config 目录>/oauth_tokens/<服务名>.json` 存在，含 token、客户端登记信息与绝对过期时间，且不写到 cwd 或其他目录

#### Scenario: 多进程准备后成对写入

- **WHEN** 两个进程各自准备了不同的客户端登记信息，其中进程 A 持锁完成换 token
- **THEN** token 文件中的 client_info 为 A 的，后续进程加载该文件续期时使用的 client_id 等于 A 的

#### Scenario: 损坏的 token 文件按无 token 处理

- **WHEN** 某上游的 token 文件内容不是合法 JSON 或缺必需字段
- **THEN** 代理不崩溃，该上游按未登录处理并进入重新登录路径

#### Scenario: 相对路径按 config 目录解析

- **WHEN** 进程 cwd 与 config 文件目录不同
- **THEN** token 目录仍解析为 config 文件同目录下的 `oauth_tokens/`

### Requirement: 过期判定与 401 后的静默续期

token 有效性 SHALL 按持久化的绝对过期时间判定（跨代理重启仍成立）。本地判定已过期、或上游返回 401/403 且本地认为未过期时，代理 SHALL 先取锁重读 token 文件（其他进程可能已刷新），仍不可用且存在 refresh_token 时 SHALL 在锁内尝试一次静默续期并重试；仅当续期失败或需人工授权时才进入登录或报需要登录。refresh 被授权服务器以 4xx（400/401，如 `invalid_grant`/`invalid_client`）拒绝时 SHALL 清空 token 文件中的失效 token（按无 token 处理）以免每次握手重复撞旧 refresh_token；5xx 或网络异常 SHALL 保留 token 文件不变（不误清有效 refresh_token）。

#### Scenario: 重启后盘载 token 已过期

- **WHEN** 代理重启时盘上 access token 的绝对过期时间已过、refresh_token 有效
- **THEN** 握手静默续期一次成功，不打开浏览器、不输出登录链接、不要求重新登录

#### Scenario: 401 被拒但其他进程已刷新

- **WHEN** 上游以 401 拒绝当前 access token，而另一进程已写入新的有效 token
- **THEN** 取锁重读后使用新 token 成功，不再发续期请求、不弹登录

#### Scenario: 401 且本地未判过期

- **WHEN** 上游以 401 拒绝当前 access token、盘上 token 未过期且无他人刷新，refresh_token 仍有效
- **THEN** 锁内静默续期一次并重试成功，不进入交互登录

#### Scenario: refresh 被 4xx 拒绝后清除失效 token

- **WHEN** 盘上 token 已过期且 refresh 返回 400/401
- **THEN** 该次按需要登录/失败处理，token 文件不再保留失效 token；下一次新进程握手不再拿旧 refresh_token 发续期请求

#### Scenario: refresh 遇 5xx 不清 token

- **WHEN** 盘上 token 已过期且 refresh 返回 500/503 或网络失败
- **THEN** token 文件保持不变，下一次握手仍会尝试用同一 refresh_token 续期

### Requirement: 启动握手非交互与登录需求呈现

启动握手（含 `list_tools`）与刷新轮重拉 SHALL 只使用已有 token 或静默续期，不打开浏览器、不等待人工登录、不执行为人工登录准备的回调监听与占位地址动态登记；需要人工登录时 SHALL 先于动态登记立即以需要登录失败，该上游记 unreachable 且原因自包含，不阻塞启动、不拖慢其他上游、不延长 `handshake_timeout`。刷新轮发现需要登录时 SHALL 把该上游交给后台登录协调器排队（受失败退避约束，不会每轮刷新重复弹）。

#### Scenario: 无 token 启动不挡启动

- **WHEN** 某 OAuth 上游无 token 且其余上游正常
- **THEN** 代理在握手超时上限内启动完成；该上游记 unreachable 且 reason 表明需要 OAuth 登录，其他上游索引正常

#### Scenario: 握手阶段不弹浏览器

- **WHEN** 启动握手期间上游返回 401 且需要人工授权
- **THEN** 握手立即结束为需要登录，不打开浏览器、不输出 traceback，登录在启动完成后由后台任务处理

#### Scenario: 刷新轮发现需登录触发后台登录

- **WHEN** 已登录的 OAuth 上游 refresh_token 失效，刷新轮重拉时报需要登录
- **THEN** 该上游记 unreachable 且 reason 表明需要 OAuth 登录，同时交给后台登录协调器排队打开登录页（若本进程此前未对该上游失败过）；先制造一次失败登录后再触发则不再自动弹

### Requirement: 后台登录准备、链接列出与排队

启动完成后或刷新轮发现需要登录时，需要登录的上游 SHALL 启动后台登录任务：在轮到前（锁外、排队期间）完成发现、动态登记与授权 URL 生成，并在 `127.0.0.1` 临时端口建立本地回调监听；stderr SHALL 在链接就绪阶段一次列出该批全部待登录链接（每上游一行、带服务名），任意链接点击后回调到达即可完成该上游并跳过排队；系统浏览器 SHALL 按 config 顺序一次只自动打开一个登录页，当前一个成功或失败后轮到下一个未完成项。回调地址变化导致已存登记信息的 `redirect_uris` 不一致时 SHALL 丢弃旧登记并重新动态登记。

#### Scenario: 多上游一次列出全部链接并按序弹一个

- **WHEN** 两个 OAuth 上游在启动时都需要登录
- **THEN** stderr 列出两条带服务名的登录链接；自动打开的浏览器页同一时刻只有一个，顺序与 config 一致

#### Scenario: 提前点后面的链接

- **WHEN** 两个上游待登录，用户先点击并完成第二个上游的登录链接
- **THEN** 第二个上游先完成登录并上线，队列随后跳过它，不重复弹它的登录页

#### Scenario: 回调地址变化重新登记

- **WHEN** 已存客户端登记信息的 `redirect_uris` 与本次本地回调地址不一致
- **THEN** 丢弃旧登记信息并以新回调地址重新动态登记，不因 redirect_uri 不匹配失败

### Requirement: 180 秒登录窗口与失败退避

后台登录的等待回调上限 SHALL 为 180 秒（常量、不进 settings）；准备（发现/登记/绑定回调监听）与排队等待不计入窗口，窗口 SHALL 从该上游轮到（开始取登录锁并打开浏览器）时起算，等锁、等回调与换 token 均计入。窗口耗尽、准备失败或回调失败后，本次尝试记为失败（拿锁后重读发现已有可用 token 除外），SHALL NOT 在本进程内再对该上游自动弹登录（重启恢复；成功登录后可因再次失效重新触发）；刷新轮与调用路径的失败退避规则相同。只点了链接但未登完的，轮到它时重新打开浏览器并从那时起算窗口。

#### Scenario: 排队中的上游不提前超时

- **WHEN** 第一个上游登录超过 180 秒后失败，第二个上游一直在排队
- **THEN** 第二个上游在轮到它时才获得完整 180 秒窗口，不因前一个慢而提前失败

#### Scenario: 超时后本进程不再自动弹

- **WHEN** 某上游登录窗口耗尽未完成回调
- **THEN** 该上游保持 unreachable，本进程后续握手/刷新不再自动弹该上游登录页；重启代理后可再次弹出

#### Scenario: 成功后再次失效可再触发

- **WHEN** 某上游曾登录成功，之后其 token 失效且续期失败
- **THEN** 允许再触发一次新的登录流程

### Requirement: 跨进程登录互斥

每个上游同时只允许一个代理进程发起交互登录；准备阶段在锁外完成且登记信息只留内存，锁覆盖「取锁 → 打开浏览器 → 等回调 → 换 token 并成对写文件」。等待登录锁的进程 SHALL 把等锁时间计入自己的 180 秒窗口，拿到锁后先重读 token 文件——已有可用或可续期 token 则不弹登录直接重握手，仍不可用且窗口有剩余才发起自己的登录，窗口已耗尽则失败且不弹登录。

#### Scenario: 两进程同时需要同一上游登录

- **WHEN** 两个代理进程共用同一 config 与 token 目录、同时需要对同一上游登录
- **THEN** 只有一个进程打开登录页；另一个等待并在拿到锁后重读 token，已可用则直接重握手

#### Scenario: 锁持有者超时后等待者不越界挂起

- **WHEN** 持有登录锁的进程等到 180 秒超时释放锁
- **THEN** 等待者因自己的 180 秒窗口已耗尽而失败，不紧接着弹出第二个登录页

### Requirement: 登录成功自动上线与通知

后台登录成功后，代理 SHALL 立即对该上游重握手（不等下一轮刷新）；成功后写索引、更新健康注册表为 live、写 `_status.json` 并走既有刷新轮尾同步（roster 签名 diff、旧代 session 与新代 bus 双线 `list_changed` 通知下游）；随后该上游工具可被搜索和调用。

#### Scenario: 登录完成自动上线

- **WHEN** 后台登录收到合法回调并换取到 token
- **THEN** 该上游自动从 unreachable 变为 live、索引落盘、搜索结果与 description 服务清单更新，下游收到 list_changed 通知，无需重启代理

### Requirement: 调用中挂起登录与取消续行

已上线 OAuth 上游在 invoke 时 token 被拒且静默续期失败时，代理 SHALL 在本次调用内进入登录等待：触发或加入该上游的独立登录任务（由登录任务完成准备与换 token，立即打开该上游登录页，不受启动队列其他上游阻塞），从调用进入等待起总计不超过 180 秒（含跨进程登录锁等待、准备与等回调）。登录任务成功后 SHALL 由当前调用在重握手后的上游 client/新 token 上重试一次并原样返回结果（不再由 SDK 流程内重试）；超时/失败 SHALL 返回 `transport_failure` 代理级错误且原因自包含，不再弹第二次。下游取消调用或宿主超时掐断请求 SHALL NOT 取消已在进行或等待的登录任务：登录在剩余窗口内完成仍写 token、重握手上线，之后调用可用。

#### Scenario: 登录后本次调用自动成功

- **WHEN** live 上游的 token 失效且续期失败，调用触发登录并在 180 秒内完成回调
- **THEN** 同一次 invoke 用新 token 重试成功并原样返回上游结果，无需再次发起调用

#### Scenario: 登录超时返回自包含错误

- **WHEN** 调用触发的登录在 180 秒窗口内未完成
- **THEN** invoke 返回 `transport_failure` 代理级错误、文案包含 OAuth 登录未完成的信息，且本进程内不再对该上游自动弹登录

#### Scenario: 调用被取消后登录继续

- **WHEN** invoke 等待登录期间下游取消或宿主工具超时掐断请求，用户随后在窗口内完成登录
- **THEN** 登录任务继续完成，token 落盘并重握手上线，下一次调用可用

### Requirement: 密钥与日志边界

登录事件（链接就绪、开始、成功、超时、失败、锁等待）SHALL 只写 stderr（可含登录链接，不含 token）；MUST NOT 写入调用日志或改变 call-log 记录契约。token 与登录链接 MUST NOT 出现在索引 JSONL、搜索结果、description、`_status.json`、`check_mcp_status` 响应或 stdout。SDK 登录异常 SHALL 由代理捕获为一行 stderr 原因、不输出 traceback。因登录超时导致的 invoke 失败 SHALL 仍按既有 `call` 记录如实落盘（`is_error=true`、`error_kind=transport_failure`）。

#### Scenario: 索引、状态与日志无 token

- **WHEN** 登录并调用完成后检查索引、搜索响应、`_status.json`、`check_mcp_status` 与调用日志
- **THEN** 其中不出现 token 值或登录链接；stderr 只有登录相关行且不含 token 值

#### Scenario: 无交互异常只出一行

- **WHEN** 握手或刷新阶段 OAuth 流程抛出异常
- **THEN** stderr 只出现一行带原因的输出，不出现 Python traceback

### Requirement: 退出清理不拖延

代理退出或下游断开时 SHALL 取消所有后台登录任务、唤醒并结束等待登录锁的循环、关闭本地回调监听并释放登录锁；退出耗时 MUST NOT 因等待 180 秒登录窗口或等锁而延长。

#### Scenario: 等待登录中退出

- **WHEN** 某上游正在等待人工登录回调时代理退出
- **THEN** 代理在既有退出时限内退出，回调端口与登录锁释放，无残留任务

#### Scenario: 等待跨进程登录锁中退出

- **WHEN** 另一进程持有登录锁、本进程的上游登录任务正在等待该锁，此时下游断开
- **THEN** 代理在既有退出时限内退出，不残留阻塞的取锁线程，端口与登录锁释放
