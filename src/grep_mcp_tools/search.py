"""读路径语义机：``search_mcp_tool`` 的纯函数实现（无 IO、无状态）。

契约唯一来源：docs/design/architecture.md『读路径』与『稳定契约』。
本模块只消费调用方喂入的索引行（调用方负责陈旧索引隔离：只喂本轮
握手成功服务的行）与 live 服务清单。
"""

from __future__ import annotations

import json
from dataclasses import dataclass

__all__ = [
    "IndexedTool",
    "LiveServer",
    "SearchContext",
    "SearchResponse",
    "render_search_description",
    "roster_signature",
    "search",
]


@dataclass(frozen=True)
class IndexedTool:
    """一行索引（raw_line 即 JSONL 原文，匹配域就是它）。"""

    server: str
    name: str
    title: str | None
    description: str | None
    input_schema: dict | None
    annotations: dict | None
    raw_line: str
    line_no: int

    @property
    def target(self) -> str:
        return f"{self.server}__{self.name}"

    @property
    def is_destructive(self) -> bool:
        annotations = self.annotations or {}
        return bool(
            annotations.get("destructiveHint") or annotations.get("destructive_hint")
        )


@dataclass(frozen=True)
class LiveServer:
    name: str
    tool_count: int
    description: str | None = None


SERVICE_DESCRIPTION_MAX_CHARS = 500


def _service_description_text(text: str | None) -> str | None:
    """服务级说明归一化：折叠单行、空值归 None、按码点截断到总长 500。

    渲染与签名必须共用本函数——签名是 description 文本的决定因素。
    """

    if not isinstance(text, str):
        return None
    normalized = " ".join(text.split())
    if not normalized:
        return None
    if len(normalized) > SERVICE_DESCRIPTION_MAX_CHARS:
        return normalized[: SERVICE_DESCRIPTION_MAX_CHARS - 3] + "..."
    return normalized


# ---------- description 注入面（下游 tools/list 的动态清单） ----------


def _visible_servers(
    live_servers: list[LiveServer] | tuple[LiveServer, ...], max_servers: int
) -> tuple[list[LiveServer], int]:
    """字典序排序；超上限取前 N（选取定死，防跨轮抖动）。返回 (可见集, 总数)。"""
    ordered = sorted(live_servers, key=lambda s: s.name)
    if len(ordered) <= max_servers:
        return ordered, len(ordered)
    return ordered[:max_servers], len(ordered)


def render_search_description(
    trigger_text: str,
    live_servers: list[LiveServer] | tuple[LiveServer, ...],
    unavailable_count: int,
    max_servers: int,
    *,
    pointer_text: str | None = None,
) -> str:
    """拼接 search_mcp_tool 的动态 description：触发文案 + 服务清单。

    清单为字典序多行 bullet（``- 名 (N tools): 说明``）；超上限降级为
    前 N + ``(of M)`` 总数标注；死者不计入清单、以 ``(k unavailable)``
    计数后缀 + 指针呈现（被动信道纪律）；空配置与全挂文案可区分。
    ``pointer_text`` 非 None 时以独立段落插在触发文案之后、清单之前（D-40）。
    """
    head = trigger_text if pointer_text is None else f"{trigger_text}\n\n{pointer_text}"
    if not live_servers:
        if unavailable_count:
            return (
                f"{head}\n\nno upstream services currently connected "
                f"({unavailable_count} unavailable). Run check_mcp_status for details."
            )
        return f"{head}\n\nno upstream services configured"
    visible, total = _visible_servers(live_servers, max_servers)
    entries = "\n".join(f"- {_render_service_entry(s)}" for s in visible)
    header = (
        "Connected services"
        if total <= max_servers
        else f"Connected services (of {total})"
    )
    line = f"{header}:\n{entries}"
    if unavailable_count:
        line += f"\n({unavailable_count} unavailable - run check_mcp_status)"
    return f"{head}\n\n{line}"


def _render_service_entry(server: LiveServer) -> str:
    entry = f"{server.name} ({server.tool_count} tool{'s' if server.tool_count != 1 else ''})"
    description = _service_description_text(server.description)
    if description:
        entry += f": {description}"
    return entry


def roster_signature(
    live_servers: list[LiveServer] | tuple[LiveServer, ...],
    unavailable_count: int,
    max_servers: int,
) -> tuple:
    """description 文本的决定因素：可见集 (server, tool_count) + 总数 + 死者数。

    未超上限时可见集即 live 全集；超上限时被隐藏服务的变化不改变签名
    （description 文本未变，不触发重注册与通知）。
    """
    visible, total = _visible_servers(live_servers, max_servers)
    return (
        tuple(
            (s.name, s.tool_count, _service_description_text(s.description))
            for s in visible
        ),
        total,
        unavailable_count,
    )


