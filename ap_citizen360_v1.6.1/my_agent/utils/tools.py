"""
tools.py
--------
Initialises both MCP clients and exposes:
  - rag_tool       : the single retrieve tool from the RAG server
  - execution_tools: SQL execution tools plus LLM-selectable RAG tools
  - all_tools      : same list, kept for compatibility

Tools loaded from mcp_rag.py:
  retrive_schema_rag   — schema vector search
  search_documents     — document vector search
  get_column_values    — distinct column value lookup
  search_exact_fewshot — exact few-shot match
  get_current_date     — current date / academic year / financial year
"""

import asyncio
import inspect
import io
import logging
import os
import sys
from pathlib import Path
from typing import Annotated, Any

import anyio
from dotenv import load_dotenv

try:
    from langchain_core.tools import InjectedToolArg, StructuredTool
except (ImportError, Exception):
    InjectedToolArg = None  # type: ignore[assignment]
    StructuredTool = None  # type: ignore[assignment]

try:
    from langchain_mcp_adapters.client import MultiServerMCPClient, load_mcp_tools
except (ImportError, Exception):
    MultiServerMCPClient = None
    load_mcp_tools = None

try:
    from mcp.shared.exceptions import McpError
    from mcp.shared.session import CONNECTION_CLOSED
except (ImportError, Exception):
    McpError = None  # type: ignore[assignment,misc]
    CONNECTION_CLOSED = -32000

BASE_DIR = str(Path(__file__).resolve().parents[2])
load_dotenv(os.path.join(BASE_DIR, ".env"))

logger = logging.getLogger("app")
_mcp_logger = logging.getLogger("app.mcp")


async def _pipe_mcp_stderr(stream: asyncio.StreamReader, prefix: str) -> None:
    """Read lines from an MCP subprocess stderr and re-emit them via the parent logging system."""
    try:
        async for raw_line in stream:
            line = raw_line.decode("utf-8", errors="replace").rstrip()
            if line:
                _mcp_logger.info("[%s] %s", prefix, line)
    except Exception:
        pass

RAG_SERVER_PATH  = os.path.join(BASE_DIR, "MCP", "mcp_rag.py")
RAG_CONFIG_PATH  = os.path.join(BASE_DIR, "MCP", "mcp_rag.yaml")
TOOL_SERVER_PATH = os.path.join(BASE_DIR, "MCP", "mcp_hive_execution.py")

RAG_SERVER_CONFIG = {
    "rag": {
        "command": sys.executable,
        "args": [RAG_SERVER_PATH],
        "transport": "stdio",
        "env": {
            **os.environ,
            "RETRIEVAL_CONFIG": RAG_CONFIG_PATH,
        },
    }
}

TOOL_SERVER_CONFIG = {
    "tools": {
        "command": sys.executable,
        "args": [TOOL_SERVER_PATH],
        "transport": "stdio",
        "env": {
            **os.environ,
            "RETRIEVAL_CONFIG": RAG_CONFIG_PATH,
        },
    }
}

# ── module-level tool lists (populated by init_tools) ─────────────────────────
rag_tool: object = None
doc_tool: object = None          # search_documents MCP tool
execution_tools: list = []       # all tools visible to the LLM during SQL path
doc_search_tools: list = []      # only search_documents (used during doc path)
all_tools: list = []

_MCP_STARTUP_TIMEOUT = float(os.getenv("MCP_STARTUP_TIMEOUT", "60.0"))
_init_lock: asyncio.Lock | None = None


class _LoggerWriter:
    """File-like writer that forwards MCP subprocess stderr lines to the logging system."""
    def __init__(self, log: logging.Logger) -> None:
        self._log = log
        self._buf = ""

    def write(self, msg: str) -> int:
        self._buf += msg
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            line = line.rstrip()
            if line:
                self._log.info("%s", line)
        return len(msg)

    def flush(self) -> None:
        if self._buf.strip():
            self._log.info("%s", self._buf.strip())
            self._buf = ""

    def fileno(self):  # noqa: ANN201
        raise io.UnsupportedOperation("fileno")


