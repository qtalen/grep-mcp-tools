"""Entry point for the grep-mcp-tools proxy server."""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from grep_mcp_tools.calllog import CallLog
from grep_mcp_tools.config import ConfigError, load_config
from grep_mcp_tools.server import run_proxy


def _resolve_call_log_path(raw: str, config_path: Path) -> Path:
    """`--call-log` 无值 → config 同目录 call_log.jsonl；相对路径按 config 目录解析。"""
    if raw == "":
        return config_path.parent / "call_log.jsonl"
    path = Path(raw)
    if not path.is_absolute():
        path = config_path.parent / path
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="grep-mcp-tools",
        description="Proxy-layer MCP server: search/invoke/status over indexed upstream tools.",
    )
    parser.add_argument(
        "--config",
        required=True,
        help="Path to the JSON config file (mcpServers + optional settings).",
    )
    parser.add_argument(
        "--call-log",
        nargs="?",
        const="",
        default=None,
        metavar="PATH",
        help=(
            "Enable the optional per-call JSONL log (default: off). "
            "Without PATH, writes <config dir>/call_log.jsonl."
        ),
    )
    parser.add_argument(
        "--feedback",
        action="store_true",
        help=(
            "Enable round feedback: implies --call-log and registers the "
            "report_mcp_usage tool (default: off; test/diagnostic only, the log "
            "contains raw user messages)."
        ),
    )
    args = parser.parse_args(argv)

    try:
        config = load_config(args.config)
    except ConfigError as exc:
        print(f"grep-mcp-tools: config error: {exc}", file=sys.stderr)
        return 2

    call_log: CallLog | None = None
    raw_log_path = args.call_log
    if raw_log_path is None and args.feedback:
        raw_log_path = ""  # --feedback 隐含开启日志，走缺省路径
    if raw_log_path is not None:
        path = _resolve_call_log_path(raw_log_path, config.config_path)
        try:
            call_log = CallLog.open(path)
        except OSError as exc:
            # 与 config 错误同级：以为在记实际没记是最坏的测试故障。
            print(f"grep-mcp-tools: call log error: {exc}", file=sys.stderr)
            return 2
        print(f"call log enabled: {path}", file=sys.stderr)

    if args.feedback:
        print("feedback enabled: report_mcp_usage", file=sys.stderr)

    try:
        asyncio.run(run_proxy(config, call_log, feedback=args.feedback))
    finally:
        if call_log is not None:
            call_log.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
