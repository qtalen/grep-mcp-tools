# Proposal

## Why

Many remote HTTP MCP servers use OAuth: a direct harness (e.g. Cherry Studio) opens a browser login page on 401 and then works. Through this proxy the harness only sees a stdio child process, so it never learns that an upstream needs OAuth — such upstreams cannot be used at all today unless the user hand-crafts a static `Authorization` bearer token. A zero-config path is needed so a plain `{"url": "..."}` entry works and the proxy handles the login itself, with the same "browser pops up when needed, then just works" experience.

Measured fact: `https://mcp.tavily.com/mcp/` returns `401` with `WWW-Authenticate` on the unauthenticated `initialize`; the tool list cannot be fetched until logged in. So login must happen at startup handshake (or on a live upstream when its token later expires), not lazily on first tool invocation. `mcp==2.3.0` already ships discovery, dynamic client registration, PKCE, and token refresh, so no new dependency is needed.

## What Changes

- HTTP/SSE upstreams whose `headers` contain no `Authorization` (case-insensitive key) automatically use OAuth authorization-code + PKCE via the SDK `OAuthClientProvider`; upstreams that do set `Authorization` behave exactly as today; stdio never uses OAuth. No new config field, no new settings key, no new dependency.
- Startup handshake is non-interactive: use a stored token or silently refresh; if a human login is needed, mark the upstream `unreachable` with a self-contained reason, do not block startup, do not dynamically register a client during handshake, and start a background login task after startup. A refusal on a later refresh round also marks the upstream unreachable and hands it to the same background login coordinator (subject to the no-auto-pop-again rule).
- Background login: open the system browser one upstream at a time in config order; print all pending login links to stderr (any link can be clicked); wait for a loopback `127.0.0.1` callback with a 180-second window that starts only when the upstream's turn comes. After failure/timeout the process does not auto-pop again for that upstream (restart resets); a successful login allows a later re-login if the token expires again. On success: immediate re-handshake, index write, registry flip, and the existing post-refresh sync (status snapshot + list-changed notifications).
- Invoke on a live OAuth upstream whose token is rejected and cannot be refreshed: suspend that call, open the browser and wait, at most 180 seconds total from entering the wait (including cross-process lock wait; the sole explicit exception to the no-proxy-timeout golden rule). Successful login retries the call transparently; failure returns a self-contained `transport_failure`. If the caller cancels/times out, the login task continues in the background.
- Token persistence and locking: `<config dir>/oauth_tokens/<server>.json` (token, client registration, absolute expiry) and `<server>.lock`; cross-process mutex around opening the browser / callback wait / token exchange and around token refresh (re-read after acquiring); preparation runs outside the lock with client registration kept in memory and token + client_info written as a pair by the token-exchanging process; atomic writes; `.gitignore` adds `oauth_tokens/`. Token file corruption is treated as no token; refresh rejected with 4xx clears the stale token, 5xx/network errors keep it.
- Secret/logging boundary: login events and links go to stderr only; no changes to the call-log contract; tokens never enter index files, search responses, descriptions, `_status.json`, `check_mcp_status`, or call logs.
- Cleanup: exit cancels background login tasks, closes callback listeners, and releases locks without waiting for the 180-second window.

## Capabilities

### New Capabilities

- `upstream-oauth`: automatic OAuth login for HTTP/SSE upstreams — trigger rule, token storage/locking/expiry semantics, non-interactive handshake, background login queue and 180-second windows, invoke-time login and cancellation, secret/logging boundary, shutdown cleanup.

### Modified Capabilities

- `upstream-config`: HTTP/SSE entries without an `Authorization` header automatically use OAuth; config fields and settings keys unchanged; entries with `Authorization` are untouched.
- `tool-invoke`: transparent passthrough gains one explicit timeout exception — OAuth login wait while invoking a live upstream, at most 180 seconds total, with transparent retry on success and a self-contained `transport_failure` on timeout.
- `connection-lifecycle`: shutdown also cancels OAuth login tasks, closes callback listeners, and releases login locks promptly (exit time is not extended by the 180-second login wait).

## Impact

- New module `src/grep_mcp_tools/oauth.py`; wiring in `src/grep_mcp_tools/index.py` and `src/grep_mcp_tools/server.py`.
- New directory `<config dir>/oauth_tokens/` (gitignored); `.gitignore` updated.
- Tests: new unit tests for storage/locks/provider/handshake/queue/invoke; fake OAuth upstream fixture + at most 2 new proxy process launches in `tests/e2e/`.
- Docs: README (zero-config OAuth, `oauth_tokens/` boundary), CHANGELOG, main specs (`upstream-oauth` new; `upstream-config`, `tool-invoke`, `connection-lifecycle` modified).
- No change to the three tool signatures, settings key table, call-log record format, or default stdout zero-pollution contract.
