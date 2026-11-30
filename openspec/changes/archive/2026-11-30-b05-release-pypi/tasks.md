# Tasks

## 1. 版本守卫与打包元数据

- [x] 1.1 新增 `tests/unit/test_version.py`：断言 `grep_mcp_tools.__version__` 等于 `pyproject.toml` 的 `project.version`；验证 `uv run pytest tests/unit/test_version.py -q` 通过（守卫测试，首次即绿属预期）
- [x] 1.2 `pyproject.toml`：加 `[tool.hatch.build.targets.sdist]` 的 `include` 五项白名单（`/src`、`/pyproject.toml`、`/README.md`、`/LICENSE`、`/CHANGELOG.md`）；补 `authors`、`classifiers`（Development Status、Python 3.11/3.12/3.13、`3 :: Only`、OS Independent、Intended Audience、Topic；不加 License 分类器）、`keywords`、`[project.urls]`（Homepage / Repository / Issues / Changelog）；依赖与入口不变；验证 `uv run python -c "import tomllib; d=tomllib.load(open('pyproject.toml','rb')); print(d['project']['version'], d['project']['dependencies'], d['project']['scripts'])"` 输出 `0.1.0`、`mcp==2.3.0`、原 console script
- [x] 1.3 执行 `uv lock`，lock 有变化则保留改动；验证 `uv sync --locked` 成功（结果：uv.lock 无变化；`uv lock --check` exit 0；`uv sync --locked` exit 0——因业主正在运行的代理进程占用 `.venv/Scripts/grep-mcp-tools.exe`，改在 `UV_PROJECT_ENVIRONMENT` 指向的临时 venv 中执行同一命令验证）
- [x] 1.4 新建 `CHANGELOG.md`（英文，Keep a Changelog 格式）：`0.1.0` 条目按用户可见能力写——三工具代理（search / invoke / status）、定时刷新与 fail-soft 自愈、服务级说明注入（config `description` 与上游 `instructions`）、可选调用日志 `--call-log`、搜索结果含参数描述与协议错误富化、拆词召回补充层、partial 逐关键词命中数——不按批次编号罗列；验证文件存在、含 `## [0.1.0]`，且 `Select-String -Path CHANGELOG.md -Pattern 'B0\d|D-\d\d'` 零命中
- [x] 1.5 确认 `config.example.json` 与 `tests/unit/test_config_example.py` 已是测试服务版本（2026-11-30 提前完成）；验证 `uv run pytest tests/unit/test_config_example.py -q` 2 passed

## 2. 冒烟脚本：制品清单断言（TDD）

- [x] 2.1 新建 `tests/release/__init__.py` 与 `tests/release/smoke.py` 骨架（`check_manifest(dist_dir, version, package_dir) -> list[str]` 先放恒返回空列表的桩）；新建 `tests/unit/test_release_manifest.py`（放在 unit 下、进 unit 闸门），用 `tmp_path` 合成 wheel / sdist 与对照的 `package_dir` 覆盖：合规制品（sdist 顶层 = 五项 + `PKG-INFO` + `.gitignore`）通过；sdist 不含 `.gitignore` 也通过（hatchling 强制项，允许而非必需，见 design D1）；sdist 多出 `tests/`、缺 `CHANGELOG.md`、缺 `PKG-INFO` 各报一条违规；wheel 多出顶层文件、包内少一个 `.py`、`src/` 子树含 `.pyc` 各报违规；制品文本成员含密钥模式（`sk-` 后 ≥16 位、`Bearer ` 后 ≥20 位）报违规；dist 目录缺 wheel 或 sdist、或多于各一个，报错；验证：负例因断言失败见红（桩恒返回空列表）
- [x] 2.2 实现 `check_manifest` 与 CLI `--dist`（退出码 0/1，逐条打印违规）；验证 `uv run pytest tests/unit/test_release_manifest.py -q` 全绿
- [x] 2.3 `uv build` 后运行 `uv run python -m tests.release.smoke --dist dist`；验证退出码 0；`tar -tzf dist/grep_mcp_tools-0.1.0.tar.gz` 全量清单人工核对：版本顶层目录下恰为 `PKG-INFO` + `.gitignore`（hatchling 强制项，见 design D1）+ 白名单五项，`src/` 下无 `.pyc`、`.py` 集合等于 `src/grep_mcp_tools/*.py`（8 个）（结果：sdist 37,878 字节、wheel 39,809 字节；sdist 顶层恰为 CHANGELOG.md / LICENSE / README.md / pyproject.toml / PKG-INFO / .gitignore / src/，src/ 下 8 个 .py 无 .pyc；`--dist` 清单断言 exit 0）

## 3. 冒烟脚本：以安装后的包拉起代理（TDD）

