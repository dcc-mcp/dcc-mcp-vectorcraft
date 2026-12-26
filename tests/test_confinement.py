"""RFC-0090 confinement, no implicit auto-connect, and vector round-trip checks."""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

import pytest
from mcp import StdioServerParameters

from dcc_mcp_vectorcraft import NativeSession, SessionConfig, VectorCraftMcpServer
from dcc_mcp_vectorcraft import cli as cli_module
from dcc_mcp_vectorcraft import server as server_module

FORBIDDEN_FLAGS = frozenset(
    {
        "--connect",
        "--when-closed",
        "--allow-plugin-grants",
        "--bridge",
        "--attach",
        "--control",
    }
)


def test_native_launch_parameters_are_explicitly_headless_and_confined(tmp_path):
    session = NativeSession(SessionConfig(cli=sys.executable, workspace=tmp_path))
    params = session._parameters()
    root = str(session.workspace.private)
    assert params.command == str(Path(sys.executable).resolve())
    assert params.cwd == root
    assert params.args == [
        "mcp",
        "--headless",
        "--automation-read-root",
        root,
        "--automation-write-root",
        root,
    ]
    assert FORBIDDEN_FLAGS.isdisjoint(params.args)
    assert params.args.count("--automation-read-root") == 1
    assert params.args.count("--automation-write-root") == 1
    assert params.args.count("--headless") == 1
    assert session.state == "new"


def test_missing_cli_fails_closed_without_spawning(monkeypatch, tmp_path):
    monkeypatch.setattr("dcc_mcp_vectorcraft.native.resolve_cli", lambda _: (None, "not found"))
    with pytest.raises(FileNotFoundError, match="VectorCraft CLI not found"):
        NativeSession(SessionConfig(cli=None, workspace=tmp_path))


def test_doctor_does_not_claim_handshake_or_gui_and_never_spawns(monkeypatch, capsys, tmp_path):
    fake_cli = tmp_path / "vectorcraft-cli"
    fake_cli.touch()
    fake_cli.chmod(fake_cli.stat().st_mode | 0o111)
    monkeypatch.setattr(cli_module, "resolve_cli", lambda configured: (fake_cli, "constructor"))
    code = cli_module.main(["doctor", "--cli", str(fake_cli)])
    report = json.loads(capsys.readouterr().out)
    assert code == 0
    assert report["native_handshake_verified"] is False
    assert report["gui_connected"] is False
    assert report["location_source"] == "constructor"


def test_doctor_reports_invalid_explicit_cli_without_fallback(monkeypatch, capsys, tmp_path):
    missing = tmp_path / "does-not-exist"
    code = cli_module.main(["doctor", "--cli", str(missing)])
    report = json.loads(capsys.readouterr().out)
    assert code == 1
    assert report["native_handshake_verified"] is False
    assert report["gui_connected"] is False
    assert "error" in report


def test_dispatch_rejects_missing_context_and_unknown_action(monkeypatch, tmp_path):
    with pytest.raises(RuntimeError, match="owning Core server context"):
        server_module.dispatch("native_tools")

    fake = Path(__file__).parent / "fake_native.py"
    monkeypatch.setattr(
        NativeSession,
        "_parameters",
        lambda self: StdioServerParameters(command=sys.executable, args=[str(fake)], cwd=str(self.workspace.private)),
    )
    instance = VectorCraftMcpServer(cli=sys.executable, workspace=tmp_path, registry_dir=str(tmp_path / "registry"))
    token = server_module.active_server.set(instance)
    try:
        with pytest.raises(ValueError, match="unknown adapter action"):
            server_module.dispatch("nonexistent_action")
    finally:
        server_module.active_server.reset(token)
        instance.stop()


def test_reviewed_vector_roundtrip_policy_preflight_on_windows_fails_closed(native_factory):
    if os.name != "nt":
        pytest.skip("Windows-specific fail-closed publication guard")
    session = native_factory()
    for name, args in [
        ("run_command", {"command": "file.new", "params": {"width": 320, "height": 200}}),
        ("draw_shape", {"shape": "rectangle"}),
        ("draw_path", {"d": "M0 0 L10 10"}),
        ("save_file", {"path": "scene.vectorcraft"}),
        ("export", {"path": "scene.svg", "format": "svg"}),
    ]:
        with pytest.raises(RuntimeError, match="POSIX"):
            session.call(name, args)
    assert session.state == "new"


@pytest.mark.skipif(os.name != "posix", reason="descriptor-relative publication requires POSIX")
def test_reviewed_vector_roundtrip_create_save_reopen_and_export(native_factory):
    expected_bytes = b'{"format":"vectorcraft","test":true}'
    expected_sha = hashlib.sha256(expected_bytes).hexdigest()

    first = native_factory()
    assert first.call("run_command", {"command": "file.new", "params": {"width": 320, "height": 200}})["ok"]
    assert first.call("draw_shape", {"shape": "star"})["ok"]
    assert first.call("draw_path", {"d": "M24 170 L296 170"})["ok"]
    assert first.call("inspect_document", {})["ok"]
    saved = first.call("save_file", {"path": "scene.vectorcraft"})["published"]
    assert saved["sha256"] == expected_sha
    assert saved["bytes"] == len(expected_bytes)
    first.close()

    second = native_factory()
    staged = second.stage_input(saved["path"])
    assert staged["sha256"] == expected_sha
    assert second.call("open_file", {"path": "scene.vectorcraft"})["ok"]
    svg = second.call("export", {"path": "reopened.svg", "format": "svg"})["published"]
    png = second.call("export", {"path": "reopened.png", "format": "png"})["published"]
    assert svg["sha256"] == expected_sha
    assert png["sha256"] == expected_sha
    assert hashlib.sha256(Path(saved["path"]).read_bytes()).hexdigest() == expected_sha
    with pytest.raises(FileExistsError):
        second.call("export", {"path": "reopened.svg", "format": "svg"})
    second.close()
