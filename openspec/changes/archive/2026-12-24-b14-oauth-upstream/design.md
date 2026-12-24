# Design: B14 上游 OAuth 自动登录

## Context

HTTP/SSE MCP 上游常以 OAuth 保护；未登录握手即 401（Tavily 实测），工具清单拿不到，因此登录不能等到首次调用。代理挂在 stdio 上，harness 不会替子进程弹登录，只能代理自己打开系统浏览器。`mcp==2.3.0` 已内置 `OAuthClientProvider`（发现、动态注册、PKCE、续期、401/403 重试），零新依赖。需求细节见 `docs/design/batches/B14-oauth-upstream.md` 与 D-44。

## Goals / Non-Goals

- Goals: `headers` 无 `Authorization` 的 HTTP/SSE 上游零配置自动 OAuth 登录；启动不阻塞；登录成功自动上线并通知；调用中续期失效挂起登录并重试；跨进程登录/刷新互斥；token 保密边界与退出清理。
- Non-Goals: `client_credentials`、直连公司统一认证中心、无桌面手工登录入口（O-15）、登录事件写调用日志、新 config/settings 字段、改变有 `Authorization` 头的上游行为。

## Decisions

### 1. 启用判定与接线

- `config.py`：不改字段与校验。新增辅助判断（放 `oauth.py`）：`oauth_enabled(entry)` = `entry.transport in {"http", "sse"}` 且 `headers` 键名大小写不敏感均无 `authorization` → 启用 OAuth。
- `index.py`：`http_client_factory(url)` 与 `_http_transport` 接受可选 `auth`；`client_for(entry)` 仅在启用 OAuth 时为 `httpx2.AsyncClient` 挂 auth（Streamable HTTP 用现有 `http_client_factory`；SSE 走 `sse_client(auth=...)` 或等价传参）。有 `Authorization` 头或 stdio 时 `auth=None`，行为与今天完全一致。
- 测试专用注入：不新增产品级环境变量或配置；e2e 用子进程环境变量 `BROWSER` 指向空操作命令（标准库 `webbrowser` 原生识别）或测试替换打开器，保证不真弹浏览器。

### 2. SDK 过期语义缺口与包装层（`src/grep_mcp_tools/oauth.py`）

SDK 事实（已核对 `mcp 2.3.0` 源码）：
- `OAuthToken` 只有 `expires_in`，无绝对过期时间；`_initialize` 从存储加载 token 时**不设** `token_expiry_time`；`is_token_valid()` 对空过期时间恒真。
- `_auth_flow` 只在本地判过期时才 refresh；收到 401 直接走完整授权流程，不先尝试续期。
- `get_tokens` 只在首次 `_initialize` 读一次（非每次从盘读）。

包装层必须补齐：
1. **绝对过期时间**：token 文件额外存 `expires_at`（= 获取时刻 + `expires_in`，epoch 秒）；加载时换算成 SDK 的 `token_expiry_time`。`TokenStorage` 实现负责读写；在 `set_tokens` 时写 `expires_at` 与 `expires_in`。
   - **成对写入**：`set_tokens(tokens)` 一次性原子写入「本次换到的 tokens + 本进程内存中的 client_info」（不保留盘上旧 client_info），避免多进程准备阶段的 client_info 覆盖导致 token 与 client_id 错配。`set_client_info` 在准备阶段只更新内存，不落盘；只有持登录锁完成换 token 的进程才把二者成对写入文件。
