"""下游 MCP 服务：三工具注册、invoke 路由、健康快照。

契约唯一来源：docs/design/architecture.md『稳定契约』与『健康通道』。
下游只暴露 search_mcp_tool / invoke_this_tool / check_mcp_status（D-01）。
"""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import json
import sys
import time
from contextvars import ContextVar
from dataclasses import asdict, replace
from pathlib import Path
from typing import Annotated, Any, Mapping, Protocol

from mcp import MCPError
from mcp.server import MCPServer
from mcp.server.lowlevel.server import NotificationOptions
from mcp.server.subscriptions import InMemorySubscriptionBus, ToolsListChanged
from mcp.types import CallToolResult, TextContent
from mcp_types import CLIENT_INFO_META_KEY, CONNECTION_CLOSED
from pydantic import Field

from grep_mcp_tools import __version__
from grep_mcp_tools.calllog import CALL_RESPONSE_LIMIT, CallLog
from grep_mcp_tools.config import Config
from grep_mcp_tools.feedback import (
    ACK_TEXT,
    FEEDBACK_INSTRUCTIONS,
    POINTER_TEXT,
    REPORT_ARGS_LIMIT,
    REPORT_DESCRIPTION,
    REPORT_PARAM_DESCRIPTIONS,
    REPORT_RESPONSE_LIMIT,
    REPORT_TOOL_NAME,
    CallEvent,
    compute_window,
    link_report,
    rejection_text,
    validate_report,
)
from grep_mcp_tools.health import HealthRegistry, emit_startup_summary, write_status_json
from grep_mcp_tools.index import (
    close_all,
    describe_error,
    handshake_all,
    load_live_tools,
)
from grep_mcp_tools.oauth import (
    LOGIN_WAIT_SECONDS,
    OAuthLoginCoordinator,
    OAuthLoginRequired,
    is_oauth_login_required,
    oauth_login_required_for,
    oauth_login_signal_for,
    set_oauth_lock_wait,
)
from grep_mcp_tools.search import (
    SearchContext,
    LiveServer,
    SearchResponse,
    _clip,
    render_search_description,
    roster_signature,
    search,
)

__all__ = ["ProxyServer", "run_proxy", "run_refresh_loop", "status_text"]

# 触发文案（静态部分）；服务清单随健康注册表动态注入（B02）。
SEARCH_TRIGGER_TEXT = (
    "Search the indexed tool catalog of all connected upstream MCP servers. "
    "Call this FIRST whenever the task might need a capability provided by an "
    "upstream service. Pass one or more keywords; multiple keywords must all match. "
    "If no tool matches all keywords, partial matches are returned ranked by how "
    "many matched. A connected service name works as a keyword too; including one "
    "scopes the search to that service. Results contain copy-ready targets for "
    "invoke_this_tool, parameter types, and [destructive] warnings."
)

INVOKE_DESCRIPTION = (
    "Invoke an upstream tool. Pass the exact target copied from search_mcp_tool "
    'results (format "server__tool") and a JSON object of arguments; arguments '
    "and results pass through to the upstream service unchanged. Do not "
    "improvise targets - copy them from search results."
)

STATUS_DESCRIPTION = (
    "Report upstream service health (snapshot, no probing). Do not call this "
    "during normal tasks; connected services are already listed in the "
    "search_mcp_tool description. Call this only when search_mcp_tool or "
    "invoke_this_tool returns an error, when a tool response or description "
    "explicitly tells you to run this, or when the user explicitly asks about "
    "upstream status. Lists each configured service as live with its tool "
    "count, or unreachable with the reason. When services are down, tell the "
    "user which ones and why."
)


class Upstream(Protocol):
    """ProxyServer 依赖的最小上游接口（真实实现 = index.UpstreamConnection）。"""

    client: object | None
    lock: asyncio.Lock
    instructions: str | None


def status_text(registry: HealthRegistry) -> str:
    """check_mcp_status 的响应文本（快照，不主动探测）。"""
    entries = registry.entries()
    if not entries:
        return "no upstream services configured"

    lines = ["Upstream services:"]
    dead = 0
    for entry in entries:
        if entry.state == "live":
            lines.append(f"- {entry.server}: live, {entry.tools} tool(s)")
        else:
            dead += 1
            lines.append(f"- {entry.server}: UNREACHABLE - {entry.reason}")
    if dead:
        lines.append("")
        lines.append(
            f"WARNING: {dead} upstream service(s) unavailable. Tell the user "
            "which services are down and why; their tools are not searchable "
            "or callable until the service recovers."
        )
    return "\n".join(lines)


def _proxy_error(message: str) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=message)], is_error=True)


# ---------- 调用日志（可选观测，默认关） ----------
#
# invoke() 在产生错误的代码分支处标注类别；包装层读取。用 contextvar 而非
# 实例属性：跨上游并发 invoke 的 await 交错会让实例属性串号（B06 design）。

