---
name: vectorcraft-core
description: Discover and call a reviewed native headless VectorCraft workflow through live MCP schemas.
license: MIT
compatibility: "VectorCraft CLI with the discovered tools; dcc-mcp-core >=0.20.44,<0.21.0"
allowed-tools: "python"
metadata:
  dcc-mcp:
    dcc: vectorcraft
    layer: domain
    version: "0.1.0"
    tools: tools.yaml
    search-hint: "vectorcraft vector svg png native shapes save reopen"
    tags: "vectorcraft,vector,illustration,svg"
---

# VectorCraft Core

Load `vectorcraft-core`, call `native_tools`, then `native_describe` for the
installed tool's actual schema. `native_call` drives one persistent, explicitly
headless engine owned by this Core service; it never attaches to a GUI.

The reviewed tools are `inspect_document`, `run_command` (only `file.new`),
`draw_shape`, `draw_path`, `open_file`, `save_file` and `export`. Discovery of
other native tools does not grant their execution. The adapter never runs
scripts, plug-ins, generic commands or UI tools.

Paths are simple artifact basenames. Saves create new `.vectorcraft` files;
exports create new `.svg` or `.png` files. The host works in a fresh private
directory; publication uses no-follow descriptor-relative new-file creation.
Existing files are never overwritten. Windows mutations fail closed because
that publication contract is unavailable there. The native automation roots
have a check/open race and are not a hostile-process security sandbox.

New sessions can reopen explicitly staged inputs supplied by the server's
`input_paths={"saved.vectorcraft": source_path}` constructor option. Staging
copies only regular bounded inputs and returns byte counts and SHA-256.
Keep native edits in one service session; a new service starts a new document.
On timeout/EOF or publication failure, inspect the artifacts and stop. The
session becomes indeterminate and never retries or replays the edit.
