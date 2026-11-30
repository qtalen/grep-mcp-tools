"""B05 2.1 发布制品清单断言（``check_manifest``）的离线单测：合成 wheel / sdist 覆盖。

口径见 openspec change b05-release-pypi design D1 / D5：
- sdist 版本顶层目录 == PKG-INFO + 五项白名单（+ 可选的 .gitignore，hatchling 强制项）；
- wheel 顶层只有包目录与 dist-info；包内 .py 集合 == 源码包；
- 两者不含 .pyc；文本成员无密钥模式；dist 目录恰有一个 wheel、一个 sdist。
"""

from __future__ import annotations

import io
import tarfile
import zipfile
from pathlib import Path

import pytest

from tests.release.smoke import check_manifest

VERSION = "0.1.0"
PACKAGE_FILES = {"__init__.py": b'__version__ = "0.1.0"\n', "server.py": b"X = 1\n"}
SDIST_FILES: dict[str, bytes] = {
    "PKG-INFO": b"Metadata-Version: 2.4\nName: grep-mcp-tools\nVersion: 0.1.0\n",
    ".gitignore": b"__pycache__/\n",
    "pyproject.toml": b"[project]\nname = 'grep-mcp-tools'\n",
    "README.md": b"# grep-mcp-tools\n",
    "LICENSE": b"MIT License\n",
    "CHANGELOG.md": b"# Changelog\n",
    **{f"src/grep_mcp_tools/{name}": data for name, data in PACKAGE_FILES.items()},
}
WHEEL_FILES: dict[str, bytes] = {
    **{f"grep_mcp_tools/{name}": data for name, data in PACKAGE_FILES.items()},
    "grep_mcp_tools-0.1.0.dist-info/METADATA": b"Name: grep-mcp-tools\nVersion: 0.1.0\n",
    "grep_mcp_tools-0.1.0.dist-info/WHEEL": b"Wheel-Version: 1.0\n",
    "grep_mcp_tools-0.1.0.dist-info/RECORD": b"\n",
}


def _write_sdist(path: Path, files: dict[str, bytes], top: str) -> None:
    with tarfile.open(path, "w:gz") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(f"{top}/{name}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))


def _write_wheel(path: Path, files: dict[str, bytes]) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)


def _write_dist(
    dist_dir: Path,
    *,
    sdist: dict[str, bytes] | None = SDIST_FILES,
    wheel: dict[str, bytes] | None = WHEEL_FILES,
    version: str = VERSION,
) -> None:
    dist_dir.mkdir(parents=True, exist_ok=True)
    if sdist is not None:
        _write_sdist(
            dist_dir / f"grep_mcp_tools-{version}.tar.gz", sdist, top=f"grep_mcp_tools-{version}"
        )
    if wheel is not None:
        _write_wheel(dist_dir / f"grep_mcp_tools-{version}-py3-none-any.whl", wheel)


def _only(violations: list[str], needle: str) -> None:
    """恰一条违规，且指名 needle。"""
    assert len(violations) == 1, violations
    assert needle in violations[0], violations


@pytest.fixture
def package_dir(tmp_path: Path) -> Path:
    pkg = tmp_path / "src" / "grep_mcp_tools"
    pkg.mkdir(parents=True)
    for name, data in PACKAGE_FILES.items():
        (pkg / name).write_bytes(data)
    return pkg


# ---- 通过 ----


def test_compliant_artifacts_pass(tmp_path: Path, package_dir: Path) -> None:
    _write_dist(tmp_path / "dist")
    assert check_manifest(tmp_path / "dist", VERSION, package_dir) == []


def test_sdist_without_gitignore_passes(tmp_path: Path, package_dir: Path) -> None:
    files = {k: v for k, v in SDIST_FILES.items() if k != ".gitignore"}
    _write_dist(tmp_path / "dist", sdist=files)
    assert check_manifest(tmp_path / "dist", VERSION, package_dir) == []


# ---- sdist 顶层集合 ----


def test_sdist_extra_top_level_entry_is_reported(tmp_path: Path, package_dir: Path) -> None:
    _write_dist(tmp_path / "dist", sdist={**SDIST_FILES, "tests/test_x.py": b""})
    _only(check_manifest(tmp_path / "dist", VERSION, package_dir), "tests")


def test_sdist_missing_changelog_is_reported(tmp_path: Path, package_dir: Path) -> None:
    files = {k: v for k, v in SDIST_FILES.items() if k != "CHANGELOG.md"}
    _write_dist(tmp_path / "dist", sdist=files)
    _only(check_manifest(tmp_path / "dist", VERSION, package_dir), "CHANGELOG.md")


def test_sdist_missing_pkg_info_is_reported(tmp_path: Path, package_dir: Path) -> None:
    files = {k: v for k, v in SDIST_FILES.items() if k != "PKG-INFO"}
    _write_dist(tmp_path / "dist", sdist=files)
    _only(check_manifest(tmp_path / "dist", VERSION, package_dir), "PKG-INFO")


# ---- wheel 顶层与包内容 ----


