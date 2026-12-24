"""B14 文档断言：README 说明零配置 OAuth、token 目录与保密边界；.gitignore 忽略目录。"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def read_text(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def test_readme_documents_oauth_usage_and_boundaries() -> None:
    text = read_text("README.md")
    assert "Zero-config OAuth" in text
    assert "OAuth login required" in text
    assert "oauth_tokens/" in text
    assert "180-second" in text
    assert "stderr" in text
    assert "call log" in text
    assert "Authorization" in text
    assert "stdio" in text


def test_gitignore_ignores_oauth_tokens() -> None:
    lines = [line.strip() for line in read_text(".gitignore").splitlines()]
    assert "oauth_tokens/" in lines


def test_changelog_mentions_oauth() -> None:
    text = read_text("CHANGELOG.md")
    unreleased = text.split("## [Unreleased]", 1)[1].split("## [0.1.0]", 1)[0]
    assert "OAuth" in unreleased
    assert "oauth_tokens/" in unreleased
