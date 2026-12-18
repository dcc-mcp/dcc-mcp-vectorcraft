import json
import os

import pytest
from jsonschema import ValidationError

from dcc_mcp_vectorcraft import SessionConfig
from dcc_mcp_vectorcraft.native import NativeOutcomeUnknown


def payload(result):
    return json.loads(result["native"]["content"][0]["text"])


def test_real_stdio_initialize_live_schemas_and_persistent_session(native_factory):
    with native_factory() as session:
        tools = session.list_tools()
        assert len(tools) == 8
        assert session.server_info["name"] == "vectorcraft" and session.server_info["version"] == "fixture"
        assert not session.describe_tool("script_run")["adapter_callable"]
        assert payload(session.call("inspect_document"))["calls"] == 1
        assert payload(session.call("inspect_document"))["calls"] == 2
        assert session.state == "ready"
    assert session.state == "closed"
    assert not session._thread.is_alive()


def test_wrong_native_identity_is_not_ready(native_factory):
    session = native_factory(wrong=True)
    with pytest.raises(RuntimeError, match="initialization failed"):
        session.list_tools()
    assert session.state == "indeterminate"


def test_repeating_empty_catalog_pagination_closes_owned_child(native_factory):
    session = native_factory(repeat_cursor=True)
    with pytest.raises(RuntimeError, match="initialization failed"):
        session.list_tools()
    session.close()
    assert not session._thread.is_alive()


def test_discovery_does_not_grant_execution(native_factory):
    session = native_factory()
    assert session.describe_tool("script_run")
    with pytest.raises(ValueError, match="reviewed"):
        session.call("script_run")
    assert payload(session.call("inspect_document"))["calls"] == 1


def test_live_schema_rejects_unknown_args_before_native_call(native_factory):
    session = native_factory()
    with pytest.raises(ValidationError):
        session.call("inspect_document", {"not_advertised": True})
    assert payload(session.call("inspect_document"))["calls"] == 1


def test_external_schema_reference_is_rejected_without_network_or_native_call(native_factory, monkeypatch):
    import socket

    from referencing.exceptions import Unresolvable

    session = native_factory()
    session.list_tools()
    original = session._tools["inspect_document"]["inputSchema"]
    attempted = []

    def deny_network(*args, **kwargs):
        attempted.append(True)
        raise RuntimeError("schema validation must not retrieve a network resource")

    monkeypatch.setattr(socket, "create_connection", deny_network)
    monkeypatch.setattr(socket.socket, "connect", deny_network)
    session._tools["inspect_document"]["inputSchema"] = {"$ref": "https://example.invalid/remote-schema.json"}
    with pytest.raises(Unresolvable):
        session.call("inspect_document")
    assert attempted == []
    assert session.state == "ready"
    session._tools["inspect_document"]["inputSchema"] = original
    assert payload(session.call("inspect_document"))["calls"] == 1


@pytest.mark.parametrize("mode", ["timeout", "crash"])
def test_incomplete_result_revokes_session_without_replay(native_factory, mode):
    from dataclasses import replace

    session = native_factory()
    session.list_tools()  # Separate process startup timing from the timed call.
    session.config = replace(session.config, timeout=0.2)
    with pytest.raises(NativeOutcomeUnknown):
        session.call("inspect_document", {"mode": mode})
    assert session.state == "indeterminate"
    with pytest.raises(RuntimeError, match="indeterminate"):
        session.call("inspect_document")


def test_explicit_native_error_is_a_completed_result(native_factory):
    session = native_factory()
    result = session.call("inspect_document", {"mode": "error"})
    assert not result["ok"] and result["outcome"] == "completed"
    assert session.state == "ready"
    assert payload(session.call("inspect_document"))["calls"] == 2


@pytest.mark.parametrize("timeout", [0, -1, float("nan"), float("inf"), 121])
def test_timeout_bounds(timeout, tmp_path):
    with pytest.raises(ValueError):
        SessionConfig(cli=None, workspace=tmp_path, timeout=timeout)


@pytest.mark.parametrize(
    "name,args",
    [
        ("run_command", {"command": "script.run"}),
        ("run_command", {"command": "file.new", "params": {"template": "/secret"}}),
        ("run_command", {"command": "file.new", "params": {"width": True}}),
        ("save_file", {"path": "../out.vectorcraft"}),
        ("save_file", {"path": "out.svg"}),
        ("export", {"path": "out.svg", "options": {"path": "/outside"}}),
        ("export", {"path": "out.png", "format": "svg"}),
        ("open_file", {"path": "missing.vectorcraft"}),
    ],
)
def test_reviewed_policy_rejects_before_native_spawn(native_factory, monkeypatch, name, args):
    monkeypatch.setattr("dcc_mcp_vectorcraft.native.require_publication_support", lambda: None)
    session = native_factory()
    with pytest.raises((ValueError, FileExistsError)):
        session.call(name, args)
    assert session.state == "new"


@pytest.mark.skipif(os.name != "nt", reason="Windows-specific fail-closed publication guard")
def test_windows_mutation_guard_precedes_native_spawn(native_factory):
    session = native_factory()
    with pytest.raises(RuntimeError, match="POSIX"):
        session.call("draw_shape", {"shape": "rectangle"})
    assert session.state == "new"


@pytest.mark.skipif(os.name != "posix", reason="descriptor-relative publication requires POSIX")
def test_saved_artifact_is_new_hashed_and_can_reopen_in_new_session(native_factory):
    import hashlib

    first = native_factory()
    receipt = first.call("save_file", {"path": "saved.vectorcraft"})["published"]
    assert receipt["sha256"] == hashlib.sha256(b'{"format":"vectorcraft","test":true}').hexdigest()
    with pytest.raises(FileExistsError):
        first.call("save_file", {"path": "saved.vectorcraft"})
    first.close()
    second = native_factory()
    staged = second.stage_input(receipt["path"])
    assert staged["sha256"] == receipt["sha256"]
    result = second.call("open_file", {"path": "saved.vectorcraft"})
    assert result["ok"]
