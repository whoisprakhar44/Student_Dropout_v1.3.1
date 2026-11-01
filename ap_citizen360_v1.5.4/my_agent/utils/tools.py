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

# ── module-level tool lists (populated by init_tools) ─────────────────────────
rag_tool: object = None
doc_tool: object = None          # search_documents MCP tool
execution_tools: list = []       # all tools visible to the LLM during SQL path
doc_search_tools: list = []      # only search_documents (used during doc path)
all_tools: list = []

# ── keep session context managers alive for the app lifetime ──────────────────
_rag_session_ctx  = None
_tool_session_ctx = None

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


async def init_tools() -> None:
    global rag_tool, doc_tool, execution_tools, doc_search_tools, all_tools
    global _rag_session_ctx, _tool_session_ctx

    # Redirect sys.stderr → _LoggerWriter so MCP subprocess stderr lines
    # are captured by the parent logging system (written to file + console).
    _mcp_writer = _LoggerWriter(_mcp_logger)
    sys.stderr = _mcp_writer  # type: ignore[assignment]

    _rag_client  = MultiServerMCPClient(RAG_SERVER_CONFIG)
    _tool_client = MultiServerMCPClient(TOOL_SERVER_CONFIG)

    # Open sessions and hold them open — subprocesses stay alive
    _rag_session_ctx  = _rag_client.session("rag")
    _tool_session_ctx = _tool_client.session("tools")

    rag_session  = await _rag_session_ctx.__aenter__()
    tool_session = await _tool_session_ctx.__aenter__()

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


async def cleanup_tools() -> None:
    """Call once on app shutdown to terminate subprocesses cleanly."""
    global _rag_session_ctx, _tool_session_ctx
    for ctx in (_rag_session_ctx, _tool_session_ctx):
        if not ctx:
            continue
        try:
            await ctx.__aexit__(None, None, None)
        except BaseException:
            pass
    _rag_session_ctx = None
    _tool_session_ctx = None
