# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Zero-config OAuth login for HTTP/SSE upstreams whose `headers` do not contain
  `Authorization`: startup stays non-blocking and marks the upstream unreachable, then
  background login prints one link per pending service on stderr and opens the system
  browser one at a time (180-second window; failure is not retried automatically in the
  same process). Tokens, client registration and absolute expiry live under
  `<config dir>/oauth_tokens/<server>.json` (atomic, cross-process lock; git-ignored) and
  are refreshed silently on expiry/401; an invoke that loses its token waits for login
  and retries once. Login events are stderr-only and never enter the index, search,
  `_status.json`, `check_mcp_status`, call log or stdout. Upstreams that set
  `Authorization` and all stdio upstreams are unchanged.
- Optional round feedback (`--feedback`, off by default, test/diagnostic only): implies
  `--call-log` and registers a fourth tool, `report_mcp_usage`, which the model calls once
  per user turn to report the user's message, intent, targets used, outcome, per-tool
  verdicts, friction, issue tags and the previous turn's verdict. The proxy validates each
  report itself (invalid reports are recorded and can be re-posted without closing the
  round), links it to the calls that actually happened, and writes a `feedback` block on
  the report record.
- Call-log fields for feedback analysis: `startup.feedback`, `session.client`, search
  `loose_targets` and invoke `shown_by`; report arguments get an independent 20000-character
  limit (the three tools keep 8000).
- `tools/feedback_replay.py` (not shipped in the wheel): replays the log into round
  cards and a summary, including a D-30 attribution column derived from the model's own
  `usefulness` / `outcome` (self-reported, not a judge verdict).
- Call-log `instance` on every record (`startup` / `session` / `call`), one per log
  opening, so replay can tell interleaved proxy processes apart. Old logs without it fall
  back to `startup` boundaries and get replay-only `legacy:N` keys.
- `concurrent` on call records under `--feedback` (true when another call was already in
  flight); replay marks those rounds as **suspect interleave**. Marking only — round
  splitting is unchanged.
- Annotation keys moved from `(startup_seq, seq)` to `(instance, seq)`; replay warns on
  stderr for the old key instead of silently applying it.
- `tools/log_metrics.py` (not shipped in the wheel): offline effect ledger. It computes the
  fixed metric vocabulary from `call_log.jsonl`, supports time windows and
  `--baseline-before` comparison, and appends one fixed-schema JSON line (default
  `call_log.metrics.jsonl` next to the log). It reuses the replay round split.
- Feedback selection-sufficiency instrumentation: `tool_verdicts` gains `partial`, valid
  reports record `feedback.unrated_targets` (missing verdicts are recorded, not rejected),
  and the metric vocabulary adds `single_tool_round_share`, `invoke_next_dist`,
  `first_tool_useful_rate`, `tool_verdict_dist` and `unrated_target_rate`. Replay cards now
  show per-tool verdicts, the first tool's hit/miss, switch reasons, same-tool runs and
  self-report/log disagreements; invoke timeline lines end with
  `result=data|empty|error|unknown`.

### Changed

- `tool_verdicts` is rated per distinct invoked tool across all its calls (paging and
  multi-code batches count once), and `useful` means the tool delivered everything asked of
  it — in a task that needs several tools, each tool that supplied its own part is `useful`.
  The report description now leads with `Rate every tool you invoked.`

- AND searches above `threshold` no longer return an empty rejection: the proxy returns a
  cross-family sample (at most `min(fallback_sample_size, threshold)`) with a
  `Showing S of T — a sample, not the full set` header and family counts, then the narrow
  hint. Truncated OR-fallback samples rotate across keywords and families instead of taking
  the first N by position; untruncated partial responses stay byte-identical. **This is a
  visible behavior change for clients that relied on the old empty rejection.**
- Feedback calibration after the first real-client logs: the pointer text is now a separate
  paragraph (after the tool blurb for `invoke_this_tool`, before the service list for
  `search_mcp_tool`); `session.client` also reads the modern
  `_meta["io.modelcontextprotocol/clientInfo"]`; `session.handshake` records `initialize` or
  `server/discover`; proxy-owned tool names in `used_targets` no longer count as
  `unverified_claims` (replay filters old logs too); the `used_targets` parameter
  description says not to list the proxy's own tools; the replay summary's residual bucket
  is renamed `unmapped` → `no_failure`.
- Feedback reminder hardened after missing reports in real logs: `--feedback` now also
  returns a static `instructions` block on both handshakes, the pointer text asks for the
  report before the final reply (naming `search_mcp_tool` / `invoke_this_tool`), the report
  tool's description leads with the same rule and demotes the skip clause to a trailing
  parenthesis, and every `search_mcp_tool` response ends with the pointer as its own
  paragraph (logged verbatim). `invoke_this_tool` responses are untouched, and the default
  surface stays byte-identical.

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