_error_kind: ContextVar[str | None] = ContextVar("grep_mcp_tools_error_kind", default=None)


def _elapsed_ms(started: float) -> int:
    return int(round((time.perf_counter() - started) * 1000))


UPSTREAM_ERROR_DATA_LIMIT = 500  # data 摘要上限（Unicode 码点，D-35）


def _enrich_upstream_error(exc: MCPError) -> MCPError:
    """重抛同 code/data 的 MCPError，message 追加 code/data 摘要（最差宿主只见 message 也能自纠）。"""
    detail = f"code={exc.code}"
    if exc.data is not None:
        try:
            data_text = json.dumps(exc.data, ensure_ascii=False, default=str)
        except Exception:
            data_text = str(exc.data)
        detail += f", data={_clip(data_text, UPSTREAM_ERROR_DATA_LIMIT)}"
    return MCPError(exc.code, f"{exc.message} [upstream jsonrpc error: {detail}]", exc.data)


async def _maybe_await(value: Any) -> Any:
    """同步/异步 callable 统一（status_text 是同步纯函数）。"""
    if inspect.isawaitable(value):
        return await value
    return value


def _search_fields(response: SearchResponse) -> dict:
    return {
        "response": response.text,
        "is_error": False,
        "outcome": {"branch": response.kind, "hits": response.total_matches},
        "targets": [tool.target for tool in response.tools],
        # B10：拆词补充条目单列；开关关时由 _observe 剥掉，旧形状不变。
        "loose_targets": [tool.target for tool in response.loose_tools],
    }


def _invoke_fields(result: CallToolResult) -> dict:
    parts: list[str] = []
    for item in result.content or ():
        if getattr(item, "type", None) == "text":
            parts.append(str(getattr(item, "text", "")))
        else:
            parts.append(f"[{getattr(item, 'type', 'unknown')}]")
    return {"response": "\n".join(parts), "is_error": bool(result.is_error)}


def _status_fields(text: str) -> dict:
    return {"response": text, "is_error": False}


class _SessionCapture:
    """旧代线（initialize 握手）：middleware 捕获首个下游请求的 session。

    每个 inbound 请求/通知都经过 middleware（含 initialize），因此首个
    下游请求即可拿到 session 句柄，供签名变化时 send_tool_list_changed。
    """

    def __init__(self, call_log: CallLog | None = None) -> None:
        self.session = None
        self.call_log = call_log

    async def __call__(self, ctx, call_next):
        if self.session is None and getattr(ctx, "session", None) is not None:
            self.session = ctx.session
        if self.call_log is not None and getattr(ctx, "method", None) in {
            "initialize",
            "server/discover",
        }:
            await self.call_log.session(
                _session_protocol(ctx), _client_info(ctx), handshake=ctx.method
            )
        return await call_next(ctx)


def _client_info(ctx) -> dict | None:
    """握手 clientInfo：``{name, version}``；取不到返回 None（B10）。

    旧代 ``initialize`` 在 ``params.clientInfo``；新代 ``server/discover`` 在
    ``params._meta["io.modelcontextprotocol/clientInfo"]``。两者都在时以旧代为准。
    """
    params = getattr(ctx, "params", None)
    if not isinstance(params, Mapping):
        return None
    info = params.get("clientInfo")
    if not isinstance(info, Mapping):
        meta = params.get("_meta")
        info = meta.get(CLIENT_INFO_META_KEY) if isinstance(meta, Mapping) else None
    if not isinstance(info, Mapping):
        return None
    name = info.get("name")
    if not isinstance(name, str):
        return None
    version = info.get("version")
    return {"name": name, "version": version if isinstance(version, str) else None}


def _session_protocol(ctx) -> str | None:
    """握手协议版本：旧代 initialize 在 params；新代 discover 在 _meta。"""
    params = getattr(ctx, "params", None)
    if isinstance(params, Mapping):
        value = params.get("protocolVersion")
        if isinstance(value, str):
            return value
        meta = params.get("_meta")
        if isinstance(meta, Mapping):
            value = meta.get("io.modelcontextprotocol/protocolVersion")
            if isinstance(value, str):
                return value
    value = getattr(ctx, "protocol_version", None)
    return value if isinstance(value, str) else None


def _advertise_tools_list_changed(mcp: MCPServer) -> None:
    """能力位修正：initialize 声明 tools.listChanged=true。

    SDK 2.3.0 的 ``run_stdio_async`` 无参调用 ``create_initialization_options``
    → ``NotificationOptions`` 默认全 False → 能力位 false，严格按能力过滤
    的客户端可能不装通知 handler。MCPServer 只无参调用该工厂，wrap 强制
    ``tools_changed=True``（依赖私有属性，SDK 升级需复验——钉 mcp==2.3.0）。
    """
    lowlevel = mcp._lowlevel_server
    original = lowlevel.create_initialization_options

    def wrapped(*args, **kwargs):
        kwargs["notification_options"] = NotificationOptions(tools_changed=True)
        return original(*args, **kwargs)

    lowlevel.create_initialization_options = wrapped


