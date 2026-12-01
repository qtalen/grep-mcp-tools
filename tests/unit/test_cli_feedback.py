"""B10 `--feedback` 开关与隐含日志单测（TDD：先于实现）。"""

from __future__ import annotations

import json
from pathlib import Path

import grep_mcp_tools.__main__ as main_module


def write_config(directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    config = directory / "config.json"
    config.write_text(json.dumps({"mcpServers": {}}), encoding="utf-8")
    return config


def patch_run_proxy(monkeypatch) -> dict:
    captured: dict = {}

    async def fake_run_proxy(config, call_log=None, feedback=False):
        captured["config"] = config
        captured["call_log"] = call_log
        captured["feedback"] = feedback

    monkeypatch.setattr(main_module, "run_proxy", fake_run_proxy)
    return captured


def test_feedback_alone_implies_default_log(tmp_path: Path, monkeypatch, capsys) -> None:
    captured = patch_run_proxy(monkeypatch)

    assert main_module.main(["--config", str(write_config(tmp_path)), "--feedback"]) == 0

    assert captured["feedback"] is True
    assert captured["call_log"] is not None
    assert (tmp_path / "call_log.jsonl").exists()
    err = capsys.readouterr().err
    assert "feedback enabled: report_mcp_usage" in err
    assert err.index("call log enabled") < err.index("feedback enabled")


def test_feedback_keeps_explicit_log_path(tmp_path: Path, monkeypatch, capsys) -> None:
    captured = patch_run_proxy(monkeypatch)

    assert (
        main_module.main(
            [
                "--config",
                str(write_config(tmp_path)),
                "--feedback",
                "--call-log",
                "logs/call.jsonl",
            ]
        )
        == 0
    )

    assert captured["feedback"] is True
    assert captured["call_log"].path == tmp_path / "logs" / "call.jsonl"
    assert not (tmp_path / "call_log.jsonl").exists()


def test_call_log_alone_keeps_feedback_off(tmp_path: Path, monkeypatch) -> None:
    captured = patch_run_proxy(monkeypatch)

    assert main_module.main(["--config", str(write_config(tmp_path)), "--call-log"]) == 0

    assert captured["feedback"] is False
    assert captured["call_log"] is not None


def test_no_flags_creates_nothing(tmp_path: Path, monkeypatch, capsys) -> None:
    captured = patch_run_proxy(monkeypatch)

    assert main_module.main(["--config", str(write_config(tmp_path))]) == 0

    assert captured["feedback"] is False
    assert captured["call_log"] is None
    assert not (tmp_path / "call_log.jsonl").exists()
    assert "feedback enabled" not in capsys.readouterr().err
