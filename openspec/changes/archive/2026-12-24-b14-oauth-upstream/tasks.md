# Tasks

> 纪律：每个实现段都先写红测试（含负例）再写实现；非法实现/变异检查在每个实现段的最后一条。「被否决实现」指只满足字面的错误做法（如大小写敏感判定、不写 `expires_at`、401 不续期、全 HTTP 都挂 OAuth、握手期动态登记、多进程各写 `client_info`、退出等锁线程不响应）。

## 1. 首个切片：发现 → 登记 → 浏览器登录 → 换 token + 最小存储（TDD）

- [x] 1.1 先写失败测试 `tests/unit/test_oauth_flow.py`、`tests/unit/test_oauth_storage_min.py`：常量 `LOGIN_WAIT_SECONDS == 180`，`Config`/`Settings` 字段集不变；`oauth_enabled(entry)` 四种判定（HTTP/SSE 无 `Authorization` 含大小写变体启用，有则不启用，stdio 永不启用），接线级 `client_for(含 Authorization 的 entry)` 产出 httpx client 不挂 auth；最小 token 存储：路径 `<config 目录>/oauth_tokens/<name>.json`（cwd 不同不漂移）、原子写、损坏/缺字段按无 token、绝对过期时间 `expires_at` 与 token+client_info 成对往返；回调监听：合法 `code`/`state` 换 token 返回提示页并关闭，错误 state 拒绝、缺 code 拒绝、无关路径/请求不误判、端口被占用时清理并记失败原因；动态登记 metadata 显式 `token_endpoint_auth_method="none"` 与 `grant_types=["authorization_code","refresh_token"]`；非交互模式无可用 token 时抛出 `OAuthLoginRequired` 且不调用 `/register`；浏览器打开失败（替换打开器返回 False）不崩、stderr 仍有完整链接。运行确认全红。
- [x] 1.2 实现 `src/grep_mcp_tools/oauth.py` 首切片：`LOGIN_WAIT_SECONDS` 常量；`oauth_enabled`/触发判定；`token_path`/`lock_path`；`FileTokenStorage`（TokenStorage 协议，读写 token + client_info + `expires_at`，损坏容错，tokens 与 client_info 成对写入）；非交互 `OAuthClientProvider` 包装（无可用 token/无法续期时先于动态登记抛 `OAuthLoginRequired`，不打开浏览器）；回调监听（`asyncio.start_server` 绑 `127.0.0.1:0`，state/code 校验）；`open_browser`（`webbrowser.open`，可替换）；客户端元数据显式公共客户端。跑绿 1.1。
- [ ] 1.3 真端点首个切片联调（用户在场，TDD 首切片之后、其余切片之前）：对 `https://mcp.tavily.com/mcp/` 真跑「发现 → 动态登记 → 浏览器登录 → 换 token → 拉工具清单 → 调一次搜索」。记录：`/register` 请求次数与响应（`token_endpoint_auth_method`）、握手异常类型为 `OAuthLoginRequired`、token 文件 `expires_in`/`expires_at`、实际回调地址形态，写入本 change `design.md` 与 `roadmap.md` 记录区。若浏览器打不开或 Tavily 不接受 `127.0.0.1` 回环回调，停下来找用户。
- [x] 1.4 变异检查：对着被否决实现（大小写敏感判定 / 不写 `expires_at` / 握手期先登记）各跑红一次再还原，确认 1.1 测试能抓住。

## 2. 存储锁、过期判定与 401 静默续期（TDD）

- [x] 2.1 先写失败测试 `tests/unit/test_oauth_refresh_lock.py`：新 provider 实例加载已过绝对过期时间的盘上 token + 有效 refresh_token → 握手静默续期一次成功、`redirect_handler` 0 次；401 被拒但盘上未过期（另一进程已写新 token）→ 取锁重读用新 token、不再 refresh、不弹登录；401 且盘上未过期无新 token → 锁内静默续期一次成功；refresh 返回 400/401 → 清空失效 token，新 provider 握手不再发 refresh（0 次）；refresh 返回 500/503/网络失败 → token 文件保持、下次仍尝试 refresh；跨进程刷新互斥（两进程/两实例共享文件，假 AS 拒绝旧 refresh_token 轮换，第二个取锁重读后不再 refresh）；跨进程登录互斥：准备在锁外完成且 client_info 不落盘、锁覆盖取锁→打开浏览器→等回调→换 token 并成对写入、两进程各备不同 client_info 时 A 持锁换 token 后文件 client_info 为 A、下一进程 refresh 带 A 的 client_id；等锁循环在停止事件置位后立即结束（不留阻塞线程）；`LOGIN_WAIT_SECONDS` 用于截断等待。运行确认全红。
- [x] 2.2 实现：标准库跨进程文件锁（Windows `msvcrt.locking` / POSIX `fcntl.flock` 或 `lockf`，非阻塞 try+短等待，响应停止/取消事件；线程池执行不阻塞事件循环，退出不残留线程）；provider 包装：绝对过期换算、401/403 取锁重读 + 锁内静默续期一次、refresh 4xx 清 token / 5xx 保留、成对写入；准备阶段（发现/登记/绑端口/生成 URL）在锁外、登记信息只在内存。跑绿 2.1。
- [x] 2.3 变异检查：对着被否决实现（不设过期时间 / 401 不续期 / refresh 非 200 一律清 token / 锁不读盘重读）各跑红一次再还原。