class _FeedbackTracker:
    """``--feedback`` 开启时的进程内轮次状态（D-40）。

    只记录本轮切分需要的最小事实：调用事件、target 曾被哪些 search 展示。
    报告关闭一轮后由调用方清空已消费事件。写盘与喂入由调用方在同一把锁
    （``lock``）内完成，避免报告插进 seq 真空带。
    """

    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self.events: list[CallEvent] = []
        self.shown: dict[str, list[dict]] = {}
        self.in_flight = 0

    def begin_call(self) -> bool:
        """标记一个调用开始；返回开始时是否已有别的调用在飞（B11）。"""
        concurrent = self.in_flight > 0
        self.in_flight += 1
        return concurrent

    def end_call(self) -> None:
        if self.in_flight > 0:
            self.in_flight -= 1

    def record(self, event: CallEvent) -> None:
        self.events.append(event)

    def remember_shown(
        self, seq: int, targets: list[str], loose: set[str]
    ) -> None:
        for target in targets:
            self.shown.setdefault(target, []).append(
                {"seq": seq, "loose": target in loose}
            )

    def snapshot_shown(self, target: str) -> list[dict]:
        return [dict(item) for item in self.shown.get(target, ())]


class ProxyServer:
    """三工具的下游服务端；搜索/透传/健康快照的接线层。"""

    def __init__(
        self,
        config: Config,
        registry: HealthRegistry,
        connections: Mapping[str, Upstream],
        index_root: Path | None = None,
        call_log: CallLog | None = None,
        feedback: bool = False,
        login_coordinator: OAuthLoginCoordinator | None = None,
    ) -> None:
        self.config = config
        self.registry = registry
        self.connections: dict[str, Upstream] = dict(connections)
        self.index_root = Path(index_root) if index_root is not None else config.index_root()
        self.call_log = call_log
        self.feedback = bool(feedback) and call_log is not None
        self.login_coordinator = login_coordinator
        self._tracker = _FeedbackTracker() if self.feedback else None
        self._known_tools = self._load_known_tools()
        self._roster_signature = self._current_roster_signature()
        # list_changed 双线（D-25）：旧代 middleware 捕获 session；
        # 新代向注入的 SubscriptionBus publish（自建实例以持引用）。
        self.bus = InMemorySubscriptionBus()
        self._session_capture = _SessionCapture(self.call_log)
        self.mcp = MCPServer(
            "grep-mcp-tools",
            instructions=FEEDBACK_INSTRUCTIONS if self.feedback else None,
            middleware=[self._session_capture],
            subscriptions=self.bus,
        )
        _advertise_tools_list_changed(self.mcp)
        self._register_tools()

    # ---------- 工具注册 ----------

    def _register_tools(self) -> None:
        mcp = self.mcp
        self._register_search_tool(self._render_search_description())

        invoke_description = INVOKE_DESCRIPTION
        if self.feedback:
            invoke_description = f"{invoke_description}\n\n{POINTER_TEXT}"

        @mcp.tool(description=invoke_description)
        async def invoke_this_tool(target: str, params: dict | None = None):
            # 无返回注解：不发布 output schema，让 CallToolResult 原样透传
            # （spike A 实证：convert_result 对 CallToolResult 直接 return）。
            extra = (
                {"shown_by": self._tracker.snapshot_shown(target)}
                if self._tracker is not None
                else None
            )
            return await self._observe(
                "invoke_this_tool",
                {"target": target, "params": params},
                lambda: self.invoke(target, params),
                _invoke_fields,
                response_limit=CALL_RESPONSE_LIMIT,
                extra=extra,
                track=lambda seq, value, started_at, ended_at: self._tracker.record(
                    CallEvent(
                        seq=seq,
                        kind="invoke",
                        target=target,
                        started=started_at,
                        ended=ended_at,
                    )
                ),
            )

        @mcp.tool(description=STATUS_DESCRIPTION)
        async def check_mcp_status() -> str:
            return await self._observe(
                "check_mcp_status",
                {},
                lambda: status_text(self.registry),
                _status_fields,
                track=lambda seq, value, started_at, ended_at: self._tracker.record(
                    CallEvent(seq=seq, kind="status", started=started_at, ended=ended_at)
                ),
            )

        if self.feedback:
            self._register_report_tool()

    def _register_report_tool(self) -> None:
        """第四个工具（D-40）：签名全可选、不限类型，校验在 ``_handle_report``。"""

        @self.mcp.tool(description=REPORT_DESCRIPTION)
        async def report_mcp_usage(
            user_message: Annotated[Any, Field(description=REPORT_PARAM_DESCRIPTIONS["user_message"])] = None,
            intent: Annotated[Any, Field(description=REPORT_PARAM_DESCRIPTIONS["intent"])] = None,
            used_targets: Annotated[Any, Field(description=REPORT_PARAM_DESCRIPTIONS["used_targets"])] = None,
            outcome: Annotated[Any, Field(description=REPORT_PARAM_DESCRIPTIONS["outcome"])] = None,
            usefulness: Annotated[Any, Field(description=REPORT_PARAM_DESCRIPTIONS["usefulness"])] = None,
            tool_verdicts: Annotated[
                Any, Field(description=REPORT_PARAM_DESCRIPTIONS["tool_verdicts"])
            ] = None,
            friction: Annotated[Any, Field(description=REPORT_PARAM_DESCRIPTIONS["friction"])] = None,
            context: Annotated[Any, Field(description=REPORT_PARAM_DESCRIPTIONS["context"])] = None,
            issue_tags: Annotated[Any, Field(description=REPORT_PARAM_DESCRIPTIONS["issue_tags"])] = None,
            irrelevant_targets: Annotated[
                Any, Field(description=REPORT_PARAM_DESCRIPTIONS["irrelevant_targets"])
            ] = None,
            topic: Annotated[Any, Field(description=REPORT_PARAM_DESCRIPTIONS["topic"])] = None,
            is_followup: Annotated[Any, Field(description=REPORT_PARAM_DESCRIPTIONS["is_followup"])] = None,
            prev_round_verdict: Annotated[
                Any, Field(description=REPORT_PARAM_DESCRIPTIONS["prev_round_verdict"])
            ] = None,
            model: Annotated[Any, Field(description=REPORT_PARAM_DESCRIPTIONS["model"])] = None,
            notes: Annotated[Any, Field(description=REPORT_PARAM_DESCRIPTIONS["notes"])] = None,
        ) -> str:
            raw = {
                "user_message": user_message,
                "intent": intent,
                "used_targets": used_targets,
                "outcome": outcome,
                "usefulness": usefulness,
                "tool_verdicts": tool_verdicts,
                "friction": friction,
                "context": context,
                "issue_tags": issue_tags,
                "irrelevant_targets": irrelevant_targets,
                "topic": topic,
                "is_followup": is_followup,
                "prev_round_verdict": prev_round_verdict,
                "model": model,
                "notes": notes,
            }
            return await self._handle_report(
                # SDK 层面 None 无法区分“未传”与“显式 null”，统一按未传处理。
                {key: value for key, value in raw.items() if value is not None}
            )

    def _register_search_tool(self, description: str) -> None:
        """注册 search_mcp_tool（构造时与签名变化重注册共用一个入口）。

        ``--feedback`` 的指路句由 ``_render_search_description`` 以独立段落
        插在触发文案与清单之间；刷新重注册走同一入口，位置不会丢失（D-40）。
        """

        @self.mcp.tool(description=description)
        async def search_mcp_tool(keywords: list[str]) -> str:
            response = await self._observe(
                "search_mcp_tool",
                {"keywords": keywords},
                lambda: self._search_response(keywords),
                _search_fields,
                track=lambda seq, value, started_at, ended_at: self._track_search(
                    seq, value, started_at, ended_at
                ),
            )
            return response.text

    async def _search_response(self, keywords: list[str]) -> SearchResponse:
        """执行搜索；``--feedback`` 时在返回前给文本追加指路尾句。

        先追加再交给 ``_observe``，日志 ``response`` 因此与模型看到的逐字一致。
        ``search.py`` 保持纯函数，不感知开关（D-40 ③）。
        """
        response = await self.search(keywords)
        if not self.feedback:
            return response
        return replace(response, text=f"{response.text}\n\n{POINTER_TEXT}")

    def _track_search(
        self, seq: int, value: SearchResponse, started_at: float, ended_at: float
    ) -> None:
        self._tracker.record(
            CallEvent(seq=seq, kind="search", started=started_at, ended=ended_at)
        )
        if value is not None:
            self._tracker.remember_shown(
                seq,
                [tool.target for tool in value.tools],
                {tool.target for tool in value.loose_tools},
            )

    async def _handle_report(self, raw: dict) -> str:
        """报告入口：校验 → 核对窗口 → 落盘 → 返回确认/纠正文案（D-40）。"""
        tracker = self._tracker
        assert tracker is not None
        concurrent = tracker.begin_call()
        started = time.perf_counter()
        try:
            async with tracker.lock:
                window = compute_window(tracker.events)
                validation = validate_report(raw)
                if validation.report is None:
                    text = rejection_text(validation.issues)
                    await self.call_log.call(
                        tool=REPORT_TOOL_NAME,
                        args=raw,
                        duration_ms=_elapsed_ms(started),
                        response=text,
                        feedback={
                            "round_status": "invalid",
                            "issues": validation.issues,
                        },
                        args_limit=REPORT_ARGS_LIMIT,
                        response_limit=REPORT_RESPONSE_LIMIT,
                        concurrent=concurrent,
                    )
                    return text

                feedback_block = link_report(
                    window, validation.report, truncated=validation.truncated
                )
                await self.call_log.call(
                    tool=REPORT_TOOL_NAME,
                    args=validation.report,
                    duration_ms=_elapsed_ms(started),
                    response=ACK_TEXT,
                    feedback=feedback_block,
                    args_limit=REPORT_ARGS_LIMIT,
                    response_limit=REPORT_RESPONSE_LIMIT,
                    concurrent=concurrent,
                )
                if feedback_block["round_status"] == "reported":
                    # 本轮调用已消费：history 清空，后续调用重新累积（D-40）。
                    tracker.events.clear()
                return ACK_TEXT
        finally:
            tracker.end_call()

    async def _observe(
        self,
        tool: str,
        args: dict,
        call,
        extract,
        *,
        response_limit: int | None = None,
        extra: dict | None = None,
        track=None,
    ) -> Any:
        """观测包装：计时 → 调用 → 落一行 call → 原样返回/传播。

        关闭日志时零路径开销；异常路径先记录再原样抛出；invoke 的
        error_kind 由分支内 contextvar 标注，未标注一律归 internal。
        ``--feedback`` 开启时写盘与 tracker 喂入在同一把反馈锁内（D-40）。
        """
        if self.call_log is None:
            return await _maybe_await(call())

        started = time.perf_counter()
        started_at = time.time()
        tracker = self._tracker
        concurrent = tracker.begin_call() if tracker is not None else None
        if concurrent is not None:
            extra = {**(extra or {}), "concurrent": concurrent}
        token = _error_kind.set(None)
        try:
            value = await _maybe_await(call())
        except Exception as exc:
            kind = _error_kind.get() or "internal"
            await self._record_call(
                tool=tool,
                args=args,
                duration_ms=_elapsed_ms(started),
                started_at=started_at,
                response=str(exc),
                is_error=True,
                error_kind=kind,
                response_limit=response_limit,
                extra=extra,
                track=track,
                value=None,
            )
            raise
        else:
            fields = dict(extract(value))
            fields.setdefault("error_kind", _error_kind.get())
            if self._tracker is None:
                # 开关关：call 记录形状与 B06 一致 + instance（不写 loose_targets）。
                fields.pop("loose_targets", None)
            await self._record_call(
                tool=tool,
                args=args,
                duration_ms=_elapsed_ms(started),
                started_at=started_at,
                response_limit=response_limit,
                extra=extra,
                track=track,
                value=value,
                **fields,
            )
            return value
        finally:
            if tracker is not None:
                tracker.end_call()
            _error_kind.reset(token)

    async def _record_call(
        self,
        *,
        tool: str,
        args: Any,
        duration_ms: int,
        response: str,
        started_at: float | None = None,
        extra: dict | None = None,
        track=None,
        value: Any = None,
        **fields: Any,
    ) -> None:
        """写盘 +（开启反馈时）同锁喂入 tracker，避免报告插入 seq 真空带。"""
        tracker = self._tracker
        if tracker is None:
            await self.call_log.call(
                tool=tool,
                args=args,
                duration_ms=duration_ms,
                response=response,
                **(extra or {}),
                **fields,
            )
            return
        async with tracker.lock:
            seq = await self.call_log.call(
                tool=tool,
                args=args,
                duration_ms=duration_ms,
                response=response,
                **(extra or {}),
                **fields,
            )
            if seq is not None and track is not None and started_at is not None:
                track(seq, value, started_at, time.time())

    # ---------- description 注入面 ----------

    def _live_servers(self) -> list[LiveServer]:
        """live 服务清单 + 生效说明：config description 优先，instructions 兜底。

        config 不热加载，但上游重连后的 instructions 可能变化，故每次现取；
        config/connections 缺该服务时说明为 None（既有单测用空映射构造）。
        """
        servers: list[LiveServer] = []
        for live in self.registry.live_servers():
            entry = self.config.servers.get(live.name)
            description = entry.description if entry is not None else None
            if description is None:
                connection = self.connections.get(live.name)
                description = getattr(connection, "instructions", None)
            servers.append(
                LiveServer(
                    name=live.name,
                    tool_count=live.tool_count,
                    description=description,
                )
            )
        return servers

    def _render_search_description(self) -> str:
        return render_search_description(
            SEARCH_TRIGGER_TEXT,
            self._live_servers(),
            self.registry.unavailable_count(),
            self.config.settings.description_max_servers,
            pointer_text=POINTER_TEXT if self.feedback else None,
        )

    def _current_roster_signature(self) -> tuple:
        """description 文本的决定因素（重注册与通知的触发判据）。"""
        return roster_signature(
            self._live_servers(),
            self.registry.unavailable_count(),
            self.config.settings.description_max_servers,
        )

    # ---------- 搜索 ----------

    async def search(self, keywords: list[str]) -> SearchResponse:
        live = self._live_servers()
        tools = load_live_tools([server.name for server in live], self.index_root)
        context = SearchContext(
            tools=tuple(tools),
            live_servers=tuple(live),
            unavailable_count=self.registry.unavailable_count(),
            threshold=self.config.settings.threshold,
            fallback_sample_size=self.config.settings.fallback_sample_size,
        )
        return search(keywords, context)

    # ---------- 透传 ----------

    async def invoke(self, target: str, params: dict | None = None) -> CallToolResult:
        if "__" not in target:
            _error_kind.set("invalid_target")
            return _proxy_error(
                f"Proxy error: invalid target {target!r} - expected 'server__tool'. "
                "Copy an exact target from search_mcp_tool results."
            )
        server_name, tool_name = target.split("__", 1)
        if not server_name or not tool_name:
            _error_kind.set("invalid_target")
            return _proxy_error(
                f"Proxy error: invalid target {target!r} - expected 'server__tool'. "
                "Copy an exact target from search_mcp_tool results."
            )

        entry = self.config.servers.get(server_name)
        if entry is None:
            _error_kind.set("server_not_configured")
            return _proxy_error(
                f"Proxy error: server {server_name!r} is not configured. "
                "Copy an exact target from search_mcp_tool results."
            )

        # config 镜像：路由表恒含全部配置服务（不因启动失败缺席）；
        # 判死单条件 client is None，原因自健康注册表（自包含）。
        connection = self.connections[server_name]
        if connection.client is None:
            return self._unreachable_error(server_name)

        if tool_name not in self._known_tools.get(server_name, set()):
            _error_kind.set("tool_not_in_index")
            return _proxy_error(
                f"Proxy error: tool {tool_name!r} does not exist on server "
                f"{server_name!r}. Run search_mcp_tool to find the right target."
            )

        arguments = params if params is not None else {}
        try:
            async with connection.lock:  # 同一上游串行化，跨上游并发
                # 复检：排队等锁期间刷新轮可能已把该上游停成 None
                # （重握手窗口），此时同样报"不可达"而非 AttributeError。
                if connection.client is None:
                    return self._unreachable_error(server_name)
                return await self._call_upstream(
                    server_name, tool_name, arguments
                )
        except MCPError as exc:
            if str(exc.code) == str(CONNECTION_CLOSED):
                # 连接已死（进程退出/传输关闭）不是上游业务错误——
                # 注册表翻转前的窗口里报代理级错误自包含原因（下轮自愈）。
                _error_kind.set("connection_closed")
                return _proxy_error(
                    f"Proxy error: call to {target!r} failed: {describe_error(exc)}. "
                    "Run check_mcp_status if the service looks unhealthy."
                )
            _error_kind.set("upstream_error")
            raise _enrich_upstream_error(exc)
        except Exception as exc:  # 传输层故障 → 自包含的代理级错误
            reason = describe_error(exc)
            _error_kind.set("transport_failure")
            return _proxy_error(
                f"Proxy error: call to {target!r} failed: {reason}. "
                "Run check_mcp_status if the service looks unhealthy."
            )

    async def _call_with_oauth_signal(
        self,
        server_name: str,
        connection,
        tool_name: str,
        arguments: dict,
    ) -> CallToolResult:
        """调用上游；同时监听认证器的需要登录信号（SSE post_writer 会吞掉认证异常）。"""
        client = connection.client
        call_task = asyncio.create_task(client.call_tool(tool_name, arguments))  # type: ignore[union-attr]
        signal = oauth_login_signal_for(self.config.config_path, server_name)
        if signal is None:
            return await call_task
        waiter = asyncio.create_task(signal.wait())
        try:
            done, _ = await asyncio.wait(
                {call_task, waiter}, return_when=asyncio.FIRST_COMPLETED
            )
            if call_task in done:
                return call_task.result()
            call_task.cancel()
            with contextlib.suppress(BaseException):
                await call_task
            raise OAuthLoginRequired()
        finally:
            if not waiter.done():
                waiter.cancel()
            with contextlib.suppress(BaseException):
                await waiter
            if not call_task.done():
                call_task.cancel()
                with contextlib.suppress(BaseException):
                    await call_task

    async def _call_upstream(
        self, server_name: str, tool_name: str, arguments: dict
    ) -> CallToolResult:
        """调用上游；live OAuth 上游续期失败时挂起登录（≤180 秒）并重试一次。"""
        connection = self.connections[server_name]
        coordinator = self.login_coordinator
        window = coordinator.window_seconds if coordinator is not None else float(LOGIN_WAIT_SECONDS)
        set_oauth_lock_wait(self.config.config_path, server_name, window)
        loop = asyncio.get_running_loop()
        started = loop.time()
        try:
            return await self._call_with_oauth_signal(
                server_name, connection, tool_name, arguments
            )
        except Exception as exc:
            login_needed = is_oauth_login_required(exc) or oauth_login_required_for(
                self.config.config_path, server_name
            )
            if not login_needed:
                raise
            if coordinator is None:
                raise
            remaining = max(0.0, window - (loop.time() - started))
            login_task = coordinator.request_login(
                server_name, immediate=True, window_budget=remaining
            )
            if login_task is None:
                raise RuntimeError(
                    "OAuth login was not completed (previous attempt failed in this process)"
                ) from None
            if remaining <= 0:
                raise RuntimeError(
                    f"OAuth login was not completed within {window:g}s"
                ) from None
            done, _ = await asyncio.wait({login_task}, timeout=remaining)
            if not done:
                raise RuntimeError(
                    f"OAuth login was not completed within {window:g}s"
                ) from None
            ok = False
            try:
                ok = login_task.result() is True
            except Exception:
                ok = False
            if not ok:
                raise RuntimeError(
                    f"OAuth login was not completed within {window:g}s"
                ) from None
            if connection.client is None:
                raise RuntimeError("upstream unavailable after OAuth login")
            return await self._call_with_oauth_signal(
                server_name, connection, tool_name, arguments
            )

    async def _complete_oauth_login(self, server_name: str) -> None:
        """后台登录成功：重握手 → 写状态快照 → 刷新轮尾同步（roster/通知）。"""
        connection = self.connections.get(server_name)
        restart = getattr(connection, "restart", None)
        if restart is not None:
            await restart(
                self.config.settings.handshake_timeout, self.registry, self.index_root
            )
        write_status_json(self.registry, self.index_root)
        try:
            await self.sync_after_refresh()
        except Exception as exc:
            print(
                f"grep-mcp-tools: post-login sync failed: {describe_error(exc)}",
                file=sys.stderr,
            )

    def _unreachable_error(self, server_name: str) -> CallToolResult:
        """config 内但不可达：原因自注册表（自包含），与其他错误可区分。"""
        _error_kind.set("server_unreachable")
        health = self.registry.get(server_name)
        reason = health.reason if health is not None and health.reason else "not connected"
        return _proxy_error(
            f"Proxy error: server {server_name!r} is configured but unreachable "
            f"({reason}). Run check_mcp_status for details."
        )

    # ---------- 刷新轮尾同步 ----------

    async def sync_after_refresh(self) -> None:
        """轮尾同步块（由刷新循环调用）：校验表重建 + roster 签名 diff。

        ``_known_tools`` 每轮无条件重建（幂等读盘，换"校验表与索引永不
        脱节"的不变式）；description 仅在签名变化时重注册（remove 与
        重注册之间无 await——并发 tools/list 不得看到窗口期缺工具）；
        变化后经双线尽力通知（D-25）。

        签名在重注册**成功之后**才提交：重注册中途异常时签名保持旧值，
        下一轮强制重试，不让 ``search_mcp_tool`` 永久缺席。remove 对
        "工具不存在"容错（上次异常中断后重试的合法态）。
        """
        self._known_tools = self._load_known_tools()
        signature = self._current_roster_signature()
        if signature != self._roster_signature:
            # 原子段：remove → 重注册之间无 await
            try:
                self.mcp.remove_tool("search_mcp_tool")
            except Exception:
                pass  # 上次重试中断后的缺席态：继续注册即可
            self._register_search_tool(self._render_search_description())
            self._roster_signature = signature  # 成功后才提交
            await self._notify_list_changed()

    async def _notify_list_changed(self) -> None:
        """双线尽力通知：新代 bus publish；旧代 session 推送。两线各自隔离。"""
        try:
            await self.bus.publish(ToolsListChanged())  # 无 listener 时静默
        except Exception:
            pass  # 换自定义 bus（网络实现）时也不得阻断另一线
        session = self._session_capture.session
        if session is not None:
            try:
                await session.send_tool_list_changed()
            except Exception:
                pass  # 尽力而为：宿主不响应/会话已死不影响代理

    # ---------- 启动 ----------

    def _load_known_tools(self) -> dict[str, set[str]]:
        """启动快照：每个 live 服务的工具名集合（供 target 校验）。"""
        known: dict[str, set[str]] = {
            entry.server: set()
            for entry in self.registry.entries()
            if entry.state == "live"
        }
        live_names = list(known)
        for tool in load_live_tools(live_names, self.index_root):
            known.setdefault(tool.server, set()).add(tool.name)
        return known


