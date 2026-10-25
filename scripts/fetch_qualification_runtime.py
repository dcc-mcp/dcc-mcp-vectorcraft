"""Fetch one audited official CLI for opt-in Linux CI; never install an editor."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path, PurePosixPath

TAG = "v0.16.0"
COMMIT = "10190753ef356ce8de7592626bcb99fd69db467c"
ARCHIVE = "vectorcraft-0.16.0-linux-x86_64.tar.gz"
ARCHIVE_SHA = "651fac17255271ad1dbc8ba1e8287db9f28e529ba9a14dd0383eca93a2cc5aa6"
SUMS_SHA = "e50cd52d5ba38a713bb283df8deb790d2963b2b1f4bc1b49b568a3900d37dfef"
MAX_ARCHIVE = 150 * 1024 * 1024
MAX_CLI = 256 * 1024 * 1024


def digest(path):
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def extract_cli(archive, output):
    """Read the single regular CLI member; never extract arbitrary archive paths."""
    with tarfile.open(archive, "r:gz") as source:
        members = source.getmembers()
        if not 0 < len(members) <= 4096:
            raise ValueError("unexpected archive member count")
        seen = set()
        matches = []
        for member in members:
            path = PurePosixPath(member.name)
            if path.is_absolute() or ".." in path.parts or "\\" in member.name or member.name in seen:
                raise ValueError("unsafe or duplicate archive member")
            seen.add(member.name)
            if path.name == "vectorcraft-cli":
                matches.append(member)
        if len(matches) != 1 or not matches[0].isfile() or not 0 < matches[0].size <= MAX_CLI:
            raise ValueError("one bounded regular CLI member is required")
        member = matches[0]
        stream = source.extractfile(member)
        if stream is None:
            raise ValueError("CLI member could not be read")
        target = output / "vectorcraft-cli"
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        with stream, os.fdopen(os.open(target, flags, 0o700), "wb") as destination:
            shutil.copyfileobj(stream, destination, length=1024 * 1024)
        if target.stat().st_size != member.size:
            raise ValueError("CLI member length differs")
        return target, member.name


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("runtime/vectorcraft-qualification"))
    args = parser.parse_args(argv)
    if os.name != "posix":
        parser.error("this opt-in native output qualification profile is Linux/POSIX only")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False, mode=0o700)
    with tempfile.TemporaryDirectory(prefix="official-download-", dir=output) as download:
        subprocess.run(
            [
                "gh",
                "release",
                "download",
                TAG,
                "--repo",
                "storytold/vectorcraft",
                "--pattern",
                ARCHIVE,
                "--pattern",
                "SHA256SUMS.txt",
                "--dir",
                download,
            ],
            check=True,
            timeout=120,
        )
        archive, sums = Path(download) / ARCHIVE, Path(download) / "SHA256SUMS.txt"
        if not 0 < archive.stat().st_size <= MAX_ARCHIVE or sums.stat().st_size > 65536:
            raise ValueError("official artifact exceeds qualification bounds")
        if digest(archive) != ARCHIVE_SHA or digest(sums) != SUMS_SHA:
            raise ValueError("official release checksum mismatch; nothing will execute")
        lines = [line.split(maxsplit=1) for line in sums.read_text(encoding="utf-8").splitlines() if line.strip()]
        matches = [parts[0] for parts in lines if len(parts) == 2 and parts[1].lstrip(" *") == ARCHIVE]
        if matches != [ARCHIVE_SHA]:
            raise ValueError("audited archive checksum is missing or ambiguous in official sums")
        cli, member = extract_cli(archive, output)
        receipt = {
            "repository": "storytold/vectorcraft",
            "tag": TAG,
            "source_commit": COMMIT,
            "archive": ARCHIVE,
            "archive_bytes": archive.stat().st_size,
            "archive_sha256": ARCHIVE_SHA,
            "checksum_file_sha256": SUMS_SHA,
            "cli_member": member,
            "cli_bytes": cli.stat().st_size,
            "cli_sha256": digest(cli),
            "license": "MIT OR Apache-2.0 for audited application source; NOTICE/third-party terms remain separate",
            "editor_installed_or_launched": False,
        }
        (output / "provenance.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(receipt))


if __name__ == "__main__":
    main()
