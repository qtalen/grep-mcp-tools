# Design

## Context

动机见 proposal.md「Why」。与实施直接相关的现状与约束：

- **打包现状**：`pyproject.toml` 已有名字、版本 `0.1.0`、`license = "MIT"`（PEP 639 表达式）、`requires-python >=3.11`、唯一运行依赖 `mcp==2.3.0`、console script `grep-mcp-tools`、hatchling 后端、wheel 只收 `src/grep_mcp_tools`。缺 authors / classifiers / keywords / 项目链接 / sdist 配置 / CHANGELOG。实测 `uv build`：wheel 顶层只有包目录 + dist-info；sdist 把全部 git 跟踪文件（含 `docs/`、`openspec/`、`tests/`、`config.example.json`、`.env.example`、`uv.lock`、`AGENTS.md`）打进版本顶层目录，且必带 `PKG-INFO`。hatchling 1.33.0 源码与临时工程实测（2026-11-30）：显式 `include` 下 VCS 忽略规则仍生效（`src/**/__pycache__/*.pyc` 不进 sdist）；但 sdist 构建器把 VCS 忽略文件无条件放进 `force_include`（`sdist.py` `get_default_build_data`，`config.py` `vcs_exclusion_files` 不受 `ignore-vcs` 约束），所以根目录 `.gitignore` 必进 sdist、`exclude` 也挡不住；wheel 不含它。
- **版本来源**：`grep_mcp_tools.__init__.__version__` 与 `pyproject.toml` 的 `version` 各写一份，当前一致（`0.1.0`）；无机制保证。
- **harness 现状**：`tests/e2e/harness.py` 的 `ProxyProcess.start()` 写死 `[sys.executable, "-m", "grep_mcp_tools", "--config", ...]`，无法用安装后的 console script 或 `uvx` 拉起代理；`RawSession.open()` 的 initialize 走 `request()` 默认 30s 超时。pytest `testpaths = ["tests"]`，默认收集 `test_*.py`。
- **仓库现状**：公开仓库 `qtalen/grep-mcp-tools`，默认分支 `main` 停在 38 个提交前且是 `dev` 的祖先；无 tag、无 `.github/`；PyPI 名 `grep-mcp-tools` 2026-11-30 仍 404；本机 uv 0.8.15（`uv publish` 支持 `--trusted-publishing` 与 `--dry-run`，后者实测本地无凭据可跑）；开发 venv 为 Python 3.13.7。
- **uv 官方文档核实（2026-11-30，context7）**：trusted publishing 不需要任何凭据，但须在 PyPI 项目侧登记 publisher；官方参考工作流把 build 与 publish 拆成两个 job，publish job 才授予 `id-token: write`，构建后对 wheel 与 sdist 各跑一次冒烟；`astral-sh/setup-uv` 的缓存在 tag push 事件下默认关闭。索引选源：uv 读 `UV_DEFAULT_INDEX`（替换默认 PyPI）/ `UV_INDEX`（追加），`UV_INDEX_URL` 是弃用别名；**uv 不读 `PIP_INDEX_URL`**，pip 读 `PIP_INDEX_URL` / `PIP_EXTRA_INDEX_URL`。
- **产品约束（设计圣经）**：`src/grep_mcp_tools/` 零改动；公共包纪律——wheel / sdist / README 不得含公司内部信息；README 数字口径 C 档且须附样本量；stdio 上游示例不用裸 `python`（`uv tool install` 形态下子进程的 `python` 解析到系统解释器，实测）。

## Goals / Non-Goals

**Goals:**

- 0.1.0 的 wheel 与 sdist 都只含运行所需，且这件事由脚本断言、不靠人记。
- 用"安装后的包"（构建出的 wheel、`uvx`、console script 三种形态）证明代理能拉起、能搜、能调、能看健康。
- README 让一个只有 uv 的用户从安装到挂进宿主一路能走通，并把所有配置讲清楚。
- 发布动作只剩"推 tag"；tag 与版本号不一致时流水线拒绝发布。

**Non-Goals:**

- 不做内网部署验证（O-07）、不做 Linux e2e 发布闸门（D-28 预留项，先摸底）。
- 不改产品运行逻辑、不新增 console script、不加 `--version` 一类新参数。
- 不解决 M2 / O-03；README 只引已定口径的数字。