@dataclass(frozen=True)
class SearchContext:
    tools: tuple[IndexedTool, ...]
    live_servers: tuple[LiveServer, ...]
    unavailable_count: int
    threshold: int = 30
    fallback_sample_size: int = 10


@dataclass(frozen=True)
class SearchResponse:
    kind: str  # matches | partial | over_threshold | signpost | empty_keywords
    tools: tuple[IndexedTool, ...] = ()
    total_matches: int = 0
    text: str = ""
    # 拆词补充条目（D-36）单列，供 B10 日志的 loose_targets / shown_by 标记。
    loose_tools: tuple[IndexedTool, ...] = ()


def search(keywords: list[str] | tuple[str, ...], ctx: SearchContext) -> SearchResponse:
    """读路径语义机的唯一入口。"""
    normalized = _normalize_keywords(keywords)
    if not normalized:
        return _empty_keywords_response(ctx)

    folded = [(tool, tool.raw_line.casefold()) for tool in ctx.tools]
    folded_by_id = {id(tool): line for tool, line in folded}

    and_hits = [tool for tool, line in folded if all(k in line for k in normalized)]
    if len(and_hits) > ctx.threshold:
        return _over_threshold_response(
            len(and_hits), normalized, ctx, and_hits, folded_by_id
        )
    if and_hits:
        ordered = sorted(and_hits, key=lambda t: (t.server, t.line_no))
        return SearchResponse(
            kind="matches",
            tools=tuple(ordered),
            total_matches=len(ordered),
            text=_render_matches(ordered, normalized),
        )

    keyword_hits = dict.fromkeys(normalized, 0)
    scored: list[tuple[int, IndexedTool]] = []
    for tool, line in folded:
        matched = 0
        for keyword in normalized:
            if keyword in line:
                matched += 1
                keyword_hits[keyword] += 1
        if matched:
            scored.append((matched, tool))

    # 拆词补充层（D-36）：只对 AND=0 路径生效；片段命中且不在整串 OR
    # 命中全集（不是样品）的工具才进补充池。
    loose_scored: list[tuple[int, IndexedTool]] = []
    fragments = _split_keywords(keywords)
    if fragments:
        exact_targets = {tool.target for _count, tool in scored}
        for tool, line in folded:
            if tool.target in exact_targets:
                continue
            matched = sum(1 for fragment in fragments if fragment in line)
            if matched:
                loose_scored.append((matched, tool))
        loose_scored.sort(key=lambda pair: (-pair[0], pair[1].server, pair[1].line_no))

    if scored or loose_scored:
        scored.sort(key=lambda pair: (-pair[0], pair[1].server, pair[1].line_no))
        truncated = len(scored) > ctx.fallback_sample_size
        if truncated:
            shown_tools = _select_sample(
                [tool for _count, tool in scored],
                normalized,
                ctx.fallback_sample_size,
                folded_by_id=folded_by_id,
            )
        else:
            shown_tools = [
                tool for _count, tool in scored[: ctx.fallback_sample_size]
            ]
        remaining = ctx.fallback_sample_size - len(shown_tools)
        loose_shown = [
            tool for _count, tool in loose_scored[:remaining]
        ] if remaining > 0 else []
        return SearchResponse(
            kind="partial",
            tools=tuple(shown_tools) + tuple(loose_shown),
            total_matches=len(scored),
            text=_render_partial(
                shown_tools,
                len(scored),
                normalized,
                loose_shown,
                keyword_hits=keyword_hits,
                truncated=truncated,
            ),
            loose_tools=tuple(loose_shown),
        )

    return _signpost_response(normalized, ctx)


# ---------- normalization ----------


def _normalize_keywords(keywords: list[str] | tuple[str, ...]) -> list[str]:
    normalized: list[str] = []
    for keyword in keywords:
        if not isinstance(keyword, str):
            continue
        stripped = keyword.strip()
        if not stripped:
            continue
        folded = stripped.casefold()
        if folded not in normalized:
            normalized.append(folded)
    return normalized


# ---------- 样品选择器（D-41） ----------


def _family_key(tool: IndexedTool) -> tuple[str, str]:
    """家族 = (服务名, name 按下划线切前两段)；无下划线用整个 name。"""
    parts = tool.name.split("_")
    family = "_".join(parts[:2]) if len(parts) >= 2 else tool.name
    return (tool.server, family)


