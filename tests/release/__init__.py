"""tests/release：发布冒烟脚本（不进 wheel、不进 pytest 收集）。

`smoke.py` 以 `uv run python -m tests.release.smoke` 运行；离线可测的纯函数
（`check_manifest` / `build_parser` / `resolve_tokens`）由 `tests/unit/` 下的单测覆盖。
"""
