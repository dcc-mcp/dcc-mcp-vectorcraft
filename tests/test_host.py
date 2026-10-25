import json
import os
from pathlib import Path

import pytest

from dcc_mcp_vectorcraft.host import resolve_cli


def executable(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()
    path.chmod(path.stat().st_mode | 0o111)
    return path.resolve()


def test_invalid_explicit_configuration_never_falls_back(monkeypatch, tmp_path):
    found = executable(tmp_path / "path-cli")
    monkeypatch.setattr("shutil.which", lambda _: str(found))
    with pytest.raises(FileNotFoundError):
        resolve_cli(tmp_path / "missing")
    with pytest.raises(ValueError, match="empty"):
        resolve_cli("")


def test_constructor_precedes_environment_and_path(monkeypatch, tmp_path):
    selected = executable(tmp_path / "own-cli")
    monkeypatch.setenv("VECTORCRAFT_CLI", "not-selected")
    assert resolve_cli(selected) == (selected, "constructor")


def test_launcher_reads_real_bounded_apps_manifest(monkeypatch, tmp_path):
    launcher = tmp_path / "launcher"
    launcher.mkdir()
    gui = executable(tmp_path / "installed" / "vectorcraft.exe")
    cli = executable(gui.parent / ("vectorcraft-cli.exe" if os.name == "nt" else "vectorcraft-cli"))
    (launcher / "installed.json").write_text(json.dumps({"apps": {"vectorcraft": {"path": str(gui)}}}))
    monkeypatch.delenv("VECTORCRAFT_CLI", raising=False)
    monkeypatch.setenv("ARTCRAFT_LAUNCHER_DATA_DIR", str(launcher))
    monkeypatch.setattr("shutil.which", lambda _: None)
    assert resolve_cli() == (cli, "Launcher hint")


def test_large_launcher_manifest_is_not_read(monkeypatch, tmp_path):
    launcher = tmp_path / "launcher"
    launcher.mkdir()
    (launcher / "installed.json").write_bytes(b" " * (1024 * 1024 + 1))
    monkeypatch.delenv("VECTORCRAFT_CLI", raising=False)
    monkeypatch.setattr("shutil.which", lambda _: None)
    monkeypatch.setattr("dcc_mcp_vectorcraft.host._launcher_directories", lambda: [launcher])
    monkeypatch.setattr("dcc_mcp_vectorcraft.host._executable", lambda _: (_ for _ in ()).throw(FileNotFoundError()))
    original = Path.open

    def guarded(path, *args, **kwargs):
        assert path.name != "installed.json"
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", guarded)
    assert resolve_cli()[0] is None
