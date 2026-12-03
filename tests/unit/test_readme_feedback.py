"""B10 文档收尾：README 必须写明 `--feedback` 用法、第四工具与隐私警告。"""

from __future__ import annotations

from pathlib import Path

README = Path(__file__).resolve().parents[2] / "README.md"


def read_readme() -> str:
    return README.read_text(encoding="utf-8")


def test_readme_documents_feedback_flag_and_tool() -> None:
    text = read_readme()
    assert "--feedback" in text
    assert "report_mcp_usage" in text


def test_readme_warns_about_raw_user_messages() -> None:
    text = read_readme()
    assert "contains raw user messages" in text
    assert "call_log.annotations.jsonl" in text


def test_readme_mentions_replay_script() -> None:
    assert "tools/feedback_replay.py" in read_readme()


# ---------- B11：实例号、并发标记与运维约束 ----------


def test_readme_documents_instance_and_concurrent() -> None:
    text = read_readme()
    assert "`instance`" in text
    assert "`concurrent`" in text
    assert "suspect interleave" in " ".join(text.split())


def test_readme_documents_annotation_key_and_legacy() -> None:
    text = read_readme()
    assert "(instance, seq)" in text
    assert "legacy:N" in text


def test_readme_states_one_conversation_per_process() -> None:
    assert "one conversation per proxy process" in read_readme()


# ---------- B10 校准：used_targets 说明 ----------


def test_readme_used_targets_excludes_entry_tools() -> None:
    text = read_readme()
    assert "never list the proxy's own tools" in text
    for name in (
        "search_mcp_tool",
        "invoke_this_tool",
        "check_mcp_status",
        "report_mcp_usage",
    ):
        assert name in text


# ---------- B13：partial、漏评与选择充分性 ----------


def test_readme_documents_partial_and_unrated() -> None:
    text = read_readme()
    assert "`partial`" in text
    assert "unrated_targets" in text
    assert "does not reject a report that omits" in text
    assert "single_tool_round_share" in text
    assert "unrated_target_rate" in text
