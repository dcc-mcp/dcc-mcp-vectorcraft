import hashlib
import os
import time

import pytest

from dcc_mcp_vectorcraft.workspace import Workspace, logical_name


@pytest.mark.parametrize("name", ["../outside", "/outside", "a/b", "a\\b", ".", "..", "", None, "a\x00b", "a:b"])
def test_artifact_names_are_plain_basenames(name):
    with pytest.raises(ValueError):
        logical_name(name)


def test_private_directory_is_fresh_per_session(tmp_path):
    first, second = Workspace(tmp_path), Workspace(tmp_path)
    assert first.private != second.private
    assert first.private.parent == tmp_path


@pytest.mark.skipif(os.name != "posix", reason="requires POSIX descriptor-relative no-follow support")
def test_publication_hash_and_no_overwrite(tmp_path):
    workspace = Workspace(tmp_path)
    workspace.path("sample.svg").write_bytes(b"<svg/>")
    result = workspace.publish("sample.svg")
    assert result["bytes"] == 6
    assert result["sha256"] == hashlib.sha256(b"<svg/>").hexdigest()
    with pytest.raises(FileExistsError):
        workspace.publish("sample.svg")
    assert (tmp_path / "sample.svg").read_bytes() == b"<svg/>"


@pytest.mark.skipif(os.name != "posix", reason="requires POSIX descriptor-relative no-follow support")
def test_source_symlink_is_rejected(tmp_path):
    workspace = Workspace(tmp_path)
    target = tmp_path / "target"
    target.write_text("secret")
    link = tmp_path / "link"
    link.symlink_to(target)
    with pytest.raises(OSError):
        workspace.stage(link)
    workspace.path("output.svg").symlink_to(target)
    with pytest.raises(OSError):
        workspace.publish("output.svg")
    assert not (tmp_path / "output.svg").exists()


@pytest.mark.skipif(os.name != "posix", reason="requires POSIX FIFO")
def test_fifo_staging_and_publication_fail_without_blocking(tmp_path):
    workspace = Workspace(tmp_path)
    fifo = tmp_path / "source.pipe"
    os.mkfifo(fifo)
    start = time.monotonic()
    with pytest.raises(ValueError, match="regular"):
        workspace.stage(fifo)
    os.mkfifo(workspace.path("output.png"))
    with pytest.raises(ValueError, match="regular"):
        workspace.publish("output.png")
    assert time.monotonic() - start < 1


@pytest.mark.skipif(os.name != "posix", reason="requires POSIX descriptor-relative no-follow support")
def test_oversized_input_is_rejected_before_copy(tmp_path):
    workspace = Workspace(tmp_path)
    source = tmp_path / "too-large"
    with source.open("wb") as file:
        file.truncate(64 * 1024 * 1024 + 1)
    with pytest.raises(ValueError, match="64 MiB"):
        workspace.stage(source)
    assert not workspace.path(source.name).exists()