- [x] 3.1 新增 `tests/unit/test_harness_command.py`（monkeypatch `subprocess.Popen`；假对象的 `stderr.readline` 返回 `b''`、`poll()` 返回 0，防读者线程死循环）：(a) `ProxyProcess(command=["x", "y"])` 时 argv == `["x", "y", "--config", <path>]`；(b) 不给 `command` 时 argv 与现状逐项一致；(c) `RawSession.open(timeout=7.5)` 把 7.5 透传到 initialize 的 `request`；(d) CLI 解析 `--proxy uvx --proxy grep-mcp-tools@0.1.0`、`--proxy=-m`、`--proxy=--from` 三种形态得到预期列表（以 `-` 开头的值必须用 `=` 形式：argparse 把任何 `-` 开头的未注册 token 都判为选项名，`--proxy -m` 报 expected one argument）；验证见红（参数尚不存在）
- [x] 3.2 修改 `tests/e2e/harness.py`：`ProxyProcess.__init__` 增 `command: list[str] | None = None`，`start()` 据此拼 argv；`RawSession.open(timeout: float = 30.0)` 透传；默认行为不变；验证 3.1 全绿且 `uv run pytest tests/e2e/test_harness_smoke.py -q` 通过
- [x] 3.3 实现 `smoke.py` 的 `run_smoke(proxy, upstream, timeout)` 与 CLI `--proxy`（可重复）、`--upstream`（可重复、可缺省）、`--timeout`（默认 180）：`--proxy` / `--upstream` 的每个 token 若在磁盘上存在则转绝对路径（基准 = 调用时 cwd = 仓库根）再交给 harness（代理 `cwd` 指向仓库外临时目录，上游子进程继承该 cwd）；给 `--upstream` 时写 `hr` stdio 上游 config，断言 `tools/list` 恰为三工具、`search_mcp_tool(["employee"])` 命中 `hr__get_employee`、`invoke_this_tool(hr__get_employee, {"employee_id": "E-1"})` 返回含 `Ada Lovelace`、`check_mcp_status` 含 `hr` 与 `live`、`unparsed_lines` 为空、`tools_index/hr.jsonl` 恰 8 行；不给 `--upstream` 时写 `{"mcpServers": {}}`，断言 `tools/list` 恰为三工具、`check_mcp_status` 返回含 `no upstream services configured`；验证源码形态通过：`--proxy <venv python> --proxy=-m --proxy grep_mcp_tools --upstream <venv python> --upstream tests/e2e/demo_servers/hr.py`，以及不带 `--upstream` 的空配置形态通过（结果：两种形态均 exit 0，stderr 输出 `proxy startup: 1/1 upstreams connected`；实现时实测发现 argparse 连单字符 `-m` 也判为选项名，D3/3.1(d) 已按实测纠正为 `--proxy=-m`）
- [x] 3.4 冷缓存演练：`UV_CACHE_DIR` 与 `UV_TOOL_DIR` 均指向空临时目录，命令 `--proxy uvx --proxy=--from --proxy <wheel 绝对路径> --proxy grep-mcp-tools --upstream <venv python 绝对路径> --upstream tests/e2e/demo_servers/hr.py`；验证退出码 0，代理 stderr 含 `1/1 upstreams connected`；再以同一 `--proxy` 不带 `--upstream` 跑一次空配置画面，验证通过（结果：两种形态均 exit 0，`proxy startup: 1/1 upstreams connected`，冷装缓存 102.9 MB）

## 4. README 英文重写

- [x] 4.1 按批次文档大纲 ①Why ②How it works ③Install ④Quick start ⑤Configuration reference ⑥Run artifacts ⑦Host integration ⑧Package index mirror ⑨System prompt tip ⑩Try the demo ⑪CLI reference ⑫Known limits / License，末尾一节 Development（测试命令、指向 `docs/design/` 与 `AGENTS.md`）重写 `README.md`；验证：无 `git clone <repo-url>` 占位、无源码目录形态挂载示例；`Select-String -Path README.md -Pattern '[\u4e00-\u9fff]'` 零命中；三组数字对照批次文档逐个人工核对（700 / 20k~60k；30 任务 / 25 非负 / deepseek-flash / low / 100% / 100% / 87.8%；102 工具 / 513 次 / 95% 估算 / 93%）并各附样本量；安装一节的「首次运行约 30 个依赖包」注明为 Windows 实测；`Select-String -Path README.md -Pattern '"command": "python"'` 零命中；镜像源一节含 `UV_DEFAULT_INDEX` 与 `PIP_INDEX_URL` 并注明 uv 不读 pip 变量（结果：中文 0、`"command": "python"` 0、`git clone <` 0、源码目录挂载示例 0、代码围栏 34 行成对；三组数字与样本量逐个在位）；指向仓库文件的链接（`docs/design/`、`AGENTS.md`、`tests/e2e/probe.py`、`CHANGELOG.md`）用 GitHub 绝对 URL
- [x] 4.2 README 配置参考逐项核对：`mcpServers` 七字段（`command`/`args`/`env`/`url`/`type`/`headers`/`description`）、六个 settings 键与默认值、CLI 两个参数、退出码，与 `src/grep_mcp_tools/config.py`、architecture.md 键表一致；验证：核对结果（字段数、键数、默认值）写入本任务勾选说明（结果：`mcpServers` 7 字段齐全；6 个 settings 键与默认值 30/600/10/15/10/null 与 config.py 及 architecture 键表逐项一致；CLI 两参数与退出码 0/2 与 __main__.py 一致；description 500 码点与 search.py SERVICE_DESCRIPTION_MAX_CHARS 一致；README 额外核对「未知 settings 键 fail-fast」「文件非 UTF-8」两项）