## Decisions

### D1 sdist 用白名单（`include`），不用排除清单

`[tool.hatch.build.targets.sdist] include = ["/src", "/pyproject.toml", "/README.md", "/LICENSE", "/CHANGELOG.md"]`。
理由：排除清单会随仓库新增文件而失效（新建一个目录就漏进 sdist），白名单默认安全。断言口径：版本顶层目录下的条目集合 == `PKG-INFO` + 五项 + `.gitignore`（hatchling 强制项，见 Context；允许而非必需——将来构建后端不再强制时断言不必改）。`.gitignore` 内容是 GitHub 标准 Python 模板 + 3 行项目忽略规则（`tools_index/`、`/config.json`、`/call_log.jsonl`），无密钥无内部信息，且本就是公开仓库里的文件；为挡掉它而引入 `hatch_build.py` 钩子只会换成另一个强制打包文件（`hatch_build.py` 同样被强制打包），换构建后端超出本批次范围。
备选：`exclude = ["/tests", "/docs", ...]`（否：开放式，易漏）；`only-include`（等价，选 `include` 语义更直白）；`hatch_build.py` 钩子改写 `force_include`（否：以一个强制文件换另一个强制文件，还多一份构建脚本要维护）；换构建后端（否：超出批次范围，收益只是一个 238 行的公开模板文件）。

### D2 冒烟脚本放 `tests/release/`，脚本不以 `test_` 开头，纯函数部分单独做单测

`tests/release/smoke.py` 是脚本（`python -m tests.release.smoke`），拉起代理的部分依赖构建与网络，不被 pytest 收集；其中可离线验证的部分抽到 `tests/unit/` 下做 TDD——制品清单断言 `check_manifest` 在 `tests/unit/test_release_manifest.py`，harness 命令前缀在 `tests/unit/test_harness_command.py`——这样两者都落在 CI 与发布流水线的 unit 闸门内。
理由：既不让单测依赖构建/联网，又不让清单断言成为无回归网的脚本代码。harness 以 `tests.shared.proc` 绝对导入，脚本须在仓库根以 `-m` 方式运行。
备选：做成 `test_*.py` 并在 `conftest` 里排除（多一层间接）；清单断言单测放 `tests/release/`（否：unit 闸门只跑 `tests/unit` 与 `tests/e2e`，放了等于没测）；做成 pytest 的 `release` marker（marker 之外的收集仍会发生）。

### D3 代理命令前缀用"可重复参数"，不用单字符串切分

CLI：`--proxy uvx --proxy grep-mcp-tools@0.1.0`、`--upstream <python> --upstream <hr.py>`（`action="append"`）；值本身以 `-` 开头时一律写 `--proxy=-m` / `--proxy=--from`——argparse 把任何以 `-` 开头、未注册的 token 都判为选项名（连单字符 `-m` 也一样；实测 Python 3.13），空格形式会报 "expected one argument"。`--proxy` / `--upstream` 的每个 token 若在磁盘上存在，脚本先转成绝对路径（`os.path.abspath`，基准 = 调用时 cwd = 仓库根，**不解析符号链接**——venv 的 `bin/python` 是指向基础解释器的链接，解析后 venv 失效、上游缺依赖）再交给 harness——代理进程的 cwd 指向仓库外临时目录，上游子进程继承该 cwd，相对路径会解析到错误位置。`--upstream` 可缺省：缺省时走空配置画面（`{"mcpServers": {}}`），对应批次文档「config 可为空对象」的冷启动验收。
理由：Windows 路径含反斜杠与空格，`shlex.split` 会吃反斜杠；可重复参数跨平台无歧义，也免了引号转义。
备选：`--proxy "uvx grep-mcp-tools@0.1.0"` + `shlex`（否：Windows 路径陷阱）；`shell=True`（否：注入面）。

### D4 harness 最小扩展：`ProxyProcess(command=...)` 与 `RawSession.open(timeout=...)`

