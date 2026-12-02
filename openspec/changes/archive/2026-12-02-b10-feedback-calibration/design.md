# Design

## Context

见 proposal.md「Why」。当前实现的相关事实：

- `search_mcp_tool` 的 description 由 `search.render_search_description` 生成（触发文案 + 空行 + 服务清单），`_register_search_tool` 再用一个空格把 `POINTER_TEXT` 接到整串末尾；`invoke_this_tool` 同样用空格拼接。`_render_search_description()`（`server.py:644`）是首次注册与刷新重注册共用的唯一入口。
- `_client_info(ctx)` 只读 `ctx.params.clientInfo`；新代 `server/discover` 的客户端身份在 `ctx.params._meta["io.modelcontextprotocol/clientInfo"]`（mcp 2.3.0 的 modern stamp，键常量 `CLIENT_INFO_META_KEY` 定义在 `mcp_types`）。
- `link_report` 的 `claimed` 同时喂 `invokes[].claimed`、`unclaimed_invokes`、`unverified_claims` 三个字段。
- 回放 `_d30_bucket` 的残余桶名是 `unmapped`，实际覆盖 `(hit|re_searched, done|no_tool_needed)`。
- 约束：mcp 钉 2.3.0；e2e harness 只会旧代 `initialize` 握手；旧日志回放的逐字不变是硬验收线（本批允许两类有意差异）。

## Goals / Non-Goals

**Goals:**
- 指路句在 `tools/list` 中以独立段落出现，归属清晰；switch 关闭时 description 逐字不变。
- 新协议握手的客户端身份可落盘；握手方法可观测。
- `unverified_claims` 只反映「上游 target 声称未调」，不因入口工具名产生假阳性。
- 回放汇总的成功轮不再显示为 `unmapped`。

**Non-Goals:**
- 不改指路句、`REPORT_DESCRIPTION`、`INVOKE_DESCRIPTION`、`SEARCH_TRIGGER_TEXT` 的文案本身。
- 不改轮次切分语义、10 分钟空闲线行为、`unverified rate` 的定义。
- 不实现按会话/对话身份分桶（`_meta` 不提供对话 id）。
- 不为 e2e 实现新代 `server/discover` 握手。

## Decisions

1. **指路句在渲染时插入，不在拼接后追加。**
   - `render_search_description` 增仅限关键字参数 `pointer_text: str | None = None`；三种返回形态统一 `f"{head}\n\n{line}"`，`head = f"{trigger_text}\n\n{pointer_text}"` 或 `trigger_text`。
   - `_render_search_description()` 按 `self.feedback` 传入 `POINTER_TEXT`；删除 `_register_search_tool` 的拼接，刷新重注册走同一入口。
   - invoke 用 `f"{INVOKE_DESCRIPTION}\n\n{POINTER_TEXT}"`。
   - 备选：在 `_register_search_tool` 里按首个 `\n\n` 拆分再插入——依赖清单格式恒有空行，逻辑脆弱；抽共享 helper——search 是插入、invoke 是追加，helper 不对称，收益低。

2. **`_client_info` 内容回退读 `_meta`。**
   - 先取 `params.clientInfo`（旧代），取不到再取 `params._meta[CLIENT_INFO_META_KEY]`（新代），两者都复用现有 name 字符串 / version 可空校验。
   - 键常量从 `mcp_types` 导入（`mcp_types.__all__` 已导出；`server.py` 已有 `from mcp_types import CONNECTION_CLOSED` 先例），并在单测钉字面量 `io.modelcontextprotocol/clientInfo` 防 SDK 漂移；SDK 已钉 2.3.0。
   - 备选：按 `ctx.protocol_version` 分支——多一条状态依赖，且回退式取值对两种来源幂等，更简单。

3. **`session.handshake` 恒写。**
   - `CallLog.session(protocol, client=None, handshake: str | None = None)` 始终写 `handshake` 键；`_SessionCapture` 在 `initialize` / `server/discover` 时传 `ctx.method`。默认值只为测试调用方便，中间件路径永远传实值；直接调用 `session()` 未传时落 `null`（仅测试路径，真实握手恒为二者之一）。
   - 备选：设为必填位置参数——会波及既有直接调用 `session()` 的测试，收益仅形式严格；键恒写已由 spec 场景锁定。

4. **入口工具剔除只作用于 `unverified_claims`。**
   - `feedback.py` 增 `ENTRY_TOOL_NAMES`（四个代理工具名）与 `is_entry_tool_claim(target)`（精确匹配或 `服务名__` 后缀匹配）。
   - `link_report`：`claimed` 保持原样；`entry_tool_shaped = [t for t in claimed if is_entry_tool_claim(t)]`；`unverified_claims = claimed − invoked − entry_tool_shaped`。
   - 回放在 `_process_cards` 归一化每张卡的 `feedback.unverified_claims`（用同一 helper 过滤），卡片与汇总同源；`unverified rate` 定义不变。
   - 备选：整体从 `claimed` 剔除——会让上游真同名工具被调且声称时误进 `unclaimed_invokes`，制造新假阳性；只在写入侧过滤——旧日志的假阳性会永久保留在回放里。
   - 已知边界：上游真有同名工具、被声称但未调用时不会进 `unverified_claims`（D-40 已记录，接受）。

5. **`used_targets` 参数说明换文案。**
   - 新文案：`Upstream targets (server__tool) you invoked via invoke_this_tool this turn, copied exactly. Empty if you only searched. Max 30. Do not list the proxy's own tools (search_mcp_tool, invoke_this_tool, check_mcp_status, report_mcp_usage).`
   - README 参数表同步；`test_copy_no_fixtures` 继续扫。

6. **回放残余桶改名。**
   - `_d30_bucket` 的末支返回 `no_failure`；`summarize` 的 Counter 初始化与渲染同步。`no_tool_needed` 也落此桶（非失败轮不归因）。
   - 备选：拆成 `ok` / `no_tool_needed` 两桶——信息增益低于标签复杂度；`no_failure` 准确覆盖两者。

7. **空闲线口径只写文档。**
   - 主 spec 已精确（相邻调用的 end→start）；代码与回放一致。在 D-40 修订段明确「报告到达时刻不参与」，不新增行为。

## Risks / Trade-offs

- [`_meta` 可能不带 clientInfo（SDK 标注为可选）] → 修复后 `client` 仍可能为 null；用 `handshake` 字段区分握手路径，部署后发一次调用核对；若确实不带，O-03 的客户端标签来源维持现状，另议。
- [上游真有同名工具被声称未调时静默不标记] → 已接受并写入 D-40；命中概率极低，且不影响真实调用（被调时本就不进 `unverified_claims`）。
- [旧日志回放输出有意变化] → 仅两类：`unmapped=` → `no_failure=`、入口工具假阳性行消失；改前先出基线，验收逐字比对。
- [e2e 不覆盖新代握手] → `_client_info` 的新路径由单测覆盖（fake ctx 的 `_meta`）；真实客户端在部署后验证。
- [参数说明变长约 25 token / 次 tools/list] → 并入 O-09 已关闭的常驻 token 增量观测：下次实测时用新文案重测，不另开项。

## Migration Plan

无数据迁移：`session` 只增字段；`--call-log` 单独使用时 `call` 记录形状不变；`--feedback` 默认关。回滚按 git 反向提交即可，旧日志与旁挂注解不受影响。

## Open Questions

（无）
