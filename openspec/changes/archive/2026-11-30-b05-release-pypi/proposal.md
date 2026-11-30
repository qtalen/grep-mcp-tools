# Proposal

## Why

B01–B09 除本批次外已全部归档、M1 已达成，但产品只能在源码目录里跑；公司内网不通 GitHub，D-19 定下的分发路径是 PyPI 公共包。2026-11-30 探索实测了三个事实：直接 `uv publish` 会把整个仓库当 sdist 发出去（hatchling 默认全量打包，436 KB，含 `docs/`、`openspec/`、`tests/`）；仓库没有任何 git tag、workflow 和 CHANGELOG；README 仍是面向源码目录的中文版。本 change 把 B05 批次文档（2026-11-30 修订版）落成可发布的 0.1.0。

## What Changes

- **打包**：sdist 改白名单五项（`src/`、`pyproject.toml`、`README.md`、`LICENSE`、`CHANGELOG.md`）；`pyproject.toml` 元数据补全（authors、classifiers、keywords、项目链接）；版本守卫（单测 `__version__` == pyproject，流水线 tag == pyproject）；新建英文 `CHANGELOG.md`。
- **README 英文重写**：按安装后的用法组织，覆盖全部配置（CLI、`mcpServers` 七字段、六个 settings 键、fail-fast 清单、`index_dir` 规则），数字按批次文档 C 档口径；中文 README 不保留。
- **config.example.json 换测试服务**（`hr` stdio 指向仓库测试上游 + `itops` http 虚构地址）——2026-11-30 已提前完成并见绿，随本 change 提交。
- **发布冒烟脚本** `tests/release/`：断言 wheel/sdist 文件清单等于白名单、包内容等于源码包、制品内无密钥模式；以任意代理命令前缀（构建出的 wheel / `uvx` / console script）拉起代理，对仓库测试上游跑 search / invoke / status。为此给 e2e harness 的 `ProxyProcess` 加可选命令前缀、给 `RawSession.open()` 加超时参数。
- **GitHub Actions**：`ci.yml`（push/PR：unit 挡路，Linux e2e 先摸底不挡路）与 `publish.yml`（tag `v*`：版本守卫 → unit → `uv build` → wheel 冒烟 → `uv publish` trusted publishing）。
- **不做**：包内 demo 上游、TestPyPI 彩排、GitHub Release、git 历史重写、内网主机实测（roadmap O-07）。
- 无 **BREAKING**：`src/grep_mcp_tools/` 零改动，三工具签名、settings 键表、config 契约、stdout 契约均不变。

## Capabilities

### New Capabilities

（无）——本 change 是发布、文档与 CI 工具链，不改变任何运行时行为；`.openspec.yaml` 声明 `skip_specs: true`。

### Modified Capabilities

（无）

## Impact

- 文件：`pyproject.toml`、`uv.lock`（`uv lock` 后如有变化）、`CHANGELOG.md`（新）、`README.md`（重写）、`config.example.json` 与 `tests/unit/test_config_example.py`（已改）、`tests/unit/test_version.py`、`tests/unit/test_release_manifest.py`、`tests/unit/test_harness_command.py`（均新）、`tests/release/`（新：`__init__.py` 与 `smoke.py`）、`tests/e2e/harness.py`（两处小改）、`.github/workflows/ci.yml` 与 `publish.yml`（新）。
- 外部动作（业主）：PyPI 注册 pending publisher；`dev` 合并到 `main` 后推 tag `v0.1.0`（推 tag 等于公开发布）；发布后复验。
- 设计圣经：批次文档与 roadmap/decisions/architecture 已于 2026-11-30 同步修订；归档后回写记录。
