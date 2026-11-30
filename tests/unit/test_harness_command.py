"""B05 3.1 harness 命令前缀、initialize 超时透传；冒烟脚本 CLI 解析与路径解析。

冒烟脚本要用「安装后的包」（console script / uvx）拉起代理，harness 现状写死
``sys.executable -m grep_mcp_tools``；冷缓存首次 uvx 要下载安装依赖，默认 30s 会假失败。
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest

from tests.e2e import harness
from tests.e2e.harness import ProxyProcess, RawSession


class _FakeStream:
    def readline(self) -> bytes:
        return b""

    def write(self, data: bytes) -> int:
        return len(data)

    def flush(self) -> None:
        return None

    def close(self) -> None:
        return None


class _FakeProc:
    """Popen 替身：stderr/stdout 立即 EOF（读者线程马上结束），视为已退出。"""

    def __init__(self) -> None:
        self.stderr = _FakeStream()
        self.stdout = _FakeStream()
        self.stdin = _FakeStream()
        self.returncode = 0

    def poll(self) -> int:
        return 0

    def wait(self, timeout: float | None = None) -> int:
        return 0

    def terminate(self) -> None:
        return None

    def kill(self) -> None:
        return None


def _capture_popen(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    calls: list[list[str]] = []

    def fake_popen(argv: list[str], **kwargs: object) -> _FakeProc:
        calls.append(list(argv))
        return _FakeProc()

    monkeypatch.setattr(harness.subprocess, "Popen", fake_popen)
    return calls


# ---- (a)(b) ProxyProcess 命令前缀 ----


def test_command_prefix_replaces_python_m(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _capture_popen(monkeypatch)
    config = tmp_path / "config.json"
    proxy = ProxyProcess(
        config,
        command=["C:/tools/uvx", "--from", "C:/wheels/x.whl", "grep-mcp-tools"],
        extra_args=["--call-log"],
    )
    try:
        proxy.start()
    finally:
        proxy.stop()
    assert calls == [
        [
            "C:/tools/uvx",
            "--from",
            "C:/wheels/x.whl",
            "grep-mcp-tools",
            "--config",
            str(config),
            "--call-log",
        ]
    ]


def test_default_command_is_unchanged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _capture_popen(monkeypatch)
    config = tmp_path / "config.json"
    proxy = ProxyProcess(config)
    try:
        proxy.start()
    finally:
        proxy.stop()
    assert calls == [[sys.executable, "-m", "grep_mcp_tools", "--config", str(config)]]


# ---- (c) RawSession.open 超时透传 ----


def _session_with_fake_proxy(monkeypatch: pytest.MonkeyPatch) -> tuple[RawSession, list[tuple[str, float]]]:
    proxy = ProxyProcess(Path("config.json"))
    proxy.proc = _FakeProc()  # type: ignore[assignment]
    session = RawSession(proxy)
    seen: list[tuple[str, float]] = []

    def fake_request(method: str, params: dict | None = None, timeout: float = 30.0) -> dict:
        seen.append((method, timeout))
        return {}

    monkeypatch.setattr(session, "request", fake_request)
    return session, seen


def test_open_passes_timeout_to_initialize(monkeypatch: pytest.MonkeyPatch) -> None:
    session, seen = _session_with_fake_proxy(monkeypatch)
    session.open(timeout=7.5)
    session.close()
    assert seen == [("initialize", 7.5)]


def test_open_keeps_default_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    session, seen = _session_with_fake_proxy(monkeypatch)
    session.open()
    session.close()
    assert seen == [("initialize", 30.0)]


def test_wait_stderr_fails_fast_when_process_exited() -> None:
    """代理一启动就退出时不得干等满 deadline。"""
    proxy = ProxyProcess(Path("config.json"))
    proxy.proc = _FakeProc()  # type: ignore[assignment]
    started = time.monotonic()
    with pytest.raises(TimeoutError, match="exited"):
        proxy.wait_stderr("upstreams connected", deadline=30.0)
    assert time.monotonic() - started < 2.0


# ---- (d) 冒烟脚本 CLI：可重复参数的解析形态与路径解析 ----


def test_cli_proxy_tokens_append() -> None:
    from tests.release.smoke import build_parser

    args = build_parser().parse_args(["--proxy", "uvx", "--proxy", "grep-mcp-tools@0.1.0"])
    assert args.proxy == ["uvx", "grep-mcp-tools@0.1.0"]
    assert args.upstream is None
    assert args.timeout == 180


def test_cli_single_dash_token_parses() -> None:
    from tests.release.smoke import build_parser

    assert build_parser().parse_args(["--proxy=-m"]).proxy == ["-m"]


def test_cli_option_like_token_needs_equals_form() -> None:
    """`-` 开头的值会被 argparse 当成选项名；唯一可靠的写法是 `--proxy=<value>`。"""
    from tests.release.smoke import build_parser

    args = build_parser().parse_args(["--proxy", "uvx", "--proxy=--from", "--proxy", "x.whl"])
    assert args.proxy == ["uvx", "--from", "x.whl"]
    with pytest.raises(SystemExit):
        build_parser().parse_args(["--proxy", "--from"])
    with pytest.raises(SystemExit):
        build_parser().parse_args(["--proxy", "-m"])


def test_cli_dist_only() -> None:
    from tests.release.smoke import build_parser

    args = build_parser().parse_args(["--dist", "dist"])
    assert args.dist == "dist"
    assert args.proxy is None


def test_resolve_tokens_makes_existing_paths_absolute(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.release.smoke import resolve_tokens

    monkeypatch.chdir(tmp_path)
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "x.whl").write_bytes(b"PK")
    tokens = ["uvx", "d/x.whl", "--from", "grep-mcp-tools"]
    assert resolve_tokens(tokens) == [
        "uvx",
        os.path.abspath(tmp_path / "d" / "x.whl"),
        "--from",
        "grep-mcp-tools",
    ]


def test_resolve_tokens_does_not_follow_symlinks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Linux 上 venv 的 bin/python 是指向基础解释器的链接；解析链接会让 venv 失效。"""
    from tests.release.smoke import resolve_tokens

    monkeypatch.chdir(tmp_path)
    target = tmp_path / "base_python"
    target.write_bytes(b"")
    link = tmp_path / "venv_python"
    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are not available on this platform")
    assert resolve_tokens(["venv_python"]) == [str(link)]