async def run_proxy(
    config: Config, call_log: CallLog | None = None, feedback: bool = False
) -> None:
    """完整启动编排：急切握手 → 健康快照/摘要 → 下游 stdio 服务 → 逆序回收。

    启动握手轮同步 await（急切契约：应答 initialize 前索引落盘）；随后起
    刷新循环任务。退出时序（黄金纪律）：先 cancel 刷新任务并等待结束，
    再 close_all——防刷新重握手与 teardown 竞态留下孤儿 stdio 进程。
    """
    registry = HealthRegistry()
    connections = await handshake_all(config, registry)
    refresh_task: asyncio.Task | None = None
    coordinator: OAuthLoginCoordinator | None = None
    try:
        write_status_json(registry, config.index_root())
        if call_log is not None:
            # startup 自描述一行（append 模式下按进程分段）；只记 config 路径。
            call_log.startup(
                version=__version__,
                config_path=config.config_path,
                settings=asdict(config.settings),
                servers=registry.snapshot()["servers"],
                feedback=feedback,
            )
        emit_startup_summary(registry)
        proxy = ProxyServer(
            config, registry, connections, call_log=call_log, feedback=feedback
        )
        coordinator = OAuthLoginCoordinator(config, on_success=proxy._complete_oauth_login)
        proxy.login_coordinator = coordinator
        startup_logins = [
            name
            for name in config.servers
            if getattr(connections.get(name), "oauth_login_required", False)
        ]
        coordinator.enqueue_startup(startup_logins)
        refresh_task = asyncio.create_task(
            run_refresh_loop(proxy, config, registry, connections)
        )
        await proxy.mcp.run_stdio_async()
    finally:
        await _shutdown(refresh_task, connections.values(), coordinator)


