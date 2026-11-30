"""B05 发布冒烟脚本：以「安装后的包」拉起代理并对仓库测试上游跑 search / invoke / status。

不以 ``test_`` 开头：``pyproject.toml`` 的 ``testpaths = ["tests"]`` 会收集 ``test_*.py``，
而本脚本的拉起部分依赖构建与网络，不进 unit 套件。须在仓库根以
``uv run python -m tests.release.smoke`` 运行（harness 以 ``tests.shared.proc`` 绝对导入）。

两种检查，可单独或同时指定：
- ``--dist <dir>``：断言 wheel / sdist 文件清单等于白名单、包内容等于源码包、无密钥模式；
- ``--proxy <token>...``：以给定命令前缀拉起代理（构建出的 console script / ``uvx`` /
  ``uvx grep-mcp-tools@<版本>``），``--upstream`` 给测试上游命令，跑三项工具。
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import sys
import tarfile
import tempfile
import tomllib
import zipfile
from pathlib import Path

PACKAGE = "grep_mcp_tools"
EXPECTED_TOOLS = {"search_mcp_tool", "invoke_this_tool", "check_mcp_status"}

# sdist 版本顶层目录下允许的条目：PKG-INFO 与 .gitignore 是 hatchling 强制打包的
# （sdist 构建器 force_include，exclude 挡不住）；.gitignore 允许而非必需。
SDIST_REQUIRED = frozenset(
    {"PKG-INFO", "src", "pyproject.toml", "README.md", "LICENSE", "CHANGELOG.md"}
)
SDIST_OPTIONAL = frozenset({".gitignore"})

# 只匹配密钥形态，不匹配占位符（`Bearer <your-token>`、`${VAR}`）。命中时只报成员名与模式，绝不打印命中内容。
# `sk-proj-` / `sk-ant-` 这类带短前缀的 key 也要覆盖（前缀后是连字符，字符类必须含 `-` 与 `_`）。
SECRET_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9_-]{16,}"),
    re.compile(r"Bearer [A-Za-z0-9._-]{20,}"),
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def project_version() -> str:
    """版本以 pyproject.toml 为准（打 tag 的同一来源）。"""
    with (REPO_ROOT / "pyproject.toml").open("rb") as handle:
        return tomllib.load(handle)["project"]["version"]  # type: ignore[no-any-return]


# ---------- 制品清单断言 ----------


def _secret_hits(label: str, name: str, data: bytes) -> list[str]:
    text = data.decode("utf-8", errors="replace")
    return [
        f"{label}: {name} matches secret pattern {pattern.pattern!r}"
        for pattern in SECRET_PATTERNS
        if pattern.search(text)
    ]


def _check_bytecode(label: str, members: list[str]) -> list[str]:
    return [
        f"{label}: contains compiled bytecode ({member})"
        for member in members
        if "__pycache__" in member.split("/") or member.endswith((".pyc", ".pyo"))
    ]


def _check_py_set(
    label: str, members: list[str], prefix: str, package_dir: Path
) -> list[str]:
    """包内 .py 集合（含子目录）必须等于源码包。"""
    expected = {
        p.relative_to(package_dir).as_posix() for p in package_dir.rglob("*.py")
    }
    actual = {
        member[len(prefix) :]
        for member in members
        if member.startswith(prefix) and member.endswith(".py")
    }
    violations = [
        f"{label}: package is missing {prefix}{name}" for name in sorted(expected - actual)
    ]
    violations += [
        f"{label}: package has unexpected module {prefix}{name}"
        for name in sorted(actual - expected)
    ]
    return violations


def _check_package_files(label: str, members: list[str], prefix: str) -> list[str]:
    """包前缀下只允许 .py（__pycache__ 由字节码检查单独报）。"""
    return [
        f"{label}: non-Python file inside the package ({member})"
        for member in members
        if member.startswith(prefix)
        and "__pycache__" not in member.split("/")
        and not member[len(prefix) :].endswith(".py")
    ]


def _check_wheel(path: Path, version: str, package_dir: Path) -> list[str]:
    label = path.name
    if not label.startswith(f"{PACKAGE}-{version}-"):
        return [f"{label}: wheel filename does not match version {version}"]
    with zipfile.ZipFile(path) as archive:
        names = [n for n in archive.namelist() if not n.endswith("/")]
        contents = {n: archive.read(n) for n in names}
    expected_tops = {PACKAGE, f"{PACKAGE}-{version}.dist-info"}
    tops = {n.split("/")[0] for n in names}
    violations: list[str] = []
    if tops != expected_tops:
        violations.append(
            f"{label}: wheel top-level entries are {sorted(tops)}, "
            f"expected {sorted(expected_tops)}"
        )
    if PACKAGE in tops:
        violations += _check_py_set(label, names, f"{PACKAGE}/", package_dir)
        violations += _check_package_files(label, names, f"{PACKAGE}/")
    violations += _check_bytecode(label, names)
    for name, data in contents.items():
        violations += _secret_hits(label, name, data)
    return violations


def _check_sdist(path: Path, version: str, package_dir: Path) -> list[str]:
    label = path.name
    if not label.startswith(f"{PACKAGE}-{version}."):
        return [f"{label}: sdist filename does not match version {version}"]
    with tarfile.open(path, "r:gz") as tar:
        files = [m for m in tar.getmembers() if m.isfile()]
        members = [m.name.rstrip("/") for m in files]
        contents: dict[str, bytes] = {}
        for member in files:
            handle = tar.extractfile(member)
            contents[member.name.rstrip("/")] = handle.read() if handle else b""
    top = f"{PACKAGE}-{version}"
    violations: list[str] = []
    tops_found = {m.split("/")[0] for m in members}
    if tops_found != {top}:
        violations.append(
            f"{label}: sdist top-level directory is {sorted(tops_found)}, expected {top}/"
        )
    else:
        tops = {m.split("/")[1] for m in members if "/" in m}
        violations += [
            f"{label}: sdist is missing {name}" for name in sorted(SDIST_REQUIRED - tops)
        ]
        violations += [
            f"{label}: sdist contains unexpected top-level entry {name}"
            for name in sorted(tops - SDIST_REQUIRED - SDIST_OPTIONAL)
        ]
        violations += _check_py_set(label, members, f"{top}/src/{PACKAGE}/", package_dir)
        violations += _check_package_files(label, members, f"{top}/src/{PACKAGE}/")
    violations += _check_bytecode(label, members)
    for name, data in contents.items():
        violations += _secret_hits(label, name, data)
    return violations


def check_manifest(dist_dir: Path, version: str, package_dir: Path) -> list[str]:
    """检查 dist 目录里的 wheel 与 sdist；返回违规列表（空 = 通过）。

    - 恰有一个 wheel、一个 sdist（``uv build`` 不清理旧产物，改版本号后旧文件会残留）；
    - wheel 顶层只有包目录与 ``<包>-<版本>.dist-info``；sdist 版本顶层目录 ==
      ``SDIST_REQUIRED``（+ 可选 ``.gitignore``）；
    - 包内 ``.py`` 集合 == ``package_dir``；两者不含 ``.pyc`` / ``__pycache__``；
    - 全部文本成员无密钥模式。
    """
    dist_dir = Path(dist_dir)
    wheels = sorted(dist_dir.glob("*.whl"))
    sdists = sorted(dist_dir.glob("*.tar.gz"))
    violations: list[str] = []
    if len(wheels) != 1:
        violations.append(
            f"{dist_dir}: expected exactly one wheel, found {len(wheels)} "
            f"({[w.name for w in wheels]})"
        )
    else:
        violations += _check_wheel(wheels[0], version, package_dir)
    if len(sdists) != 1:
        violations.append(
            f"{dist_dir}: expected exactly one sdist, found {len(sdists)} "
            f"({[s.name for s in sdists]})"
        )
    else:
        violations += _check_sdist(sdists[0], version, package_dir)
    return violations


# ---------- 以安装后的包拉起代理 ----------


def resolve_tokens(tokens: list[str]) -> list[str]:
    """把存在于磁盘的 token 转成绝对路径（基准 = 调用时 cwd = 仓库根）。

    代理进程的 cwd 指向仓库外临时目录、上游子进程继承该 cwd，相对路径会解析到
    错误位置；`-m`、`--from`、包名一类不存在的 token 原样保留。只用
    ``os.path.abspath``、**不解析符号链接**：venv 的 ``bin/python`` 是指向基础
    解释器的链接，解析后 venv 失效、上游会缺依赖。
    """
    resolved: list[str] = []
    for token in tokens:
        candidate = Path(token)
        resolved.append(os.path.abspath(token) if candidate.exists() else token)
    return resolved


def run_smoke(proxy: list[str], upstream: list[str] | None, timeout: float) -> list[str]:
    """以 ``proxy`` 命令前缀拉起代理，跑三项工具；返回违规列表（空 = 通过）。

    代理 cwd 指向仓库外临时目录（干净环境画面）；``upstream`` 给定时写
    ``hr`` stdio 上游配置，缺省时写 ``{"mcpServers": {}}`` 空配置画面。
    """
    from tests.e2e.harness import (
        ProxyProcess,
        RawSession,
        read_index_lines,
        write_config,
    )

    proxy_cmd = resolve_tokens(proxy)
    servers: dict[str, dict] = {}
    if upstream:
        upstream_cmd = resolve_tokens(upstream)
        servers["hr"] = {"command": upstream_cmd[0], "args": upstream_cmd[1:]}

    workdir = Path(tempfile.mkdtemp(prefix="grep-mcp-tools-smoke-"))
    process: ProxyProcess | None = None
    violations: list[str] = []
    try:
        config_path = write_config(workdir, servers)
        process = ProxyProcess(config_path, cwd=workdir, command=proxy_cmd)
        process.start()
        if upstream:
            summary = process.wait_stderr("upstreams connected", deadline=timeout)
            print(f"proxy startup: {summary}")
            expected_summary = f"{len(servers)}/{len(servers)} upstreams connected"
            if not summary.startswith(expected_summary):
                violations.append(f"upstream connect summary: {summary}")

        session = RawSession(process)
        session.open(timeout=timeout)
        try:
            tools = {tool["name"] for tool in session.list_tools()}
            if tools != EXPECTED_TOOLS:
                violations.append(
                    f"tools/list = {sorted(tools)}, expected {sorted(EXPECTED_TOOLS)}"
                )
            if upstream:
                hits = session.call_tool_text(
                    "search_mcp_tool", {"keywords": ["employee"]}
                )
                if "hr__get_employee" not in hits:
                    violations.append(
                        "search_mcp_tool(['employee']) did not return hr__get_employee: "
                        f"{hits[:300]!r}"
                    )
                invoked = session.call_tool_text(
                    "invoke_this_tool",
                    {
                        "target": "hr__get_employee",
                        "params": {"employee_id": "E-1"},
                    },
                )
                if "Ada Lovelace" not in invoked:
                    violations.append(
                        "invoke_this_tool(hr__get_employee, E-1) did not return "
                        f"'Ada Lovelace': {invoked[:300]!r}"
                    )
                index_lines = read_index_lines(workdir / "tools_index", "hr")
                if len(index_lines) != 8:
                    violations.append(
                        f"tools_index/hr.jsonl has {len(index_lines)} line(s), expected 8"
                    )
            status = session.call_tool_text("check_mcp_status")
            if upstream and "hr: live" not in status:
                violations.append(f"check_mcp_status missing 'hr: live': {status[:300]!r}")
            if not upstream and "no upstream services configured" not in status:
                violations.append(
                    "empty config: check_mcp_status missing "
                    f"'no upstream services configured': {status[:300]!r}"
                )
            if session.unparsed_lines:
                violations.append(
                    f"stdout carried non-protocol lines: {session.unparsed_lines[:3]}"
                )
        finally:
            session.close()
    except Exception as exc:  # 超时、握手失败、进程早退都算冒烟失败
        tail = process.stderr_text()[-2000:] if process is not None else ""
        violations.append(f"smoke run raised {type(exc).__name__}: {exc}\nstderr tail:\n{tail}")
    finally:
        if process is not None:
            process.stop()
        shutil.rmtree(workdir, ignore_errors=True)
    return violations


# ---------- CLI ----------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m tests.release.smoke",
        description="Release smoke checks for grep-mcp-tools (see module docstring).",
    )
    parser.add_argument(
        "--dist",
        metavar="DIR",
        help="Check the wheel and sdist in DIR against the release whitelist.",
    )
    parser.add_argument(
        "--proxy",
        action="append",
        metavar="TOKEN",
        help=(
            "Proxy command prefix token; repeat once per token "
            "(e.g. --proxy uvx --proxy grep-mcp-tools@0.1.0). "
            "Values starting with '-' must use --proxy=<value>."
        ),
    )
    parser.add_argument(
        "--upstream",
        action="append",
        metavar="TOKEN",
        help=(
            "Test upstream command token; repeat once per token "
            "(e.g. --upstream <python> --upstream tests/e2e/demo_servers/hr.py). "
            "Omit to check the empty-config picture."
        ),
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=180.0,
        metavar="SECONDS",
        help="initialize timeout used for cold-cache runs (default: 180).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.dist and not args.proxy:
        parser.error("nothing to do: pass --dist <dir> and/or --proxy <token>...")

    violations: list[str] = []
    if args.dist:
        print(f"checking manifest in {args.dist} ...")
        violations += check_manifest(
            Path(args.dist), project_version(), REPO_ROOT / "src" / PACKAGE
        )
    if args.proxy:
        print(
            f"smoke: proxy={' '.join(args.proxy)!r} upstream={args.upstream!r} "
            f"timeout={args.timeout}"
        )
        violations += run_smoke(args.proxy, args.upstream, args.timeout)
    for violation in violations:
        print(f"FAIL: {violation}")
    if not violations:
        print("smoke OK")
    return 1 if violations else 0


if __name__ == "__main__":
    sys.exit(main())
