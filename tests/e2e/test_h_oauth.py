"""B14 e2e：OAuth 上游自动登录、续期、重登录与静态 Authorization 隔离。

预算口径：OAuth e2e 新增代理进程启动合计 2 次（场景组 1 与 2 各 1 次），
共用同一假 OAuth 上游进程。
"""

from __future__ import annotations

import json
import os
import socket
import sys
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx2
import pytest

from tests.e2e.harness import (
    ProxyProcess,
    RawSession,
    pick_ports,
    spawn_demo,
    wait_port_accepts,
    wait_until,
    write_config,
)

STATIC_TOKEN = "static-e2e"


def make_noop_browser(tmp_path: Path) -> str:
    """返回一个不弹窗、立即成功退出的浏览器命令（标准库 webbrowser 识别 BROWSER）。"""
    if os.name == "nt":
        script = tmp_path / "noop_browser.cmd"
        script.write_text("@exit 0\r\n", encoding="ascii")
    else:
        script = tmp_path / "noop_browser.sh"
        script.write_text("#!/bin/sh\nexit 0\n", encoding="ascii")
        script.chmod(0o755)
    return str(script)


def control(base: str, path: str, body: dict | None = None) -> dict:
    with httpx2.Client(timeout=5.0) as client:
        if body is None:
            resp = client.get(f"{base}{path}")
        else:
            resp = client.post(f"{base}{path}", json=body)
        resp.raise_for_status()
        return resp.json()


def parse_login_url(line: str) -> str:
    marker = "OAuth login required: "
    assert marker in line, line
    return line.split(marker, 1)[1].strip()


def complete_callback(login_url: str) -> None:
    with httpx2.Client(follow_redirects=False, timeout=10.0) as client:
        authorize = client.get(login_url)
        assert authorize.status_code == 302, authorize.text
        callback = client.get(authorize.headers["location"])
        assert callback.status_code == 200
        assert "OAuth login received" in callback.text


def wait_status_contains(session: RawSession, needle: str, deadline: float = 20.0) -> str:
    def probe() -> str | None:
        text = session.call_tool_text("check_mcp_status")
        return text if needle in text else None

    return wait_until(probe, deadline=deadline)


def token_file(root: Path, server: str) -> Path:
    return root / "oauth_tokens" / f"{server}.json"


def read_token_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def invoke_and_complete_login(
    proxy: ProxyProcess,
    session: RawSession,
    server: str,
    target: str,
    params: dict,
    stderr_start: int,
) -> str:
    box: dict[str, object] = {}

    def run_invoke() -> None:
        try:
            box["text"] = session.call_tool_text(
                "invoke_this_tool",
                {"target": target, "params": params},
                timeout=40,
            )
        except BaseException as exc:  # noqa: BLE001 - 回传线程失败
            box["error"] = exc

    thread = threading.Thread(target=run_invoke, daemon=True)
    thread.start()
    line = proxy.wait_stderr(
        f"{server}: OAuth login required:", deadline=20.0, start=stderr_start
    )
    complete_callback(parse_login_url(line))
    thread.join(timeout=40)
    assert not thread.is_alive(), "invoke did not finish after callback"
    if "error" in box:
        raise box["error"]  # type: ignore[misc]
    return str(box["text"])


