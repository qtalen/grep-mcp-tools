# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-11-30

### Added

- Proxy-layer MCP server that exposes exactly three tools to the downstream agent:
  `search_mcp_tool`, `invoke_this_tool` and `check_mcp_status`, instead of every upstream tool definition.
- Upstream transports: stdio, Streamable HTTP and legacy HTTP+SSE, configured in a
  `mcpServers` block (same shape as Claude Code's config) with optional `settings`.
- Plain-text JSONL tool index (`tools_index/<server>.jsonl`, one tool per line), written
  atomically at startup and refreshed on a timer (`refresh_interval`, default 600 s).
  An upstream that was down at startup is re-connected on a later refresh without restarting
  the proxy.
- Optional per-server `description` field and upstream `instructions`, injected into the
  search tool's description so the agent knows what each service is for.
- Optional call log (`--call-log [path]`, off by default) that records startup, session and
  per-call entries as JSONL for testing and diagnosis. Credentials from `env` / `headers`
  are never written.
- Search results carry parameter names, types and full parameter descriptions (including any
  enum or range constraints the upstream states in them), so a single search is enough to
  build a valid call.
- Upstream JSON-RPC errors are passed through with their original code and data plus a readable
  suffix; proxy-level errors are prefixed `Proxy error:` so the agent can tell them apart.
- Keyword-split recall layer for CJK compound words when an AND search returns nothing
  (extra hits are marked `[loose]`).
- Partial-match responses report per-keyword hit counts (`Keyword hits: ...`), so the agent can
  see which keyword to drop instead of guessing.
- Fail-fast config validation (exit code 2 with a specific message) and a health snapshot
  (`tools_index/_status.json`) for troubleshooting.

[0.1.0]: https://github.com/qtalen/grep-mcp-tools/tree/v0.1.0