async def _shutdown(
    refresh_task: asyncio.Task | None, connections, coordinator=None
) -> None:
    """退出时序：cancel 刷新 → 等待其结束 → 取消登录任务 → 逆序回收全部上游连接。"""
    if refresh_task is not None:
        refresh_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await refresh_task
    if coordinator is not None:
        await coordinator.close()
    await close_all(connections)


async def _refresh_round(proxy: "ProxyServer", config: Config, registry, connections) -> None:
    """一轮刷新：并发刷新全部上游 + 轮尾同步块（顺序固定）。

    轮内单上游异常不冒泡（每上游 refresh 自身 fail-soft）；轮尾三件事
    由轮级兜底包裹（见 run_refresh_loop）——写盘失败只记日志不杀循环。
    """
    index_root = config.index_root()
    timeout = config.settings.handshake_timeout
    await asyncio.gather(
        *(conn.refresh(timeout, registry, index_root) for conn in connections.values())
    )
    coordinator = getattr(proxy, "login_coordinator", None)
    if coordinator is not None:
        needing_login = [
            name
            for name in config.servers
            if connections.get(name) is not None
            and getattr(connections[name], "oauth_login_required", False)
        ]
        if needing_login:
            coordinator.enqueue_startup(needing_login)
    # 轮尾同步块：盘上状态 = 内存状态；校验表与索引永不脱节。
    # 两阶段各自兜底：一处失败（如 Windows 上 _status.json 被占用）只
    # 记一行 stderr，不连带跳过另一处——否则持续写盘失败会把
    # description 清单与 target 校验冻结在旧值，与 search/status 矛盾。
    try:
        write_status_json(registry, index_root)
    except Exception as exc:
        print(
            f"grep-mcp-tools: status snapshot write failed: {describe_error(exc)}",
            file=sys.stderr,
        )
    try:
        await proxy.sync_after_refresh()
    except Exception as exc:
        print(
            f"grep-mcp-tools: post-refresh sync failed: {describe_error(exc)}",
            file=sys.stderr,
        )


async def run_refresh_loop(proxy: "ProxyServer", config: Config, registry, connections) -> None:
    """定时刷新循环：轮与轮串行不重叠，慢轮顺延（固定频率语义）。

    实际轮间隔 = max(refresh_interval, 单轮耗时)——每轮按"开始时刻 +
    interval"对齐下一轮；轮级异常兜底：单轮任何异常（含轮尾写盘失败）
    只记一行 stderr，循环不死。
    """
    interval = config.settings.refresh_interval
    loop = asyncio.get_running_loop()
    while True:
        started = loop.time()
        try:
            await _refresh_round(proxy, config, registry, connections)
        except Exception as exc:  # 轮级兜底：刷新循环必须比单轮故障活得久
            print(
                f"grep-mcp-tools: refresh round failed: {describe_error(exc)}",
                file=sys.stderr,
            )
        await asyncio.sleep(max(0.0, interval - (loop.time() - started)))
