"""
tools.py
--------
Initialises both MCP clients and exposes:
  - rag_tool       : the single retrieve tool from the RAG server
  - execution_tools: SQL execution tools plus LLM-selectable RAG tools
  - all_tools      : same list, kept for compatibility

Tools loaded from mcp_rag.py:
  retrive_schema_rag   â€” schema vector search
  search_documents     â€” document vector search
  get_column_values    â€” distinct column value lookup
  search_exact_fewshot â€” exact few-shot match
  get_current_date     â€” current date / academic year / financial year
"""

import asyncio
import io
import logging
import os
import sys
from pathlib import Path
from dotenv import load_dotenv

try:
    from langchain_mcp_adapters.client import MultiServerMCPClient, load_mcp_tools
except (ImportError, Exception):
    MultiServerMCPClient = None
    load_mcp_tools = None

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

HIVE_ENABLED = os.getenv("HIVE_MCP_ENABLED", "false").strip().lower() in ("true", "1", "yes")
if HIVE_ENABLED:
    TOOL_SERVER_PATH = os.path.join(BASE_DIR, "MCP", "mcp_hive_execution.py")
else:
    TOOL_SERVER_PATH = os.path.join(BASE_DIR, "MCP", "mcp_sql_execution.py")

SQLITE_DB_PATH   = os.path.join(BASE_DIR, "database", "schema.db")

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
            "SQLITE_DATABASE_PATH": SQLITE_DB_PATH,
            "RETRIEVAL_CONFIG": RAG_CONFIG_PATH,
        },
    }
}

# â”€â”€ module-level tool lists (populated by init_tools) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
rag_tool: object = None
doc_tool: object = None          # search_documents MCP tool
execution_tools: list = []       # all tools visible to the LLM during SQL path
doc_search_tools: list = []      # only search_documents (used during doc path)
all_tools: list = []

# â”€â”€ dedicated session-lifecycle task â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
# anyio cancel scopes are strictly task-local: the task that enters a scope
# (via __aenter__ on the MCP stdio session generator) MUST be the same task
# that exits it (__aexit__).  Running the session lifecycle in its own
# long-lived task guarantees this invariant, regardless of which worker task
# calls init_tools() or gets cancelled mid-query.
_session_task: asyncio.Task | None = None
_session_ready: asyncio.Event | None = None
_session_shutdown: asyncio.Event | None = None
_session_error: Exception | None = None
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