def _field_score(tool: IndexedTool, hit_set: frozenset[str]) -> int:
    """每个命中词取其最高命中字段权重后求和（name 4 / title 3 / description 2 / 其它 1）。"""
    name = tool.name.casefold()
    title = (tool.title or "").casefold()
    description = (tool.description or "").casefold()
    score = 0
    for keyword in hit_set:
        if keyword in name:
            score += 4
        elif keyword in title:
            score += 3
        elif keyword in description:
            score += 2
        else:
            score += 1
    return score


def _select_sample(
    candidates: list[IndexedTool] | tuple[IndexedTool, ...],
    keywords: list[str],
    limit: int,
    *,
    folded_by_id: dict[int, str] | None = None,
) -> list[IndexedTool]:
    """两个入口共用的样品选择器（纯函数、确定性）。

    覆盖预取 → 按 |hit_set| 分层降序 → 层内关键词轮转 → 家族新鲜度
    （只看命中当前词的已露面行）→ 字段分 → (server, line_no)。
    输出顺序为层降序；同层 reserved 行在前，其余按选择顺序。
    """
    if limit <= 0:
        return []

    unique: list[IndexedTool] = []
    seen_ids: set[int] = set()
    for tool in candidates:
        key = id(tool)
        if key in seen_ids:
            continue
        seen_ids.add(key)
        unique.append(tool)

    info: dict[int, tuple[frozenset[str], int, tuple[str, str]]] = {}
    for tool in unique:
        folded = (
            folded_by_id[id(tool)]
            if folded_by_id is not None and id(tool) in folded_by_id
            else tool.raw_line.casefold()
        )
        hit_set = frozenset(k for k in keywords if k in folded)
        info[id(tool)] = (hit_set, _field_score(tool, hit_set), _family_key(tool))

    def hits(tool: IndexedTool) -> frozenset[str]:
        return info[id(tool)][0]

    def score(tool: IndexedTool) -> int:
        return info[id(tool)][1]

    def family(tool: IndexedTool) -> tuple[str, str]:
        return info[id(tool)][2]

    selected_ids: set[int] = set()
    reserved: list[IndexedTool] = []

    # ① 覆盖预取：每个有候选且尚未被已选行覆盖的关键词保底 1 条。
    for keyword in keywords:
        if len(reserved) >= limit:
            break
        if any(keyword in hits(tool) for tool in reserved):
            continue
        pool = [
            tool
            for tool in unique
            if id(tool) not in selected_ids and keyword in hits(tool)
        ]
        if not pool:
            continue
        best = min(
            pool,
            key=lambda tool: (
                -len(hits(tool)),
                -score(tool),
                tool.server,
                tool.line_no,
            ),
        )
        reserved.append(best)
        selected_ids.add(id(best))

    # ② 按层降序、层内关键词轮转；家族新鲜度按命中当前词的已露面行计算。
    layers = sorted(
        {len(hits(tool)) for tool in unique} | {len(hits(tool)) for tool in reserved},
        reverse=True,
    )
    seen_families: dict[str, set[tuple[str, str]]] = {
        keyword: set() for keyword in keywords
    }
    for tool in reserved:
        for keyword in hits(tool):
            seen_families[keyword].add(family(tool))

    picks: list[IndexedTool] = []
    for layer in layers:
        layer_pool = [
            tool
            for tool in unique
            if id(tool) not in selected_ids and len(hits(tool)) == layer
        ]
        while len(reserved) + len(picks) < limit:
            progressed = False
            for keyword in keywords:
                if len(reserved) + len(picks) >= limit:
                    break
                candidates_for_keyword = [
                    tool
                    for tool in layer_pool
                    if id(tool) not in selected_ids and keyword in hits(tool)
                ]
                if not candidates_for_keyword:
                    continue
                fresh = [
                    tool
                    for tool in candidates_for_keyword
                    if family(tool) not in seen_families[keyword]
                ]
                pool = fresh or candidates_for_keyword
                best = min(
                    pool,
                    key=lambda tool: (-score(tool), tool.server, tool.line_no),
                )
                picks.append(best)
                selected_ids.add(id(best))
                for hit_keyword in hits(best):
                    seen_families[hit_keyword].add(family(best))
                progressed = True
            if not progressed:
                break

    # ③ 输出：层降序，同层 reserved 在前，其余按选择顺序。
    ordered: list[IndexedTool] = []
    for layer in layers:
        ordered.extend(tool for tool in reserved if len(hits(tool)) == layer)
        ordered.extend(tool for tool in picks if len(hits(tool)) == layer)
    return ordered


# ---------- 拆词补充层（D-36） ----------

_CJK_MIN = 0x4E00
_CJK_MAX = 0x9FFF