`command` 给定时替代 `sys.executable -m grep_mcp_tools`，脚本仍由 harness 追加 `--config <path>` 与 `extra_args`；`open()` 把超时透传给 initialize 请求，默认值不变（30s），既有 e2e 用例行为不变。
理由：复用 `RawSession`（stdout 零污染观察口、请求/通知处理）而不是再写一个客户端；冷缓存首次 `uvx` 要下载安装约 30 个包，默认 30s 会假失败。
备选：脚本自己 `Popen` + 手写 JSON-RPC（重复 harness 已有能力）；全局调大 `RawSession` 默认超时（拖慢既有 e2e 的失败反馈）。

### D5 清单断言同时核对"包内容 == 源码包内容"，并扫描密钥模式

wheel 的 `grep_mcp_tools/` 下 `.py` 集合必须等于 `src/grep_mcp_tools/*.py`；sdist 的 `src/` 子树同理，且两者都不得含 `.pyc`；包前缀下只允许 `.py`（多出 `.json`/`.txt` 等报违规）。dist 目录必须恰有一个 wheel、一个 sdist（`uv build` 不清理旧产物，改版本号后旧文件会残留）。另对两个制品的全部文本成员扫描密钥模式（`sk-` 后 ≥16 位字母数字/`_`/`-`，覆盖 `sk-proj-`/`sk-ant-` 形态；`Bearer ` 后 ≥20 位），命中即违规。
理由：白名单只保证"没多"，不保证"没少"（漏一个模块 sdist 就装不上、wheel 缺功能）；密钥模式扫描把业主真正关心的"API key 不得进仓库/制品"变成可执行断言。公司内部信息（真实服务名、实例地址、真实 config）不做机械拒绝表：业主 2026-11-30 裁定只查 key；白名单已把 `docs/`、`openspec/`、`tests/`、`config.example.json` 结构性挡在 sdist 外，能携带内部信息的只剩 README / CHANGELOG / 源码，由人工审查（任务 6.3）覆盖。
备选：只断言顶层条目（否：漏文件无人发现）；内部信息拒绝表（否：拒绝表本身要把片段写进仓库，且业主已裁定不以它为验收口径）。

### D6 `publish.yml` 拆两个 job，按 uv 官方参考工作流

job `build`（`contents: read`）：tag 提交必须在 `origin/main` 上（批次计划要求 tag 打在 `main`）→ 版本守卫 → unit → `uv build` → 清单断言 → 临时 venv 装 wheel 跑冒烟 → 上传 `dist/` 为 artifact；job `publish`（`needs: build`，`id-token: write` + `actions: read` 用于下载 artifact）：下载 artifact → `uv publish --trusted-publishing always`。tag 过滤用 `v*`（再由版本守卫收窄到与 pyproject 一致的版本）；`setup-uv` 钉 `version: 0.8.15`（与本地验证版本一致，避免 `--trusted-publishing` 语义随版本漂移）。action 按 uv 文档给的 SHA 固定并注明版本；不用 GitHub environment（单一维护者，pending publisher 的 environment 字段留空）。
理由：发布凭据不与构建步骤共享，缩小供应链攻击面；`uv build` 默认先 sdist 再从 sdist 构建 wheel，sdist 的可构建性由这条链验证，冒烟只对 wheel（批次文档口径；官方参考工作流对 wheel 与 sdist 各跑一次，这里不重复）。`always` 而非 `automatic`：发布 job 明确只走 trusted publishing，`always` 把意图写死；`automatic` 的回退条件随 uv 版本变化（本机 0.8.15 与 CI 安装版可能不同），发布 job 不应依赖它。
备选：单 job（凭据权限过宽）；`automatic`（语义随版本漂移）。

### D7 `ci.yml`：unit 挡路（Python 3.11 与 3.13 矩阵），Linux e2e `continue-on-error` 摸底

理由：3.11 是 `requires-python` 下限、3.13 是开发与发布环境，矩阵同时守住两头；e2e 在 Linux 上从未跑过，先采集信号，连续 3 次全绿后再转挡路（批次文档口径）。`setup-uv` 同样钉 `version: 0.8.15`，与本地验证版本一致。
备选：e2e 直接挡路（否：首跑可能因平台差异全红，挡住无关提交）。

### D8 README 的数字与示例按批次文档 C 档写死

