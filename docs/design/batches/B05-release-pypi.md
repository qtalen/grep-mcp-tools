# B05 release-pypi —— PyPI 公共包发布

> 状态：✅ 已实施并归档 2026-11-30（发布动作待业主：注册 pending publisher → `dev`→`main` → 推 tag `v0.1.0`）
> 形态：功能批

## 验收画面

### 发布前（本地可验证）

- **包体只含运行所需**（文件清单由发布冒烟脚本断言，内容由人工审查）：
  - wheel 顶层只有 `grep_mcp_tools/` 与 `grep_mcp_tools-<版本>.dist-info/`；
  - sdist 在版本顶层目录 `grep_mcp_tools-<版本>/` 下只有 `PKG-INFO`（hatchling 必带）加白名单五项——`src/`、`pyproject.toml`、`README.md`、`LICENSE`、`CHANGELOG.md`；
  - 两者均不得含 `config.example.json`、`docs/`、`openspec/`、`tests/`、`AGENTS.md`、`.env.example`、`uv.lock`，以及任何公司内部信息（真实服务名、内网地址、真实 config）或密钥。
- **干净环境拉起**（无本仓库、冷缓存：从仓库外的临时目录执行，`UV_CACHE_DIR` 指向空目录）：`uvx --from dist/<wheel> grep-mcp-tools --config <cfg>` 拉起成功，`tools/list` 返回三工具，`check_mcp_status` 可调（config 可为 `{"mcpServers": {}}`）。
- **可搜可调**（发布冒烟脚本）：安装后的包 + 仓库测试上游 `tests/e2e/demo_servers/hr.py`——`search_mcp_tool` 命中 `hr__get_employee`、`invoke_this_tool` 透传成功、`check_mcp_status` 报 live、stdout 无非协议输出。
- `uv publish --dry-run` 通过（2026-11-30 实测本地无凭据可跑，exit 0）；**复检 PyPI 名 `grep-mcp-tools` 仍可用**（2026-11-30 核实仍为 404，时点事实，D-19）。
- B03 全绿：`uv run pytest tests/e2e -n 4`（Windows 本机 ≤150s，D-28）。

### 发布后

- PyPI 页面：README（英文）完整渲染；元数据完整（描述、作者、分类、项目链接）；文件区只有 wheel 与 sdist 各一个。
- 下载 sdist 后清单等于白名单（同冒烟脚本口径）。
- `uvx grep-mcp-tools@0.1.0 --config <cfg>` 从 PyPI 冷缓存拉起成功；发布冒烟脚本以 `uvx grep-mcp-tools@0.1.0` 为代理命令复跑通过。
- git tag `v0.1.0` 打在 `main` 上，与 `pyproject.toml` 版本一致。

> 公司内网主机实测（`uv tool install` + DeepAgents 以 console script 拉起）**已移出本批验收**（2026-11-30 用户裁定，见 roadmap O-07：首次内网部署时验证）。

## 边界

- **不做包内 demo 上游**（2026-11-30 翻 2026-11-04 审核修订「内置 demo_server 模块入包」）。实现证据：按 `python -m grep_mcp_tools.demo_server` 形态，`uvx` 下上游子进程的 `python` 解析到 uvx 临时环境（可用），`uv tool install` 下解析到系统解释器（找不到本包，`0/1 upstreams connected`）；业主裁定 demo 不值得进 wheel，演示走源码仓库（README 一节指向 `uv run python tests/e2e/probe.py`）。代价：纯 PyPI 用户没有现成上游可搜，「可搜可调」改由发布冒烟脚本证明。
- **sdist 白名单**（翻原「tests/、docs/ 不进 wheel、留在 sdist」）。实现证据：hatchling 默认把全部 git 跟踪文件打进 sdist——实测 436 KB，含 `config.example.json`（当时为真实上游）、`docs/`、`openspec/`、`tests/`、`AGENTS.md`、`.env.example`、`uv.lock`，与「公共包纪律」冲突。
- **不重写 git 历史**：仓库保持公开（`https://github.com/qtalen/grep-mcp-tools`）；真实上游端点仍留在公开 `dev` 分支历史（提交 b57bdc3，密钥为占位符、未泄露）。只做向前修正：设计文档现存正文已脱敏真实服务名（2026-11-30，占位符 `market-<redacted>`）；`config.example.json` 已换测试服务（同日提前完成）；要洗历史另议。
- 不发内部 PyPI 镜像/私有源（O-01）。
- 只做 tag→publish 单通道：不做 TestPyPI 彩排（trusted publishing 配错时上传被拒、不会发出任何文件，修好重推 tag 即可）、不做 GitHub Release（tag 即指针）、不做多环境发布。上传按文件逐个进行：若出现部分上传（wheel 成功、sdist 失败），`0.1.0` 版本号即被占用，按语义化版本升 `0.1.1` 重发，不删版本。
- 不做 Linux e2e 发布闸门（D-28 预留的 `<60s` 闸门待 ci 摸底后再定）；发布闸门 = unit 测试 + wheel 冒烟。
- 内网可达性实测不在本批（O-07）。
- v0.1.0 即首版占名：内容为打 tag 时 `main` 上的全部已归档功能（B01–B09 与 D-37/D-39 小改）；M2 未达成不阻塞发布（M3 只依赖本批）。
- 不改产品运行时行为：`src/grep_mcp_tools/` 零改动；三工具签名、settings 键表、config 契约、stdout 零污染均不变。
- README 英文单语；中文 README 不保留。

