"""One official MCP SDK session, held by one async owner task until close.

Only a reviewed vector workflow is callable. The full upstream catalog remains
discoverable and its schemas, rather than copied schemas, validate every call.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import copy
import json
import math
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jsonschema.validators import validator_for
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from referencing import Registry

from .host import resolve_cli
from .workspace import Workspace, logical_name, require_publication_support

REVIEWED_TOOLS = frozenset(
    {"inspect_document", "draw_shape", "draw_path", "run_command", "open_file", "save_file", "export"}
)
MAX_JSON_BYTES = 1024 * 1024


class NativeOutcomeUnknown(RuntimeError):
    """A submitted call did not return a complete result. Never replay it."""


@dataclass(frozen=True)
class SessionConfig:
    cli: Path | str | None
    workspace: Path | str
    timeout: float = 30.0

    def __post_init__(self):
        if not math.isfinite(self.timeout) or not 0.1 <= self.timeout <= 120:
            raise ValueError("timeout must be finite and between 0.1 and 120 seconds")


class NativeSession:
    """Lazily started, serialized, owned headless session; never auto-restarted.

    ``workspace`` is an existing task-owned output directory. Native reads and
    writes use a fresh private child. Save/export publish only new plain names;
    input files are explicitly copied with ``stage_input`` before ``open_file``.
    """

    def __init__(self, config: SessionConfig):
        self.config = config
        self.binary, self.binary_source = resolve_cli(config.cli)
        if self.binary is None:
            raise FileNotFoundError("VectorCraft CLI not found; configure VECTORCRAFT_CLI or cli explicitly")
        self.workspace = Workspace(Path(config.workspace))
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._queue: asyncio.Queue | None = None
        self._ready = threading.Event()
        self._lock = threading.RLock()
        self._state = "new"
        self._startup_error: BaseException | None = None
        self._owner_task: asyncio.Task | None = None
        self._tools: dict[str, dict] = {}
        self.server_info: dict = {}

    @property
    def state(self) -> str:
        return self._state

    def _parameters(self) -> StdioServerParameters:
        root = str(self.workspace.private)
        return StdioServerParameters(
            command=str(self.binary),
            args=["mcp", "--headless", "--automation-read-root", root, "--automation-write-root", root],
            cwd=root,
        )

    def _start(self) -> None:
        if self._state == "new":
            self._state = "starting"
            self._thread = threading.Thread(target=self._thread_main, name="vectorcraft-native-mcp", daemon=True)
            self._thread.start()
            if not self._ready.wait(self.config.timeout + 5):
                self._state = "indeterminate"
                raise NativeOutcomeUnknown("VectorCraft initialization did not complete; session will not be reused")
        if self._startup_error is not None:
            raise RuntimeError("VectorCraft MCP initialization failed") from self._startup_error
        if self._state != "ready":
            raise RuntimeError(
                f"VectorCraft session is {self._state}; create a new session, do not replay failed edits"
            )

    def _thread_main(self) -> None:
        try:
            asyncio.run(self._owner())
        except BaseException as exc:
            if not self._ready.is_set():
                self._startup_error = exc
            self._state = "indeterminate" if self._state != "closed" else self._state
        finally:
            self._ready.set()

    async def _owner(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._owner_task = asyncio.current_task()
        self._queue = asyncio.Queue()
        current: concurrent.futures.Future | None = None
        try:
            # Both AnyIO contexts enter and exit in this one coroutine/task.
            with open(os.devnull, "w", encoding="utf-8") as stderr:
                async with stdio_client(self._parameters(), errlog=stderr) as (read, write):
                    async with ClientSession(read, write) as session:
                        initialized = await asyncio.wait_for(session.initialize(), self.config.timeout)
                        self.server_info = initialized.serverInfo.model_dump(mode="json")
                        if self.server_info.get("name") != "vectorcraft":
                            raise RuntimeError("configured CLI did not identify as the official vectorcraft MCP server")
                        cursor = None
                        seen_cursors = set()
                        deadline = time.monotonic() + self.config.timeout
                        for _ in range(32):
                            if self._state != "starting":
                                return
                            if time.monotonic() >= deadline:
                                raise TimeoutError("native tool catalog deadline exceeded")
                            page = await asyncio.wait_for(session.list_tools(cursor=cursor), self.config.timeout)
                            for tool in page.tools:
                                if tool.name in self._tools or len(self._tools) >= 1024:
                                    raise RuntimeError("invalid or excessive native tool catalog")
                                schema = tool.inputSchema
                                validator_for(schema).check_schema(schema)
                                self._tools[tool.name] = tool.model_dump(mode="json", by_alias=True)
                            cursor = page.nextCursor
                            if not cursor:
                                break
                            if cursor in seen_cursors:
                                raise RuntimeError("native tool pagination repeated its cursor")
                            seen_cursors.add(cursor)
                        else:
                            raise RuntimeError("native tool catalog exceeds 32 pages")
                        if len(json.dumps(self._tools).encode()) > 4 * MAX_JSON_BYTES:
                            raise RuntimeError("native tool catalog exceeds 4 MiB")
                        if self._state != "starting":
                            return
                        self._state = "ready"
                        self._ready.set()
                        while True:
                            request = await self._queue.get()
                            if request is None:
                                break
                            name, arguments, current = request
                            try:
                                result = await asyncio.wait_for(session.call_tool(name, arguments), self.config.timeout)
                                current.set_result(result.model_dump(mode="json", by_alias=True))
                            except BaseException as exc:
                                self._state = "indeterminate"
                                current.set_exception(
                                    NativeOutcomeUnknown(
                                        "native call outcome is unknown; inspect artifacts and never auto-replay"
                                    )
                                )
                                if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                                    raise
                                break
                            finally:
                                current = None
        finally:
            if current is not None and not current.done():
                current.set_exception(NativeOutcomeUnknown("native session closed before a complete result"))
            if self._queue is not None:
                while not self._queue.empty():
                    pending = self._queue.get_nowait()
                    if pending is not None and not pending[2].done():
                        pending[2].set_exception(NativeOutcomeUnknown("session closed; queued call was not replayed"))

    def list_tools(self) -> list[dict]:
        with self._lock:
            self._start()
            return [
                dict(copy.deepcopy(tool), adapter_callable=name in REVIEWED_TOOLS) for name, tool in self._tools.items()
            ]

    def describe_tool(self, name: str) -> dict:
        with self._lock:
            self._start()
            if name not in self._tools:
                raise ValueError("tool not advertised by the installed VectorCraft server")
            return dict(copy.deepcopy(self._tools[name]), adapter_callable=name in REVIEWED_TOOLS)

    def stage_input(self, source: Path | str, name: str | None = None) -> dict:
        with self._lock:
            if self._state not in {"new", "ready"}:
                raise RuntimeError("cannot stage input in a closed or indeterminate session")
            return self.workspace.stage(Path(source), name)

    def _prepare(self, name: str, arguments: dict[str, Any]) -> tuple[dict, str | None]:
        if name not in REVIEWED_TOOLS:
            raise ValueError("tool is outside this adapter's reviewed vector workflow")
        if not isinstance(arguments, dict) or len(json.dumps(arguments, allow_nan=False).encode()) > MAX_JSON_BYTES:
            raise ValueError("arguments must be a JSON object of at most 1 MiB")
        args = copy.deepcopy(arguments)
        if name != "inspect_document":
            require_publication_support()  # Fail before native spawn or mutation on unsupported platforms.
        published = None
        if name in {"open_file", "save_file", "export"}:
            filename = logical_name(args.get("path"))
            path = self.workspace.path(filename)
            if name == "open_file":
                if set(args) != {"path"} or not path.is_file() or path.is_symlink():
                    raise ValueError("open_file requires an explicitly staged plain input")
            else:
                if path.exists() or path.is_symlink() or (self.workspace.root / filename).exists():
                    raise FileExistsError("save/export never overwrite an existing artifact")
                if name == "save_file":
                    if set(args) != {"path"} or not filename.lower().endswith(".vectorcraft"):
                        raise ValueError("save_file currently accepts only a new .vectorcraft path")
                else:
                    if set(args) - {"path", "format", "scale", "artboard"}:
                        raise ValueError("export options outside the reviewed single-artboard PNG/SVG surface")
                    format_name = args.get("format", Path(filename).suffix[1:]).lower()
                    if format_name not in {"svg", "png"} or Path(filename).suffix.lower() != "." + format_name:
                        raise ValueError("export requires a matching .svg or .png path and format")
                    args["format"] = format_name
                    if "scale" in args and (not isinstance(args["scale"], (float, int)) or not 0 < args["scale"] <= 4):
                        raise ValueError("export scale must be between 0 and 4")
                args["path"] = str(path)
                published = filename
            args["path"] = str(path)
        if name == "run_command":
            if set(args) - {"command", "params"} or args.get("command") != "file.new":
                raise ValueError("run_command currently permits only file.new")
            params = args.get("params", {})
            if not isinstance(params, dict) or set(params) - {"width", "height", "name"}:
                raise ValueError("file.new accepts only width, height and name")
            for dimension in ("width", "height"):
                value = params.get(dimension, 320)
                if isinstance(value, bool) or not isinstance(value, (float, int)) or not 1 <= value <= 4096:
                    raise ValueError("file.new dimensions must be from 1 to 4096 points")
        return args, published

    def call(self, name: str, arguments: dict[str, Any] | None = None) -> dict:
        with self._lock:
            args, published = self._prepare(name, arguments if arguments is not None else {})
            self._start()
            if name not in self._tools:
                raise ValueError("tool not advertised by the installed VectorCraft server")
            schema = self._tools[name]["inputSchema"]
            # Live schemas must not turn validation into network retrieval.
            # Internal references resolve in the schema; unknown external refs
            # fail before submitting a native call.
            validator_for(schema)(schema, registry=Registry()).validate(args)
            assert self._loop is not None and self._queue is not None
            future: concurrent.futures.Future = concurrent.futures.Future()
            self._loop.call_soon_threadsafe(self._queue.put_nowait, (name, args, future))
            try:
                native = future.result(timeout=self.config.timeout + 5)
            except concurrent.futures.TimeoutError as exc:
                self._state = "indeterminate"
                raise NativeOutcomeUnknown("native call did not finish; session cannot be reused") from exc
            result = {"ok": not native.get("isError", False), "outcome": "completed", "native": native}
            if published is not None and result["ok"]:
                try:
                    result["published"] = self.workspace.publish(published)
                except BaseException as exc:
                    # Native save may have completed. Never hide it behind a retryable failure.
                    self._state = "indeterminate"
                    raise NativeOutcomeUnknown(
                        "native write completed but publication failed; inspect private artifacts"
                    ) from exc
            return result

    def close(self) -> None:
        with self._lock:
            if self._state == "closed":
                return
            if self._loop is not None and self._queue is not None and self._loop.is_running():
                if self._state in {"starting", "indeterminate"} and self._owner_task is not None:
                    self._loop.call_soon_threadsafe(self._owner_task.cancel)
                else:
                    self._loop.call_soon_threadsafe(self._queue.put_nowait, None)
            if self._thread is not None:
                self._thread.join(timeout=self.config.timeout + 10)
                if self._thread.is_alive():
                    raise RuntimeError("owned VectorCraft child shutdown is still pending")
            self._state = "closed"

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