## 3. 握手接线、后台登录队列与刷新轮触发（TDD）

- [x] 3.1 先写失败测试 `tests/unit/test_oauth_handshake_queue.py`：无 token 握手立即 `OAuthLoginRequired`（不弹浏览器、不延 `handshake_timeout`、`/register` 0 次）；握手/刷新轮需要登录 → 上游 unreachable 且 reason 含 `OAuth login required`；启动不阻塞、其他上游正常；刷新轮重拉发现 refresh 被拒 → 标 unreachable **并交给后台登录协调器**（打开器调用 1 次）；先制造一次失败登录后再刷新 → 不再自动弹（打开器 0 次）；成功后再次失效 → 可再触发；多上游 stderr 一次列出全部带服务名链接、自动打开按 config 顺序一次一个、提前点后面链接完成则跳过、排队期间不计时、前一个超时后下一个获完整 180 秒窗口；准备失败/回调失败/超时后本进程不再自动弹、重启可再弹；回调地址变化丢弃旧 client_info 重登记；负例：PRM/AS 元数据缺失或 500、登记被拒（含拒绝 `none`）、token 端点报错、401 无 OAuth 元数据（普通鉴权错）、浏览器打不开 → 原因自包含、不弹循环、不崩、无 token 残留；无交互/后台异常 stderr 只一行原因无 traceback；密钥边界：token/Authorization/登录链接不进索引 JSONL、搜索响应、description、`_status.json`、`check_mcp_status`、调用日志 JSONL、stdout，stderr 仅含登录链接不含 token；退出：等待回调、等待跨进程登录锁两种状态下 teardown 在 1 秒内返回、监听关闭、锁释放、无线程残留。运行确认全红。
- [x] 3.2 实现接线：`index.py` 的 `http_client_factory`/`_http_transport`/`client_for`/`UpstreamConnection._run` 按 `oauth_enabled` 传 auth 并识别 `OAuthLoginRequired`；SSE 走 `auth=`、Streamable HTTP 走 `http_client_factory` 的 auth；`server.py` 登录协调器（启动后入队、刷新轮失败交接、准备阶段锁外、队列串行弹窗与失败不重弹集合、成功清除并重握手+索引+注册表 live+`_status.json`+双线 `list_changed`）、SDK OAuth logger 过滤为一行 stderr、`run_proxy` teardown 停止事件+取消任务+关监听+释放锁。跑绿 3.1。
- [x] 3.3 变异检查：对着被否决实现（刷新轮只标 unreachable 不入队 / 握手先登记 / 退出只取消协程不等锁线程 / 链接与 token 混入日志）各跑红一次再还原。

## 4. 调用中挂起登录与取消续行（TDD）

- [x] 4.1 先写失败测试 `tests/unit/test_oauth_invoke.py`：live 上游 token 失效且续期失败 → invoke 触发/加入独立登录任务并打开浏览器（不受启动队列其他上游阻塞）；回调成功 → 登录任务换 token、成对写文件、重握手，**同一次** invoke 在重握手后的 client 上重试成功返回上游结果（假 AS 记录 token 端点只被换一次，无授权码重放）；180 秒窗口（含等锁+准备+回调）耗尽 → 返回 `transport_failure` 代理级错误、文案自包含含 OAuth 登录未完成、本进程不再对该上游自动弹、仍按既有 `call` 记录落盘（`is_error=true`、`error_kind=transport_failure`）；两进程争同一上游锁、持有者超时 → 等待者从调用进入起总挂起 ≤180 秒；下游取消/超时掐断 invoke → 登录任务不被取消、窗口内完成仍写 token 并重握手上线、之后调用可用；刷新令牌被撤销（4xx）→ 清 token 进重登录一次，不无限刷新；成功后再次失效可再触发。运行确认全红。
- [x] 4.2 实现：provider 调用阶段 401/403 续期失败抛标记异常结束原请求流程；invoke 捕获后触发/加入登录任务、共享 future 等待剩余窗口、成功在重握手 client 上重试一次、失败映射 `transport_failure`；独立 task/shield 保证取消续行。跑绿 4.1。
- [x] 4.3 变异检查：对着被否决实现（在 SDK 流程内等回调 / invoke 取消连带取消登录 / 失败可重复自动弹）各跑红一次再还原。