## 实施要点

### 打包（`pyproject.toml`）

- **sdist 白名单**：`[tool.hatch.build.targets.sdist] include = ["/src", "/pyproject.toml", "/README.md", "/LICENSE", "/CHANGELOG.md"]`；wheel 不变（`packages = ["src/grep_mcp_tools"]`，实测仅 8 个包文件 + dist-info）。
- **元数据补全**：`authors`（`Peng Qian`，与 `LICENSE` 版权行一致，已公开）、`classifiers`（Development Status、Python 版本、`3 :: Only`、OS Independent、Intended Audience :: Developers、Topic；不加 License 分类器——已用 PEP 639 `license = "MIT"` 表达式）、`keywords`、`[project.urls]`（Homepage / Repository / Issues / Changelog 指向公开仓库）。依赖与入口不变（`mcp==2.3.0`、console script `grep-mcp-tools`）。
- 改 `pyproject.toml` 后跑 `uv lock`，lock 有变则一并提交；CI 用 `uv sync --locked`。
- **版本守卫**：单测断言 `grep_mcp_tools.__version__` == pyproject `version`；publish 流水线断言 tag `v<版本>` == pyproject `version`。

### CHANGELOG.md（新建，英文，Keep a Changelog 格式）

- 0.1.0 条目按用户可见能力写（三工具代理、定时刷新与自愈、服务级说明注入、调用日志、参数描述与错误富化、拆词召回、partial 逐词命中数），不按批次编号罗列。

### config.example.json

- 换为测试服务，两条示例：`hr`（stdio：`uv run --directory /path/to/grep-mcp-tools python tests/e2e/demo_servers/hr.py`，路径占位）+ `itops`（http：`https://mcp.example.com/mcp`，`Bearer <your-token>` 占位，英文 `description`）；settings 六键照旧全列；SSE 写在 README。
- `tests/unit/test_config_example.py` 同步（服务集合、transport、description 断言）。
- **状态：已于 2026-11-30 提前完成**（用户裁定「任何地方都不要暴露这个服务」，不等本批实施）；先改测试见红、再换示例见绿。

### README（英文重写，按安装后的用法组织）

- 大纲：① Why（上下文爆炸 → 按需检索）② How it works（图 + 三工具）③ Install（`uvx` / `uv tool install` / pip；首次运行约 30 个依赖包，Windows 实测 30 个、含平台专属包）④ Quick start（写 config → 挂到宿主 → 第一次搜索）⑤ Configuration reference（**全部配置**：CLI 两个参数；`mcpServers` 条目的 7 个字段与命名规则；6 个 settings 键；fail-fast 清单；`index_dir` 解析规则；**stdio 上游示例不用裸 `python`**——代理子进程按 PATH 解析 `command`，`uv tool install` 形态下裸 `python` 是系统解释器，示例一律用 `uv run` 或绝对解释器路径，并说明子进程 env 为 SDK 默认白名单）⑥ Run artifacts（`tools_index/`、`_status.json`、`--call-log`）⑦ Host integration（Claude Code / Cherry Studio；DeepAgents 用 `MultiServerMCPClient.session()` 保持长会话；`MCPAdapter` 的警告）⑧ Using a package index mirror（uv 与 pip 的选源环境变量，实施时查官方文档核实变量名）⑨ System prompt tip ⑩ Try the demo（克隆仓库后 `uv run python tests/e2e/probe.py`）⑪ CLI reference 与退出码 ⑫ Known limits、License；末尾一节简短 Development（测试命令、指向 `docs/design/` 与 `AGENTS.md`）。
- 挂载示例一律 console script 形态（`grep-mcp-tools --config ...` / `uvx grep-mcp-tools@0.1.0 --config ...`），去掉 `git clone <repo-url>` 占位与源码目录形态。
- **README 数字口径（2026-11-30 用户裁定 C 档；数字须附样本量与测量设置）**：
  - 机制账：常驻约 700 token（三工具 + 服务清单，不含可选服务级说明），对比直挂 20k~60k（经验值）。
  - A/B 实测（B04/D-30：30 个任务、其中 25 个非负样本计召回，弱模型 deepseek-flash、reasoning_effort=low）：发现 100%、召回 100%、常驻 token 缩减 87.8%。**不引选择差，不声称任务质量无损**；完整数据指向仓库设计文档。
  - 真实客户端匿名汇总（2026-11-06→11-30，单一部署、102 工具上游）：513 次调用、常驻省约 95%（字符口径估算，README 须标注为估算）、93% 的搜索返回工具。不出现服务名、地址、真实 config。
