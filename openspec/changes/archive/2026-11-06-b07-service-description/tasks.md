# Tasks

## 1. Config 服务级 description 字段

- [x] 1.1 先写失败单测：`tests/unit/test_config.py` 覆盖 `description` 合法字符串解析、非字符串（数字/对象/数组）fail-fast 且报错指认条目与字段、空串/纯空白视同未配置；运行 `uv run pytest tests/unit/test_config.py -q` 确认新增用例先红
- [x] 1.2 实现 `ServerEntry.description` 与 `_parse_entry` 校验/归一化；运行 `uv run pytest tests/unit/test_config.py -q` 转绿
- [x] 1.3 `config.example.json` 的 `hr` 条目追加示例 `description`（保留工作区既有 `fallback_sample_size: 30` 不动）；在 `tests/unit/test_config_example.py` 增加断言该字段被解析；运行 `uv run pytest tests/unit/test_config_example.py -q`（预期仍有一个既有 fallback 10→30 失败，逐条报告）

## 2. 上游 instructions 采集

- [x] 2.1 先写失败单测：`tests/unit/test_handshake.py`（或 `test_refresh_restart.py`）用 Fake Client 覆盖——握手成功读取 `instructions`、config 有 description 时不读取、读取抛错仍记 live、`stop()`/不可达后清空；运行对应测试确认先红
- [x] 2.2 实现 `UpstreamConnection.instructions` 的置空/读取/清空（`start`/`_run`/`stop`，含索引写盘失败分支）；运行对应测试转绿
- [x] 2.3 验证刷新重连路径：`uv run pytest tests/unit/test_refresh.py tests/unit/test_refresh_restart.py tests/unit/test_invoke_refresh.py -q`

## 3. 服务清单多行渲染与签名

- [x] 3.1 先写失败单测：`tests/unit/test_search_description.py` 覆盖多行 bullet、说明显示、config 优先、instructions 兜底、无说明只显示名+工具数、160 码点边界（159/160/161/中文/第 157 码点为空格）、签名含说明且说明变化翻签名、超上限仍只列前 N、`Available services:` 路标仍只有名+工具数；运行 `uv run pytest tests/unit/test_search_description.py -q` 确认先红
- [x] 3.2 实现 `LiveServer.description`、共享归一化/截断函数、多行渲染与 `roster_signature` 扩展；运行上述测试转绿
- [x] 3.3 接线 `ProxyServer._live_servers()` 的优先级（config → instructions → 无），并让 `_render_search_description`/`_current_roster_signature`/`search()` 共用；在 `tests/unit/test_description_injection.py`、`tests/unit/test_list_changed.py` 增加/更新断言；运行 `uv run pytest tests/unit/test_description_injection.py tests/unit/test_list_changed.py tests/unit/test_search_description.py -q`

## 4. 静态文案与搜索提示去夹具化

- [x] 4.1 先写失败单测：产品触发文案与搜索提示不得出现 `hr`/`leave`/`itops`/`audit`/`fleet_gen` 等夹具词（词边界扫描），且仍包含先搜、AND、服务名收窄、target 可复制等行为信息；运行新增测试确认先红
- [x] 4.2 重写 `SEARCH_TRIGGER_TEXT`，并改 `search.py` 的超量收窄提示、双零路标提示、空关键词 Usage；更新 `tests/e2e/test_b_search.py` 的 `(e.g. "hr leave")` 断言；运行相关单测与 `uv run pytest tests/e2e/test_b_search.py -q`

## 5. E2E D 区说明注入

- [x] 5.1 给共享 fixture `tests/e2e/demo_servers/hr.py` 的 `MCPServer(...)` 补 `instructions=`（不新增工具、不改工具数）；确认既有 `test_d_description.py` 的清单断言在新格式下存活
- [x] 5.2 新增 E2E 用例：config `description` 注入、`instructions` 兜底、config 优先、160 码点截断、说明不参与搜索匹配；运行 `uv run pytest tests/e2e/test_d_description.py -q` 全绿
- [x] 5.3 更新其余受格式影响的精确断言（`tests/unit/test_search_description.py` 单行逗号断言、`tests/unit/test_description_injection.py` 单行断言等），运行 `uv run pytest tests/unit -q` 全绿（如仅剩 `test_config_example` 的既有 fallback 失败，单独记录）

## 6. 集成验证

- [x] 6.1 运行 `uv run pytest tests/e2e -n 4`，确认耗时 ≤150s 且全绿（e2e 侧唯一已知观察是开放项里的偶发握手抖动，复跑确认）；记录实际用例数与耗时
- [x] 6.2 运行 `openspec validate b07-service-description --strict` 与 `openspec validate --specs --strict`，确认 change 制品与主 specs 合法（归档前主 specs 尚未同步时以 change 校验为准）

## Workflow follow-up

- 对照 change 制品完成代码审核并修复第一层问题；记录逐条验证结论。
- 归档 change（`/opsx-archive`），同步主 specs。
- 翻台账：roadmap 批次行翻 ✅、当前批次指针回 B05、B07 批次文档状态头、architecture 契约标注与记录条目。
- 提交并推送代码。
