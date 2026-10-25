# VectorCraft adapter

This is a task-local, unpublished adapter candidate. No upstream application or
runtime binaries are bundled. Reuse Core and the official MCP SDK. Never add a
second gateway, installer or Python runtime manager.

Always launch the official CLI with `mcp --headless` and explicit read/write
roots. The default upstream MCP command may attach to an existing desktop;
this adapter must never use that default. No GUI process is bound to the Core
standalone service.

Discover upstream schemas live. The small reviewed execution subset is policy,
not an exhaustive frozen upstream tool catalog. Do not enable scripts, generic
commands, plug-ins, remote endpoints or UI tools without a separate review.

Native output stays in a fresh private session directory. Publication and input
staging require POSIX descriptor-relative no-follow support and never overwrite
an existing output. Do not weaken that guard to make Windows produce outputs.
Official automation roots have a documented check/open race; they are not an
OS security sandbox. Keep workspace directories private to the task.

Tests use a real stdio fake child and the installed Core. Native acceptance is
separate and must report the actual official artifact and output hashes.
Do not claim a native host, GUI, color profile or PyPI release from unit tests.
