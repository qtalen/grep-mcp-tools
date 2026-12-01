"""B06 2.x：`--call-log` 开关与路径解析单测（TDD：先于实现）。"""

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


def test_default_off(tmp_path: Path, monkeypatch, capsys) -> None:
    captured = patch_run_proxy(monkeypatch)
    config = write_config(tmp_path)

    assert main_module.main(["--config", str(config)]) == 0

    assert captured["call_log"] is None
    assert "call log enabled" not in capsys.readouterr().err
    assert not (tmp_path / "call_log.jsonl").exists()


def test_flag_without_value_uses_default_path(tmp_path: Path, monkeypatch, capsys) -> None:
    captured = patch_run_proxy(monkeypatch)
    config = write_config(tmp_path)

    assert main_module.main(["--config", str(config), "--call-log"]) == 0

    call_log = captured["call_log"]
    assert call_log is not None
    assert Path(call_log.path) == tmp_path / "call_log.jsonl"
    assert "call log enabled" in capsys.readouterr().err


def test_relative_path_resolves_against_config_dir(tmp_path: Path, monkeypatch) -> None:
    captured = patch_run_proxy(monkeypatch)
    config_dir = tmp_path / "cfg"
    config = write_config(config_dir)
    monkeypatch.chdir(tmp_path)  # cwd 与 config 目录不同

    assert (
        main_module.main(["--config", str(config), "--call-log", "logs/call.jsonl"]) == 0
    )

    assert Path(captured["call_log"].path) == config_dir / "logs" / "call.jsonl"


def test_absolute_path_kept(tmp_path: Path, monkeypatch) -> None:
    captured = patch_run_proxy(monkeypatch)
    config = write_config(tmp_path)
    target = tmp_path / "abs" / "call.jsonl"

    assert main_module.main(["--config", str(config), "--call-log", str(target)]) == 0

    assert Path(captured["call_log"].path) == target


def test_startup_open_failure_exits_2(tmp_path: Path, monkeypatch, capsys) -> None:
    patch_run_proxy(monkeypatch)
    config = write_config(tmp_path)
    (tmp_path / "call_log.jsonl").mkdir()  # 目录不可作为日志文件打开

    code = main_module.main(["--config", str(config), "--call-log"])

    assert code == 2
    err = capsys.readouterr().err
    assert "call log error" in err
    assert "call_log.jsonl" in err