def _is_cjk(ch: str) -> bool:
    return _CJK_MIN <= ord(ch) <= _CJK_MAX


def _is_ascii_alnum(ch: str) -> bool:
    return ch.isascii() and ch.isalnum()


def _split_keyword(keyword: str) -> tuple[str, ...]:
    """把关键词拆成宽松匹配片段（保留大小写，供 camelCase 边界识别）。

    先按 CJK/ASCII 连续段切分：CJK 段 ≥3 字取 2-gram、1-2 字保留整段；
    ASCII 段按 camelCase 边界拆（非字母数字字符只作段边界）；片段长度 ≥2、
    去重；等于整个关键词的片段不计（整串层已处理）。CJK 之外的非 ASCII
    字符（emoji/标点）只作边界。
    """
    if not keyword:
        return ()
    folded_keyword = keyword.casefold()
    pieces: list[str] = []
    index = 0
    length = len(keyword)
    while index < length:
        ch = keyword[index]
        if _is_cjk(ch):
            end = index
            while end < length and _is_cjk(keyword[end]):
                end += 1
            segment = keyword[index:end]
            if len(segment) >= 3:
                pieces.extend(segment[pos : pos + 2] for pos in range(len(segment) - 1))
            else:
                pieces.append(segment)
            index = end
        elif _is_ascii_alnum(ch):
            end = index
            while end < length and _is_ascii_alnum(keyword[end]):
                end += 1
            pieces.extend(_split_camel_segment(keyword[index:end]))
            index = end
        else:
            index += 1

    seen: set[str] = set()
    out: list[str] = []
    for piece in pieces:
        if len(piece) < 2 or piece.casefold() == folded_keyword:
            continue
        folded = piece.casefold()
        if folded in seen:
            continue
        seen.add(folded)
        out.append(piece)
    return tuple(out)


def _split_camel_segment(segment: str) -> list[str]:
    """ASCII 连续段内按 camelCase 边界（小写/数字→大写）再拆。"""
    parts: list[str] = []
    start = 0
    for pos in range(1, len(segment)):
        prev, cur = segment[pos - 1], segment[pos]
        if (prev.islower() or prev.isdigit()) and cur.isupper():
            parts.append(segment[start:pos])
            start = pos
    parts.append(segment[start:])
    return [part for part in parts if part]


def _split_keywords(keywords: list[str] | tuple[str, ...]) -> tuple[str, ...]:
    """全部关键词的片段合并去重（casefold 用于匹配）；空片段不参与。"""
    seen: set[str] = set()
    out: list[str] = []
    for keyword in keywords:
        if not isinstance(keyword, str):
            continue
        stripped = keyword.strip()
        if not stripped:
            continue
        for piece in _split_keyword(stripped):
            folded = piece.casefold()
            if folded in seen:
                continue
            seen.add(folded)
            out.append(folded)
    return tuple(out)


# ---------- response builders ----------


def _render_matches(tools: list[IndexedTool], keywords: list[str]) -> str:
    header = f"{len(tools)} tool(s) matched [{', '.join(keywords)}]:"
    body = "\n\n".join(_render_tool(tool) for tool in tools)
    return f"{header}\n\n{body}"


def _render_partial(
    shown: list[IndexedTool],
    total: int,
    keywords: list[str],
    loose_shown: list[IndexedTool] | tuple = (),
    *,
    keyword_hits: dict[str, int],
    truncated: bool = False,
) -> str:
    header = (
        f"Partial match: no tool matched all keywords [{', '.join(keywords)}]. "
        f"Showing {len(shown)} of {total} tools matching at least one keyword, "
    )
    if truncated:
        header += "spread across keywords (best first)."
    else:
        if loose_shown:
            noun = "match" if len(loose_shown) == 1 else "matches"
            header += f"plus {len(loose_shown)} loose fragment {noun}, "
        header += "sorted by match count (best first)."
    hits_line = "Keyword hits: " + ", ".join(
        f"{keyword}={keyword_hits[keyword]}" for keyword in keywords
    )
    body_parts = [_render_tool(tool) for tool in shown]
    body_parts += [_render_tool(tool, loose=True) for tool in loose_shown]
    return f"{header}\n{hits_line}\n\n" + "\n\n".join(body_parts)