- 公共包纪律：wheel / sdist / README 不得含任何公司内部信息；示例一律用测试服务。

### 发布冒烟脚本（`tests/release/`，不进 wheel）

- **命名与调用**：脚本不以 `test_` 开头——`pyproject.toml` 的 `testpaths = ["tests"]` 会收集 `test_*.py`，而本脚本依赖构建与网络，不进 unit 套件；harness 以 `tests.shared.proc` 导入，须在仓库根以 `uv run python -m tests.release.<脚本名>` 运行。
- 复用 `tests/e2e/harness.py` 的 `RawSession`；`ProxyProcess` 加可选的自定义命令前缀（现状写死 `sys.executable -m grep_mcp_tools`）。
- 输入：代理命令前缀 + 测试上游命令 + dist 目录（清单断言用）。
- 断言：`tools/list` 三工具、search 命中 `hr__get_employee`、invoke 透传、status live、`RawSession.unparsed_lines` 为空（stdout 零污染）；wheel 与 sdist 文件清单等于验收画面「包体只含运行所需」的口径。
- 冷缓存模式下放宽 initialize 超时：`RawSession.open()` 走默认 30s，而首次 uvx 要下载安装约 30 个包，慢网下会假失败。
- 三处复用：本地演练 `uvx --from dist/<wheel>`（冷缓存）；流水线临时 venv 安装 wheel 后的 console script；发布后 `uvx grep-mcp-tools@0.1.0`。

### 发布流水线（`.github/workflows/`，新建）

- **`ci.yml`**（push 到 `dev`/`main`、PR）：`uv sync --locked` → `uv run pytest tests/unit -q`（ubuntu，挡路）；e2e 在 ubuntu 上 `continue-on-error` 摸底，连续 3 次全绿后转挡路（与 O-04 同口径）。
- **`publish.yml`**（tag `v*`，`permissions: id-token: write`）：版本守卫 → unit 测试 → `uv build`（默认先 sdist、再从 sdist 构建 wheel，顺带验证 sdist 可构建）→ 临时 venv 安装 wheel 跑发布冒烟 → `uv publish --trusted-publishing always`。
- **trusted publishing**：PyPI 侧由业主注册 pending publisher（项目名 `grep-mcp-tools`、owner `qtalen`、仓库 `grep-mcp-tools`、workflow `publish.yml`、environment 留空）；无长期 token。
- **分支**：发布线 = `main`；打 tag 前 `dev` 合并到 `main`（2026-11-30 时点可快进：`main` 是 `dev` 的祖先、落后 38 提交）；推 tag 等于公开发布，须业主明确点头。

### 发布前检查单

- B03 全绿；冷缓存 uvx 演练 + 发布冒烟；`uv publish --dry-run`；包内容审查（无内部信息、无密钥）。
- PyPI 名复检；pending publisher 已注册。
- `dev` 已合并到 `main`；tag 与 pyproject 版本一致。

## 依赖与关联

- 前置批次：B03（质量门槛）；B04 结果可引述（非硬依赖）；B06–B09 均已归档，随 0.1.0 一并发布。
- 关联决策：D-19（分发）、D-28（E2E 耗时口径与 Linux CI 闸门预留）、D-30（体积与召回口径 → README 数字）。
- 开放项：O-01（公司镜像切换，README 部署节按选源环境变量写法预留）、O-07（内网可达性实测，本批移出）。
- 主 specs 不新增 capability（发布/打包非运行时行为）。

