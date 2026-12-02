"""可选调用日志（B06/D-32）：append JSONL，默认关。

契约来源：docs/design/architecture.md『调用日志（可选观测，默认关）』与
openspec/changes/b06-call-log/specs/call-log/spec.md。

本模块只负责字段成形与落盘；开关、路径解析与挂点在 ``__main__`` / ``server``。
纪律：
- 启动期打开失败由调用方 fail-fast（不是本模块静默兜底）；
- 运行期写盘失败只记一行 stderr（去重），绝不影响工具调用（fail-soft）；
- config 内容永不入日志（startup 只记路径，vision 密钥边界）。
"""

from __future__ import annotations

import asyncio
import json
import os
import secrets
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, TextIO

__all__ = ["ARGS_LIMIT", "CALL_RESPONSE_LIMIT", "CallLog"]

# 截断上限（字符数）；*_chars 恒写截断前总长。
CALL_RESPONSE_LIMIT = 4000
ARGS_LIMIT = 8000


def _now() -> str:
    """ISO 8601，本地时区偏移，毫秒精度。"""
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def _new_instance() -> str:
    """每次打开日志一个实例号：pid + 本地启动时刻 + 6 位随机后缀。"""
    stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    return f"{os.getpid()}-{stamp}-{secrets.token_hex(3)}"


class CallLog:
    """一个 append JSONL 文件的写入器（进程内 seq 单调）。"""

    def __init__(
        self, path: Path, handle: TextIO, instance: str | None = None
    ) -> None:
        self.path = Path(path)
        self._handle = handle
        self._lock = asyncio.Lock()
        self._seq = 0
        self._write_failures = 0
        self.instance = instance or _new_instance()

    @classmethod
    def open(cls, path: str | Path) -> "CallLog":
        """打开（必要时创建父目录）；失败抛 OSError，由调用方 fail-fast。"""
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        handle = target.open("a", encoding="utf-8", newline="\n")
        return cls(target, handle)

    def close(self) -> None:
        try:
            self._handle.close()
        except Exception:
            pass

    # ---------- 内部 ----------

    def _next_seq(self) -> int:
        seq = self._seq
        self._seq += 1
        return seq

    def _note_failure(self, exc: Exception) -> None:
        self._write_failures += 1
        if self._write_failures == 1:
            print(
                f"grep-mcp-tools: call log write failed: {exc}",
                file=sys.stderr,
            )

    def _emit(self, payload: dict) -> None:
        """写一行；任何失败都不冒泡（fail-soft），首次失败记一行 stderr。"""
        try:
            self._handle.write(json.dumps(payload, ensure_ascii=False) + "\n")
            self._handle.flush()
        except Exception as exc:
            self._note_failure(exc)

    # ---------- 三类记录 ----------

    def startup(
        self,
        *,
        version: str,
        config_path: str | Path,
        settings: dict,
        servers: dict,
        feedback: bool = False,
    ) -> None:
        """进程启动一行；只记 config 路径，不记 config 内容。"""
        self._emit(
            {
                "seq": self._next_seq(),
                "kind": "startup",
                "ts": _now(),
                "instance": self.instance,
                "version": version,
                "pid": os.getpid(),
                "config_path": str(config_path),
                "settings": settings,
                "servers": servers,
                "feedback": bool(feedback),  # 恒写：日志自描述（B10）
            }
        )

    async def session(
        self,
        protocol: str | None,
        client: dict | None = None,
        handshake: str | None = None,
    ) -> None:
        """下游握手一行（会话分段）；client/handshake 取不到也写键（B10）。"""
        async with self._lock:
            payload = {
                "seq": self._next_seq(),
                "kind": "session",
                "ts": _now(),
                "instance": self.instance,
                "protocol": protocol,
                "client": client,
                "handshake": handshake,
            }
            self._emit(payload)

    async def call(
        self,
        *,
        tool: str,
        args: Any,
        duration_ms: int,
        response: str,
        is_error: bool = False,
        error_kind: str | None = None,
        outcome: dict | None = None,
        targets: list[str] | None = None,
        response_limit: int | None = None,
        args_limit: int | None = None,
        loose_targets: list[str] | None = None,
        shown_by: list[dict] | None = None,
        feedback: dict | None = None,
        concurrent: bool | None = None,
    ) -> int | None:
        """一次工具调用一行，返回写入的 ``seq``（序列化失败时 None）。

        ``response_limit=None`` 记全文（search/status）；invoke 传 4000。
        ``args`` 序列化后超过 ``args_limit`` 只截断日志侧，``args_chars`` 恒记总长。
        ``loose_targets`` / ``shown_by`` / ``feedback`` / ``concurrent`` 仅在传入时写（B10/B11）。
        """
        limit = ARGS_LIMIT if args_limit is None else int(args_limit)
        response_text = "" if response is None else str(response)
        response_chars = len(response_text)

        async with self._lock:
            try:
                serialized = json.dumps(args, ensure_ascii=False, default=str)
                args_chars = len(serialized)
                seq = self._next_seq()
                record: dict[str, Any] = {
                    "seq": seq,
                    "kind": "call",
                    "ts": _now(),
                    "instance": self.instance,
                    "tool": tool,
                    "args": args if args_chars <= limit else serialized[:limit],
                    "args_chars": args_chars,
                    "duration_ms": int(duration_ms),
                    "is_error": bool(is_error),
                    "error_kind": error_kind,
                    "response_chars": response_chars,
                    "response": (
                        response_text
                        if response_limit is None
                        else response_text[:response_limit]
                    ),
                }
                if outcome is not None:
                    record["outcome"] = outcome
                if targets is not None:
                    record["targets"] = targets
                if loose_targets is not None:
                    record["loose_targets"] = loose_targets
                if shown_by is not None:
                    record["shown_by"] = shown_by
                if feedback is not None:
                    record["feedback"] = feedback
                if concurrent is not None:
                    record["concurrent"] = bool(concurrent)
            except Exception as exc:  # 序列化失败同样 fail-soft，绝不伤调用
                self._note_failure(exc)
                return None
            self._emit(record)
            return seq