数字三组：机制账（约 700 token，不含可选服务级说明，对比 20k~60k 经验值）；A/B 实测（30 个任务、25 个非负样本、deepseek-flash、reasoning_effort=low：发现 100%、召回 100%、常驻缩减 87.8%）；真实客户端匿名汇总（单部署、102 工具、513 次调用、常驻省约 95%——标注为字符口径估算、93% 搜索返回工具）。不引选择差、不声称任务质量无损。stdio 上游示例一律 `uv run` 或绝对解释器路径，并说明子进程 env 为 SDK 默认白名单。镜像源一节写 `UV_DEFAULT_INDEX` 与 `PIP_INDEX_URL`，并注明 uv 不读 pip 的变量。
理由：批次文档 2026-11-30 用户裁定；`uv tool install` 下裸 `python` 的解析结果有实测证据。
备选：中文双语 README（业主裁定英文单语）；数字引选择差（M2 未达成、O-03 未裁决）。

### D9 版本守卫双保险

单测 `tests/unit/test_version.py` 断言 `__version__` == pyproject `version`（本地与 CI 都跑）；`publish.yml` 的第一步断言 tag `v<版本>` == pyproject `version`，不一致直接失败、不构建不上传。
理由：tag 打错版本会把这个版本号永久占用（PyPI 不允许重传同版本）。该测试是守卫，首次即绿属预期。
备选：`dynamic = ["version"]` 从 `__init__` 派生（hatch 需要额外配置，收益小于一条单测）。

## Risks / Trade-offs

- [首次 CI 在 Linux 上可能红（unit 或 e2e 有平台假设）] → unit 挡路的部分首跑即验证、红了修；e2e 以 `continue-on-error` 摸底，不影响发布。
- [unit 从未在 Python 3.11 上跑过（开发 venv 为 3.13.7），矩阵的 3.11 格首跑可能红] → 红了就是真实的下限兼容问题，修在发布前比修在发布后便宜；只影响 ci，不影响 publish（publish 只跑 3.13）。
- [冷缓存演练若只清缓存，uvx 仍可能复用已有工具环境] → 演练同时把 `UV_CACHE_DIR` 与 `UV_TOOL_DIR` 指向空目录。
- [action 的 SHA 固定若有误会解析失败] → 错误在 workflow 启动时即暴露，按提示换 SHA 即可，不影响制品。
- [部分上传：wheel 成功、sdist 失败，`0.1.0` 版本号被占用] → 发布后立即核对 PyPI 文件区；出现部分上传则按语义化版本升 `0.1.1` 重发，不删版本。
- [pending publisher 未注册或字段不匹配] → 发布 job 被 PyPI 拒绝、不上传任何文件；修正后删除并重推 tag。发布前检查单要求业主先完成注册。
- [冷缓存首次 `uvx` 下载约 30 个包，慢网下冒烟超时] → `--timeout` 默认 180s，只作用于 initialize。
- [`uv lock` 可能因 pyproject 元数据变化而变动] → 改完即 `uv lock` 并提交 lock；CI 用 `uv sync --locked`，lock 过期会立刻失败而不是悄悄重新解析。
- [README 数字被读成普适结论] → 每组数字附样本量与测量设置；真实客户端数字标注"单一部署""估算"。
- [批次文档写的 sdist 白名单是五项，实际制品多一个 `.gitignore`（hatchling 强制）] → 清单断言把它列为允许项；归档回写时在批次文档记下实际结果；业主若坚持严格五项，需另立批次换构建后端。

## Migration Plan

发布顺序：实施与本 change 归档 → 本地发布前验收（build、清单断言、冷缓存 uvx 冒烟、`uv publish --dry-run`、unit/e2e 全绿）→ `dev` 合并到 `main`（可快进）并推送 → 业主注册 pending publisher → 业主点头后推 tag `v0.1.0` → Actions 发布 → 发布后复验（`uvx grep-mcp-tools@0.1.0` 冷缓存冒烟、PyPI 页面与文件区核对、下载 sdist 核对清单）。
回滚：tag 推送前无任何对外影响；发布后如制品有缺陷，按语义化版本发补丁版本，不删已发版本。