async def _session_lifecycle() -> None:
    """
    Long-lived task that owns the MCP session async-generator lifecycle.

    WHY THIS EXISTS
    ---------------
    The anyio cancel scopes created inside ``mcp.client.stdio.stdio_client``
    (and the ``ClientSession`` task group) are strictly task-local: the task
    that ENTERS a scope MUST be the same task that EXITS it, otherwise anyio
    raises ``RuntimeError: Attempted to exit cancel scope in a different
    task than it was entered in``.

    Previously the session context managers were entered in the startup
    (lifespan) task, but when a worker task was cancelled mid-query the
    ``GeneratorExit`` propagated through the shared session's async-generator
    chain and its cleanup tried to exit those scopes from the WORKER task â€”
    producing the RuntimeError seen in the logs.

    Fix: keep ``__aenter__`` / ``__aexit__`` inside this single dedicated
    task.  Worker tasks only ever call ``session.call_tool(...)`` (plain
    async I/O over the stdio streams), which is safe from any task.  This
    task is never cancelled by worker-task cancellation; it is stopped
    cleanly via the ``_session_shutdown`` event in ``cleanup_tools()``.
    """
    global rag_tool, doc_tool
    global _session_error, _session_ready

    _rag_client  = MultiServerMCPClient(RAG_SERVER_CONFIG)
    _tool_client = MultiServerMCPClient(TOOL_SERVER_CONFIG)

    # Open sessions and hold them open â€” subprocesses stay alive
    rag_session_ctx  = _rag_client.session("rag")
    tool_session_ctx = _tool_client.session("tools")

    try:
        rag_session  = await rag_session_ctx.__aenter__()
        tool_session = await tool_session_ctx.__aenter__()
    except BaseException as exc:
        # __aenter__ failed â€” clean up whichever context did enter
        for ctx in (rag_session_ctx, tool_session_ctx):
            try:
                await ctx.__aexit__(None, None, None)
            except BaseException:
                pass
        _session_error = exc
        if _session_ready:
            _session_ready.set()
        raise

    try:
        rag_tools_list  = await load_mcp_tools(rag_session)
        sql_tools_list  = await load_mcp_tools(tool_session)

        if not rag_tools_list:
            raise RuntimeError("RAG MCP server returned no tools.")
        if not sql_tools_list:
            raise RuntimeError("Execution MCP server returned no tools.")

        col_val_tool = None
        fewshot_tool = None
        date_tool    = None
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

        # SQL path tools: schema RAG + column values + few-shot + date + SQL execution
        execution_tools.clear()
        tools_to_add = [rag_tool]
        if col_val_tool:
            tools_to_add.append(col_val_tool)
        if fewshot_tool:
            tools_to_add.append(fewshot_tool)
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

        # Signal init_tools() that tools are ready
        if _session_ready:
            _session_ready.set()

        # Hold the sessions open until cleanup_tools() signals shutdown.
        # Awaiting an Event (rather than a bare sleep loop) means the task
        # stays suspended with no CPU cost and wakes exactly once on shutdown.
        if _session_shutdown is not None:
            await _session_shutdown.wait()

    except BaseException as exc:
        _session_error = exc
        if _session_ready:
            _session_ready.set()
        raise
    finally:
        # Exit the session contexts in THIS task â€” the same task that
        # entered them.  This is the invariant anyio requires.
        for ctx in (rag_session_ctx, tool_session_ctx):
            try:
                await ctx.__aexit__(None, None, None)
            except BaseException:
                pass


async def init_tools() -> None:
    """
    Starts the dedicated MCP session-lifecycle task and waits until tools
    are loaded (or raises if the MCP servers failed to start).

    Safe to call from any task â€” the cancel-scope-bound work happens inside
    ``_session_lifecycle``, not here.  Idempotent: a second call while the
    lifecycle task is already running simply waits for readiness.
    """
    global _session_task, _session_ready, _session_shutdown, _session_error, _init_lock

    if _init_lock is None:
        _init_lock = asyncio.Lock()

    async with _init_lock:
        if _session_task is not None and not _session_task.done():
            # Already running â€” just wait for readiness below
            pass
        else:
            # Redirect sys.stderr â†’ _LoggerWriter so MCP subprocess stderr
            # lines are captured by the parent logging system.
            _mcp_writer = _LoggerWriter(_mcp_logger)
            sys.stderr = _mcp_writer  # type: ignore[assignment]

            _session_ready = asyncio.Event()
            _session_shutdown = asyncio.Event()
            _session_error = None
            _session_task = asyncio.create_task(
                _session_lifecycle(), name="mcp_session_lifecycle"
            )

        # Wait for the lifecycle task to finish loading tools (or fail)
        await _session_ready.wait()

        if _session_error is not None:
            raise _session_error


async def cleanup_tools() -> None:
    """
    Call once on app shutdown to terminate the MCP subprocesses cleanly.

    Signals the dedicated lifecycle task to exit; its finally-block then
    exits the session contexts (and their anyio cancel scopes) in the same
    task that entered them.  Falls back to task cancellation if the task
    fails to exit promptly.
    """
    global _session_task, _session_shutdown
    if _session_task is None:
        return
    task = _session_task
    if _session_shutdown is not None:
        _session_shutdown.set()
    try:
        await asyncio.wait_for(asyncio.shield(task), timeout=10.0)
    except (asyncio.TimeoutError, asyncio.CancelledError, Exception):
        # Task did not exit cleanly â€” force-cancel as a last resort
        task.cancel()
        try:
            await task
        except (asyncio.CancelledError, Exception):
            pass
    _session_task = None