## 5. 发布流水线

- [x] 5.1 新建 `.github/workflows/ci.yml`（push 到 `dev`/`main` 与 PR：`uv sync --locked` → unit 在 Python 3.11/3.13 矩阵挡路；e2e 在 ubuntu `continue-on-error` 摸底；action 按 SHA 固定）；验证 YAML 可解析：`uv run --with pyyaml --no-project python -c "import yaml,sys; yaml.safe_load(open(sys.argv[1]))" .github/workflows/ci.yml`
- [x] 5.2 新建 `.github/workflows/publish.yml`（tag `v*`：job `build` = 版本守卫 → unit → `uv build` → `--dist` 清单断言 → 临时 venv 装 wheel 跑冒烟 → 上传 `dist/`；job `publish` = `id-token: write` → 下载 artifact → `uv publish --trusted-publishing always`）；验证 YAML 可解析，且版本守卫命令本地模拟——tag 版本与 pyproject 不一致时退出码非 0、一致时为 0（结果：YAML 解析通过，jobs=build/publish；Git Bash 模拟 v0.1.0 exit 0、v0.0.9 exit 1；另在本机等价跑通 build job 的「临时 venv 装 wheel → console script 冒烟」，`1/1 upstreams connected`、exit 0）

## 6. 发布前验收

- [x] 6.1 `uv run pytest tests/unit -q` 与 `uv run pytest tests/e2e -n 4` 全绿（Windows 本机 e2e ≤150s）；验证：通过数与耗时写入勾选说明（结果：unit 321 passed / 37.6s；e2e 85 passed / 131.4s（-n 4）；代码审核修复后回归：unit 325 passed / 36.1s、e2e 85 passed / 129.2s，含新增 4 条防回归用例；其间 `test_three_transports_handshake_together` 曾偶发失败一次，单跑与全量复跑均通过，该用例不经 harness、与本次改动无关）
- [x] 6.2 `uv publish --dry-run dist/grep_mcp_tools-0.1.0-py3-none-any.whl dist/grep_mcp_tools-0.1.0.tar.gz` 通过（本地无凭据）；验证退出码 0（结果：README 重写后重建 dist，exit 0，两个文件均被 PyPI 上传端点检查）
- [x] 6.3 制品内容审查：sdist 与 wheel 分别解包到临时目录（wheel 的 `dist-info/METADATA` 内嵌整篇 README），对全部文本文件 `Select-String -Pattern 'sk-[A-Za-z0-9]{16,}|Bearer [A-Za-z0-9._-]{20,}'` 零命中；人工浏览 README 标题层级与代码块闭合；人工核对无公司内部信息（真实服务名、实例地址、真实 config）；验证：命令与结果写入勾选说明（结果：sdist 顶层 = PKG-INFO + .gitignore + 五项、src 下 8 个 .py；wheel 仅包目录 + dist-info（METADATA 21.6KB 内嵌英文 README、License-Expression MIT、9 classifiers、4 Project-URL）；密钥模式 0 命中、内部标记 0 命中；sdist README 中文 0、代码围栏成对）
- [x] 6.4 `openspec validate --changes --strict` 与 `openspec validate --specs --strict` 通过（结果：changes 1 passed、specs 8 passed，均 exit 0）

## Workflow follow-up

- 代码审核（reviewer，对照本 change 制品）→ 归档 → roadmap 回写（B05 登记行：实施完成、待发布；记录行）→ 提交并推送 `dev`
- 推送后观察 Actions 首跑：ci 的 unit（3.11 / 3.13）应绿；Linux e2e 摸底结果记入 roadmap（红则登记开放项，连续 3 次全绿后再转挡路）
- 业主：发布前复检 PyPI 名 `grep-mcp-tools` 仍可用；在 PyPI 注册 pending publisher（项目 `grep-mcp-tools`、owner `qtalen`、仓库 `grep-mcp-tools`、workflow `publish.yml`、environment 留空）
- 业主点头后：`dev` 合并到 `main`（可快进）并推送 → 推 tag `v0.1.0` → Actions 发布
- 发布后复验：`uvx grep-mcp-tools@0.1.0` 冷缓存冒烟；PyPI 页面 README 渲染、元数据完整（描述、作者、分类、项目链接）、文件区只有 wheel 与 sdist 各一；下载 sdist 核对清单；随后 roadmap 登记表 B01–B09 各压缩为一行 `✅ + git tag 指针`、M3 翻 ✅、当前批次指针清空