## 5. 端到端与测试夹具

- [x] 5.1 新增假 OAuth 上游 fixture（`tests/e2e/`）：单个假服务进程内含 PRM 元数据、授权服务器（元数据、`/register` 计数与校验、`/authorize` 自动/需手工触发回调、`/token` 授权码+PKCE 与 refresh 轮换）、两类 MCP Streamable HTTP 端点（OAuth 保护、静态 `Authorization` 保护）；可配置：access token 被拒/过期、refresh 被拒 4xx 或 5xx、拒绝 `token_endpoint_auth_method` 等；测试给子进程设 `BROWSER` 指向空操作命令（标准库原生识别）或打开器替身，禁止真弹浏览器。
- [x] 5.2 e2e 场景组 1（代理进程启动 #1）：未登录启动 → stderr 有带服务名登录链接、上游 unreachable、`/register` 0 次 → 触发回调完成登录 → `/register` 恰 1 次、自动 live、索引落盘、`search_mcp_tool` 命中、`invoke_this_tool` 调通；随后令 access token 被拒且 refresh 被拒 4xx → invoke 触发登录 → 第二次回调 → 同一次 invoke 成功、token 文件更新、无重复弹窗。
- [x] 5.3 e2e 场景组 2（代理进程启动 #2，复用同一假服务进程）：把 token 文件 `expires_at` 改为已过期且假 AS 拒旧 access、认 refresh → 同一 config 再启动：不弹登录、握手静默续期成功、可搜可调；同一 config 加入走静态 `Authorization` 头的上游（指向假服务静态端点）→ 不挂 OAuth、`/register` 零新增、不产生该上游 token 文件、stderr 无其登录链接、可搜可调。**预算口径：OAuth e2e 新增代理进程启动合计 2 次（每个场景组 1 次），共用同一假 OAuth 上游进程；不在 e2e 增加其他 OAuth 启动。热跑 `-n 4` >150s 则记录并向用户提 D-28 修订，不静默超标。**
- [x] 5.4 无头/浏览器不可用冒烟：单测替换打开器失败路径为必测项（见 1.1）；本机/CI 可设 `BROWSER` 为不存在命令模拟无桌面，确认 stderr 仍打印完整链接、上游保持 unreachable、不崩、退出正常；无真实无头环境则在记录中注明以该模拟替代，手工登录入口属 O-15 不在本批。

## 6. 文档、收尾与全量验证

- [x] 6.1 `.gitignore` 加 `oauth_tokens/`；`README.md` 补零配置 OAuth 使用说明、`oauth_tokens/` 目录与边界（登录只写 stderr、不写调用日志）；`CHANGELOG.md` Unreleased 加条目；按 `tests/unit/test_readme_feedback.py` 先例加 README 断言测试，确认 `tests/unit/test_copy_no_fixtures.py` 绿。
- [x] 6.2 全量验证：`uv run pytest tests/unit -q`；`uv run pytest tests/e2e -n 4`（记录热跑时间，≤150s）；`openspec validate b14-oauth-upstream --strict`；`openspec validate --specs --strict`。
- [ ] 6.3 真实端点人工验证（用户在场，结果写入 `roadmap.md` 记录区）：M1（Tavily 全链路，记录 `/register` 响应与 `expires_in`/`expires_at`——含 U1 观察：`/register` 次数是否 >1、握手异常类型）；M2（重启不弹登录；等 token 过期或撤销 access token 后**保持代理运行**再 invoke，观察同一调用是否成功——U2；失败则回写 B14/D-44「SDK 自动重试」措辞）；M3（环境前提）；M4（条件允许时两进程共用 config/token 目录，只有一个弹登录、互不撞刷新）。未验证项不得写成已通过。

## Workflow follow-up

- 代码完成后按 @reviewer 审核纪律用 `reviewer` 审核 `origin/dev..HEAD`，第一层逐条验证修复，第二层一次分流。
- 归档时翻台账：roadmap 批次行 ✅、M1 里程碑状态、当前批次指针、批次文档状态头、architecture 契约标注；开放项总账扫 O-15/O-16；跑 `tools/log_metrics.py` 对比基线并回写或登记 O 项。
- 提交并推送代码。