2. **401 / 403 `insufficient_scope` 静默路径**：自定义 `OAuthClientProvider` 子类或 `httpx2.Auth` 包装。收到 401 或 403 且 `WWW-Authenticate` 含 `error="insufficient_scope"` 时先取锁重读 token 文件——若文件比内存新且可用，替换内存 token 并重试；否则若 `refresh_token` 存在，锁内做一次静默 refresh 并重试；仍失败才转入交互（握手阶段抛 `OAuthLoginRequired`；刷新轮/调用阶段进入挂起/后台登录）。（`refresh` 失败分两类见 §3 第 3 条。）
3. **非交互模式不登记**：非交互握手在判断「无可用 token 且无法静默续期」后，**先于 SDK 的动态登记步骤**立即抛 `OAuthLoginRequired`（不向授权服务器发 `/register`，不用占位 `redirect_uri`）；动态登记只在启动/刷新触发的后台登录任务（或 invoke 触发的登录任务）里用本次真实的 `127.0.0.1:<port>` 回调地址做一次。`redirect_handler` 在非交互标记下同样立即抛 `OAuthLoginRequired`，不打开浏览器、不等回调。异常由本层捕获，stderr 一行原因，不泄漏 SDK logger traceback：导入 `oauth.py` 时给 SDK OAuth logger（`mcp.client.auth.*`）挂过滤并禁止向 root 传播，由本层统一输出一行原因（不靠调用点捕获，因 SDK 先 `logger.exception` 再 raise）。
4. **客户端元数据**：动态登记时显式带上 `token_endpoint_auth_method="none"`、`grant_types=["authorization_code","refresh_token"]`；若已存 client_info 的 `redirect_uris` 与本次回调地址不一致，丢弃旧 client_info 重新登记。

### 3. 存储与跨进程锁

- 路径：`config_path.parent / "oauth_tokens" / f"{name}.json"`，目录按需创建（`mkdir(parents=True, exist_ok=True)`）。相对 config 目录解析，cwd 不漂移。
- 格式：JSON 含 `tokens`（`access_token`、`token_type`、`expires_in`、`refresh_token`、`scope`、`expires_at`）与 `client_info`（动态登记结果/元数据）。两者成对由换 token 的进程写入；原子写：同目录临时文件 + `os.replace`。损坏/字段缺失 → 视同无 token（不崩）。
- refresh 被拒的处置：refresh 返回 400/401（如 `invalid_grant` / `invalid_client`，令牌确定失效）→ 清空 token 文件中的失效 token（按无 token 处理），后续握手不再拿旧 refresh_token 反复撞；refresh 返回 5xx/网络异常（瞬时）→ 不改 token 文件，本次报错/待下轮，保留有效 refresh_token。
- 锁：`oauth_tokens/<name>.lock`，标准库文件锁：Windows `msvcrt.locking`（锁 1 字节），POSIX `fcntl.flock` 或 `lockf`。取锁在事件循环外执行或非阻塞 try+短等待；等待循环检查取消/停止事件，teardown 置事件后立即结束，不留下阻塞线程（`asyncio.run` 收尾会等工作线程退出）。锁只覆盖单次刷新或交互登录的「取锁 → 打开浏览器 → 等回调 → 换 token 并成对写文件」；准备（发现/登记/绑定回调监听/生成授权 URL）在轮到前的后台任务里、锁外完成并保留本进程内存中，不落盘。取锁后先重读 token 文件，已有可用 token 则跳过。180 秒窗口自轮到（开始取锁、打开浏览器）起算，等锁与等回调均计入，按剩余时间截断等待。

### 4. 启动握手、后台队列与重握手

- `UpstreamConnection._run` / `client_for` 把非交互 OAuth provider 传入；握手失败若是 `OAuthLoginRequired`（非交互模式先于动态登记立即抛出）：该上游标记 unreachable，`reason` 含 `OAuth login required`，不重试，不延长握手超时。
- 登录协调器统一接收三类触发，按 config 顺序排队、受「本进程失败不重弹 / 成功后可再触发」集合约束：① 启动握手报 `OAuthLoginRequired`；② 刷新轮重拉/handshake 失败报 `OAuthLoginRequired`（刷新轮发现需登录即标 unreachable 并把该上游交给登录协调器，不能只记 unreachable 等重启；受同一失败不重弹集合约束，不因每轮刷新重复弹）；③ live 上游 invoke 遇 token 失效且续期失败（见 §5，立即排队，不受启动队列其他上游阻塞）。
- 每个待登录上游一个后台任务：
  - 准备阶段（锁外、排队期间）：发现受保护资源/授权服务器元数据、若已存 client_info 的 `redirect_uris` 与本次回调地址不一致则丢弃并用本次 `127.0.0.1` 临时端口回调地址重新动态登记（client metadata 显式 `token_endpoint_auth_method="none"`、`grant_types=["authorization_code","refresh_token"]`）、生成 PKCE/state/授权 URL、绑定本地回调监听；新 client_info 只放本进程内存。把链接写 stderr（带服务名，一次列出全部待登录链接）。
  - 轮到：开始 180 秒窗口（含等锁+打开浏览器+等回调+换 token）；取登录锁（拿不到则等待并计入窗口，取锁后先重读 token 文件——已有可用/可续期 token 则跳过弹窗直接重握手）；一次只自动打开一个浏览器页（`webbrowser.open`），顺序按 config；当前成功/失败/超时后轮到下一个；提前点链接已完成的跳过。
  - 准备或回调失败、或窗口耗尽：关闭监听；若尚未拿到 token 则释放锁、记本进程失败集合（不再自动弹）；若拿锁后重读发现有可用 token 则不算失败。
  - 登录成功：持锁换 token → 成对写 token 文件 → 释放锁 → 立即重握手（新 client，不等下一轮刷新）→ 成功则更新索引、健康注册表 live、写 `_status.json`、走既有刷新轮尾同步（roster 签名 diff、双线 `list_changed`）→ 清除失败集合（成功后再失效可再触发）。
