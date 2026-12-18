"""A real JSON-lines stdio peer; never used as a vendor qualification."""

import json
import sys
import time
from pathlib import Path


def schema(properties=None, required=None):
    return {"type": "object", "properties": properties or {}, "required": required or [], "additionalProperties": False}


catalog = [
    {"name": "inspect_document", "inputSchema": schema({"mode": {"type": "string"}})},
    {
        "name": "run_command",
        "inputSchema": schema({"command": {"type": "string"}, "params": {"type": "object"}}, ["command"]),
    },
    {"name": "draw_shape", "inputSchema": schema({"shape": {"type": "string"}}, ["shape"])},
    {"name": "draw_path", "inputSchema": schema({"d": {"type": "string"}}, ["d"])},
    {"name": "open_file", "inputSchema": schema({"path": {"type": "string"}}, ["path"])},
    {"name": "save_file", "inputSchema": schema({"path": {"type": "string"}}, ["path"])},
    {"name": "export", "inputSchema": schema({"path": {"type": "string"}, "format": {"type": "string"}}, ["path"])},
    {"name": "script_run", "inputSchema": schema()},
]
calls = 0
for line in sys.stdin:
    message = json.loads(line)
    if "id" not in message:
        continue
    method = message["method"]
    if method == "initialize":
        result = {
            "protocolVersion": "2025-06-18",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "wrong" if "--wrong-identity" in sys.argv else "vectorcraft", "version": "fixture"},
        }
    elif method == "tools/list":
        result = {"tools": [], "nextCursor": "same"} if "--repeat-cursor" in sys.argv else {"tools": catalog}
    elif method == "tools/call":
        calls += 1
        name = message["params"]["name"]
        arguments = message["params"].get("arguments", {})
        mode = arguments.get("mode")
        if mode == "crash":
            sys.exit(0)
        if mode == "timeout":
            time.sleep(3)
        if name in {"save_file", "export"}:
            Path(arguments["path"]).write_bytes(b'{"format":"vectorcraft","test":true}')
        payload = {"calls": calls, "name": name, "arguments": arguments}
        result = {"content": [{"type": "text", "text": json.dumps(payload)}], "isError": mode == "error"}
    else:
        result = {}
    print(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result}), flush=True)