def _over_threshold_response(
    total: int,
    keywords: list[str],
    ctx: SearchContext,
    and_hits: list[IndexedTool],
    folded_by_id: dict[int, str],
) -> SearchResponse:
    limit = min(ctx.fallback_sample_size, ctx.threshold)
    sample = _select_sample(
        and_hits, keywords, limit, folded_by_id=folded_by_id
    )

    family_counts: dict[tuple[str, str], int] = {}
    for tool in and_hits:
        key = _family_key(tool)
        family_counts[key] = family_counts.get(key, 0) + 1
    ordered_families = sorted(
        family_counts.items(), key=lambda item: (-item[1], item[0][0], item[0][1])
    )
    family_parts = [
        f"{server}__{family} ×{count}"
        for (server, family), count in ordered_families[:8]
    ]
    if len(ordered_families) > 8:
        family_parts.append("...")

    lines = [
        f"Too many matches: {total} tools match [{', '.join(keywords)}] "
        f"(threshold: {ctx.threshold}). Showing {len(sample)} of {total} — "
        "a sample, not the full set.",
        "Narrow the search: add more keywords, or include a connected service "
        "name to scope the search.",
    ]
    if family_parts:
        lines.append("Families: " + ", ".join(family_parts))
    body = "\n\n".join(_render_tool(tool) for tool in sample)
    text = "\n".join(lines)
    if body:
        text += "\n\n" + body
    return SearchResponse(
        kind="over_threshold",
        tools=tuple(sample),
        total_matches=total,
        text=text,
    )


def _signpost_response(keywords: list[str], ctx: SearchContext) -> SearchResponse:
    keyword_repr = ", ".join(keywords)
    if not ctx.live_servers:
        if ctx.unavailable_count == 0:
            text = (
                f"No tools matched [{keyword_repr}]. "
                "No upstream services are configured."
            )
        else:
            text = (
                f"No tools matched [{keyword_repr}], and NO upstream services are "
                f"currently available ({ctx.unavailable_count} configured service(s) "
                "unreachable).\n"
                "Run check_mcp_status to see which services failed and why."
            )
    else:
        text = (
            f"No tools matched [{keyword_repr}].\n\n"
            f"{_render_service_list(ctx)}\n\n"
            "Tip: try fewer or different keywords, or include a connected "
            "service name to scope the search."
        )
    return SearchResponse(kind="signpost", text=text)


def _empty_keywords_response(ctx: SearchContext) -> SearchResponse:
    text = (
        'Usage: search_mcp_tool(keywords: ["keyword1", "keyword2"]) - pass one '
        "or more keywords.\n\n" + _render_service_list(ctx)
    )
    return SearchResponse(kind="empty_keywords", text=text)


def _render_service_list(ctx: SearchContext) -> str:
    if not ctx.live_servers:
        if ctx.unavailable_count == 0:
            return "No upstream services are configured."
        return (
            f"NO upstream services are currently available ({ctx.unavailable_count} "
            "configured service(s) unreachable).\n"
            "Run check_mcp_status to see which services failed and why."
        )
    lines = ["Available services:"]
    for server in sorted(ctx.live_servers, key=lambda s: s.name):
        lines.append(f"- {server.name}: {server.tool_count} tools")
    if ctx.unavailable_count:
        lines.append(
            f"({ctx.unavailable_count} unavailable -- run check_mcp_status for details)"
        )
    return "\n".join(lines)


# ---------- tool rendering ----------


def _clip(text: str, limit: int) -> str:
    """按 Unicode 码点截断；超长以 ``...`` 收尾（limit<4 装不下省略号，直接截断）。"""
    if len(text) <= limit:
        return text
    if limit < 4:
        return text[:limit]
    return text[: limit - 3] + "..."


def _render_tool(tool: IndexedTool, *, loose: bool = False) -> str:
    target = tool.target
    if tool.is_destructive:
        target += " [destructive]"
    description = " ".join((tool.description or "").split())
    head = f"{target} - {description}" if description else target
    if loose:
        head += " [loose]"
    return f"{head}\n  {_render_params(tool)}"


def _render_params(tool: IndexedTool) -> str:
    schema = tool.input_schema or {}
    properties = schema.get("properties") or {}
    if not isinstance(properties, dict) or not properties:
        return "params: none"
    required = set(schema.get("required") or ())
    lines: list[str] = []
    for name, prop in properties.items():
        prop = prop if isinstance(prop, dict) else {}
        type_repr = _type_repr(prop)
        optional = "" if name in required else ", optional"
        description = " ".join(str(prop.get("description") or "").split())
        line = f"  - {name} ({type_repr}{optional})"
        if description:
            line += f" - {description}"
        lines.append(line)
    return "params:\n" + "\n".join(lines)


def _type_repr(prop: dict) -> str:
    type_value = prop.get("type")
    if isinstance(type_value, str):
        return type_value
    if isinstance(type_value, list):
        return "|".join(str(item) for item in type_value)
    if "anyOf" in prop or "oneOf" in prop:
        return "any"
    return "any"
