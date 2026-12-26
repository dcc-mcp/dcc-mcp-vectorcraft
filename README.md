# DCC-MCP VectorCraft adapter candidate

This unpublished Python package integrates the official
[VectorCraft](https://github.com/storytold/vectorcraft) headless MCP server with
DCC-MCP Core's lifecycle, readiness, discovery and Skills. It keeps the native
vector engine and official SDK; no Rust/JS features are rewritten and no vendor
binary is shipped. There is no PyPI project registration, upload or release.

## Install and enable the official CLI

`dccmcp` is the standard installation and enablement path for shell-capable
agents. The installer also provides `dcc-mcp-cli` as a compatibility alias.
Review the installer before running it. On Linux or macOS:

```bash
curl -fL https://raw.githubusercontent.com/dcc-mcp/dcc-mcp-cli/main/scripts/install-cli.sh -o install-cli.sh
cat install-cli.sh
sh ./install-cli.sh
```

On Windows PowerShell:

```powershell
Invoke-WebRequest https://raw.githubusercontent.com/dcc-mcp/dcc-mcp-cli/main/scripts/install-cli.ps1 -OutFile .\install-cli.ps1
Get-Content -Raw .\install-cli.ps1
& .\install-cli.ps1
```

Keep the CLI current with `dccmcp update check` and `dccmcp update apply`.
Use the CLI to discover hosts and tools, review the returned JSON plan, then
execute an approved installation:

```bash
dccmcp dcc-types
dccmcp list
dccmcp search --query "vectorcraft native vector document" --dcc-type vectorcraft
dccmcp describe <tool-slug>
dccmcp install --dcc-type vectorcraft --json
dccmcp install --dcc-type vectorcraft --execute --json
```

This candidate is unpublished: the CLI commands above are the supported enablement
route once an audited VectorCraft adapter profile is available in the release
catalog, not a claim that this repository is installable today. It uses
`dcc-mcp-core` 0.22.2 or newer on the tested `>=0.22.2,<0.23` line, with the
official Python MCP SDK. Core keeps its Python 3.7 compatibility declaration;
this bounded candidate requires Python 3.10 or newer because the audited native
qualification code needs that language level. See the
[adapter install runbook](https://dcc-mcp.github.io/dcc-mcp-core/guide/adapter-install-sop)
for verification, upgrade and removal steps.

## Scope

The server owns one persistent native document session. It discovers the
installed MCP tool schemas, exposes them through `vectorcraft-core`, and allows
the reviewed vector workflow: create, draw shapes/paths, inspect, save a native
`.vectorcraft`, reopen it in a new session, and export a single SVG/PNG artboard.
Generic commands, scripts, plug-ins, UI operations and other exports remain
outside this candidate's execution policy. Discovery is broader than execution.

The official v0.27.0 release artifact and command contract were checked at source commit
[`afcec8a0331eda50a9f2fd5063b6bf8b846bb099`](https://github.com/storytold/vectorcraft/tree/afcec8a0331eda50a9f2fd5063b6bf8b846bb099).
See [docs/runtime-qualification.json](docs/runtime-qualification.json) for the
pinned release metadata, RFC-0052 headless audit summary, and RFC-0090
confinement audit. That file explicitly separates release metadata verification
from live Linux native CI qualification.
Compatibility is determined by the actual native handshake and schemas; the
adapter does not reject a host merely because its version differs. Runtime
qualification evidence is separate from source inspection and unit tests.

## Use an existing DCC-MCP Runtime profile

VectorCraft has no embedded Python. Add this package to an already approved
shared DCC-MCP Runtime profile; do not install a Python interpreter per product
or change a running shared runtime. For source development, use an isolated
environment with `python -m pip install -e '.[dev]'`. Python 3.10+ is required
by the official MCP SDK; Core stays on the tested `>=0.22.2,<0.23` line.

`dcc-mcp-vectorcraft doctor --cli /absolute/path/vectorcraft-cli` only locates
the executable. A hint is not provenance or a native/GUI connection. Discovery
uses an explicit CLI, `VECTORCRAFT_CLI`, PATH, a bounded official Launcher
`installed.json` location hint, then platform locations. An invalid explicit
path never falls back. Launcher retains installation/update ownership.
On macOS the upstream `.app` contains the GUI only; the separately supplied CLI
must be configured explicitly or placed on PATH. The adapter does not invent a
CLI inside that application bundle.

Create a dedicated task-owned output directory, then run:

```sh
dcc-mcp-vectorcraft serve --cli /absolute/path/vectorcraft-cli --workspace /work/vector-output
```

The adapter uses the official SDK with exactly `mcp --headless
--automation-read-root <private-dir> --automation-write-root <private-dir>`.
Per the RFC-0090 audit of upstream v0.27.0
([apps/vectorcraft-cli/src/main.rs](https://github.com/storytold/vectorcraft/blob/v0.27.0/apps/vectorcraft-cli/src/main.rs)),
plain `vectorcraft-cli mcp` still uses `LiveBackend` (desktop connection file
and default launch behavior), `--connect` remains available as a deprecated
unverified path, `--headless` without roots runs unconfined with user stores,
and providing only one root flag grants no access for the omitted kind instead
of refusing startup. Passing both explicit roots forces headless mode, disables
the plug-in store, and calls `confine_process` across process threads.
This adapter therefore never omits `--headless` or either root flag, and never
uses upstream's default port-7979 auto-attach/fallback behavior.
Core identity is `standalone` with no GUI PID; native MCP initialization and
schema discovery must succeed before Core advertises readiness. No gateway
failover or shared-daemon update is enabled by this candidate's CLI.

Through Core, call `load_skill` with `skill_name: vectorcraft-core`. The loaded
tools are `vectorcraft_core__native_tools`, `vectorcraft_core__native_describe`
and `vectorcraft_core__native_call`. A native call has this shape:

```json
{"name":"run_command","arguments":{"command":"file.new","params":{"width":320,"height":200}}}
```

Save with `{"name":"save_file","arguments":{"path":"sample.vectorcraft"}}`.
Paths are logical basenames, not arbitrary native filesystem paths. The result
contains the native reply plus a publication receipt with path, bytes and SHA-256.
The native save's compression preference is preserved; readers must detect
gzip rather than assume uncompressed JSON.

For a new Core service, stage a saved input explicitly:

```python
from dcc_mcp_vectorcraft import VectorCraftMcpServer

server = VectorCraftMcpServer(
    cli="/absolute/path/vectorcraft-cli",
    workspace="/work/new-output",
    input_paths={"saved.vectorcraft": "/work/vector-output/sample.vectorcraft"},
)
handle = server.start(install_atexit_hook=False)
# Call open_file with path "saved.vectorcraft" through Core's loaded Skill.
# Always stop the service and its owned native child when finished.
server.stop()
```

## File and failure boundaries

Each session creates a unique private workspace child. Input staging accepts
bounded regular files and records SHA-256. Native paths are rewritten to that
private child; saves and exports publish new files with POSIX `dir_fd`,
`O_NOFOLLOW` and `O_EXCL`, never overwriting existing output. Mutations and
input staging fail closed on Windows, before native edits, because this
publication contract is unavailable. Read-only doctor/schema inspection is
separate from output qualification.

The official automation roots check a path before opening it and explicitly
do not guard against another process swapping links in the meantime. They are
command file-access restrictions, **not an OS sandbox**. Keep output directories
private to the task and do not share them with untrusted writers. This adapter
does not broaden native roots to a home directory or bind an existing desktop.

Native calls are serialized. A timeout, incomplete response or failed output
publication makes the session indeterminate and stops reuse. No edit is
automatically retried or replayed. Preserve the private artifact and inspect
the result before beginning a new workflow.

## Development and licensing

Run `python -m pytest`, `ruff check src tests` and `ruff format --check src tests`.
Unit tests use a real stdio fake child and the installed Core, without vendor
software, GUI, network, credentials or paid services. Native acceptance is a
separate explicit job with pinned official artifact provenance and independent
JSON/XML/pixel oracles. Passing unit tests does not prove that native job ran.

Adapter code is MIT. Upstream application source is separately MIT OR Apache-2.0
at the inspected tag; upstream NOTICE and third-party fonts, codecs, media,
marks and service terms remain separate. This package does not claim the whole
upstream bundle is free to redistribute or provide Photoshop/Illustrator binary
compatibility, ICC/OCIO color equivalence or GUI acceptance.
