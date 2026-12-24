# Spec Delta

## MODIFIED Requirements

### Requirement: 退出耗时不因不可达上游拖延

代理 SHALL 在关闭上游连接时不因目标不可达而等待连接级超时：配置中存在不可达的 Streamable HTTP 上游时，下游断开后代理进程 SHALL 在 10 秒内退出（不出现 30s 级拖延）。退出时 SHALL 同时取消所有 OAuth 后台登录任务、结束等待登录锁的循环、关闭本地回调监听并释放登录锁，退出耗时 MUST NOT 因等待 180 秒 OAuth 登录窗口或等锁而延长。

#### Scenario: 不可达 HTTP 上游不拖退出

- **WHEN** config 含一个不可达的 Streamable HTTP 上游，下游客户端断开
- **THEN** 代理进程在 10 秒内退出，stderr 无异常堆积

#### Scenario: 等待 OAuth 登录中退出不拖延

- **WHEN** 某 OAuth 上游正在等待人工登录回调（180 秒窗口尚未结束）或正在等待跨进程登录锁，下游客户端断开
- **THEN** 代理进程在既有退出时限内退出，本地回调监听与登录锁释放，无残留后台登录任务或阻塞等锁线程
