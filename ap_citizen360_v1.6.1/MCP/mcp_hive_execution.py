"""
mcp_hive_execution.py
─────────────────────
MCP server for Impala SQL execution (Kerberos/GSSAPI auth).

The class and file names are preserved for backward compatibility.
Internally this server uses HiveExecutor backed by Impyla + Impala.

Activated when HIVE_MCP_ENABLED=true in .env.

Tool exposed (same contract as mcp_sql_execution.py):
    execute_sql(query: str) -> str   JSON result

JSON contract
─────────────
Success:
    { "status": "success", "columns": [...], "rows": [...], "row_count": N }

Error:
    { "status": "error", "error_type": "...", "error_msg": "...", "query": "..." }

Startup behaviour
─────────────────
• If HIVE_MCP_ENABLED != "true"  → server starts but returns a clear
  "not_configured" error for every query (safe for local SQLite dev).
• If HIVE_MCP_ENABLED == "true"  → HiveExecutor is initialised at import
  time; if config or env is broken the process exits immediately (fail fast).
"""

import json
import logging
import os
import re
import sys
from typing import Any

from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

_ROOT_ENV = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env")
if os.path.isfile(_ROOT_ENV):
    load_dotenv(_ROOT_ENV, override=False)
load_dotenv(override=False)

logging.basicConfig(
    level=logging.INFO,
    stream=sys.stderr,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    force=True,
)
logger = logging.getLogger("impala-mcp")

# ─────────────────────────────────────────────────────────────────────────────
#  Resolve config path relative to this file (works regardless of CWD)
# ─────────────────────────────────────────────────────────────────────────────

_HERE        = os.path.dirname(os.path.abspath(__file__))
_CONFIG_PATH = os.path.join(_HERE, "hive_config.yaml")

# ─────────────────────────────────────────────────────────────────────────────
#  Conditional initialisation
# ─────────────────────────────────────────────────────────────────────────────

try:
    from hive_executor import HiveExecutor, parse_max_query_rows  # type: ignore[import]
except ImportError:
    from MCP.hive_executor import HiveExecutor, parse_max_query_rows  # type: ignore[import]

_HIVE_ENABLED = os.getenv("HIVE_MCP_ENABLED", "false").strip().lower() in ("true", "1", "yes")
_executor = None

if _HIVE_ENABLED:
    try:
        # HiveExecutor name is preserved for backward compatibility;
        # it connects to Impala internally via Impyla.
        _executor = HiveExecutor(_CONFIG_PATH)
        logger.info("HiveExecutor (Impala) ready — MCP server active")
    except Exception as exc:
        logger.critical("Failed to initialise HiveExecutor: %s", exc)
        if __name__ == "__main__":
            sys.exit(1)   # fail fast when run as standalone MCP server
else:
    logger.info(
        "HIVE_MCP_ENABLED is not set to true — Impala execution disabled"
    )

# ─────────────────────────────────────────────────────────────────────────────
#  Impala SQL sanitizer
# ─────────────────────────────────────────────────────────────────────────────

# Impala reserved words that LLMs commonly use as bare aliases.
# When used after AS or in LATERAL VIEW EXPLODE ... AS <kw>, they must be
# backtick-escaped, otherwise Impala throws a ParseException.
_IMPALA_RESERVED_ALIAS_KEYWORDS: set[str] = {
    "element", "key", "value", "values", "date", "timestamp", "interval",
    "cast", "count", "sum", "max", "min", "avg", "year", "month", "day",
    "hour", "minute", "second", "table", "column", "row", "rows", "type",
    "name", "index", "range", "level", "start", "end", "offset", "size",
    "comment", "current",
}

# Pattern: "AS <keyword>" where the keyword is NOT already backtick-quoted.
# Uses a word-boundary so we don't match partial words.
_AS_RESERVED_RE = re.compile(
    r"\bAS\s+(?!`)("
    + "|".join(re.escape(kw) for kw in sorted(_IMPALA_RESERVED_ALIAS_KEYWORDS, key=len, reverse=True))
    + r")\b",
    re.IGNORECASE,
)

# Pattern: bare `current_date` NOT followed by `(` — must become `current_date()`.
_CURRENT_DATE_RE = re.compile(r"\bcurrent_date\b(?!\s*\()", re.IGNORECASE)


_UNSET = object()


def _sanitize_impala_sql(sql: str, max_rows: Any = _UNSET) -> str:
    """
    Deterministically fix the most common Impala dialect/keyword errors
    that LLMs produce, before the query is sent to Impala:

    1. ``current_date`` → ``current_date()``
       Impala requires the parentheses; bare form raises AnalysisException.

    2. ``AS element``, ``AS value``, ``AS date``, etc. (reserved keywords
       used as aliases) → ``AS `element```, ``AS `value```, …
       These cause ParseException because Impala reserves these tokens.

    3. Optional row limit enforcement driven by ``MAX_QUERY_ROWS`` in .env
       (None / 0 = unlimited; positive int N = clamp/append ``LIMIT N``).
    """
    # Fix 1: current_date → current_date()
    sql = _CURRENT_DATE_RE.sub("current_date()", sql)

    # Fix 2: AS <reserved_keyword> → AS `<reserved_keyword>`
    sql = _AS_RESERVED_RE.sub(lambda m: f"AS `{m.group(1).lower()}`", sql)

    # Fix 3: Configurable row cap from MAX_QUERY_ROWS (None = unlimited)
    effective_max = parse_max_query_rows() if max_rows is _UNSET else max_rows
    trimmed = sql.strip().rstrip(";")
    if effective_max is None:
        return trimmed

    limit_match = re.search(r"\bLIMIT\s+(\d+)\b", trimmed, re.IGNORECASE)
    if limit_match:
        val = int(limit_match.group(1))
        if val > effective_max:
            sql = re.sub(r"\bLIMIT\s+\d+\b", f"LIMIT {effective_max}", trimmed, flags=re.IGNORECASE)
        else:
            sql = trimmed
    else:
        is_scalar_agg = (
            re.search(r"\b(COUNT|SUM|AVG|MIN|MAX)\s*\(", trimmed, re.IGNORECASE)
            and not re.search(r"\bGROUP\s+BY\b", trimmed, re.IGNORECASE)
        )
        if not is_scalar_agg:
            sql = f"{trimmed} LIMIT {effective_max}"
        else:
            sql = trimmed

    return sql


# ─────────────────────────────────────────────────────────────────────────────
#  MCP server
# ─────────────────────────────────────────────────────────────────────────────

mcp = FastMCP("impala-sql-server")


@mcp.tool()
def execute_sql(query: str) -> str:
    """
    Execute a read-only Impala SQL SELECT query against the CDP cluster.

    Requires HIVE_MCP_ENABLED=true and a valid Kerberos ticket (kinit).
    Supports Iceberg tables via Impala — no Hive compatibility issues.

    Returns JSON:
        success → { status, columns, rows, row_count }
        error   → { status, error_type, error_msg, query }
    """
    if not _HIVE_ENABLED or _executor is None:
        return json.dumps({
            "status":     "error",
            "error_type": "not_configured",
            "error_msg": (
                "Impala execution is disabled. "
                "Set HIVE_MCP_ENABLED=true in .env and ensure the server has "
                "a valid Kerberos ticket and Impala access."
            ),
            "query": query,
        })

    query = _sanitize_impala_sql(query)
    return _executor.execute(query)


# ─────────────────────────────────────────────────────────────────────────────
#  Entry point
# ─────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    mcp.run(transport="stdio")