def test_oauth_login_refresh_relogin_and_static_isolation(tmp_path: Path) -> None:
    port = pick_ports(1)[0]
    fake = spawn_demo("oauth_upstream.py", port)
    base = f"http://127.0.0.1:{port}"
    proxy1: ProxyProcess | None = None
    session1: RawSession | None = None
    proxy2: ProxyProcess | None = None
    session2: RawSession | None = None
    try:
        browser = make_noop_browser(tmp_path)
        env = {"BROWSER": browser}
        config_root = tmp_path / "cfg"
        servers = {
            "fake_oauth": {"url": f"{base}/mcp"},
            "hr": {
                "command": sys.executable,
                "args": [str(Path(__file__).resolve().parent / "demo_servers" / "hr.py")],
            },
        }
        settings = {"handshake_timeout": 15, "refresh_interval": 600}
        config_path = write_config(config_root, servers, settings)
        token_path = token_file(config_root, "fake_oauth")

        # ---------- 场景组 1：代理进程启动 #1 ----------
        proxy1 = ProxyProcess(config_path, env=env).start()
        session1 = RawSession(proxy1).open()

        # 未登录启动：stderr 有带服务名的登录链接；/register 0 次；保持 unreachable 不阻塞
        link_line = proxy1.wait_stderr(
            "fake_oauth: OAuth login required:", deadline=20.0
        )
        login_url = parse_login_url(link_line)
        assert "/authorize?" in login_url
        assert "code_challenge_method=S256" in login_url
        # 握手阶段不登记（单测断言 0 次）；后台登录准备恰好登记一次后再给出链接
        assert control(base, "/_control/state")["register_count"] == 1
        assert not token_path.exists()
        status_before = wait_status_contains(session1, "fake_oauth: UNREACHABLE")
        assert "OAuth login required" in status_before
        assert "hr: live" in status_before

        # 触发回调完成登录 → /register 恰 1 次、自动 live、索引落盘、可搜可调
        complete_callback(login_url)
        wait_until(
            lambda: proxy1.stderr_text().find("fake_oauth: OAuth login succeeded") >= 0,
            deadline=20.0,
        )
        wait_status_contains(session1, "fake_oauth: live")
        state = control(base, "/_control/state")
        assert state["register_count"] == 1
        assert token_path.exists()
        index_path = config_root / "tools_index" / "fake_oauth.jsonl"
        assert index_path.exists()
        index_text = index_path.read_text(encoding="utf-8")
        assert '"name":"ping"' in index_text
        assert '"name":"echo"' in index_text
        search_text = session1.call_tool_text(
            "search_mcp_tool", {"keywords": ["echo"]}
        )
        assert "fake_oauth__echo" in search_text
        invoked = session1.call_tool_text(
            "invoke_this_tool",
            {"target": "fake_oauth__echo", "params": {"text": "one"}},
        )
        assert invoked == "echo:one"

        rec1 = read_token_json(token_path)
        access1 = rec1["tokens"]["access_token"]
        assert access1 not in proxy1.stderr_text()
        assert "Authorization" not in proxy1.stderr_text()
        assert session1.unparsed_lines == []
        status_json_text = (
            config_root / "tools_index" / "_status.json"
        ).read_text(encoding="utf-8")
        assert access1 not in status_json_text
        assert access1 not in index_text

        # 令 access 被拒且 refresh 被拒 4xx → invoke 触发重登录，第二次回调成功
        control(base, "/_control/revoke_access", {"token": access1})
        control(base, "/_control/refresh_status", {"status": 400})
        stderr_mark = len(proxy1.stderr_lines)
        invoked2 = invoke_and_complete_login(
            proxy1,
            session1,
            "fake_oauth",
            "fake_oauth__echo",
            {"text": "relogin"},
            stderr_mark,
        )
        assert invoked2 == "echo:relogin"
        rec2 = read_token_json(token_path)
        access2 = rec2["tokens"]["access_token"]
        assert access2 != access1
        state = control(base, "/_control/state")
        assert state["register_count"] == 2
        assert state["code_exchange_count"] == 2
        # 无重复弹窗：整个场景组只出现两行登录链接（首次 + 重登录）
        login_lines = [
            line
            for line in proxy1.stderr_lines
            if "fake_oauth: OAuth login required:" in line
        ]
        assert len(login_lines) == 2
        assert access2 not in proxy1.stderr_text()
        assert "Authorization" not in proxy1.stderr_text()
        assert "Traceback" not in proxy1.stderr_text()
        assert "never retrieved" not in proxy1.stderr_text()
        assert session1.unparsed_lines == []

        # V10：等待登录中关闭 stdio 必须快速退出、关闭回调监听（不等 180 秒窗口）
        control(base, "/_control/revoke_access", {"token": access2})
        third_mark = len(proxy1.stderr_lines)

        def pending_invoke() -> None:
            try:
                session1.call_tool_text(
                    "invoke_this_tool",
                    {"target": "fake_oauth__echo", "params": {"text": "pending"}},
                    timeout=30,
                )
            except BaseException:
                pass

        pending_thread = threading.Thread(target=pending_invoke, daemon=True)
        pending_thread.start()
        third_line = proxy1.wait_stderr(
            "fake_oauth: OAuth login required:", deadline=20.0, start=third_mark
        )
        third_url = parse_login_url(third_line)
        redirect = parse_qs(urlparse(third_url).query)["redirect_uri"][0]
        callback_port = urlparse(redirect).port
        assert callback_port is not None
        proxy1.close_stdin()
        exit_started = time.perf_counter()
        exit_code = proxy1.wait_exit(timeout=8.0)
        exit_elapsed = time.perf_counter() - exit_started
        assert exit_code == 0, f"proxy exit code={exit_code}"
        assert exit_elapsed < 8.0, f"exit took {exit_elapsed:.2f}s"
        with pytest.raises(OSError):
            with socket.create_connection(("127.0.0.1", callback_port), timeout=1.0):
                pass
        session1.close()
        proxy1.stop()
        session1 = None
        proxy1 = None

        # ---------- 场景组 2：代理进程启动 #2（同一 config/假服务进程） ----------
        # access/refresh 状态：认 refresh、拒旧 access；token 文件 expires_at 改为已过期
        control(base, "/_control/refresh_status", {"status": None})
        control(base, "/_control/revoke_access", {"token": access2})
        rec2["expires_at"] = time.time() - 60
        token_path.write_text(json.dumps(rec2), encoding="utf-8")
        state_before = control(base, "/_control/state")
        # 场景组 1 末的第三次登录准备重新登记过一次客户端；场景组 2 不得再新增
        assert state_before["register_count"] == 3

        servers2 = dict(servers)
        servers2["static_svc"] = {
            "url": f"{base}/static/mcp",
            "headers": {"Authorization": f"Bearer {STATIC_TOKEN}"},
        }
        write_config(config_root, servers2, settings)

        proxy2 = ProxyProcess(config_path, env=env).start()
        session2 = RawSession(proxy2).open()
        wait_status_contains(session2, "fake_oauth: live")
        assert "static_svc: live" in session2.call_tool_text("check_mcp_status")
        # 不弹登录：stderr 无登录链接；/register 零新增；refresh 恰增加 1 次
        wait_until(
            lambda: control(base, "/_control/state")["refresh_count"]
            >= state_before["refresh_count"] + 1,
            deadline=20.0,
        )
        state_after = control(base, "/_control/state")
        assert state_after["register_count"] == 3
        assert "OAuth login required" not in proxy2.stderr_text()
        assert "static_svc: OAuth login required" not in proxy2.stderr_text()
        assert "static_svc" not in proxy2.stderr_text()
        assert not token_file(config_root, "static_svc").exists()
        rec3 = read_token_json(token_path)
        assert rec3["tokens"]["access_token"] != access2
        assert rec3["expires_at"] is not None and rec3["expires_at"] > time.time()
        # 静态 Authorization 上游与 OAuth 上游都可搜可调
        search_text = session2.call_tool_text(
            "search_mcp_tool", {"keywords": ["echo"]}
        )
        assert "fake_oauth__echo" in search_text
        assert "static_svc__echo" in search_text
        assert (
            session2.call_tool_text(
                "invoke_this_tool",
                {"target": "fake_oauth__echo", "params": {"text": "after-restart"}},
            )
            == "echo:after-restart"
        )
        assert (
            session2.call_tool_text(
                "invoke_this_tool",
                {"target": "static_svc__echo", "params": {"text": "static"}},
            )
            == "echo:static"
        )
        assert session2.unparsed_lines == []
        assert rec3["tokens"]["access_token"] not in proxy2.stderr_text()
        assert "Traceback" not in proxy2.stderr_text()
        assert "never retrieved" not in proxy2.stderr_text()
    finally:
        if session1 is not None:
            session1.close()
        if proxy1 is not None:
            proxy1.stop()
        if session2 is not None:
            session2.close()
        if proxy2 is not None:
            proxy2.stop()
        fake.stop()
