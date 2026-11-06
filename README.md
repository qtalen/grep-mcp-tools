# grep-mcp-tools

Use grep to find the tool you need from all the MCP tools, then have the agent call it.

## Usage

```bash
grep-mcp-tools --config /path/to/config.json

# Optional: record every downstream tool call for offline analysis (default: off)
grep-mcp-tools --config /path/to/config.json --call-log [path]
```

- `--call-log` without a path writes `<config dir>/call_log.jsonl`; a relative path is resolved against the config directory.
- One JSON object per line: `startup` (version, config path, settings, health snapshot), `session` (downstream handshake), `call` (tool, raw args, duration, `is_error`, `error_kind`, truncated response; search adds `outcome` and `targets`).
- Intended for testing/diagnostics: invoke params/results are recorded as upstream business data (truncated); config contents (`env`/`headers`) are never logged. stdout stays protocol-clean.