- 等待回调用本地超时 180 秒（从轮到起算），超时/失败关闭监听并释放锁。
- 回调监听：标准库 `asyncio.start_server` 绑 `127.0.0.1:0`；校验 `state`（SDK 或本层比对），取 `code`，返回简单 HTML 后关闭；错误路径/缺 code/错误 state 不写 token 并记 stderr 一行；端口占用等错误清理并记失败。
- 登录事件只写 stderr（`grep-mcp-tools:` 前缀）；测试可注 `webbrowser.open` 替身或子进程 `BROWSER` 环境变量。

### 5. 调用中挂起登录（`server.py` invoke 路径）

- invoke 使用上游 client 发起；若 OAuth provider 在调用阶段收到 401 或 403 `insufficient_scope` 且静默重读/续期都失败，且该上游是本进程 live 的 OAuth 上游：
  - provider 立即抛出特定标记异常并结束本次请求流程（不在 provider/SDK 流程内等回调、不自己换 token）；invoke 捕获取标记后触发/加入该上游的独立登录任务（见 §4：准备→取锁→打开浏览器→等回调→换 token 均由该任务完成，不受启动队列中其他上游阻塞，受同一把跨进程锁与失败不重弹/成功后可再触发规则约束）。
  - 当前调用以共享 future 等待登录任务结果，从调用进入等待起总计 ≤180 秒（含等锁、准备与等回调）。
  - 成功：登录任务已完成换 token、成对写文件并重握手；invoke 在该上游重握手后的 client/新 token 上重试一次，返回原样结果，上游保持 live。（不再由 SDK 流程内重试，避免登录任务与请求各换一次 token 重放授权码。）
  - 超时/失败：返回代理级 `transport_failure`（文案自包含，如「OAuth 登录未在 180 秒内完成」），记入本进程不重弹集合；登录任务窗口耗尽自行结束并关闭监听/释放锁。
  - 下游取消/请求超时掐断 invoke：不取消登录后台任务（独立 task/shield），登录在剩余窗口内完成仍写 token、重握手、上线；窗口耗尽才结束。
- 因登录超时导致的 invoke 失败仍按既有 `call` 记录落盘（`is_error=true`、`error_kind=transport_failure`），不改 call-log 契约。

### 6. 退出清理

- `run_proxy` teardown 顺序：置停止事件并取消刷新循环与 OAuth 登录队列任务（等锁循环响应停止事件立即退出、关闭回调 server、释放文件锁），再逆序关闭上游连接；确保端口与锁释放、不因 180 秒窗口或等锁拖退出。

### 7. 兼容与边界

- `Authorization` 头判定用 `{k.lower() for k in headers}`；有则完全不创建 OAuth provider/不写目录。
- token、Authorization、登录 URL 不进索引 JSONL、搜索响应、description、`_status.json`、`check_mcp_status`、调用日志与 stdout；stderr 仅可含登录 URL。
- `.gitignore` 加 `oauth_tokens/`。
- 假 OAuth 上游 fixture（e2e）：最小 PRM 元数据 + 授权服务器（元数据、`/register`、`/authorize` 直接 302 或自动返回 code、`/token` 支持授权码与 refresh，校验 PKCE/客户端）+ MCP Streamable HTTP 端点（initialize 需 Bearer，401 带 WWW-Authenticate）。可配置：access token 过期/被拒、refresh 轮换拒绝旧令牌、延迟回调模拟超时（测试缩短窗口常量）。