def _is_closed_session_error(exc: BaseException) -> bool:
    """Return True if *exc* indicates a closed/broken MCP transport or session."""
    if isinstance(
        exc,
        (
            anyio.ClosedResourceError,
            anyio.BrokenResourceError,
            anyio.EndOfStream,
            EOFError,
            BrokenPipeError,
            ConnectionResetError,
        ),
    ):
        return True
    if McpError is not None and isinstance(exc, McpError):
        err_code = getattr(getattr(exc, "error", None), "code", None)
        if err_code == CONNECTION_CLOSED or "connection closed" in str(exc).lower():
            return True
    if isinstance(exc, BaseExceptionGroup):
        return any(_is_closed_session_error(sub) for sub in exc.exceptions)
    return False


def _accepts_runtime_arg(coro: Any) -> bool:
    """Return True if *coro* explicitly declares a ``runtime`` parameter."""
    try:
        return "runtime" in inspect.signature(coro).parameters
    except (ValueError, TypeError):
        return False


class _MCPServerManager:
    """
    Manages one long-lived MCP stdio session with automatic recovery.

    The anyio cancel scopes created inside ``mcp.client.stdio.stdio_client``
    (and ``ClientSession``) are strictly task-local: the task that enters a
    scope (``__aenter__``) MUST be the same task that exits it (``__aexit__``).
    Keeping each server's session inside its own dedicated ``_lifecycle`` task
    preserves that invariant while isolating failures between servers and
    enabling transparent reconnection if a subprocess or stdio pipe closes.
    """

    def __init__(self, server_name: str, config: dict[str, Any]) -> None:
        self.server_name = server_name
        self._config = config
        self._lock: asyncio.Lock | None = None
        self._task: asyncio.Task | None = None
        self._shutdown_event: asyncio.Event | None = None
        self._session: Any = None
        self._raw_tools: dict[str, Any] = {}
        self._startup_error: BaseException | None = None

    def _get_lock(self) -> asyncio.Lock:
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    def _is_session_alive(self) -> bool:
        if self._task is None or self._task.done():
            return False
        if self._session is None:
            return False

        write_stream = getattr(self._session, "_write_stream", None)
        if write_stream is not None:
            if getattr(write_stream, "_closed", False):
                return False
            state = getattr(write_stream, "_state", None)
            if state is not None and getattr(state, "open_receive_channels", 1) <= 0:
                return False

        read_stream = getattr(self._session, "_read_stream", None)
        if read_stream is not None:
            if getattr(read_stream, "_closed", False):
                return False
            state = getattr(read_stream, "_state", None)
            if state is not None and getattr(state, "open_send_channels", 1) <= 0:
                return False

        return True

    @staticmethod
    def _on_task_done(task: asyncio.Task) -> None:
        if task.cancelled():
            return
        try:
            exc = task.exception()
        except asyncio.CancelledError:
            return
        if exc is not None:
            logger.debug("MCP lifecycle task '%s' exited with: %r", task.get_name(), exc)

    async def _lifecycle(
        self,
        ready_event: asyncio.Event,
        shutdown_event: asyncio.Event,
    ) -> None:
        if MultiServerMCPClient is None or load_mcp_tools is None:
            self._startup_error = RuntimeError("langchain_mcp_adapters is not available.")
            ready_event.set()
            return

        client = MultiServerMCPClient(self._config)
        session_ctx = client.session(self.server_name)
        session = None

        try:
            session = await session_ctx.__aenter__()
        except BaseException as exc:
            try:
                await session_ctx.__aexit__(type(exc), exc, exc.__traceback__)
            except BaseException:
                pass
            self._startup_error = exc
            ready_event.set()
            raise

        try:
            loaded = await load_mcp_tools(session)
            if not loaded:
                raise RuntimeError(f"MCP server '{self.server_name}' returned no tools.")

            self._session = session
            self._raw_tools = {t.name: t for t in loaded}
            self._startup_error = None
            ready_event.set()

            await shutdown_event.wait()
        except asyncio.CancelledError:
            if not shutdown_event.is_set():
                logger.warning(
                    "MCP session '%s' terminated unexpectedly (transport/subprocess closed).",
                    self.server_name,
                )
            if not ready_event.is_set():
                self._startup_error = RuntimeError(
                    f"MCP session '{self.server_name}' cancelled during startup."
                )
                ready_event.set()
            raise
        except BaseException as exc:
            if not ready_event.is_set():
                self._startup_error = exc
                ready_event.set()
            else:
                logger.error(
                    "MCP session '%s' failed unexpectedly: %s",
                    self.server_name,
                    exc,
                    exc_info=True,
                )
            raise
        finally:
            if self._session is session:
                self._session = None
                self._raw_tools = {}
            try:
                await session_ctx.__aexit__(None, None, None)
            except BaseException:
                pass

    async def _start_locked(self) -> None:
        ready_event = asyncio.Event()
        shutdown_event = asyncio.Event()
        self._shutdown_event = shutdown_event
        self._startup_error = None
        task = asyncio.create_task(
            self._lifecycle(ready_event, shutdown_event),
            name=f"mcp_session_{self.server_name}",
        )
        task.add_done_callback(self._on_task_done)
        self._task = task

        try:
            await asyncio.wait_for(ready_event.wait(), timeout=_MCP_STARTUP_TIMEOUT)
        except BaseException:
            await self._stop_locked()
            raise

        if self._startup_error is not None:
            err = self._startup_error
            await self._stop_locked()
            raise err

    async def _stop_locked(self) -> None:
        task = self._task
        shutdown = self._shutdown_event
        self._task = None
        self._shutdown_event = None
        self._session = None
        self._raw_tools = {}

        if task is None:
            return

        if shutdown is not None:
            shutdown.set()

        if not task.done():
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout=10.0)
            except (asyncio.TimeoutError, asyncio.CancelledError, BaseException):
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    async def ensure_started(self) -> None:
        if self._is_session_alive() and self._raw_tools:
            return
        async with self._get_lock():
            if self._is_session_alive() and self._raw_tools:
                return
            await self._stop_locked()
            await self._start_locked()

    async def reconnect(self, failed_session: Any = None) -> None:
        async with self._get_lock():
            if (
                self._is_session_alive()
                and self._raw_tools
                and (failed_session is None or self._session is not failed_session)
            ):
                return
            logger.warning("Reconnecting MCP server '%s'...", self.server_name)
            await self._stop_locked()
            await self._start_locked()
            logger.info("Reconnected MCP server '%s' successfully.", self.server_name)

    async def stop(self) -> None:
        async with self._get_lock():
            await self._stop_locked()

    def get_raw_tools(self) -> list[Any]:
        return list(self._raw_tools.values())

    async def call_tool(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        runtime: Any = None,
    ) -> Any:
        last_exc: BaseException | None = None
        for attempt in range(2):
            await self.ensure_started()
            session_used = self._session
            raw_tool = self._raw_tools.get(tool_name)
            if raw_tool is None:
                raise RuntimeError(
                    f"MCP tool '{tool_name}' is not available on server '{self.server_name}'."
                )
            coro = getattr(raw_tool, "coroutine", None)
            if coro is None:
                raise RuntimeError(f"MCP tool '{tool_name}' has no async coroutine.")
            try:
                if _accepts_runtime_arg(coro):
                    return await coro(runtime=runtime, **arguments)
                return await coro(**arguments)
            except BaseException as exc:
                if attempt == 0 and _is_closed_session_error(exc):
                    last_exc = exc
                    logger.warning(
                        "MCP tool '%s' on server '%s' hit closed/broken session (%s); "
                        "reconnecting and retrying once...",
                        tool_name,
                        self.server_name,
                        type(exc).__name__,
                    )
                    await self.reconnect(failed_session=session_used)
                    continue
                raise
        assert last_exc is not None
        raise last_exc


