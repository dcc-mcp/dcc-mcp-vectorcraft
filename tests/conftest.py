import os
import sys
from pathlib import Path

import pytest
from mcp import StdioServerParameters

from dcc_mcp_vectorcraft import NativeSession, SessionConfig


@pytest.fixture(autouse=True)
def hermetic(monkeypatch):
    for key in (
        "DCC_MCP_DISABLE_DEFAULT_SKILL_PATHS",
        "DCC_MCP_DISABLE_ACCUMULATED_SKILLS",
        "DCC_MCP_DISABLE_VERSION_CHECK",
    ):
        monkeypatch.setenv(key, "1")
    monkeypatch.setenv("DCC_MCP_LOG_DIR", os.environ.get("TEMP", "."))


@pytest.fixture
def native_factory(monkeypatch, tmp_path):
    sessions = []

    def factory(*, wrong=False, timeout=5, repeat_cursor=False):
        root = tmp_path / str(len(sessions))
        root.mkdir()
        instance = NativeSession(SessionConfig(cli=sys.executable, workspace=root, timeout=timeout))
        parameters = StdioServerParameters(
            command=sys.executable,
            args=[str(Path(__file__).parent / "fake_native.py")]
            + (["--wrong-identity"] if wrong else [])
            + (["--repeat-cursor"] if repeat_cursor else []),
            cwd=str(instance.workspace.private),
        )
        monkeypatch.setattr(instance, "_parameters", lambda: parameters)
        sessions.append(instance)
        return instance

    yield factory
    for instance in sessions:
        instance.close()
