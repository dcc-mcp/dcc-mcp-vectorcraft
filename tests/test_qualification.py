"""Consistency checks for runtime qualification metadata and fetcher guards."""

from __future__ import annotations

import io
import json
import tarfile
from importlib.metadata import requires, version
from pathlib import Path

import pytest
from packaging.requirements import Requirement

from scripts import fetch_qualification_runtime as fetcher

ROOT = Path(__file__).resolve().parent.parent


def test_runtime_qualification_matches_fetcher_and_package_metadata():
    doc = json.loads((ROOT / "docs" / "runtime-qualification.json").read_text(encoding="utf-8"))
    core_req = next(item for item in requires("dcc-mcp-vectorcraft") if item.startswith("dcc-mcp-core"))

    assert doc["adapter"] == "dcc-mcp-vectorcraft"
    assert doc["adapter_version"] == version("dcc-mcp-vectorcraft")
    assert Requirement(doc["core_requirement"]) == Requirement(core_req)

    upstream = doc["upstream"]
    assert upstream["tag"] == fetcher.TAG
    assert upstream["source_commit"] == fetcher.COMMIT
    assert upstream["archive"] == fetcher.ARCHIVE
    assert upstream["archive_sha256"] == fetcher.ARCHIVE_SHA
    assert upstream["checksum_file_sha256"] == fetcher.SUMS_SHA
    assert fetcher.MAX_ARCHIVE >= upstream["archive_bytes"]

    verification = doc["verification"]
    if not verification["native_roundtrip_verified"]:
        assert upstream["cli_sha256"] is None
        assert verification["native_handshake_verified"] is False
    assert verification["gui_verified"] is False
    assert verification["pypi_released"] is False


def test_skill_and_ci_align_with_core_requirement():
    core_req = next(item for item in requires("dcc-mcp-vectorcraft") if item.startswith("dcc-mcp-core"))
    skill = (ROOT / "src" / "dcc_mcp_vectorcraft" / "skills" / "vectorcraft-core" / "SKILL.md").read_text(
        encoding="utf-8"
    )
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "dcc-mcp-core >=0.22.2,<0.23.0" in skill
    assert Requirement(core_req) == Requirement("dcc-mcp-core>=0.22.2,<0.23.0")
    assert '"dcc-mcp-core==0.22.2"' in ci
    assert "efc97e31929901fa680d358f9a9b4d25b44e87a3" not in ci


def _make_tar(path: Path, entries: list[tuple[str, bytes, object | None]]) -> Path:
    with tarfile.open(path, "w:gz") as archive:
        for name, data, symlink_target in entries:
            info = tarfile.TarInfo(name=name)
            if symlink_target is not None:
                info.type = tarfile.SYMTYPE
                info.linkname = str(symlink_target)
                archive.addfile(info)
            else:
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))
    return path


@pytest.mark.parametrize(
    "bad_entries",
    [
        [("../escape/vectorcraft-cli", b"x", None)],
        [("/abs/vectorcraft-cli", b"x", None)],
        [("dir\\vectorcraft-cli", b"x", None)],
        [("a/vectorcraft-cli", b"x", None), ("b/vectorcraft-cli", b"y", None)],
        [("pkg/vectorcraft-cli", b"", "target")],
    ],
)
def test_extract_cli_rejects_unsafe_or_ambiguous_archives(tmp_path, bad_entries):
    archive = _make_tar(tmp_path / "bad.tar.gz", bad_entries)
    output = tmp_path / "out"
    output.mkdir()
    with pytest.raises(ValueError):
        fetcher.extract_cli(archive, output)
    assert not (output / "vectorcraft-cli").exists()
