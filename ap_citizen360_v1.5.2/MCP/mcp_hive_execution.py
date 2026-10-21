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

from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

load_dotenv()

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

_HIVE_ENABLED = os.getenv("HIVE_MCP_ENABLED", "false").strip().lower() in ("true", "1", "yes")
_executor = None

if _HIVE_ENABLED:
    try:
        # HiveExecutor name is preserved for backward compatibility;
        # it connects to Impala internally via Impyla.
        from hive_executor import HiveExecutor  # type: ignore[import]
        _executor = HiveExecutor(_CONFIG_PATH)
        logger.info("HiveExecutor (Impala) ready — MCP server active")
    except Exception as exc:
        logger.critical("Failed to initialise HiveExecutor: %s", exc, exc_info=True)
        sys.exit(1)   # fail fast — broken config should surface immediately
else:
    logger.info(
        "HIVE_MCP_ENABLED is not set to true — "
        "Impala execution disabled (local SQLite mode active)"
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

# Pattern: bare or dbo-prefixed pension table names that must be prefixed with pensionap_mdf_schema.
_PENSION_TABLE_NAMES = [
    "monthly_additions",
    "monthly_deletions",
    "payorder_info_gsws",
    "ssp_realtime_transactions",
    "unpaid_pensioners_details",
]
_PENSION_TABLE_RE = re.compile(
    r"\b(FROM|JOIN)\s+(?!pensionap_mdf_schema\.)(?:dbo\.)?("
    + "|".join(_PENSION_TABLE_NAMES)
    + r")\b",
    re.IGNORECASE,
)

# Pattern: bare community table names that must be prefixed with community360.
_COMMUNITY_TABLE_NAMES = [
    "dim_facility",
    "dim_facility_anganwadi",
    "dim_facility_blood_bank",
    "dim_facility_community_center",
    "dim_facility_community_hostel",
    "dim_facility_electricity_epdcl",
    "dim_facility_fps",
    "dim_facility_hospital",
    "dim_facility_park",
    "dim_facility_phc",
    "dim_facility_reservoir",
    "dim_facility_school",
    "dim_facility_type",
    "dim_facility_worship",
    "dim_geography",
    "fact_facility_access",
    "fact_facility_access_blood_bank",
    "fact_facility_access_electricity_infra",
    "fact_facility_access_fps",
    "fact_facility_access_phc",
    "fact_facility_access_rbk",
    "fact_facility_anganwadi_service",
    "fact_facility_angwanwadi_access",
    "fact_facility_coverage_angwanwadi",
    "fact_facility_coverage_blood_bank",
    "fact_facility_coverage_fps",
    "fact_facility_coverage_phc",
    "fact_facility_service",
    "fact_facility_service_electricity",
    "fact_facility_service_fps",
    "fact_facility_service_phc",
    "fact_facility_service_rbk",
    "fact_facility_service_reservoir",
]
_COMMUNITY_TABLE_RE = re.compile(
    r"\b(FROM|JOIN)\s+(?!community360\.)("
    + "|".join(_COMMUNITY_TABLE_NAMES)
    + r")\b",
    re.IGNORECASE,
)



def _sanitize_impala_sql(sql: str) -> str:
    """
    Deterministically fix the most common Impala dialect/keyword errors
    that LLMs produce, before the query is sent to Impala:

    1. ``current_date`` → ``current_date()``
       Impala requires the parentheses; bare form raises AnalysisException.

    2. ``AS element``, ``AS value``, ``AS date``, etc. (reserved keywords
       used as aliases) → ``AS `element```, ``AS `value```, …
       These cause ParseException because Impala reserves these tokens.

    3. Pension tables must always be qualified with ``pensionap_mdf_schema.``
    4. Community tables must always be qualified with ``community360.``
    """
    # Fix 1: current_date → current_date()
    sql = _CURRENT_DATE_RE.sub("current_date()", sql)

    # Fix 2: AS <reserved_keyword> → AS `<reserved_keyword>`
    sql = _AS_RESERVED_RE.sub(lambda m: f"AS `{m.group(1).lower()}`", sql)

    # Fix 3: Prefix pension tables with pensionap_mdf_schema. if missing or using dbo.
    sql = _PENSION_TABLE_RE.sub(r"\1 pensionap_mdf_schema.\2", sql)
    sql = re.sub(r"\bdbo\.", "pensionap_mdf_schema.", sql, flags=re.IGNORECASE)

    # Fix 4: Prefix community tables with community360. if missing
    sql = _COMMUNITY_TABLE_RE.sub(r"\1 community360.\2", sql)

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

    impala_host = getattr(_executor, "host", None) or os.getenv("HIVE_HOST", "dl-dev-cl-fn01.datalake-dev.local")
    impala_port = getattr(_executor, "port", None) or os.getenv("HIVE_PORT", "21050")
    logger.info("⚙️  [execute_sql] Impala: %s:%s | Query: %s", impala_host, impala_port, query)

    query = _sanitize_impala_sql(query)
    return _executor.execute(query)


# ─────────────────────────────────────────────────────────────────────────────
#  Entry point
# ─────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    mcp.run(transport="stdio")