## Risks / Trade-offs

- [风险] 挂起 invoke 180 秒可能超过宿主工具超时，被宿主先掐断 → 已登记 O-16；取消时登录任务 shield 继续，完成后上线。
- [风险] SDK 内部实现（私有 `_auth_flow`/`_initialize`）在补丁处可能有版本耦合 → 依赖固定 `mcp==2.3.0`；单元测试直接覆盖 401/过期/重读/续期路径。
- [风险] 多进程同时准备时各自向授权服务器登记一次不同回调地址的客户端（只有持锁完成登录者的 client_info 成对落盘；另一份登记会遗留在授权服务器侧成为未使用客户端） → 不造成 token/客户端错配；对登记限流的 AS 影响有限，按上游实际表现观察。
- [取舍] token 文件与锁同目录，锁粒度按上游；不追求目录级锁，换取不同上游并行登录互不阻塞（后台队列的浏览器自动弹仍串行；调用触发立即打开、不受队列阻塞）。

## Migration Plan

- 新增 `oauth.py`，改 `index.py`、`server.py`；不改 config/settings 结构，既有 config 无需迁移。
- 已有 `Authorization` 头上游零变化；无头 config 的 HTTP 上游此前会握手 401 失败，现可能进入 OAuth 后台登录（预期新行为）。
- 实施顺序：先写单元/e2e 测试（红，含负例）→ 第一个切片（发现→登记→浏览器登录→换 token + 最小存储）→ 真端点 Tavily 人工联调（记录 token `expires_in` 与 `/register` 响应）→ 其余切片（锁/过期补丁/401 静默路径/非交互不登记/后台队列与刷新轮触发/调用挂起/退出清理/文档）→ 全量验证。

## Open Questions

- 真端点联调确认：Tavily 是否接受 `127.0.0.1` 临时端口回调与 `token_endpoint_auth_method="none"`；harness 子进程能否打开桌面浏览器。不成立则停下找用户。

## 验证记录（2026-12-23 / 2026-12-24）

- 审核修复（第 4 轮 reviewer 第一层问题，均已补红测并修复）：
  1. 无 token 不再在发请求前抛 `OAuthLoginRequired`：先不带 token 发请求，公开/非 `Authorization` 鉴权上游照常成功，只有收到 401/403 `insufficient_scope` 挑战才进入登录判定；既有演示上游测试的静态 `Authorization` 变通头已全部撤销，恢复原覆盖。
  2. 盘上 token 未过期但被拒且续期救不回时，认证器记录被拒的 access token（`rejected_access_token`），`complete_login` 不再因「盘上有可用 token」走捷径，改为真正弹登录并替换 token。
  3. 刷新轮触发的登录改为 `enqueue_startup` 批量排队；协调器 `_open_gate` 只约束后台队列路径（启动/刷新轮），排队等门不计入 180 秒、拿到门后起算完整窗口；调用触发（`timeout` 给定）不取门、立即打开并保留自己的总窗口（符合规格「不受启动队列其他上游阻塞」）。`enqueue_startup` 排除已在 `_startup_pending` 的上游，避免刷新轮立刻重复准备；被拒 token 改在真正进入登录时读取，避免入队后 token 轮换造成误走「已有可用 token」捷径。
  4. SSE 上游调用期认证异常被 SDK `post_writer` 吞掉的问题：认证器新增 `login_signal` 事件，`_call_upstream` 监听 call task 与登录信号，SSE 挑战时取消挂起调用并进入同一登录/重试流程；`mcp.client.sse` logger 过滤 `OAuthLoginRequired` traceback；假服务补 `/sse` 与 `/messages/` 端点，新增 SSE 调用期 401 重登录重试测试。
  5. `_is_challenge` 对齐 SDK：401 或 403 且 `WWW-Authenticate` 含 `error="insufficient_scope"` 才算挑战；普通 403 原样返回。
  6. 补 V10 进程级退出覆盖：e2e 场景组 1 末尾触发第三次登录等待后关闭 stdio，测得到进程正常退出耗时 <8s、回调端口已拒绝连接；该场景仍复用 2 个代理进程启动，不增加 OAuth e2e 启动预算。
  7. 顺手处理：`client_for` 不再为 HTTP 分支重复构造认证器；`restart` 去重；`run_proxy` teardown 走 `_shutdown(..., coordinator)` 顺序（cancel 刷新 → 关协调器 → 关连接）；回调 `state` 校验对非 ASCII 安全；被拒 token 在登录入口实时读取且 `_mark_ok` 不再提前清掉它（只有 token 真正换新才清），避免并发请求抹掉拒绝记录。
  8. 复验 N1（串行门挡住调用触发登录，违反 spec「不受启动队列其他上游阻塞」）：改为队列路径取门且门后起算窗口、调用路径不取门；新增 N1 红测（A 占启动队列等回调时 B invoke 触发登录须远早于 A 的窗口就打开并成功）与刷新轮双上游经 `_refresh_round` 入队串行测试（替换原先断言「immediate 被门挡住」的反规格测试），并为被拒 token 补启动队列入口回归。