def test_wheel_extra_top_level_file_is_reported(tmp_path: Path, package_dir: Path) -> None:
    _write_dist(tmp_path / "dist", wheel={**WHEEL_FILES, "README.md": b"leaked\n"})
    _only(check_manifest(tmp_path / "dist", VERSION, package_dir), "README.md")


def test_wheel_missing_module_is_reported(tmp_path: Path, package_dir: Path) -> None:
    files = {k: v for k, v in WHEEL_FILES.items() if k != "grep_mcp_tools/server.py"}
    _write_dist(tmp_path / "dist", wheel=files)
    _only(check_manifest(tmp_path / "dist", VERSION, package_dir), "server.py")


def test_sdist_missing_module_is_reported(tmp_path: Path, package_dir: Path) -> None:
    files = {k: v for k, v in SDIST_FILES.items() if k != "src/grep_mcp_tools/server.py"}
    _write_dist(tmp_path / "dist", sdist=files)
    _only(check_manifest(tmp_path / "dist", VERSION, package_dir), "server.py")


def test_non_python_file_inside_package_is_reported(
    tmp_path: Path, package_dir: Path
) -> None:
    _write_dist(
        tmp_path / "dist",
        sdist={**SDIST_FILES, "src/grep_mcp_tools/data.json": b"{}"},
        wheel={**WHEEL_FILES, "grep_mcp_tools/data.json": b"{}"},
    )
    violations = check_manifest(tmp_path / "dist", VERSION, package_dir)
    assert len(violations) == 2, violations
    assert all("data.json" in v for v in violations), violations


# ---- .pyc / __pycache__ ----


def test_pyc_inside_package_is_reported_for_both_archives(
    tmp_path: Path, package_dir: Path
) -> None:
    _write_dist(
        tmp_path / "dist",
        sdist={**SDIST_FILES, "src/grep_mcp_tools/__pycache__/x.cpython-313.pyc": b"\x00"},
        wheel={**WHEEL_FILES, "grep_mcp_tools/__pycache__/x.cpython-313.pyc": b"\x00"},
    )
    violations = check_manifest(tmp_path / "dist", VERSION, package_dir)
    assert len(violations) == 2, violations
    assert all(".pyc" in v for v in violations), violations


# ---- 密钥模式 ----


def test_secret_patterns_are_reported(tmp_path: Path, package_dir: Path) -> None:
    _write_dist(
        tmp_path / "dist",
        sdist={**SDIST_FILES, "README.md": b"key: sk-A1b2C3d4E5f6G7h8\n"},
        wheel={
            **WHEEL_FILES,
            "grep_mcp_tools-0.1.0.dist-info/METADATA": b"Authorization: Bearer "
            + b"a" * 24
            + b"\n",
        },
    )
    violations = check_manifest(tmp_path / "dist", VERSION, package_dir)
    assert len(violations) == 2, violations
    assert any("sk-" in v for v in violations), violations
    assert any("Bearer" in v for v in violations), violations


def test_short_prefixed_api_key_is_reported(tmp_path: Path, package_dir: Path) -> None:
    """`sk-proj-...` / `sk-ant-...` 这类带短前缀的 key 也属于密钥形态。"""
    _write_dist(
        tmp_path / "dist",
        sdist={**SDIST_FILES, "README.md": b"key: sk-proj-AbCdEf0123456789\n"},
    )
    _only(check_manifest(tmp_path / "dist", VERSION, package_dir), "sk-")


def test_placeholder_token_does_not_trigger_secret_scan(tmp_path: Path, package_dir: Path) -> None:
    """`Bearer <your-token>` 这类占位符不是密钥，不得误报。"""
    _write_dist(
        tmp_path / "dist",
        sdist={**SDIST_FILES, "README.md": b"Authorization: Bearer <your-token>\n"},
    )
    assert check_manifest(tmp_path / "dist", VERSION, package_dir) == []


# ---- dist 目录内容 ----


@pytest.mark.parametrize(
    ("sdist", "wheel", "needle"),
    [
        (None, WHEEL_FILES, "sdist"),
        (SDIST_FILES, None, "wheel"),
    ],
)
def test_missing_archive_is_reported(
    tmp_path: Path,
    package_dir: Path,
    sdist: dict[str, bytes] | None,
    wheel: dict[str, bytes] | None,
    needle: str,
) -> None:
    _write_dist(tmp_path / "dist", sdist=sdist, wheel=wheel)
    _only(check_manifest(tmp_path / "dist", VERSION, package_dir), needle)


def test_stale_extra_wheel_is_reported(tmp_path: Path, package_dir: Path) -> None:
    """uv build 不清理旧产物：改版本号后旧 wheel 残留，必须被抓住。"""
    _write_dist(tmp_path / "dist")
    _write_wheel(tmp_path / "dist" / "grep_mcp_tools-0.0.9-py3-none-any.whl", WHEEL_FILES)
    _only(check_manifest(tmp_path / "dist", VERSION, package_dir), "wheel")


def test_version_mismatch_is_reported(tmp_path: Path, package_dir: Path) -> None:
    _write_dist(tmp_path / "dist", version="0.0.9")
    violations = check_manifest(tmp_path / "dist", VERSION, package_dir)
    assert len(violations) == 2, violations
    assert all("0.0.9" in v for v in violations), violations