## 实施结果（2026-11-30 归档）

- **打包**：sdist 白名单五项生效；实际顶层为 `PKG-INFO` + `.gitignore` + 五项（hatchling 1.33.0 把根 `.gitignore` 放进 `force_include`，`include`/`exclude`/`ignore-vcs` 均挡不住，故断言口径为「允许而非必需」）；`src/` 下 8 个 `.py`、无 `.pyc`。`uv build` 产物：sdist 37,878 B、wheel 39,809 B；wheel 顶层仅包目录 + dist-info（METADATA 21.6 KB 内嵌英文 README、`License-Expression: MIT`、9 classifiers、4 Project-URL）。
- **验证**：unit 325 passed / 36.1s（新增 25 条发布相关单测 + 4 条审核修复回归）、e2e 85 passed / 129.2s（`-n 4`）、`--dist` 清单断言 exit 0、`uv publish --dry-run` exit 0、冷缓存 `uvx --from <wheel>` 与临时 venv 装 wheel 的 console script 冒烟均 `1/1 upstreams connected`；制品密钥模式与内部标记各 0 命中。
- **审核修复**：`resolve_tokens` 不再解析符号链接（Linux venv 的 `bin/python` 是链接，解析后 venv 失效、CI 冒烟必红）；`wait_stderr` 在进程已退出时快速失败；密钥模式覆盖 `sk-proj-`/`sk-ant-` 形态；包前缀下禁止非 `.py` 文件。workflow 加固：publish.yml 增加「tag 提交必须在 `origin/main`」、补 `actions: read`、tag 过滤回 `v*`（由版本守卫收窄）；两条 workflow 均钉 `setup-uv` 0.8.15。
- **未验证**：Actions 首跑（Linux / Python 3.11、trusted publishing）与实际发布；需业主完成 pending publisher 后由 tag 触发。
- 观察：`test_three_transports_handshake_together` 在一次全量并发跑中偶发失败，单跑与复跑均通过，该用例不经 harness、与本次改动无关（O-04 同类抖动）。

## 记录

- 2026-11-04 落盘。
- 2026-11-04 审核修订：内置 demo_server 模块入包（修干净环境验收不可演示的矛盾）；发布前复检包名与内网实测入检查单；归档动作具体化。
- 2026-11-30 修订（探索讨论，用户裁定）：demo 上游不进包（`python -m` 形态实测在 `uv tool install` 下解析到系统解释器；演示改走源码仓库）；sdist 改白名单五项（hatchling 默认全量打包，实测 436 KB 含 config.example/docs/openspec/tests）；README 英文重写、按安装后用法组织、覆盖全部配置、数字口径 C 档；config.example.json 换测试服务（`hr` stdio + `itops` http）；发布线 = `main`（tag 前 `dev` 合并到 `main`）、发布闸门 = unit + wheel 冒烟、ci 的 Linux e2e 先摸底不挡路、跳过 TestPyPI、不做 GitHub Release；内网实测移出本批登记 O-07；仓库保持公开、不重写历史；PyPI 名复检仍 404。
- 2026-11-30 审核修订：清单断言口径精确到顶层目录（sdist 必带 `PKG-INFO`）；PyPI 页面只能看文件数、sdist 清单下载后核对；冒烟脚本不以 `test_` 命名并写明调用方式与 dist 输入；README 的 stdio 上游示例不用裸 `python`；机制账补「不含可选服务级说明」、数字附样本量；ci e2e「连续 3 次全绿后转挡路」；补部分上传处置（升 `0.1.1`）；CHANGELOG 按用户可见能力写；O-07 只管内网实测（镜像源写法归 O-01）。同日业主裁定：设计文档现存正文脱敏真实服务名（已执行）；README 末尾 Development 节保留。
- 2026-11-30 归档：实施、审核与验证结果见上节「实施结果（2026-11-30 归档）」。
- 2026-11-30 发布：0.1.0 上线 PyPI（首个 pending publisher 配置填错导致流水线在授权步失败，修正后删除并重推同名 tag 重触发成功）；冷缓存 `uvx grep-mcp-tools@0.1.0` 复验通过，M3 翻 ✅。
- 归档动作（发布后执行）：roadmap 登记表 B01–B09 各压缩为一行 `✅ + git tag 指针`，批次明细文件原地保留；里程碑 M3 翻 ✅；当前批次指针清空。