- 全量单测：`uv run --no-sync pytest tests/unit -q` → **600 passed in 64.83s**（`.venv` 内 `grep-mcp-tools.exe` 被已在运行的代理进程占用，`uv run` 同步失败，改用 `--no-sync` 跑同一环境；另含 `test_oauth_review_fixes.py` 8 个回归测试）。
- 全量 e2e：`uv run --no-sync pytest tests/e2e -n 4 -q` → **88 passed in 170.21s**（热跑 174.7s 墙钟；超出 D-28 的 150s 验收线，已向用户提出 D-28 修订；用户裁定保持 150s 不处理，记录实测事实，不改 D-28、不登记 O 项）。OAuth e2e 新增代理进程启动恰为 2 次：`tests/e2e/test_h_oauth.py` 单测内启动两个代理进程（场景组 1/2），两者与测试进程共用同一假 OAuth 上游进程。
- OAuth e2e 场景：启动 #1 未登录 → stderr 带服务名登录链接、unreachable、握手不登记（链接给出前准备阶段登记恰 1 次）、回调后自动 live、索引落盘、search 命中、invoke 调通；access 被拒 + refresh 4xx → invoke 挂起登录、第二次回调后同一次 invoke 成功、token 更新、仅 2 行登录链接；末尾再触发登录等待后关 stdio 快速正常退出且回调端口关闭；启动 #2 过期 token 静默 refresh 成功、无登录链接、`/register` 零新增、静态 `Authorization` 上游独立可搜可调且无 token 文件/无登录链接；stderr 均无 `Traceback`/`never retrieved`。
- 无头/浏览器不可用冒烟（5.4）：以单测替身 `webbrowser.open → False` 模拟无桌面（Windows 真实 `BROWSER` 找不到命令会回落默认浏览器，故不在带桌面机器上直接设不存在命令）；stderr 仍有带服务名的完整链接、上游保持 unreachable、不崩、`coordinator.close()` 正常退出。无真实无头环境，已记录替代方式；无桌面手工登录入口仍属 O-15。
- 变异检查：首轮 1.4（大小写敏感判定、省略 `expires_at`、握手先登记）、2.3（过期不静默刷新、401 不续期、refresh 非 200 清 token、锁内不重读）、3.3（刷新轮不入队、退出不关回调监听、token 泄露到 stderr）、4.3（失败后可重复自动弹、invoke 取消连带取消登录）逐项改坏实现后对应测试均失败并还原；审核修复新增的回归测试亦在修复前全部跑红（首轮 6 个：5 个失败 + 1 个正例守卫；复验 N1 新增 2 个：N1 失败、刷新轮串行通过）。
- e2e 复跑说明：N1 修复后首次 `-n 4` 与第二次 `-n 4` 各出现演示夹具偶发 unreachable（分别 8 例/1 例，集中在 `test_b_search`、`test_d_description`，目标用例单跑均绿），第三次 `-n 4` 全量 88 passed；最终以全绿热跑 170.21s 记录（已告知 D-28 超线，用户裁定保持 150s）。
- `openspec validate b14-oauth-upstream --strict` 与 `openspec validate --specs --strict`（10/10）通过。
- 真 Tavily 端点联调与 M1–M4 人工验证（1.3 / 6.3）：用户裁定稍后自行执行，本次保持未勾选并在归档/roadmap 记录中注明；记录要求见批次文档。
