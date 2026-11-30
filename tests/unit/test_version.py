"""B05 1.1 版本守卫：`__version__` 必须等于 pyproject.toml 的 project.version。

两处各写一份版本号，没有任何机制保证一致；打 tag 时以 pyproject 为准、
运行时以 `__version__` 为准，不一致就会发出一个"号错"的版本。
"""

from __future__ import annotations

import tomllib
from pathlib import Path

import grep_mcp_tools

PYPROJECT = Path(__file__).resolve().parents[2] / "pyproject.toml"


def test_dunder_version_matches_pyproject() -> None:
    with PYPROJECT.open("rb") as handle:
        version = tomllib.load(handle)["project"]["version"]
    assert grep_mcp_tools.__version__ == version
