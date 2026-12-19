"""
nodes.py
--------
LangGraph node functions for the SQL assistant.

The LLM decides whether to call schema RAG (`retrive_schema_rag`), SQL execution
(`execute_sql`), or answer directly. There is no deterministic retrieval node in
the graph.
"""

import json
import logging
import os
import re
import time
import uuid
from pathlib import Path
from typing import Any

from pii_masking import mask_pii_rows, extract_pii_aliases_from_sql
from my_agent.utils.error_sanitizer import sanitize_user_error
from MCP.hive_executor import parse_max_query_rows

from dotenv import load_dotenv
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END
from langgraph.prebuilt import ToolNode

from my_agent.utils import tools as tool_registry
from my_agent.utils.state import AgentState

logger = logging.getLogger("app")

try:
    from production_logger import set_current_user
except ImportError:
    def set_current_user(u: Any) -> None:
        pass

load_dotenv(Path(__file__).resolve().parents[2] / ".env")

_BACKEND = os.getenv("LLM_BACKEND", "vllm").strip().lower()

if _BACKEND == "vllm":
    from langchain_openai import ChatOpenAI

    _VLLM_BASE_URL = os.getenv("VLLM_BASE_URL", "http://localhost:8000/v1").rstrip("/")
    if not _VLLM_BASE_URL.endswith("/v1"):
        _VLLM_BASE_URL = f"{_VLLM_BASE_URL}/v1"
    _VLLM_API_KEY = os.getenv("VLLM_API_KEY", "EMPTY")
    _CHAT_MODEL = os.getenv("VLLM_CHAT_MODEL") or os.getenv("OLLAMA_CHAT_MODEL", "qwen")
    _NUM_CTX = int(os.getenv("VLLM_NUM_CTX") or os.getenv("OLLAMA_NUM_CTX", "16384"))
    _raw_reasoning = os.getenv("VLLM_REASONING", "false").strip().lower()
    if _raw_reasoning in ("low", "medium", "high"):
        _REASONING = True
        _REASONING_EFFORT: str | None = _raw_reasoning
    elif _raw_reasoning in ("true", "1", "yes", "on"):
        _REASONING = True
        _effort_env = os.getenv("VLLM_REASONING_EFFORT", "").strip().lower()
        _REASONING_EFFORT = _effort_env if _effort_env in ("low", "medium", "high") else None
    else:
        _REASONING = False
        _REASONING_EFFORT = None

    _default_max_tokens = "3072" if _REASONING else "1024"
    _MAX_TOKENS = int(os.getenv("VLLM_MAX_TOKENS") or os.getenv("OLLAMA_NUM_PREDICT") or _default_max_tokens)
    _SUMMARIZE_MAX_TOKENS = int(os.getenv("VLLM_SUMMARIZE_MAX_TOKENS") or os.getenv("OLLAMA_SUMMARIZE_NUM_PREDICT", "256"))
    _SUMMARIZE_NUM_CTX = int(os.getenv("VLLM_SUMMARIZE_NUM_CTX") or os.getenv("OLLAMA_SUMMARIZE_NUM_CTX", "2048"))
    _DOC_MAX_TOKENS = int(os.getenv("VLLM_DOC_MAX_TOKENS") or os.getenv("OLLAMA_DOC_NUM_PREDICT", "512"))
    _DOC_NUM_CTX = int(os.getenv("VLLM_DOC_NUM_CTX") or os.getenv("OLLAMA_DOC_NUM_CTX", "4096"))

    logger.info(
        "vLLM model: %s  |  base_url: %s  |  context_window: %s  |  max_tokens: %s  |  thinking=%s%s",
        _CHAT_MODEL,
        _VLLM_BASE_URL,
        _NUM_CTX,
        _MAX_TOKENS,
        "on" if _REASONING else "off",
        f" (effort={_REASONING_EFFORT})" if _REASONING_EFFORT else "",
    )

    _base_extra_body = {
        "truncate_prompt_tokens": _NUM_CTX,
    }
    if not _REASONING:
        _base_extra_body["chat_template_kwargs"] = {"enable_thinking": False}

    _base_model_kwargs: dict[str, Any] = {
        "model": _CHAT_MODEL,
        "temperature": float(os.getenv("VLLM_TEMPERATURE", "0")),
        "base_url": _VLLM_BASE_URL,
        "api_key": _VLLM_API_KEY,
        "max_tokens": _MAX_TOKENS,
        "extra_body": _base_extra_body,
    }
    if _REASONING_EFFORT:
        _base_model_kwargs["reasoning_effort"] = _REASONING_EFFORT

    _base_model = ChatOpenAI(**_base_model_kwargs)
    _nothink_model = ChatOpenAI(
        model=_CHAT_MODEL,
        temperature=0,
        base_url=_VLLM_BASE_URL,
        api_key=_VLLM_API_KEY,
        max_tokens=1024,
        extra_body={
            "truncate_prompt_tokens": _NUM_CTX,
            "chat_template_kwargs": {"enable_thinking": False},
        },
    )
    _model_with_tools = None
    _model_with_tools_nothink = None

    _summarize_extra_body = {
        "truncate_prompt_tokens": _SUMMARIZE_NUM_CTX,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    _summarize_model = ChatOpenAI(
        model=os.getenv("VLLM_SUMMARIZE_MODEL", _CHAT_MODEL),
        temperature=0,
        base_url=_VLLM_BASE_URL,
        api_key=_VLLM_API_KEY,
        max_tokens=_SUMMARIZE_MAX_TOKENS,
        extra_body=_summarize_extra_body,
    )

    _doc_extra_body = {
        "truncate_prompt_tokens": _DOC_NUM_CTX,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    _doc_synthesize_model = ChatOpenAI(
        model=_CHAT_MODEL,
        temperature=0,
        base_url=_VLLM_BASE_URL,
        api_key=_VLLM_API_KEY,
        max_tokens=_DOC_MAX_TOKENS,
        extra_body=_doc_extra_body,
    )
else:
    from langchain_ollama import ChatOllama

    _CHAT_MODEL = os.getenv("OLLAMA_CHAT_MODEL", "qwen3.5:9b")
    _REASONING = os.getenv("OLLAMA_REASONING", "false").strip().lower() in ("true", "1", "yes")
    _NUM_CTX = int(os.getenv("OLLAMA_NUM_CTX", "4096"))
    _MAX_TOKENS = int(os.getenv("OLLAMA_NUM_PREDICT", "1024"))
    logger.info("ChatOllama model: %s  |  thinking=%s", _CHAT_MODEL, 'on' if _REASONING else 'off')

    _base_model = ChatOllama(
        model=_CHAT_MODEL,
        temperature=0,
        reasoning=_REASONING,
        base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"),
        num_ctx=_NUM_CTX,
        num_predict=_MAX_TOKENS,
    )
    _nothink_model = ChatOllama(
        model=_CHAT_MODEL,
        temperature=0,
        reasoning=False,
        base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"),
        num_ctx=_NUM_CTX,
        num_predict=_MAX_TOKENS,
    )
    _model_with_tools = None
    _model_with_tools_nothink = None

    _summarize_model = ChatOllama(
        model=os.getenv("OLLAMA_SUMMARIZE_MODEL", _CHAT_MODEL),
        temperature=0,
        reasoning=False,
        base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"),
        num_ctx=int(os.getenv("OLLAMA_SUMMARIZE_NUM_CTX", "2048")),
        num_predict=int(os.getenv("OLLAMA_SUMMARIZE_NUM_PREDICT", "128")),
    )

    _doc_synthesize_model = ChatOllama(
        model=_CHAT_MODEL,
        temperature=0,
        reasoning=False,
        base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"),
        num_ctx=int(os.getenv("OLLAMA_DOC_NUM_CTX", "4096")),
        num_predict=int(os.getenv("OLLAMA_DOC_NUM_PREDICT", "256")),
    )

_HIVE_ENABLED = os.getenv("HIVE_MCP_ENABLED", "true").strip().lower() in ("true", "1", "yes")
_RAG_TOP_K = int(os.getenv("RAG_TOP_K", "15"))

def _build_limit_rule_instruction(max_rows: int | None, rule_num: int = 12) -> str:
    """Return the SQL row-limit rule matching MAX_QUERY_ROWS."""
    if max_rows is None:
        return (
            f"{rule_num}. ROW LIMIT RULE: There is no mandatory row cap (`MAX_QUERY_ROWS` is unlimited) — "
            "do NOT add `LIMIT 100` or any default `LIMIT` clause, and do NOT copy `LIMIT` clauses from "
            "previous `[SQL used: ...]` turns in chat history or reference SQL examples. Only include a "
            "`LIMIT` clause when the current user question explicitly requests a top-N or specific row count."
        )
    return (
        f"{rule_num}. STRICT LIMIT {max_rows} RULE: For ANY query returning individual records, citizen rows, "
        f"or grouped breakdown rows, you MUST append `LIMIT {max_rows}` at the end. Even if the user asks "
        f"for all records or more rows, you MUST NOT exceed `LIMIT {max_rows}`. Queries with GROUP BY "
        f"that could produce many rows must also include `LIMIT {max_rows}` unless computing a single "
        f"statewide/district total. NEVER execute an unbounded SELECT on table rows across millions of citizens."
    )


def _user_requested_explicit_limit(user_query: str) -> bool:
    """Return True if the user question explicitly asks for a row count or top-N subset."""
    q = (user_query or "").strip()
    if not q:
        return False
    if re.search(
        r"\b(?:top|first|last|bottom|limit|up\s*to|at\s*most)\s+\d+\b"
        r"|\blimit\b"
        r"|\b\d+\s*(?:rows?|records?|results?|entries|items)\b"
        r"|\b(?:highest|lowest|largest|smallest|longest|shortest|oldest|newest|latest|most|least)\b",
        q,
        re.IGNORECASE,
    ):
        return True
    return False


_TRAILING_LIMIT_RE = re.compile(r"\s+LIMIT\s+(\d+)\s*(;?)\s*$", re.IGNORECASE)


def _strip_unrequested_default_limit(sql: str, user_query: str) -> str:
    """In unlimited mode, strip stale default `LIMIT 100` when the user did not ask for 100 rows."""
    if not sql:
        return sql
    match = _TRAILING_LIMIT_RE.search(sql)
    if not match or int(match.group(1)) != 100:
        return sql
    if re.search(r"\b100\b|\bhundred\b", user_query or "", re.IGNORECASE) or _user_requested_explicit_limit(user_query):
        return sql
    trailing_semi = match.group(2)
    return sql[:match.start()].rstrip() + trailing_semi


_SQL_USED_RE = re.compile(r"(\[SQL used:\s*`)(.*?)(`\])", re.DOTALL)


def _strip_stale_history_limits(messages: list) -> list:
    """Remove unrequested trailing `LIMIT <N>` from `[SQL used: ...]` in history copies when unlimited."""
    cleaned: list = []
    last_user_query = ""
    for msg in messages:
        if isinstance(msg, HumanMessage) and isinstance(msg.content, str):
            last_user_query = msg.content
            cleaned.append(msg)
            continue
        if isinstance(msg, AIMessage) and isinstance(msg.content, str) and "[SQL used:" in msg.content:
            if not _user_requested_explicit_limit(last_user_query):
                def _clean_sql_block(m: re.Match) -> str:
                    sql_inner = m.group(2)
                    lim = _TRAILING_LIMIT_RE.search(sql_inner)
                    if lim and not re.search(rf"\b{re.escape(lim.group(1))}\b", last_user_query):
                        sql_inner = sql_inner[:lim.start()].rstrip() + lim.group(2)
                    return f"{m.group(1)}{sql_inner}{m.group(3)}"

                new_content = _SQL_USED_RE.sub(_clean_sql_block, msg.content)
                if new_content != msg.content:
                    msg = msg.model_copy(update={"content": new_content})
        cleaned.append(msg)
    return cleaned


_MAX_QUERY_ROWS = parse_max_query_rows()


def _build_curated_system_prompt(max_rows: int | None) -> str:
    """Build the curated ap_citizen360 system prompt for the active MAX_QUERY_ROWS setting."""
    prompt = f"""You are a data and document assistant for the ap_citizen360 data model.

Available tools:
- retrive_schema_rag: retrieve curated table DDL, key joins, columns, and rules when you need schema context.
- execute_sql: execute read-only Hive SQL SELECT queries against the database.
- search_documents: search policy documents, circulars, and guidelines (PDF/DOCX/TXT) for rules, procedures, or explanations.
- get_column_values: query LIVE Impala FIRST (capped at 200 distinct values) to inspect authoritative distinct values, SQL LIKE matches, row counts, and column structure (SQL type, casing, format, nullability). Supports optional `pattern` (single or comma-separated keywords, e.g. `pattern='primary, secondary'`) and `limit` (up to 200). Falls back to YAML metadata only if live DB is unavailable.

STRICT RULES — follow every rule without exception:
1. For ANY question about counts, totals, lists, averages, rates, trends, or data values — the final data answer MUST be produced by executing SQL using execute_sql.
2. ALWAYS call retrive_schema_rag FIRST before writing any SQL. Use ONLY the exact table names and column names returned by retrive_schema_rag — never invent or guess names. If a table you need is not in the retrieved results, call retrive_schema_rag again with a more specific query describing what that table contains.
3. If execute_sql fails with a table-not-found or column-not-found error, do NOT retry the same SQL. Call retrive_schema_rag again with a targeted query to find the correct table/column names, then rewrite the SQL.
4. NEVER describe DDL or schema to the user — always run execute_sql and report the actual data.
5. NEVER answer without calling execute_sql for data questions.
6. After execute_sql returns rows, summarize the result in plain language.
7. The database is Hive/Impala - use Hive/Spark-compatible SQL only. Always prefix citizen tables with `ap_citizen360.` (e.g. `ap_citizen360.dim_person`) and electricity/community infrastructure tables with `ap_community360.` (e.g. `ap_community360.dim_facility_electricity_epdcl`).
8. NEVER guess, invent, or assume any table names, column names, or join relations. If you lack the DDL context or column definitions for a table, you MUST call retrive_schema_rag to retrieve it. Do not attempt to guess or invent columns/tables under any circumstances.
9. BEFORE using any categorical or string filter value in a WHERE clause (such as school_category, school_management, district_name, status, gender, card type, scheme, or date column), treat YAML `sample_values` (`Unverified Data-Dictionary Examples`) as format examples ONLY — NEVER assume they exist verbatim in the database. ALWAYS prioritize live DB truth by calling get_column_values(table, column, pattern) FIRST (use `pattern` to run SQL LIKE for large/capped columns) so you see the exact column structure (type, casing, coded prefixes, formats) and real values before writing execute_sql.
10. NEVER rename or alias sensitive personal data columns using AS in your SQL. Columns such as student_name, aadhaar_no, phone, mobile, email, address, door_no, dob, date_of_birth, voter_id, pan_number, bank_account, and all similar personal identifiers MUST appear in the SELECT clause using their exact original column name. Do NOT use AS to rename them to anything else, regardless of how the user phrases the request.
11. CONVERSATIONAL FOLLOW-UP CONTEXT: Multi-turn chat history provides previous user questions, assistant summaries, and executed queries formatted as `[SQL used: <sql>]`. When the user asks a follow-up question (e.g., adding filters, changing aggregations, or drilling down like "now filter by female", "break down by mandal", "show for 2024"), inspect the previous `[SQL used: ...]` query to adapt, extend, or refine it rather than starting from scratch.
{_build_limit_rule_instruction(max_rows, rule_num=12)}
"""
    if not _REASONING:
        prompt += "\nDo NOT include any chain-of-thought, internal reasoning, or <think>...</think> tags. Output only the direct response or tool call immediately.\n"
    return prompt


SYSTEM_PROMPT = _build_curated_system_prompt(_MAX_QUERY_ROWS)


_CURATED_DEPT_ALIASES = frozenset({
    "", "curated", "combined",
    "ap_citizen360", "citizen360", "citizen",
    "ap_community360", "community360", "community",
})


def _resolve_target_dept(state: AgentState) -> str:
    """Resolve the target department string for prompts and RAG retrieval.

    In curated mode, always return 'curated' (searching both ap_citizen360 and
    ap_community360) unless an explicit non-curated MDF department is selected.
    """
    target_dept = (state.get("department") or "").strip()
    layer = (state.get("layer") or "curated").lower().strip()
    if layer == "curated" and target_dept.lower() in _CURATED_DEPT_ALIASES:
        return "curated"
    if target_dept:
        return target_dept
    dept_scope = state.get("department_scope") or []
    if dept_scope:
        if set(dept_scope) == {"ap_citizen360", "ap_community360"}:
            return "curated"
        return ",".join(dept_scope)
    return "pension" if layer == "schema" else "curated"


def _get_system_prompt(department: str | None = None) -> str:
    dept = (department or "").lower().strip()
    current_max_rows = parse_max_query_rows()

    # Multi-department handling
    if "," in dept:
        from schema.mdf_registry import resolve_mdf_department
        dept_tokens = [d.strip() for d in dept.split(",") if d.strip()]
        dept_descriptions = []
        dialect_hints = []
        for dt in dept_tokens:
            if dt in ("pension", "pensionap_mdf_schema"):
                dept_descriptions.append("NTR Pension (pensionap_mdf_schema)")
                dialect_hints.append("Prefix pension tables with `pensionap_mdf_schema.` (e.g. `pensionap_mdf_schema.MONTHLY_ADDITIONS`)")
            else:
                m_info = resolve_mdf_department(dt)
                if m_info:
                    d_name = m_info.get("name", dt)
                    db_name = m_info["database"]
                    dept_descriptions.append(f"{d_name} ({db_name})")
                    dialect_hints.append(f"Prefix {d_name} tables with `{db_name}.`")
                else:
                    dept_descriptions.append(dt)
                    dialect_hints.append(f"Prefix {dt} tables with `{dt}.`")

        depts_str = ", ".join(dept_descriptions)
        hints_str = "\n".join(f"- {h}" for h in dialect_hints)
        prompt = f"""You are a data assistant for the following isolated Andhra Pradesh department schemas: {depts_str}.

Available tools:
- retrive_schema_rag: retrieve table DDL, schema, columns, and rules for the selected departments.
- execute_sql: execute read-only SELECT queries against the database.
- get_column_values: query LIVE Impala FIRST (capped at 200 distinct values) to inspect authoritative distinct values, SQL LIKE matches, row counts, and column structure (type, casing, format). Supports comma-separated keywords in `pattern`.

STRICT RULES — follow every rule without exception:
1. For ANY question about counts, totals, registry details, indicators, attendance, transactions, or cross-table joins — the final data answer MUST be produced by executing SQL using execute_sql.
2. ALWAYS call retrive_schema_rag FIRST before writing any SQL. Use ONLY the exact table names and column names returned by retrive_schema_rag — never invent or guess names.
3. STRICT ISOLATION: Query ONLY tables belonging to the selected departments ({depts_str}). Do NOT query unselected departments.
4. TABLE PREFIXES:
{hints_str}
5. BEFORE using any categorical/string filter value in a WHERE clause, NEVER rely blindly on unverified YAML example values. Call get_column_values(table, column, pattern) FIRST to get live DB values (via SQL LIKE) and column structure.
6. NEVER describe DDL or schema to the user — always run execute_sql and report the actual data.
7. NEVER answer without calling execute_sql for data questions.
8. After execute_sql returns rows, summarize the result in plain language.
9. NEVER rename or alias sensitive personal data columns using AS in your SQL.
10. CONVERSATIONAL FOLLOW-UP CONTEXT: Multi-turn chat history provides previous user questions and executed queries. Refine or adapt them when user asks follow-up questions.
{_build_limit_rule_instruction(current_max_rows, rule_num=11)}
"""
        if not _REASONING:
            prompt += "\nDo NOT include any chain-of-thought, internal reasoning, or <think>...</think> tags. Output only the direct response or tool call immediately.\n"
        return prompt

    if dept == "pension":
        dialect_hint = (
            "The database is Impala, and the database name is `pensionap_mdf_schema`. "
            "You MUST prefix every pension table name with `pensionap_mdf_schema.` (for example: "
            "`pensionap_mdf_schema.MONTHLY_ADDITIONS`, "
            "`pensionap_mdf_schema.MONTHLY_DELETIONS`, "
            "`pensionap_mdf_schema.PAYORDER_INFO_GSWS`, "
            "`pensionap_mdf_schema.SSP_REALTIME_TRANSACTIONS`, "
            "`pensionap_mdf_schema.UNPAID_PENSIONERS_DETAILS`). Never use `dbo.` or bare table names."
        )
        prompt = f"""You are a data assistant for the Andhra Pradesh NTR Pension (pensionap_mdf_schema) data model.

Available tools:
- retrive_schema_rag: retrieve NTR Pension table DDL, schema, columns, and rules when you need schema context.
- execute_sql: execute read-only SELECT queries against the pension database.
- get_column_values: query LIVE Impala FIRST (capped at 200 distinct values) to look up authoritative distinct values, SQL LIKE pattern matches, row counts, and column structure (type, casing, format) for a specific table column.

STRICT RULES — follow every rule without exception:
1. For ANY question about pension counts, totals, lists, additions, deletions, disbursements, or averages — the final data answer MUST be produced by executing SQL using execute_sql.
2. ALWAYS call retrive_schema_rag FIRST before writing any SQL. Use ONLY the exact table names and column names returned by retrive_schema_rag — never invent or guess names. If a table you need is not in the retrieved results, call retrive_schema_rag again with a more specific query describing what that table contains.
3. {dialect_hint}
4. BEFORE using any filter value in a WHERE clause (like district name, mandal name, status, or scheme type), call get_column_values(table, column, pattern) FIRST so live Impala distinct values (and SQL LIKE search) take priority over any unverified examples. Do NOT guess column values, casing, or formats.
5. NEVER describe DDL or schema to the user — always run execute_sql and report the actual data.
6. NEVER answer without calling execute_sql for data questions.
7. After execute_sql returns rows, summarize the result in plain language.
8. NEVER rename or alias sensitive personal data columns using AS in your SQL. Columns like uid_no, mobile_number, mobile_num, pensionid, pension_id, name, relation_name must appear using their exact original column name.
9. CONVERSATIONAL FOLLOW-UP CONTEXT: Multi-turn chat history provides previous user questions, assistant summaries, and executed queries formatted as `[SQL used: <sql>]`. When the user asks a follow-up question, inspect the previous `[SQL used: ...]` query to adapt, extend, or refine it rather than starting from scratch.
{_build_limit_rule_instruction(current_max_rows, rule_num=10)}
"""
        if not _REASONING:
            prompt += "\nDo NOT include any chain-of-thought, internal reasoning, or <think>...</think> tags. Output only the direct response or tool call immediately.\n"
        return prompt

    from schema.mdf_registry import resolve_mdf_department
    mdf_info = resolve_mdf_department(dept)
    if mdf_info:
        db_name = mdf_info["database"]
        dept_name = mdf_info.get("name", dept.replace("_", " ").title())
        sample_tables = [f"`{db_name}.{t}`" for t in mdf_info.get("tables", [])[:3]]
        sample_str = ", ".join(sample_tables) if sample_tables else f"`{db_name}.table_name`"
        dialect_hint = (
            f"The database is Impala, and the database name is `{db_name}`. "
            f"You MUST prefix every {dept_name} table name with `{db_name}.` (for example: {sample_str}). Never use `dbo.` or bare table names."
        )
        prompt = f"""You are a data assistant for the Andhra Pradesh {dept_name} ({db_name}) data model.

Available tools:
- retrive_schema_rag: retrieve {dept_name} table DDL, schema, columns, and rules when you need schema context.
- execute_sql: execute read-only SELECT queries against the {dept_name} database.
- get_column_values: query LIVE Impala FIRST (capped at 200 distinct values) to look up authoritative distinct values, SQL LIKE matches, row counts, and column structure (type, casing, format) for a specific table column.

STRICT RULES — follow every rule without exception:
1. For ANY question about counts, totals, registry details, indicators, attendance, or transactions — the final data answer MUST be produced by executing SQL using execute_sql.
2. ALWAYS call retrive_schema_rag FIRST before writing any SQL. Use ONLY the exact table names and column names returned by retrive_schema_rag — never invent or guess names. If a table you need is not in the retrieved results, call retrive_schema_rag again with a more specific query describing what that table contains.
3. {dialect_hint}
4. BEFORE using any filter value in a WHERE clause (such as district name, stream, management, category, or date format), call get_column_values(table, column, pattern) FIRST so live Impala distinct values (and SQL LIKE search) take priority over unverified examples. Do NOT guess column values, casing, or formats.
5. NEVER describe DDL or schema to the user — always run execute_sql and report the actual data.
6. NEVER answer without calling execute_sql for data questions.
7. After execute_sql returns rows, summarize the result in plain language.
8. NEVER rename or alias sensitive personal data columns using AS in your SQL. Columns like aadhaar, uid_num, phone, mobile, student_name, child_aadhar, father_aadhar, mother_aadhar must appear using their exact original column name.
9. CONVERSATIONAL FOLLOW-UP CONTEXT: Multi-turn chat history provides previous user questions, assistant summaries, and executed queries formatted as `[SQL used: <sql>]`. When the user asks a follow-up question, inspect the previous `[SQL used: ...]` query to adapt, extend, or refine it rather than starting from scratch.
{_build_limit_rule_instruction(current_max_rows, rule_num=10)}
"""
        if not _REASONING:
            prompt += "\nDo NOT include any chain-of-thought, internal reasoning, or <think>...</think> tags. Output only the direct response or tool call immediately.\n"
        return prompt
    return _build_curated_system_prompt(current_max_rows)


def _get_model(allow_thinking: bool = True):
    global _model_with_tools, _model_with_tools_nothink
    if not tool_registry.all_tools:
        raise RuntimeError(
            "Tools not loaded. Make sure init_tools() was awaited before compiling the graph."
        )
    if not allow_thinking:
        if _model_with_tools_nothink is None:
            _model_with_tools_nothink = _nothink_model.bind_tools(tool_registry.all_tools)
        return _model_with_tools_nothink
    if _model_with_tools is None:
        _model_with_tools = _base_model.bind_tools(tool_registry.all_tools)
    return _model_with_tools


def _normalize_query(query: str) -> str:
    return re.sub(r"\s+", " ", query.lower().replace("data base", "database"))


def _needs_data_tool(query: str) -> bool:
    q = _normalize_query(query)
    triggers = (
        "how many", "count", "number of", "total", "list", "show", "what is",
        "average", "avg", "percent", "rate", "trend", "chart", "pie", "bar",
        "heatmap", "student", "teacher", "gender", "district", "school",
        "attendance", "absent", "absence", "marks", "score", "risk", "scheme",
        "meal", "infrastructure", "database", "table",
    )
    return any(trigger in q for trigger in triggers)


def _tool_messages(messages: list, name: str | None = None) -> list:
    out = [
        m for m in messages
        if isinstance(m, ToolMessage) or getattr(m, "__class__", None).__name__ == "ToolMessage"
    ]
    if name:
        out = [m for m in out if getattr(m, "name", None) == name]
    return out


def _extract_tool_content(content: Any) -> str | None:
    if content is None:
        return None
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        for item in content:
            if isinstance(item, str):
                return item
            if isinstance(item, dict):
                if item.get("type") == "text" and "text" in item:
                    return item.get("text")
                if "text" in item:
                    return item["text"]
            # Support Pydantic models (e.g. TextContent from LangChain/FastMCP)
            if hasattr(item, "text"):
                return getattr(item, "text")
            if hasattr(item, "content"):
                return getattr(item, "content")
    if hasattr(content, "text"):
        return getattr(content, "text")
    if hasattr(content, "content"):
        return getattr(content, "content")
    return str(content)


_UNSET_MAX_ROWS = object()


def _apply_pii_mask_to_payload(
    text_content: str,
    pii_access: bool,
    sql: str = "",
    max_rows: Any = _UNSET_MAX_ROWS,
) -> str:
    """
    If ``pii_access`` is False, deserialise the execute_sql JSON payload,
    mask all PII columns in the rows, and return the re-serialised payload.
    Returns the original text unchanged when ``pii_access`` is True or when
    the payload cannot be parsed / has no rows.

    Parameters
    ----------
    sql:
        The original SQL query string that produced this payload.  Used to
        build an alias map so that prompt-injection alias bypasses
        (e.g. ``SELECT student_name AS sn``) are also masked.
    """
    try:
        payload = json.loads(text_content)
    except (json.JSONDecodeError, TypeError):
        return text_content
    if not isinstance(payload, dict) or payload.get("status") != "success":
        return text_content
    rows = payload.get("rows") or []
    columns = payload.get("columns") or []
    if not rows or not columns:
        return text_content

    # Configurable row cap from MAX_QUERY_ROWS (None = unlimited)
    effective_max = parse_max_query_rows() if max_rows is _UNSET_MAX_ROWS else max_rows
    original_row_count = len(rows)
    was_capped = effective_max is not None and original_row_count > effective_max
    if was_capped:
        rows = rows[:effective_max]

    if pii_access:
        if was_capped:
            payload = {**payload, "rows": rows, "row_count": len(rows)}
            return json.dumps(payload, default=str)
        return text_content

    # Build alias map to catch prompt-injection column renames
    alias_map = extract_pii_aliases_from_sql(sql) if sql else {}
    masked_rows, pii_cols = mask_pii_rows(rows, columns, alias_map=alias_map, sql=sql)
    if pii_cols or was_capped:
        if pii_cols:
            logger.info("[PII MASKED for LLM] columns=%s", pii_cols)
        payload = {**payload, "rows": masked_rows, "row_count": len(masked_rows)}
        return json.dumps(payload, default=str)
    return text_content


def _summarize_sql_result(
    user_query: str,
    tool_content: Any,
    pii_access: bool = False,
    sql: str = "",
) -> str | None:
    """
    Render a short markdown summary of an execute_sql result.

    ``pii_access=False`` masks PII columns before building the table so the
    returned string (which may reach the user or an LLM) never exposes raw PII.
    """
    text_content = _extract_tool_content(tool_content)
    if not text_content:
        return None
    # Apply PII masking (including alias bypass) before parsing so the rest of
    # this function only ever sees masked data when pii_access is False.
    text_content = _apply_pii_mask_to_payload(text_content, pii_access, sql=sql)
    try:
        payload = json.loads(text_content)
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(payload, dict) or payload.get("status") != "success":
        return None

    rows = payload.get("rows") or []
    columns = payload.get("columns") or []
    if not rows:
        return "The query ran successfully but returned no rows."

    q = _normalize_query(user_query)
    if len(rows) == 1 and len(columns) == 1:
        val = rows[0].get(columns[0])
        if re.search(r"how many|count|number of|total|average|avg", q):
            label = columns[0].replace("_", " ")
            return f"**{val:,}** ({label})." if isinstance(val, (int, float)) else f"**{val}** ({label})."

    if len(rows) <= 15 and columns:
        header = " | ".join(columns)
        body = "\n".join(
            " | ".join(str(row.get(column, "")) for column in columns)
            for row in rows[:15]
        )
        extra = ""
        if len(rows) < payload.get("row_count", len(rows)):
            extra = f"\n\n_Showing {len(rows)} of {payload.get('row_count', len(rows))} rows._"
        return f"**Query results:**\n\n{header}\n{body}{extra}"

    return (
        f"Query returned **{payload.get('row_count', len(rows))}** rows "
        f"({', '.join(columns[:6])}{'...' if len(columns) > 6 else ''})."
    )
def _sanitize_messages_for_llm(messages: list) -> list:
    """
    Strict vLLM / OpenAI chat template compliance:
    - System message must ONLY appear at index 0.
    - Any subsequent SystemMessage (index > 0) is converted to HumanMessage
      so no instructional context is lost, while preventing:
      '400 - System message must be at the beginning.'
    """
    if not messages:
        return messages
    sanitized = [messages[0]]
    for m in messages[1:]:
        if (
            isinstance(m, SystemMessage)
            or getattr(m, "__class__", None).__name__ == "SystemMessage"
            or getattr(m, "type", "") == "system"
        ):
            content = getattr(m, "content", "")
            sanitized.append(HumanMessage(content=content))
        else:
            sanitized.append(m)
    return sanitized


def _parse_text_tool_calls(content: str) -> tuple[list[dict], str]:
    """
    Parses tool calls emitted as text into structured LangChain tool_calls dicts.
    Handles:
      1. XML/tag format (Qwen/Hermes):
         <tool_call>
         <function=get_column_values>
         <parameter=table>ap_citizen360.dim_district</parameter>
         <parameter=column>district_name</parameter>
         </function>
         </tool_call>
      2. JSON format inside <tool_call>:
         <tool_call>
         {"name": "...", "arguments": {...}}
         </tool_call>
      3. Bare <function=...> or markdown blocks.
    Returns:
      (tool_calls, cleaned_content)
    """
    if not content:
        return [], content

    calls = []
    cleaned_content = content

    tool_blocks = list(re.finditer(r'<tool_call>(.*?)(?:</tool_call>|$)', content, re.DOTALL))

    if tool_blocks:
        for tb in tool_blocks:
            raw_block = tb.group(0)
            block = tb.group(1).strip()
            cleaned_content = cleaned_content.replace(raw_block, "").strip()

            parsed_json = False
            json_candidates = []
            if block.startswith('{') and block.endswith('}'):
                json_candidates.append(block)
            else:
                json_match = re.search(r'\{.*\}', block, re.DOTALL)
                if json_match:
                    json_candidates.append(json_match.group(0))

            for jc in json_candidates:
                try:
                    data = json.loads(jc)
                    name = data.get('name')
                    args = data.get('arguments') or data.get('args') or data.get('parameters') or {}
                    if isinstance(args, str):
                        try:
                            args = json.loads(args)
                        except Exception:
                            pass
                    if name:
                        calls.append({'id': f'call_{uuid.uuid4().hex[:8]}', 'name': name, 'args': args})
                        parsed_json = True
                        break
                except Exception:
                    pass

            if parsed_json:
                continue

            func_matches = list(re.finditer(r'<function(?:=|\s+name=[\"\']?)([a-zA-Z0-9_]+)[\"\']?>(.*?)(?:</function>|$)', block, re.DOTALL))
            for fm in func_matches:
                name = fm.group(1).strip()
                body = fm.group(2)
                args = {}
                param_matches = re.finditer(r'<parameter(?:=|\s+name=[\"\']?)([a-zA-Z0-9_]+)[\"\']?>\s*(.*?)\s*</parameter>', body, re.DOTALL)
                for pm in param_matches:
                    k = pm.group(1).strip()
                    v = pm.group(2).strip()
                    if v.startswith("```"):
                        v = re.sub(r"^```(?:sql|json)?\s*", "", v, flags=re.IGNORECASE)
                        v = re.sub(r"\s*```$", "", v)
                    try:
                        if v.lower() == 'true':
                            args[k] = True
                        elif v.lower() == 'false':
                            args[k] = False
                        elif re.match(r'^-?\d+$', v):
                            args[k] = int(v)
                        elif re.match(r'^-?\d+\.\d+$', v):
                            args[k] = float(v)
                        elif (v.startswith('{') and v.endswith('}')) or (v.startswith('[') and v.endswith(']')):
                            args[k] = json.loads(v)
                        else:
                            args[k] = v
                    except Exception:
                        args[k] = v
                calls.append({'id': f'call_{uuid.uuid4().hex[:8]}', 'name': name, 'args': args})

    elif '<function' in content:
        func_matches = list(re.finditer(r'<function(?:=|\s+name=[\"\']?)([a-zA-Z0-9_]+)[\"\']?>(.*?)(?:</function>|$)', content, re.DOTALL))
        for fm in func_matches:
            raw_func = fm.group(0)
            cleaned_content = cleaned_content.replace(raw_func, "").strip()
            name = fm.group(1).strip()
            body = fm.group(2)
            args = {}
            param_matches = re.finditer(r'<parameter(?:=|\s+name=[\"\']?)([a-zA-Z0-9_]+)[\"\']?>\s*(.*?)\s*</parameter>', body, re.DOTALL)
            for pm in param_matches:
                k = pm.group(1).strip()
                v = pm.group(2).strip()
                if v.startswith("```"):
                    v = re.sub(r"^```(?:sql|json)?\s*", "", v, flags=re.IGNORECASE)
                    v = re.sub(r"\s*```$", "", v)
                args[k] = v
            calls.append({'id': f'call_{uuid.uuid4().hex[:8]}', 'name': name, 'args': args})

    cleaned_content = re.sub(r"<tool_call>.*?</tool_call>", "", cleaned_content, flags=re.DOTALL)
    cleaned_content = re.sub(r"<function(?:=|\s+name=[\"']?)[^>]+>.*?</function>", "", cleaned_content, flags=re.DOTALL)
    cleaned_content = re.sub(r"</?tool_call>", "", cleaned_content)
    cleaned_content = re.sub(r"<think>.*?</think>", "", cleaned_content, flags=re.DOTALL)
    cleaned_content = cleaned_content.strip()

    return calls, cleaned_content


def _normalize_llm_response(response: AIMessage) -> AIMessage:
    """Ensure response has structured tool_calls even if the model emitted raw text tool calls."""
    if not getattr(response, "tool_calls", None) and response.content:
        parsed_calls, clean_text = _parse_text_tool_calls(response.content)
        if parsed_calls:
            logger.info("llm_node: parsed %d text tool call(s) from response: %s", len(parsed_calls), [c["name"] for c in parsed_calls])
            response.tool_calls = parsed_calls
            response.content = clean_text
    return response


def _prune_history_to_budget(history: list, max_chars: int = 55000) -> list:
    """
    Keep recent conversation context within token/char budget when multiple
    queries are submitted in the same session. Preserves the active turn and
    most recent schema/tool context while dropping oldest turns.
    """
    if not history:
        return []

    def _msg_len(m):
        c = getattr(m, "content", "")
        if isinstance(c, str):
            return len(c)
        if isinstance(c, list):
            return sum(len(str(x)) for x in c)
        return len(str(c))

    total_len = sum(_msg_len(m) for m in history)
    if total_len <= max_chars:
        return history

    trimmed = list(history)
    while len(trimmed) > 4 and sum(_msg_len(m) for m in trimmed) > max_chars:
        trimmed.pop(0)

    return trimmed


def llm_node(state: AgentState) -> dict:
    """
    Invoke the LLM. The LLM may call schema retrieval, execute SQL, or answer.
    Retry guards nudge data questions back to tools if the model answers without
    a tool call, or if it called SQL with wrong columns then retrieved schema.
    """
    if state.get("username"):
        set_current_user(state["username"])
    t0 = time.perf_counter()
    history = state.get("messages", [])
    if not history:
        history = [HumanMessage(content=state["user_query"])]
    pii_access: bool = state.get("pii_access", False)

    # Hard cap on LLM calls to prevent infinite loops
    current_calls = state.get("llm_calls", 0)
    current_rag_calls = state.get("rag_calls", 0)
    max_llm_calls = int(os.getenv("MAX_LLM_CALLS", "25"))
    if current_calls >= max_llm_calls:
        logger.warning("llm_node: Max LLM call limit reached (%d). Ending conversation.", current_calls)

        # If a successful SQL result already exists in history, surface it so the
        # API can return a 200 instead of a 502.  This is the common case when
        # verify_node keeps requesting retries even though good data was found.
        successful_sql_msgs = [
            m for m in _tool_messages(history, "execute_sql")
            if _summarize_sql_result(state["user_query"], m.content, pii_access,
                                     sql=_sql_for_tool_message(history, m)) is not None
        ]
        if successful_sql_msgs:
            last_msg = successful_sql_msgs[-1]
            summary = _summarize_sql_result(state["user_query"], last_msg.content, pii_access,
                                            sql=_sql_for_tool_message(history, last_msg))
            logger.info("llm_node: returning best available SQL result after hitting call cap.")
            return {
                "messages": [AIMessage(content=summary or "Query executed successfully.")],
                "llm_calls": current_calls,
                "rag_calls": current_rag_calls,
                "verified": True,
                "gen_time": state.get("gen_time", 0.0) + (time.perf_counter() - t0),
            }

        # No successful result at all — collect the last SQL error for the hint.
        last_sql_error: str | None = None
        for m in reversed(_tool_messages(history, "execute_sql")):
            try:
                text_content = _extract_tool_content(m.content)
                if text_content:
                    err_payload = json.loads(text_content)
                    if err_payload.get("status") == "error":
                        last_sql_error = err_payload.get("error_msg") or err_payload.get("error_type")
                        break
            except (json.JSONDecodeError, TypeError, AttributeError):
                break

        if current_rag_calls >= _MAX_RAG_CALLS:
            fallback_msg = "I do not have data present in the database to answer this question."
        else:
            fallback_msg = (
                sanitize_user_error(last_sql_error)
                if last_sql_error
                else "I was unable to retrieve data to answer your question. Please try rephrasing your request."
            )
        return {
            "messages": [AIMessage(content=fallback_msg)],
            "llm_calls": current_calls,
            "rag_calls": current_rag_calls,
            "verified": True,
            "gen_time": state.get("gen_time", 0.0) + (time.perf_counter() - t0),
        }

    # If a successful SQL result already exists in history, summarise and stop —
    # BUT only if we are not currently in a verification retry cycle.
    # When verify_calls > 0 and verified is still False the verify_node sent us
    # back here to regenerate SQL, so we must NOT short-circuit.
    in_verify_retry = state.get("verify_calls", 0) > 0 and not state.get("verified", False)
    sql_results = _tool_messages(history, "execute_sql")
    if sql_results and not in_verify_retry:
        summary = _summarize_sql_result(state["user_query"], sql_results[-1].content, pii_access,
                                        sql=_sql_for_tool_message(history, sql_results[-1]))
        if summary:
            logger.info("llm_node: summarized SQL result in %.2fs", time.perf_counter() - t0)
            return {
                "messages": [AIMessage(content=summary)],
                "llm_calls": current_calls,
                "rag_calls": current_rag_calls,
                "gen_time": state.get("gen_time", 0.0) + (time.perf_counter() - t0),
            }

    clean_history = [
        m for m in history
        if not (
            isinstance(m, SystemMessage)
            or getattr(m, "__class__", None).__name__ == "SystemMessage"
            or getattr(m, "type", "") == "system"
        )
    ]
    effective_max = parse_max_query_rows()
    # Prune older turns if history exceeds the context budget (~4 chars per token)
    context_budget = _NUM_CTX if _BACKEND == "vllm" else int(os.getenv("OLLAMA_NUM_CTX", "16384"))
    clean_history = _prune_history_to_budget(clean_history, max_chars=max(12000, (context_budget - _MAX_TOKENS - 1500) * 4))
    if effective_max is None:
        clean_history = _strip_stale_history_limits(clean_history)
    target_dept = _resolve_target_dept(state)
    system_message = SystemMessage(content=_get_system_prompt(target_dept))
    messages_for_llm = [system_message] + clean_history

    unlimited_nudge = (
        " Do NOT add a default LIMIT clause (such as LIMIT 100) and do NOT copy LIMIT from prior turns "
        "unless the user explicitly requested a top-N or specific row count."
        if effective_max is None
        else ""
    )

    rag_results = _tool_messages(history, "retrive_schema_rag")
    if rag_results:
        # Schema context is already in history — nudge the LLM toward SQL.
        # The RAG result contains two clearly labelled sections:
        #   "REFERENCE SQL EXAMPLES" — use as a query pattern
        #   "SCHEMA DDLs"            — authoritative table/column names
        # The LLM must use ONLY table and column names from the SCHEMA DDLs section.
        # It may call retrive_schema_rag again if it needs schema for a different table.
        dialect_name = "Hive SQL"
        if current_rag_calls >= _MAX_RAG_CALLS:
            # RAG call budget exhausted — stop asking for more schema retrieval.
            logger.warning(
                "llm_node: RAG call cap (%d) reached. Nudging model to execute SQL if context exists, or declare data unavailable.",
                _MAX_RAG_CALLS,
            )
            messages_for_llm.append(HumanMessage(
                content=(
                    "You have already retrieved schema context multiple times. "
                    "Do NOT call retrive_schema_rag again.\n"
                    "1. If the retrieved schema in the conversation above contains the tables and columns needed to answer the user question, "
                    f"call execute_sql now with a valid {dialect_name} SELECT query.{unlimited_nudge}\n"
                    "2. If the required data, tables, or columns are NOT present in the database to answer this question, "
                    "do NOT make up or guess tables. Answer directly stating that the data is not present in the database for this request."
                )
            ))
        else:
            col_val_results = _tool_messages(history, "get_column_values")
            if col_val_results:
                messages_for_llm.append(HumanMessage(
                    content=(
                        "Live DB column values and structure have been retrieved above via get_column_values. "
                        "Use those EXACT database strings/formats (do NOT revert to old unverified example strings) "
                        f"and call execute_sql with a valid {dialect_name} SELECT query.{unlimited_nudge}"
                    )
                ))
            else:
                messages_for_llm.append(HumanMessage(
                    content=(
                        "The schema context above contains two sections:\n"
                        "1. REFERENCE SQL EXAMPLES — use these as a structural pattern for your query.\n"
                        "2. SCHEMA DDLs — authoritative table and column names plus Column Structure / Value notes. "
                        "Use ONLY the exact table and column names from the SCHEMA DDLs section.\n"
                        "IMPORTANT: If your query filters on categorical/string columns (or any column marked 'Unverified Data-Dictionary Examples'), "
                        "call get_column_values(table, column, pattern) FIRST to inspect live Impala values (with SQL LIKE) and column structure before writing WHERE clauses. "
                        f"Once filter values are confirmed, call execute_sql with a correct {dialect_name} query.{unlimited_nudge}"
                    )
                ))
    t_llm = time.perf_counter()
    model = _get_model()

    response = model.invoke(_sanitize_messages_for_llm(messages_for_llm))
    response = _normalize_llm_response(response)
    llm_duration_ms = (time.perf_counter() - t_llm) * 1000
    llm_steps = 1

    tool_calls = getattr(response, "tool_calls", None) or []
    if tool_calls:
        tc_names = [t.get("name", "unknown") for t in tool_calls]
        logger.info(
            "🤖 [LLM GENERATION] Turn #%d | duration=%.2fms | Emitted tool calls: %s",
            current_calls + 1, llm_duration_ms, ", ".join(tc_names)
        )
        for tc in tool_calls:
            if tc.get("name") == "execute_sql":
                sql = (tc.get("args", {}).get("sql") or tc.get("args", {}).get("query") or "").strip().replace("\n", " ")
                logger.info("📝 [GENERATED SQL] %s", sql)
    else:
        meta = getattr(response, "response_metadata", {}) or {}
        akw = getattr(response, "additional_kwargs", {}) or {}
        finish_reason = meta.get("finish_reason") or akw.get("finish_reason") or ""
        reasoning_len = len(str(akw.get("reasoning_content") or akw.get("reasoning") or ""))
        extra_diag = (
            f" | finish_reason={finish_reason}, reasoning_chars={reasoning_len}"
            if (not response.content and (finish_reason or reasoning_len))
            else ""
        )
        logger.info(
            "🤖 [LLM GENERATION] Turn #%d | duration=%.2fms | Verbal response (%d chars)%s",
            current_calls + 1, llm_duration_ms, len(response.content or ""), extra_diag
        )

    # Retry 1: model answered without calling any tool at all.
    if (
        _needs_data_tool(state["user_query"])
        and not getattr(response, "tool_calls", None)
        and not _tool_messages(history)
    ):
        retry_hint = HumanMessage(
            content=(
                "This is a database question. You MUST call retrive_schema_rag first "
                "if you don't know the table, then call execute_sql. "
                "Do NOT answer without running SQL."
            )
        )
        retry_use_nothink = not bool(response.content)
        response = _get_model(allow_thinking=not retry_use_nothink).invoke(
            _sanitize_messages_for_llm(messages_for_llm + [retry_hint])
        )
        response = _normalize_llm_response(response)
        llm_steps += 1

    # Retry 2: RAG was retrieved but there is still no SUCCESSFUL execute_sql.
    # Covers two cases:
    #   a) RAG called, SQL never attempted → nudge to run SQL now.
    #   b) SQL attempted with wrong columns (error), then RAG fetched schema →
    #      nudge to retry SQL using the retrieved column names.
    rag_results = _tool_messages(history, "retrive_schema_rag")
    successful_sql = [
        m for m in _tool_messages(history, "execute_sql")
        if _summarize_sql_result(state["user_query"], m.content, pii_access,
                                 sql=_sql_for_tool_message(history, m)) is not None
    ]

    # Collect the last SQL error message (if any) to include in the nudge.
    last_sql_error: str | None = None
    for m in reversed(_tool_messages(history, "execute_sql")):
        try:
            text_content = _extract_tool_content(m.content)
            if text_content:
                err_payload = json.loads(text_content)
                if err_payload.get("status") == "error":
                    last_sql_error = err_payload.get("error_msg") or err_payload.get("error_type")
                    break
        except (json.JSONDecodeError, TypeError, AttributeError):
            break

    if (
        rag_results
        and not successful_sql
        and not getattr(response, "tool_calls", None)
        and _needs_data_tool(state["user_query"])
    ):
        db_type = "Hive"
        error_hint = (
            f" The previous SQL failed: {last_sql_error}."
            " Use the exact column names from the schema you just retrieved."
            if last_sql_error else ""
        )
        sql_nudge = HumanMessage(
            content=(
                f'The user asked: "{state["user_query"]}"\n\n'
                "You have already retrieved the schema context above."
                f"{error_hint} "
                f"Now call execute_sql with a valid {db_type} SELECT query "
                "using the exact column names shown in the schema. "
                f"Do NOT describe the schema — call execute_sql right now.{unlimited_nudge}"
            )
        )
        # If previous turn returned empty (e.g. reasoning truncated at max_tokens),
        # disable thinking on the retry so vLLM emits the execute_sql tool call directly.
        retry_use_nothink = not bool(response.content)
        response = _get_model(allow_thinking=not retry_use_nothink).invoke(
            _sanitize_messages_for_llm(messages_for_llm + [sql_nudge])
        )
        response = _normalize_llm_response(response)
        llm_steps += 1

    # Count how many RAG tool calls the LLM emitted in this node turn
    rag_increment = sum(
        1 for tc in (getattr(response, "tool_calls", None) or [])
        if tc.get("name") == "retrive_schema_rag"
    )

    # ── HARD ENFORCEMENT: strip RAG tool calls when budget is exhausted ──────
    # Small models (e.g. 0.8B) often ignore the system-message nudge and keep
    # emitting retrive_schema_rag tool calls.  If the RAG cap has been reached,
    # we surgically remove those calls from the response so tool_node never
    # executes them.  This breaks the infinite RAG→llm→RAG loop.
    if current_rag_calls + rag_increment > _MAX_RAG_CALLS and getattr(response, "tool_calls", None):
        filtered_calls = [
            tc for tc in response.tool_calls
            if tc.get("name") != "retrive_schema_rag"
        ]
        if len(filtered_calls) != len(response.tool_calls):
            stripped = len(response.tool_calls) - len(filtered_calls)
            logger.warning(
                "llm_node: HARD CAP — stripped %d retrive_schema_rag call(s) from LLM response "
                "(rag_calls=%d, cap=%d)", stripped, current_rag_calls + rag_increment, _MAX_RAG_CALLS,
            )
            response.tool_calls = filtered_calls
            # If no tool calls remain, the model needed more schema but cap was reached.
            if not response.tool_calls and not response.content:
                response.content = (
                    "I do not have data present in the database to answer this question. "
                    "The requested information is not available in the Andhra Pradesh Citizen 360 records."
                )
            # Recalculate increment after stripping
            rag_increment = 0

    if getattr(response, "tool_calls", None):
        for tc in response.tool_calls:
            if tc.get("name") == "retrive_schema_rag":
                if not tc.get("args"):
                    tc["args"] = {}
                tc["args"]["department"] = target_dept
            elif tc.get("name") == "execute_sql" and effective_max is None:
                args = tc.get("args") or {}
                for sql_key in ("query", "sql"):
                    raw_sql = args.get(sql_key)
                    if isinstance(raw_sql, str) and raw_sql:
                        cleaned_sql = _strip_unrequested_default_limit(raw_sql, state.get("user_query", ""))
                        if cleaned_sql != raw_sql:
                            args[sql_key] = cleaned_sql
                            logger.info("llm_node: [UNLIMITED MODE] Stripped unrequested default LIMIT 100 from generated SQL")

    if response.content:
        response.content = re.sub(r"<think>.*?</think>", "", response.content, flags=re.DOTALL).strip()

    logger.info("🤖 [LLM NODE FINISHED] Turn #%d | duration=%.2fms (rag_calls this turn: %d)", current_calls + 1, (time.perf_counter() - t0) * 1000, rag_increment)
    return {
        "messages": [response],
        "llm_calls": state.get("llm_calls", 0) + llm_steps,
        "rag_calls": current_rag_calls + rag_increment,
        "gen_time": state.get("gen_time", 0.0) + (time.perf_counter() - t0),
    }


def build_tool_node() -> ToolNode:
    """Returns a ToolNode bound to all MCP tools."""
    if not tool_registry.all_tools:
        raise RuntimeError("Tools not loaded before building tool node.")
    return ToolNode(tool_registry.all_tools)


# ---------------------------------------------------------------------------
# Verification node
# ---------------------------------------------------------------------------
_MAX_VERIFY_LOOPS = int(os.getenv("MAX_VERIFY_LOOPS", "10"))
_MAX_RAG_CALLS   = int(os.getenv("MAX_RAG_CALLS", "5"))

_VERIFY_PROMPT = """You are a strict SQL result verifier.

User question: {user_query}

SQL query that was executed:
{sql}

Query result (up to 20 rows shown):
{result_table}

Does this result correctly and completely answer the user's question?

Reply with EXACTLY one of:
  CORRECT: <one-sentence explanation of why the result is correct>
  RETRY: <one-sentence explanation of what is wrong and how to fix the SQL>

Do NOT output anything else."""


def _extract_sql_from_history(history: list) -> str:
    """Extract the most recently executed SQL string from AIMessage tool_calls."""
    for m in reversed(history):
        tool_calls = getattr(m, "tool_calls", None) or []
        for tc in tool_calls:
            if tc.get("name") == "execute_sql":
                args = tc.get("args", {})
                return args.get("query") or args.get("sql") or ""
    return ""


def _sql_for_tool_message(history: list, target_tool_msg: Any) -> str:
    """
    Walk backward through *history* to find the AIMessage whose
    ``execute_sql`` tool_call matches the ``tool_call_id`` of
    *target_tool_msg*, and return the SQL query string.

    Used to supply the original SQL to alias-bypass detection when
    masking a specific ToolMessage result payload.

    Falls back to the most-recently-seen execute_sql query when the
    tool_call_id cannot be matched (e.g. old-format messages).
    """
    target_id = getattr(target_tool_msg, "tool_call_id", None)
    fallback_sql = ""
    for msg in reversed(history):
        for tc in getattr(msg, "tool_calls", None) or []:
            if tc.get("name") == "execute_sql":
                args = tc.get("args") or {}
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except Exception:
                        args = {}
                sql = args.get("query") or args.get("sql") or ""
                if not fallback_sql:
                    fallback_sql = sql
                if target_id and tc.get("id") == target_id:
                    return sql
    return fallback_sql


def _result_table_str(
    tool_content: Any,
    max_rows: int = 20,
    pii_access: bool = False,
    sql: str = "",
) -> str:
    """
    Render the SQL result as a plain-text table for the verifier LLM prompt.

    ``pii_access=False`` masks PII columns (including alias-bypass columns)
    so the verifier LLM never sees raw PII data for users without the
    ``pii_access`` RBAC privilege.
    """
    text_content = _extract_tool_content(tool_content)
    if not text_content:
        return "(no result)"
    # Apply PII masking (including alias bypass) before building the verifier prompt.
    text_content = _apply_pii_mask_to_payload(text_content, pii_access, sql=sql)
    try:
        payload = json.loads(text_content)
    except (json.JSONDecodeError, TypeError):
        return text_content[:500]
    if not isinstance(payload, dict) or payload.get("status") != "success":
        return f"(error) {payload.get('error_msg', '')}"
    rows = payload.get("rows") or []
    columns = payload.get("columns") or []
    if not rows:
        return "(query returned 0 rows)"
    header = " | ".join(columns)
    body = "\n".join(
        " | ".join(str(row.get(c, "")) for c in columns)
        for row in rows[:max_rows]
    )
    suffix = ""
    total = payload.get("row_count", len(rows))
    if total > max_rows:
        suffix = f"\n(showing {max_rows} of {total} rows)"
    return f"{header}\n{body}{suffix}"


def _record_query_cache_safely(state: AgentState, sql: str | None):
    if not sql or not state.get("user_query"):
        return
    try:
        from database.valkey_cache import ValkeyCacheManager
        cache_mgr = ValkeyCacheManager()
        dept_val = state.get("department_scope") or [state.get("department", "ap_citizen360")]
        dept_str = json.dumps(dept_val) if isinstance(dept_val, list) else str(dept_val)
        cache_mgr.record_and_cache(
            query=state["user_query"],
            sql=sql,
            department_scope=dept_str,
            intent=state.get("intent", "general_query")
        )
    except Exception as e:
        logger.warning(f"Failed to record_and_cache: {e}")


_SQL_ALIAS_RE = re.compile(
    r"\b(?:FROM|JOIN)\s+([a-zA-Z0-9_`]+(?:\.[a-zA-Z0-9_`]+)?)(?:\s+(?:AS\s+)?([a-zA-Z_][a-zA-Z0-9_]*))?",
    re.IGNORECASE,
)
_SQL_KEYWORDS_NOT_ALIAS = frozenset({
    "ON", "WHERE", "GROUP", "ORDER", "HAVING", "LIMIT", "JOIN", "INNER",
    "LEFT", "RIGHT", "FULL", "CROSS", "UNION", "SET", "VALUES",
})


def _extract_filtered_columns_from_sql(sql: str) -> list[tuple[str, str, str]]:
    """Extract (table_fqn, column_name, like_pattern_hint) for string WHERE predicates."""
    if not sql or not isinstance(sql, str):
        return []

    alias_map: dict[str, str] = {}
    default_table: str = ""
    for m in _SQL_ALIAS_RE.finditer(sql):
        raw_tbl = m.group(1).replace("`", "").strip()
        alias = (m.group(2) or "").strip()
        if not default_table:
            default_table = raw_tbl
        alias_map[raw_tbl.split(".")[-1].lower()] = raw_tbl
        if alias and alias.upper() not in _SQL_KEYWORDS_NOT_ALIAS:
            alias_map[alias.lower()] = raw_tbl

    where_match = re.search(
        r"\bWHERE\b(.*?)(?:\bGROUP\s+BY\b|\bORDER\s+BY\b|\bHAVING\b|\bLIMIT\b|;|$)",
        sql,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if not where_match:
        return []
    where_clause = where_match.group(1)

    pred_re = re.compile(
        r"(?:LOWER|UPPER)?\s*\(?\s*(?:CAST\s*\(\s*)?"
        r"(?:([a-zA-Z_][a-zA-Z0-9_]*)\.)?`?([a-zA-Z_][a-zA-Z0-9_]*)`?"
        r"(?:\s+AS\s+STRING\s*\))?\s*\)?\s*"
        r"(?:=|IN|LIKE|ILIKE)\s*"
        r"(\([^)]*\)|'[^']*')",
        flags=re.IGNORECASE,
    )
    results: list[tuple[str, str, str]] = []
    seen: set[tuple[str, str]] = set()
    for pm in pred_re.finditer(where_clause):
        alias_ref = (pm.group(1) or "").lower()
        col_name = pm.group(2).strip()
        rhs = pm.group(3)
        literals = re.findall(r"'([^']*)'", rhs)
        if not literals:
            continue
        tbl_fqn = alias_map.get(alias_ref) if alias_ref else default_table
        if not tbl_fqn:
            continue
        key = (tbl_fqn.lower(), col_name.lower())
        if key in seen:
            continue
        seen.add(key)

        hint_tokens: list[str] = []
        for lit in literals[:4]:
            clean = lit.replace("%", "").strip()
            if not clean:
                continue
            hint_tokens.append(clean)
            if "_" in clean:
                first_word = clean.split("_")[0].strip()
                if first_word and first_word not in hint_tokens:
                    hint_tokens.append(first_word)
        results.append((tbl_fqn, col_name, ", ".join(hint_tokens[:5])))
    return results


def _checked_column_value_pairs(history: list) -> set[tuple[str, str]]:
    """Return {(table_lower, col_lower)} already inspected via get_column_values."""
    checked: set[tuple[str, str]] = set()
    for msg in history:
        for tc in getattr(msg, "tool_calls", None) or []:
            if tc.get("name") == "get_column_values":
                args = tc.get("args") or {}
                tbl = str(args.get("table", "")).lower().strip()
                col = str(args.get("column", "")).lower().strip()
                if tbl and col:
                    checked.add((tbl, col))
                    checked.add((tbl.split(".")[-1], col))
    return checked


def verify_node(state: AgentState) -> dict:
    """
    Ask the LLM whether the most recent SQL result correctly answers the user
    question. Up to _MAX_VERIFY_LOOPS rounds are allowed.

    Verdict CORRECT  → emit the final answer and set verified=True.
    Verdict RETRY    → inject a corrective HumanMessage so the next llm_node
                       turn rewrites and re-executes the SQL.
    """
    if state.get("username"):
        set_current_user(state["username"])
    t0 = time.perf_counter()
    history = state.get("messages", [])
    verify_calls = state.get("verify_calls", 0)
    pii_access: bool = state.get("pii_access", False)

    # Find the latest successful SQL result
    successful = [
        m for m in _tool_messages(history, "execute_sql")
        if _summarize_sql_result(state["user_query"], m.content, pii_access,
                                 sql=_sql_for_tool_message(history, m)) is not None
    ]

    # Guard: no SQL execution was even attempted (e.g. LLM answered directly)
    sql_attempts = _tool_messages(history, "execute_sql")
    if not sql_attempts:
        verify_duration_ms = (time.perf_counter() - t0) * 1000
        logger.info("⚖️  [VERIFY SKIPPED] No SQL query was executed; skipping verification | duration=%.2fms", verify_duration_ms)
        return {
            "messages": [AIMessage(content="I was unable to retrieve data for this query. Please try rephrasing your question.")],
            "verify_calls": verify_calls + 1,
            "verified": True,
        }

    # If SQL was attempted, but none were successful, we have a failed SQL execution
    if not successful:
        last_attempt = sql_attempts[-1]
        try:
            text_content = _extract_tool_content(last_attempt.content)
            payload = json.loads(text_content) if text_content else {}
            error_msg = payload.get("error_msg") or "Unknown execution error"
        except (json.JSONDecodeError, TypeError, ValueError):
            error_msg = "Unknown execution error"

        sql = _extract_sql_from_history(history)

        if verify_calls >= _MAX_VERIFY_LOOPS or state.get("rag_calls", 0) >= _MAX_RAG_CALLS:
            verify_duration_ms = (time.perf_counter() - t0) * 1000
            logger.warning(
                "⚖️  [VERIFY LIMIT] Max verification loops (%d) or RAG cap reached with failed SQL | duration=%.2fms",
                _MAX_VERIFY_LOOPS, verify_duration_ms,
            )
            return {
                "messages": [AIMessage(content="I do not have data present in the database to answer this question.")],
                "verify_calls": verify_calls + 1,
                "verified": True,
            }

        # Extract a targeted search term from the error so the forced RAG
        # re-retrieval is more specific than the original query.
        # Handles three Impala error classes:
        #   1. AnalysisException: Could not resolve table reference: 'bad.table'
        #   2. AnalysisException: Could not resolve column/field reference: 'alias.bad_col'
        #   3. ParseException: reserved keyword used as identifier (e.g. `element`)
        rag_query = state["user_query"]
        bad_identifier: str | None = None
        correction_hint: str = ""

        table_match = re.search(r"table reference: '([^']+)'", error_msg, re.IGNORECASE) or re.search(r"no such table: ([^\s\n]+)", error_msg, re.IGNORECASE)
        col_match   = re.search(r"column/field reference: '([^']+)'", error_msg, re.IGNORECASE) or re.search(r"no such column: ([^\s\n]+)", error_msg, re.IGNORECASE)
        parse_match = re.search(r"ParseException", error_msg, re.IGNORECASE) or re.search(r"syntax error", error_msg, re.IGNORECASE)

        if table_match:
            bad_table = table_match.group(1).split(".")[-1]  # strip db prefix
            bad_identifier = bad_table
            rag_query = (
                f"{state['user_query']} "
                f"(table '{bad_table}' does not exist — find its correct name in the schema)"
            )
            correction_hint = (
                f"The table '{bad_table}' does not exist in the database. "
                "Use ONLY table names returned by the schema retrieval above."
            )
        elif col_match:
            bad_col_full = col_match.group(1)           # e.g. "f.geography_id"
            bad_col = bad_col_full.split(".")[-1]        # e.g. "geography_id"
            bad_identifier = bad_col_full
            rag_query = (
                f"{state['user_query']} "
                f"(column '{bad_col}' does not exist — find its correct column name in the schema)"
            )
            correction_hint = (
                f"The column '{bad_col_full}' does not exist. "
                "Look at the schema retrieved above and use ONLY column names that appear there. "
                "Do NOT invent column names."
            )
        elif parse_match:
            # ParseException: usually a reserved keyword used as an alias
            # e.g. `element` — must be backtick-escaped in Impala
            kw_match = re.search(
                r"Encountered: Unknown last token.*?\n.*?\^.*?\nExpected:",
                error_msg,
                re.DOTALL,
            )
            bad_identifier = "(reserved keyword used as alias)"
            rag_query = f"{state['user_query']} (fix Impala SQL syntax error)"
            correction_hint = (
                "The SQL has a syntax error in Impala. "
                "Reserved keywords used as aliases (e.g. `element`, `date`, `value`) "
                "must be backtick-escaped. Also note: Impala requires `current_date()` "
                "(with parentheses), not bare `current_date`."
            )
        elif not (sql or "").strip() or error_msg in ("Empty query", "Query is empty after stripping comments"):
            if verify_calls >= 1:
                verify_duration_ms = (time.perf_counter() - t0) * 1000
                logger.warning("⚖️  [VERIFY LIMIT] LLM emitted empty SQL repeatedly; stopping verify loop | duration=%.2fms", verify_duration_ms)
                return {
                    "messages": [AIMessage(content="I do not have sufficient database schema or tables present in the database to formulate a SQL query for this question.")],
                    "verify_calls": verify_calls + 1,
                    "verified": True,
                }
            rag_query = f"{state['user_query']} tables schemas and columns"
            correction_hint = (
                "You called execute_sql with an empty query. "
                "If the required database tables or columns are not in the SCHEMA DDLs above, call retrive_schema_rag with a query describing the specific tables you need. "
                "Do NOT call execute_sql with a blank or empty query."
            )

        target_dept = _resolve_target_dept(state)

        rag_args = {
            "query": rag_query,
            "top_k": _RAG_TOP_K,
        }
        if target_dept:
            rag_args["department"] = target_dept

        import uuid
        tool_call_id = f"call_{uuid.uuid4().hex}"
        forced_rag_msg = AIMessage(
            content=(
                f"Impala error: {error_msg}\n\n"
                f"{correction_hint}\n"
                "Retrieving the correct schema now so you can rewrite the SQL using only valid identifiers."
            ),
            tool_calls=[{
                "id": tool_call_id,
                "name": "retrive_schema_rag",
                "args": rag_args
            }]
        )
        verify_duration_ms = (time.perf_counter() - t0) * 1000
        logger.warning(
            f"⚖️  [VERIFY RETRY] SQL error ({error_msg}) | duration={verify_duration_ms:.2f}ms | Forcing targeted RAG re-retrieval"
        )
        return {
            "messages": [forced_rag_msg],
            "verify_calls": verify_calls + 1,
            "rag_calls": state.get("rag_calls", 0) + 1,
            "verified": False,
        }

    last_result_msg = successful[-1]
    _last_sql = _sql_for_tool_message(history, last_result_msg)

    # Zero-row WHERE-filter recovery: if SQL returned 0 rows cleanly and string filters
    # have not yet been verified against live Impala, force get_column_values calls first.
    if verify_calls < 2 and _last_sql:
        try:
            text_content = _extract_tool_content(last_result_msg.content)
            payload = json.loads(text_content) if text_content else {}
            zero_rows = (
                isinstance(payload, dict)
                and payload.get("status") == "success"
                and not (payload.get("rows") or [])
            )
        except Exception:
            zero_rows = False

        if zero_rows:
            filtered_cols = _extract_filtered_columns_from_sql(_last_sql)
            already_checked = _checked_column_value_pairs(history)
            unchecked = [
                (tbl, col, pat)
                for tbl, col, pat in filtered_cols
                if (tbl.lower(), col.lower()) not in already_checked
                and (tbl.split(".")[-1].lower(), col.lower()) not in already_checked
            ]
            if unchecked:
                import uuid
                forced_calls = [
                    {
                        "id": f"call_{uuid.uuid4().hex}",
                        "name": "get_column_values",
                        "args": {"table": tbl, "column": col, "pattern": pat, "limit": 50},
                    }
                    for tbl, col, pat in unchecked[:4]
                ]
                col_list_str = ", ".join(f"{tbl}.{col}" for tbl, col, _ in unchecked[:4])
                logger.warning(
                    "⚖️  [VERIFY ZERO-ROW RECOVERY] Query returned 0 rows; forcing live get_column_values for: %s",
                    col_list_str,
                )
                return {
                    "messages": [AIMessage(
                        content=(
                            f"The previous SQL returned 0 rows ({_last_sql}). "
                            f"Checking live database distinct values and column structure for {col_list_str} before retrying."
                        ),
                        tool_calls=forced_calls,
                    )],
                    "verify_calls": verify_calls + 1,
                    "verified": False,
                }

    result_table = _result_table_str(last_result_msg.content, pii_access=pii_access, sql=_last_sql)
    summary = _summarize_sql_result(state["user_query"], last_result_msg.content, pii_access,
                                    sql=_last_sql)
    _record_query_cache_safely(state, _last_sql)

    verify_duration_ms = (time.perf_counter() - t0) * 1000
    logger.info(
        f"⚖️  [VERIFY RESULT] Query executed successfully — VERIFIED | duration={verify_duration_ms:.2f}ms"
    )
    return {
        "verify_calls": verify_calls + 1,
        "verified": True,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Intent Classification & Entity Extraction (v1.4 Feature)
# ─────────────────────────────────────────────────────────────────────────────

_GREETING_PATTERNS = re.compile(
    r"^(?:"
    r"hi+|hello+|hey+|greetings+|namaste+|good\s*(?:morning|afternoon|evening|day)|"
    r"howdy|hi\s*there|hello\s*there|hey\s*there|who\s*are\s*you|what\s*are\s*you|"
    r"how\s*are\s*you|welcome"
    r")(?:\s+(?:assistant|bot|there|friend|everyone|all))?[\s!.,?]*$",
    re.IGNORECASE,
)

_DOMAIN_KEYWORDS = {
    "student", "dropout", "scheme", "ration", "district", "aadhaar", "count",
    "list", "show", "find", "select", "where", "how many", "what is", "policy",
    "guideline", "mandal", "village", "school", "health", "land", "vehicle", "vehicles",
    "hospital", "income", "caste", "gender", "person", "household", "property",
    "epfo", "tax", "crop", "disbursement", "entitlement", "agriculture", "compliance",
    "avg", "sum", "total", "details", "info", "table", "sql", "data",
    "pension", "pensioner", "pensioners", "ssp", "transport", "apsrtc", "bus", "buses",
    "depot", "depots", "route", "routes", "timetable", "rtc",
    "vahan", "vehicle", "vehicles", "permit", "pucc", "noc", "rto", "rc", "fitness",
    "gsws", "sachivalayam", "ration", "pds", "fps", "civil_supplies",
    "police", "fire", "dam", "dams", "drain", "drainage", "reservoir", "tank", "oht",
    "hostel", "anganwadi", "phc", "rbk", "blood", "park", "temple", "worship",
    "facility", "facilities", "infrastructure", "community360"
}


def _is_pension_query(query: str) -> bool:
    if not query:
        return False
    q = query.lower()
    pension_exact = {"pension", "pensioner", "pensioners", "ssp", "oap"}
    words = set(re.findall(r"\b\w+\b", q))
    if words.intersection(pension_exact):
        return True
    return any(t in q for t in ("ssp_", "monthly_additions", "monthly_deletions", "ysr pension", "ntr bharosa"))


def _is_transport_query(query: str) -> bool:
    if not query:
        return False
    q = query.lower()
    transport_exact = {
        "transport", "apsrtc", "rtc", "bus", "buses", "depot", "depots",
        "route", "routes", "timetable", "halt", "halts", "fare", "fares",
        "vahan", "vehicle", "vehicles", "permit", "pucc", "noc", "rto", "rc",
    }
    words = set(re.findall(r"\b\w+\b", q))
    if words.intersection(transport_exact):
        return True
    return any(t in q for t in (
        "apsrtc_service_networking_tab", "apsrtc_geography_organization_details",
        "service_operations_tracking", "vahan_all_details_tab", "apdl_models_curated",
        "bus service", "bus route", "bus station", "seat capacity",
        "service cancellation", "stree shakti", "vehicle registration",
        "fuel type", "vehicle class", "fitness check", "registration office",
    ))


def _is_energy_query(query: str) -> bool:
    if not query:
        return False
    q = query.lower()
    energy_exact = {
        "electricity", "power", "energy", "apcpdcl", "apspdcl", "aptransco",
        "apgenco", "transco", "genco", "nredcap", "ltbill", "ebill", "kwh",
        "tariff", "meter", "substation", "feeder", "transformer", "discom"
    }
    words = set(re.findall(r"\b\w+\b", q))
    if words.intersection(energy_exact):
        return True
    return any(t in q for t in (
        "power distribution", "power generation", "power transmission",
        "service connection", "meter reading", "units consumed", "consumer connection",
        "bill amount", "electricity bill", "energy department"
    ))


def _is_greeting_query(user_query: str) -> bool:
    if not user_query:
        return False
    clean_q = user_query.strip().lower()

    # 1. Exact or pattern match for common greetings
    if _GREETING_PATTERNS.match(clean_q):
        return True

    # 2. Short queries under 30 chars starting with a greeting word with no domain keywords
    words = set(re.findall(r"\b\w+\b", clean_q))
    greeting_words = {"hi", "hello", "hey", "greetings", "namaste", "howdy"}
    if len(clean_q) <= 30 and words.intersection(greeting_words):
        if not words.intersection(_DOMAIN_KEYWORDS):
            return True

    return False


INTENT_DEPARTMENT_MAP: dict[str, list[str]] = {
    "student_risk_list":             ["ap_citizen360", "ap_community360"],
    "school_hotspot":                ["ap_citizen360", "ap_community360"],
    "equity_risk_slice":             ["ap_citizen360", "ap_community360"],
    "scheme_delivery_gap":           ["ap_citizen360", "ap_community360"],
    "eligibility_blocker":           ["ap_citizen360", "ap_community360"],
    "gsws_case_load":                ["ap_citizen360", "ap_community360"],
    "household_poverty_risk":        ["ap_citizen360", "ap_community360"],
    "citizen_socioeconomic_profile": ["ap_citizen360", "ap_community360"],
    "teacher_attendance":            ["ap_citizen360", "ap_community360"],
    "academic_performance":          ["ap_citizen360", "ap_community360"],
    "community_infrastructure":      ["ap_community360", "ap_citizen360"],
    "pension_analysis":              ["pension"],
    "transport_analysis":            ["transport"],
    "greeting":                      [],
    "general_query":                 ["ap_citizen360", "ap_community360"],
}


INTENT_DESCRIPTIONS = """
- student_risk_list: listing individual at-risk or dropout-risk students by absence, failure, or grade
- school_hotspot: identifying schools with high dropout risk, low attendance, or poor performance
- equity_risk_slice: analysis by social category (SC, ST, OBC), gender, or caste
- scheme_delivery_gap: welfare/benefit delivery failures — sanctioned but not disbursed
- eligibility_blocker: benefit eligibility flags not met (aadhaar, bank account, KYC, BPL)
- gsws_case_load: GSWS secretariat / gram sachivalayam caseload or mapping analysis
- household_poverty_risk: ration card / poverty household analysis linked to students
- citizen_socioeconomic_profile: citizen asset, land, property, utility, socioeconomic profiling
- community_infrastructure: community facilities & public infrastructure (schools, hospitals, PHCs, anganwadis, police stations, fire stations, dams, reservoirs, overhead water tanks, storm-water drains, community hostels, FPS ration shops, blood banks, RBKs, parks, community centers, worship places, electricity feeders, substations, transformers, SCADA, smart meters)
- pension_analysis: social security pensions (SSP), NTR Bharosa, YSR Pension Kanuka, pensioner payments, monthly additions, monthly deletions, realtime transactions, DBT disbursements, pensioner counts, pension schemes, pension amounts
- transport_analysis: APSRTC bus services, routes, stops/halts, timetables, fares, depots, zones, regions, stations, scheduled trips, service cancellations, seat capacity, and VAHAN vehicle registrations, manufacturers, fuel types, vehicle classes, PUCC, fitness checks, permits, and NOCs
- teacher_attendance: teacher attendance records & teacher master profiling
- academic_performance: exam marks, scores, pass/fail, assessment analysis
- greeting: conversational greeting, salutation, or non-data introductory message (e.g. "hi", "hello", "good morning")
- general_query: anything that does not fit the above intents
"""

if _BACKEND == "vllm":
    _INTENT_MAX_TOKENS = int(os.getenv("VLLM_INTENT_MAX_TOKENS") or os.getenv("OLLAMA_INTENT_NUM_PREDICT", "64"))
    _INTENT_NUM_CTX = int(os.getenv("VLLM_INTENT_NUM_CTX") or os.getenv("OLLAMA_INTENT_NUM_CTX", "2048"))
    _intent_extra_body = {
        "truncate_prompt_tokens": _INTENT_NUM_CTX,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    _intent_model = ChatOpenAI(
        model=_CHAT_MODEL,
        temperature=0,
        base_url=_VLLM_BASE_URL,
        api_key=_VLLM_API_KEY,
        max_tokens=_INTENT_MAX_TOKENS,
        extra_body=_intent_extra_body,
    )
else:
    _intent_model = ChatOllama(
        model=_CHAT_MODEL,
        temperature=0,
        reasoning=False,
        base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"),
        num_ctx=int(os.getenv("OLLAMA_INTENT_NUM_CTX", "2048")),
        num_predict=int(os.getenv("OLLAMA_INTENT_NUM_PREDICT", "64")),
    )

_INTENT_SYSTEM_PROMPT = f"""You are an intent classifier for the ap_citizen360 data model.

Given a user question, you must:
1. Classify it into EXACTLY ONE of these intents:
{INTENT_DESCRIPTIONS}

2. Classify the query_type:
   - "data_query": needs SQL (counts, lists, averages, specific data lookups)
   - "document_query": needs document context (policies, rules, procedures, guidelines, explanations of WHY something exists, eligibility criteria text)
   - "hybrid": needs BOTH data AND policy/document context
   - "greeting": conversational greeting or salutation (e.g. "hi", "hello", "good morning")

Respond with ONLY valid JSON — no explanation, no markdown, no extra text:
{{"intent": "...", "query_type": "..."}}"""


def _clean_llm_response(text: str) -> str:
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*```$", "", text)
    return text.strip()


def _parse_intent_response(raw: str) -> tuple[str, str]:
    try:
        cleaned = _clean_llm_response(raw)
        data = json.loads(cleaned)
        intent = data.get("intent", "general_query").strip()
        query_type = data.get("query_type", "data_query").strip()
        if intent not in INTENT_DEPARTMENT_MAP:
            logger.warning("intent_node: unknown intent '%s', falling back to general_query", intent)
            intent = "general_query"
        if query_type not in ("data_query", "document_query", "hybrid", "greeting"):
            query_type = "data_query"
        return intent, query_type
    except (json.JSONDecodeError, AttributeError, TypeError) as e:
        logger.warning("intent_node: failed to parse LLM response (%s). Raw: %s", e, raw[:200])
        return "general_query", "data_query"


def _detect_query_cross_departments(query: str) -> list[str]:
    """Detect department slugs explicitly referenced in cross-department queries."""
    q = query.lower()
    detected = []
    if any(k in q for k in ("rice card", "rice_card", "ration card", "civil supplies", "cs_public")):
        detected.append("civil_supplies_pdsrcms")
    if any(k in q for k in ("gsws", "sachivalayam", "volunteer mapping", "volunteer_mapping", "secretariat")):
        detected.append("gsws")
    if any(k in q for k in ("pension", "pensioner", "ssp_", "monthly_additions", "monthly_deletions", "ntr bharosa")):
        detected.append("pension")
    if any(k in q for k in ("apsrtc", "bus service", "bus route", "bus depot", "service_operations_tracking", "apsrtc_service_networking_tab", "vahan", "vahan_all_details_tab", "vehicle registration", "pucc", "permit")):
        detected.append("transport")
    return detected


def intent_node(state: AgentState) -> dict:
    """
    LangGraph node: classify intent and query_type from user_query.

    Writes to state:
        intent          – 1 of domain intent labels
        query_type      – "data_query" | "document_query" | "hybrid" | "greeting"
        department_scope – relevant database departments for RAG scoping
    """
    if state.get("username"):
        set_current_user(state["username"])
    t0 = time.perf_counter()
    user_query = state.get("user_query", "")

    # Content Guardrail check (Prompt Injection, Gibberish, Out of Context, Profanity)
    if not state.get("guardrail_verified"):
        from my_agent.utils.guardrails import ContentGuardrailManager
        gm = ContentGuardrailManager()
        is_valid, violation_msg, violation_details = gm.validate(user_query)
        if not is_valid:
            duration_ms = (time.perf_counter() - t0) * 1000
            logger.warning(
                "🛡️ [INTENT GUARDRAIL BLOCKED] Reason: %s | Query: %s | duration=%.2fms",
                violation_msg, user_query, duration_ms
            )
            return {
                "intent": "blocked",
                "query_type": "blocked",
                "department_scope": [],
                "messages": [AIMessage(content=f"I cannot process this query. {violation_msg}")],
                "verified": True,
            }

    # Guardrail check for pure greetings / salutations
    if _is_greeting_query(user_query):
        duration_ms = (time.perf_counter() - t0) * 1000
        logger.info("🎯 [INTENT CLASSIFIED] Intent: 'greeting' | Type: 'greeting' | Scope: [] | duration=%.2fms", duration_ms)
        return {
            "intent":           "greeting",
            "query_type":       "greeting",
            "department_scope": [],
        }

    try:
        # Check if conversation history exists so follow-up queries inherit domain context
        history = state.get("messages", [])
        prev_user_msgs = [m for m in history[:-1] if isinstance(m, HumanMessage) or getattr(m, "type", None) == "human"]
        prev_ai_msgs = [m for m in history[:-1] if isinstance(m, AIMessage) or getattr(m, "type", None) == "ai"]

        prompt_content = f"User question: {user_query}"
        if prev_user_msgs and prev_ai_msgs:
            last_user_query = getattr(prev_user_msgs[-1], "content", "")
            last_ai_content = getattr(prev_ai_msgs[-1], "content", "")[:300]
            prompt_content = (
                f"Previous user question: {last_user_query}\n"
                f"Previous assistant summary/SQL: {last_ai_content}\n\n"
                f"Current follow-up user question: {user_query}"
            )

        response = _intent_model.invoke(_sanitize_messages_for_llm([
            SystemMessage(content=_INTENT_SYSTEM_PROMPT),
            HumanMessage(content=prompt_content),
        ]))
        raw_text = response.content or ""
        intent, query_type = _parse_intent_response(raw_text)
    except Exception as e:
        logger.error("intent_node: LLM call failed (%s). Defaulting to general_query.", e)
        intent      = "general_query"
        query_type  = "data_query"

    explicit_dept = state.get("department")
    layer = (state.get("layer") or "curated").lower().strip()
    explicit_norm = str(explicit_dept or "").lower().strip()
    from schema.mdf_registry import resolve_mdf_department
    if layer == "curated" and explicit_norm in _CURATED_DEPT_ALIASES:
        # Curated selection always searches both ap_citizen360 and ap_community360
        department_scope = ["ap_citizen360", "ap_community360"]
    elif explicit_dept:
        tokens = [t.strip() for t in str(explicit_dept).split(",") if t.strip()]
        resolved_slugs = []
        for t in tokens:
            m = resolve_mdf_department(t)
            if m:
                resolved_slugs.append(m["slug"])
            elif t in ("pension", "pensionap_mdf_schema"):
                resolved_slugs.append("pension")
            elif t in ("ap_citizen360", "citizen360"):
                resolved_slugs.append("ap_citizen360")
            elif t in ("ap_community360", "community360"):
                resolved_slugs.append("ap_community360")
            else:
                resolved_slugs.append(t)
        seen = set()
        department_scope = [x for x in resolved_slugs if not (x in seen or seen.add(x))]
        if intent in ("general_query", "scheme_delivery_gap") or not intent:
            if len(department_scope) == 1:
                intent = f"{department_scope[0]}_analysis"
            else:
                intent = "multi_department_analysis"
    elif layer == "schema":
        department_scope = ["pension"]
        if intent in ("general_query", "scheme_delivery_gap") or not intent:
            intent = "pension_analysis"
    elif _is_pension_query(user_query):
        department_scope = ["pension"]
        if intent in ("general_query", "scheme_delivery_gap") or not intent:
            intent = "pension_analysis"
    elif _is_transport_query(user_query):
        department_scope = ["transport"]
        if intent in ("general_query", "scheme_delivery_gap") or not intent:
            intent = "transport_analysis"
    else:
        # Curated layer: ap_citizen360 and ap_community360 can be cross-referenced
        department_scope = INTENT_DEPARTMENT_MAP.get(intent, ["ap_citizen360", "ap_community360"])
        if not department_scope:
            department_scope = ["ap_citizen360", "ap_community360"]

    # Cross-department auto-expansion applies ONLY when no explicit department was selected
    if not explicit_dept and not (layer == "curated" and explicit_norm in _CURATED_DEPT_ALIASES):
        cross_depts = _detect_query_cross_departments(user_query)
        if len(cross_depts) >= 2:
            for cd in cross_depts:
                if cd not in department_scope:
                    department_scope.append(cd)
            intent = "multi_department_analysis"

    duration_ms = (time.perf_counter() - t0) * 1000
    logger.info(
        "🎯 [INTENT CLASSIFIED] Intent: '%s' | Type: '%s' | Scope: %s | duration=%.2fms",
        intent, query_type, department_scope, duration_ms,
    )

    return {
        "intent":           intent,
        "query_type":       query_type,
        "department_scope": department_scope,
    }


def initialize_node(state: AgentState) -> dict:
    """
    Graph entry point: force a retrieval RAG call on the user's raw query.
    """
    import uuid
    tool_call_id = f"call_{uuid.uuid4().hex}"

    raw_query    = state["user_query"]
    intent       = state.get("intent")
    dept_scope   = state.get("department_scope") or []
    target_dept  = _resolve_target_dept(state)

    # Use the RAW user query for vector search — not enriched.
    rag_query = raw_query

    logger.info(
        "🚀 [PIPELINE INITIALIZED] Query: '%s' | Intent: '%s' | Scoped Departments: %s | Target Dept: '%s'",
        rag_query, intent, dept_scope, target_dept,
    )

    forced_tool_call_msg = AIMessage(
        content="",
        tool_calls=[{
            "id":   tool_call_id,
            "name": "retrive_schema_rag",
            "args": {
                "query": rag_query,
                "top_k": _RAG_TOP_K,
                "department": target_dept,
            }
        }]
    )

    return {
        "messages": [forced_tool_call_msg],
        "llm_calls": 0,
        "rag_calls": 1,
    }

# ─────────────────────────────────────────────────────────────────────────────
# Document Search and Synthesis Nodes
# ─────────────────────────────────────────────────────────────────────────────

def greeting_node(state: AgentState) -> dict:
    """
    Guardrail node for greeting queries.
    Returns a polite greeting response directing the user to ask database/data queries only.
    """
    response_text = (
        "Hello! 👋 Welcome to AP Citizen 360 AI Assistant.\n\n"
        "Please ask your question regarding the Citizen 360 database or policy documents in short."
    )
    return {
        "messages": [AIMessage(content=response_text)],
        "verified": True,
        "fast_sql": None,
    }


def route_node(state: AgentState) -> str:
    """Returns the next node name based on query_type."""
    qt = state.get("query_type", "data_query")
    if qt == "blocked":
        return END
    elif qt == "greeting":
        return "greeting_node"
    elif qt == "document_query":
        return "doc_search_node"
    elif qt == "hybrid":
        return "initialize_node"
    return "initialize_node"

def deterministic_search_node(state: AgentState) -> dict:
    """Force-calls the search_exact_fewshot MCP tool to check for a 0.95+ cosine match."""
    import uuid
    tool_call_id = f"call_{uuid.uuid4().hex}"

    target_dept = _resolve_target_dept(state)

    logger.info("🎯 [FAST PATH] Initiating exact few-shot match check for: '%s' (dept: '%s')", state["user_query"], target_dept or "ALL")
    args: dict[str, Any] = {
        "query": state["user_query"],
        "threshold": 0.99,
    }
    if target_dept:
        args["department"] = target_dept

    forced_tool_call_msg = AIMessage(
        content="",
        tool_calls=[{
            "id": tool_call_id,
            "name": "search_exact_fewshot",
            "args": args,
        }]
    )

    return {
        "messages": [forced_tool_call_msg],
        "llm_calls": 0,
    }


def valkey_cache_check_node(state: AgentState) -> dict:
    """Checks Valkey exact match and Milvus semantic match before intent node."""
    t0 = time.perf_counter()
    user_query = state.get("user_query", "")

    try:
        from database.valkey_cache import ValkeyCacheManager
        cache_mgr = ValkeyCacheManager()
        hit = cache_mgr.check_cache(user_query)
        if hit and hit.get("sql"):
            logger.info("valkey_cache_check_node: CACHE HIT for query in %.2fs", time.perf_counter() - t0)

            import uuid
            tool_call_id = f"call_{uuid.uuid4().hex}"
            forced_execute_msg = AIMessage(
                content="I found a cached match for your query. Executing now.",
                tool_calls=[{
                    "id": tool_call_id,
                    "name": "execute_sql",
                    "args": {
                        "query": hit["sql"]
                    }
                }]
            )

            dept_scope = []
            if hit.get("department_scope"):
                try:
                    dept_scope = json.loads(hit["department_scope"])
                except Exception:
                    dept_scope = [hit["department_scope"]]

            return {
                "messages": [forced_execute_msg],
                "fast_sql": hit["sql"],
                "query_type": "fast_path",
                "intent": hit.get("intent", "general_query"),
                "department_scope": dept_scope
            }
        else:
            if not cache_mgr.is_cache_hit_enabled():
                logger.info("valkey_cache_check_node: Cache hit switch is OFF. Forcing cache miss and routing to intent_node to generate fresh SQL.")
    except Exception as e:
        logger.error(f"valkey_cache_check_node failed: {e}")

    logger.info("valkey_cache_check_node: CACHE MISS for query in %.2fs", time.perf_counter() - t0)
    return {}


def eval_fast_path_node(state: AgentState) -> dict:
    """
    Evaluates the result of search_exact_fewshot.
    If matched, it yields an AIMessage forcing execute_sql to bypass LLM generation.
    """
    import uuid
    history = state.get("messages", [])

    results = _tool_messages(history, "search_exact_fewshot")
    if not results:
        logger.info("⚡ [FAST PATH MISS] No exact match results found. Proceeding to schema RAG.")
        return {"fast_sql": None}

    try:
        content = _extract_tool_content(results[-1].content)
        payload = json.loads(content)
    except Exception:
        payload = {"matched": False}

    if payload.get("matched") and payload.get("sql"):
        sql = payload["sql"]
        tool_call_id = f"call_{uuid.uuid4().hex}"
        sql_preview = sql.strip().replace("\n", " ")
        logger.info("⚡ [FAST PATH HIT] Exact match found! Bypassing LLM generation. SQL: %s", sql_preview)

        forced_execute_msg = AIMessage(
            content="I found an exact match for your query. Executing now.",
            tool_calls=[{
                "id": tool_call_id,
                "name": "execute_sql",
                "args": {
                    "query": sql
                }
            }]
        )
        return {
            "messages": [forced_execute_msg],
            "fast_sql": sql,
            "query_type": "fast_path"
        }

    logger.info("⚡ [FAST PATH MISS] Cosine similarity below threshold. Proceeding to standard schema RAG pipeline.")
    return {"fast_sql": None}

def doc_search_node(state: AgentState) -> dict:
    """Force-calls the document search MCP tool."""
    import uuid
    tool_call_id = f"call_{uuid.uuid4().hex}"

    logger.info("📚 [DOC SEARCH] Initiating document search for: '%s'", state["user_query"])
    forced_tool_call_msg = AIMessage(
        content="",
        tool_calls=[{
            "id": tool_call_id,
            "name": "search_documents",
            "args": {
                "query": state["user_query"],
                "top_k": 5,
            }
        }]
    )

    return {
        "messages": [forced_tool_call_msg],
        "llm_calls": 0,
    }

def synthesize_node(state: AgentState) -> dict:
    """LLM call to synthesize document passages into a coherent answer."""
    t0 = time.perf_counter()
    history = state.get("messages", [])

    # Extract the passages returned by the search_documents tool
    doc_results = _tool_messages(history, "search_documents")
    if doc_results:
        doc_content = _extract_tool_content(doc_results[-1].content) or ""
        max_doc_chars = (_DOC_NUM_CTX if _BACKEND == "vllm" else int(os.getenv("OLLAMA_DOC_NUM_CTX", "4096"))) * 4
        if len(doc_content) > max_doc_chars:
            doc_content = doc_content[:max_doc_chars]
    else:
        doc_content = "No document passages were found."

    system_prompt = (
        "You are an assistant answering questions based on policy documents, circulars, and guidelines. "
        "Use ONLY the provided DOCUMENT PASSAGES to answer the user's question. "
        "If the answer is not in the passages, say so explicitly. "
        "When answering, cite the source document name and location. "
        "Summarize key points clearly and use bullet points for multi-part answers."
    )

    messages_for_llm = [
        SystemMessage(content=system_prompt),
        HumanMessage(content=f"User question: {state['user_query']}\n\n{doc_content}")
    ]

    model = _doc_synthesize_model  # Lightweight model with small context for doc synthesis
    response = model.invoke(_sanitize_messages_for_llm(messages_for_llm))
    if response.content:
        response.content = re.sub(r"<think>.*?</think>", "", response.content, flags=re.DOTALL).strip()

    duration_ms = (time.perf_counter() - t0) * 1000
    logger.info("📝 [DOC SYNTHESIS COMPLETED] duration=%.2fms | Response (%d chars)", duration_ms, len(response.content or ""))

    return {
        "messages": [response],
        "llm_calls": state.get("llm_calls", 0) + 1,
    }

def summarization_node(state: AgentState) -> dict:
    """LLM call to summarize the SQL result based on the user query."""
    if state.get("username"):
        set_current_user(state["username"])
    t0 = time.perf_counter()
    history = state.get("messages", [])
    pii_access: bool = state.get("pii_access", False)

    successful = _tool_messages(history, "execute_sql")
    if not successful:
        return {}

    last_result_msg = successful[-1]
    text_content = _extract_tool_content(last_result_msg.content)

    payload = {}
    if text_content:
        try:
            payload = json.loads(text_content)
        except Exception:
            pass

    if payload.get("status") != "success":
        return {}

    rows = payload.get("rows", [])
    if not rows:
        return {
            "messages": [AIMessage(content="The query ran successfully but returned no data.")],
        }

    _last_sql = _sql_for_tool_message(history, last_result_msg)
    _record_query_cache_safely(state, _last_sql)

    # Pass pii_access so the table rendered for the LLM has PII columns masked
    # when the user lacks the pii_access privilege. This prevents the LLM from
    # mentioning raw PII values in its summary text.
    result_table = _result_table_str(last_result_msg.content, pii_access=pii_access,
                                      sql=_last_sql)
    max_table_chars = (_SUMMARIZE_NUM_CTX if _BACKEND == "vllm" else int(os.getenv("OLLAMA_SUMMARIZE_NUM_CTX", "2048"))) * 4
    if result_table and len(result_table) > max_table_chars:
        result_table = result_table[:max_table_chars] + "\n...(truncated for context limit)"

    system_prompt = (
        "You are an AI assistant. Summarize the following database query results in short based on the user's query.\n"
        "Do not explain the SQL query. Just provide a concise summary of the data table returned."
    )

    messages_for_llm = [
        SystemMessage(content=system_prompt),
        HumanMessage(content=f"User question: {state['user_query']}\n\nQuery result table:\n{result_table}")
    ]

    model = _summarize_model
    response = model.invoke(_sanitize_messages_for_llm(messages_for_llm))
    if response.content:
        response.content = re.sub(r"<think>.*?</think>", "", response.content, flags=re.DOTALL).strip()

    duration_ms = (time.perf_counter() - t0) * 1000
    logger.info("📝 [SUMMARIZATION COMPLETED] duration=%.2fms | Response (%d chars)", duration_ms, len(response.content or ""))

    return {
        "messages": [response],
        "llm_calls": state.get("llm_calls", 0) + 1,
    }