_rag_manager = _MCPServerManager("rag", RAG_SERVER_CONFIG)
_tool_manager = _MCPServerManager("tools", TOOL_SERVER_CONFIG)


def _make_resilient_tool(manager: _MCPServerManager, raw_tool: Any) -> Any:
    """
    Wrap an MCP ``StructuredTool`` in a stable proxy tool that delegates to the
    manager's currently live session and reconnects transparently on closed-stream errors.
    """
    if StructuredTool is None or InjectedToolArg is None:
        return raw_tool

    tool_name = raw_tool.name

    async def _resilient_call(
        runtime: Annotated[object | None, InjectedToolArg()] = None,
        **arguments: Any,
    ) -> Any:
        return await manager.call_tool(tool_name, arguments, runtime=runtime)

    return StructuredTool(
        name=tool_name,
        description=getattr(raw_tool, "description", "") or "",
        args_schema=raw_tool.args_schema,
        coroutine=_resilient_call,
        response_format=getattr(raw_tool, "response_format", "content_and_artifact"),
        metadata=getattr(raw_tool, "metadata", None),
        handle_tool_error=getattr(raw_tool, "handle_tool_error", False),
    )


async def init_tools() -> None:
    """
    Starts dedicated MCP session-lifecycle tasks for the RAG and SQL servers
    and populates resilient tool proxies (or raises if startup fails).

    Safe to call from any task — the cancel-scope-bound work happens inside each
    manager's ``_lifecycle`` task.  Idempotent across concurrent or repeated calls.
    """
    global rag_tool, doc_tool, _init_lock

    if _init_lock is None:
        _init_lock = asyncio.Lock()

    async with _init_lock:
        if not isinstance(sys.stderr, _LoggerWriter):
            sys.stderr = _LoggerWriter(_mcp_logger)  # type: ignore[assignment]

        await asyncio.gather(
            _rag_manager.ensure_started(),
            _tool_manager.ensure_started(),
        )

        # Keep existing proxy objects intact if already bound to ToolNode, unless
        # lists were cleared (e.g., first init or after cleanup_tools()).
        if all_tools and rag_tool is not None and doc_tool is not None:
            return

        rag_tools_list = [_make_resilient_tool(_rag_manager, t) for t in _rag_manager.get_raw_tools()]
        sql_tools_list = [_make_resilient_tool(_tool_manager, t) for t in _tool_manager.get_raw_tools()]

        if not rag_tools_list:
            raise RuntimeError("RAG MCP server returned no tools.")
        if not sql_tools_list:
            raise RuntimeError("Execution MCP server returned no tools.")

        rag_tool = None
        doc_tool = None
        col_val_tool = None
        fewshot_tool = None
        date_tool = None
        for t in rag_tools_list:
            if t.name == "retrive_schema_rag":
                rag_tool = t
            elif t.name == "search_documents":
                doc_tool = t
            elif t.name == "get_column_values":
                col_val_tool = t
            elif t.name == "search_exact_fewshot":
                fewshot_tool = t
            elif t.name == "get_current_date":
                date_tool = t

        if not rag_tool or not doc_tool:
            raise RuntimeError("RAG server did not return both tools.")

        # SQL path tools: schema RAG + column values + date + SQL execution
        # (search_exact_fewshot fast-path bypass is intentionally excluded;
        # few-shots are still retrieved alongside schemas inside retrive_schema_rag)
        execution_tools.clear()
        tools_to_add = [rag_tool]
        if col_val_tool:
            tools_to_add.append(col_val_tool)
        if date_tool:
            tools_to_add.append(date_tool)
        execution_tools.extend(tools_to_add + sql_tools_list)

        # Document path tools: only search_documents
        doc_search_tools.clear()
        doc_search_tools.extend([doc_tool])

        # all_tools: everything the LLM can ever call
        all_tools.clear()
        all_tools.extend(execution_tools + doc_search_tools)

        logger.info("RAG tool loaded   : %s", rag_tool.name)
        logger.info("Doc tool loaded   : %s", doc_tool.name)
        if fewshot_tool:
            logger.info("Fewshot tool loaded : %s", fewshot_tool.name)
        if date_tool:
            logger.info("Date tool loaded    : %s", date_tool.name)
        logger.info("LLM tools loaded  : %s", [t.name for t in all_tools])


async def cleanup_tools() -> None:
    """
    Call once on app shutdown to terminate the MCP subprocesses cleanly.

    Signals each dedicated lifecycle task to exit; its finally-block then
    exits the session context (and its anyio cancel scopes) in the same task
    that entered it.  Falls back to task cancellation if a task hangs.
    """
    global rag_tool, doc_tool
    await asyncio.gather(
        _rag_manager.stop(),
        _tool_manager.stop(),
        return_exceptions=True,
    )
    rag_tool = None
    doc_tool = None
    execution_tools.clear()
    doc_search_tools.clear()
    all_tools.clear()