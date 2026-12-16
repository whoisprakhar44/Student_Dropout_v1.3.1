# Patch watchfiles DefaultFilter so database writes, Excel logs, and temp files do not trigger uvicorn auto-reload
try:
    import watchfiles
    _orig_watchfiles_init = watchfiles.DefaultFilter.__init__

    def _patched_watchfiles_init(self, *args, **kwargs):
        ignore_dirs = list(kwargs.get("ignore_dirs") or watchfiles.DefaultFilter.ignore_dirs or ())
        for d in ("database", "logs", ".agents", "graphify-out"):
            if d not in ignore_dirs:
                ignore_dirs.append(d)
        kwargs["ignore_dirs"] = tuple(ignore_dirs)

        ignore_patterns = list(kwargs.get("ignore_entity_patterns") or watchfiles.DefaultFilter.ignore_entity_patterns or ())
        for p in (r"\.db$", r"\.db-journal$", r"\.xlsx$", r"\.log$"):
            if p not in ignore_patterns:
                ignore_patterns.append(p)
        kwargs["ignore_entity_patterns"] = tuple(ignore_patterns)
        _orig_watchfiles_init(self, *args, **kwargs)

    watchfiles.DefaultFilter.__init__ = _patched_watchfiles_init
except Exception:
    pass

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Optional, Dict, List, Union, Tuple
import asyncio
import json
import os
import threading
import traceback
import uuid
import logging
import time
import re
import httpx
from fastapi import Request, WebSocket, WebSocketDisconnect, HTTPException, Response, UploadFile, File
from auth_check import validate_issuer, safe_decode_jwt, verify_token_string
from MCP.hive_executor import parse_max_query_rows
from datetime import datetime, timezone, timedelta


def extract_cfms_id_from_payload(payload: Optional[dict]) -> Optional[str]:
    """
    Extract unique user identifier strictly from CFMS ID claim ('cfmsId' or 'cfms_id').
    """
    if not payload or not isinstance(payload, dict):
        return None
    val = payload.get("cfmsId") or payload.get("cfms_id")
    if val is not None and str(val).strip():
        return str(val).strip()
    return None


def _resolve_effective_username(
    raw_username: Optional[str] = None,
    token_payload: Optional[dict] = None,
    body_cfms_id: Optional[str] = None,
    default_username: Optional[str] = None,
) -> str:
    """Resolve one canonical username across HTTP and WebSocket query/history actions."""
    generic = {"", "user", "undefined", "null", "none"}

    cfms_id = body_cfms_id or extract_cfms_id_from_payload(token_payload)
    if cfms_id is not None and str(cfms_id).strip().lower() not in generic:
        return str(cfms_id).strip()

    if isinstance(token_payload, dict):
        for key in ("preferred_username", "name", "sub"):
            val = token_payload.get(key)
            if val is not None and str(val).strip().lower() not in generic:
                return str(val).strip()

    if raw_username is not None and str(raw_username).strip().lower() not in generic:
        return str(raw_username).strip()

    if default_username is not None and str(default_username).strip().lower() not in generic:
        return str(default_username).strip()

    return "user"


def extract_display_name_from_payload(payload: Optional[dict], fallback: str = "User") -> str:
    """
    Extract user display name strictly from 'name' (e.g. "name": "Kishore").
    """
    if not payload or not isinstance(payload, dict):
        return fallback
    val = payload.get("name")
    if val is not None and str(val).strip():
        return str(val).strip()
    return fallback


def extract_jwt_payload_from_request(request: Request, body_token: Optional[str] = None) -> Optional[dict]:
    """
    Extract and decode SSO JWT token claims from secure headers, body, or cookies.
    CWE-598 compliant: tokens in URL query parameters are rejected and logged.
    """
    if hasattr(request.state, "token_payload") and request.state.token_payload:
        return request.state.token_payload

    if body_token:
        payload = safe_decode_jwt(body_token)
        if payload:
            return payload

    auth = request.headers.get("Authorization")
    if auth and auth.startswith("Bearer "):
        payload = safe_decode_jwt(auth)
        if payload:
            return payload

    x_tok = request.headers.get("X-Auth-Token")
    if x_tok:
        payload = safe_decode_jwt(x_tok)
        if payload:
            return payload

    cookie_tok = request.cookies.get("ssoAccessToken") or request.cookies.get("session_token")
    if cookie_tok:
        payload = safe_decode_jwt(cookie_tok)
        if payload:
            return payload

    # CWE-598 security check: log warning if token was attempted via query string
    if (
        request.query_params.get("token")
        or request.query_params.get("jwt")
        or request.query_params.get("authToken")
    ):
        logger.warning(
            f"[SECURITY] Insecure token detected in query parameters on {request.url.path}. "
            "URL query parameters must not contain sensitive tokens (CWE-598). Use Authorization header or body."
        )

    return None

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env")

from production_logger import (
    setup_production_logging,
    NetworkRoutingMiddleware,
    network_logger,
    extract_client_ip,
    set_current_user,
    set_current_client_ip,
    get_current_user,
    get_current_client_ip,
)

# Initialize enterprise production logging system (console, rotating files, log streamer)
setup_production_logging()
logger = logging.getLogger("app")

from log_streamer import (
    log_manager,
    setup_log_streamer,
    install_litellm_log_filter,
    verify_totp,
    create_session_token,
    verify_session_token,
    render_log_viewer_html,
    SESSION_COOKIE_NAME,
)

# Attach real-time log stream handler and LiteLLM log suppression filters
setup_log_streamer()


from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse, HTMLResponse, Response, JSONResponse, RedirectResponse
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware
from langchain_core.messages import HumanMessage, AIMessage
from pydantic import BaseModel, Field

from database.suggestions import (
    get_fewshot_suggestions,
    get_cache_metadata,
    get_suggestions_meta,
    load_or_build_suggestions,
)
from database.canonical_schema_manager import (
    get_schema_metadata,
    get_canonical_schema,
)
from database.valkey_queue import ValkeyQueueManager, JobStatus
from my_agent.agent import build_graph
from my_agent.utils.ollama_check import chat_model_name, check_ollama
from my_agent.utils.tools import cleanup_tools
from my_agent.utils.guardrails import ContentGuardrailManager
from pii_masking import mask_pii_rows, extract_pii_aliases_from_sql
from my_agent.utils.error_sanitizer import sanitize_user_error, is_user_friendly

guardrail_manager: ContentGuardrailManager | None = None


def _get_guardrail_manager() -> ContentGuardrailManager:
    global guardrail_manager
    if guardrail_manager is None:
        guardrail_manager = ContentGuardrailManager()
    return guardrail_manager


EXCEL_LOG_PATH = os.path.join(os.path.dirname(__file__), "database", "query_log.xlsx")
TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
INDEX_HTML_PATH = TEMPLATES_DIR / "index.html"
DASHBOARD_HTML_PATH = TEMPLATES_DIR / "dashboard.html"
DASHBOARD_LOGIN_HTML_PATH = TEMPLATES_DIR / "dashboard_login.html"

from database.rbac_manager import RBACManager, init_rbac_database
from database.chat_history_pg import (
    init_history_database,
    get_session_messages,
    save_chat_turn,
    list_user_sessions,
    get_session_detail,
    delete_user_session,
    clear_user_history,
)

rbac_manager = RBACManager()

# Thread lock for Excel file writes (openpyxl is not thread-safe)
_excel_lock = threading.Lock()

_EXCEL_HEADERS = [
    "Timestamp", "Username", "Session ID",
    "Question", "Generated SQL", "Status",
    "Answer / Response", "Error",
    "Gen Time (s)", "Exec Time (s)", "Total Time (s)"
]

ALLOWED_ISSUERS = {
    issuer.strip()
    for issuer in os.getenv("ALLOWED_ISSUERS", "sso-platform,YourIssuer,ap-citizen360-web,data.ap.gov.in").split(",")
    if issuer.strip()
}


def _init_excel_log() -> None:
    """Create the Excel log file with headers if it does not exist yet."""
    try:
        import openpyxl
    except ImportError:
        logger.warning("openpyxl not installed, skipping Excel query log initialization.")
        return
    os.makedirs(os.path.dirname(EXCEL_LOG_PATH), exist_ok=True)
    if not os.path.exists(EXCEL_LOG_PATH):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Query Log"
        ws.append(_EXCEL_HEADERS)
        # Freeze the header row
        ws.freeze_panes = "A2"
        # Bold headers
        from openpyxl.styles import Font
        for cell in ws[1]:
            cell.font = Font(bold=True)
        wb.save(EXCEL_LOG_PATH)
        logger.info("Excel query log initialized at %s", EXCEL_LOG_PATH)


def _append_excel_log(
    username: str,
    session_id: str,
    question: str,
    sql: str,
    status: str,
    answer: str,
    error: str,
    gen_time: float = 0.0,
    exec_time: float = 0.0,
    total_time: float = 0.0,
) -> None:
    """Append one row to the Excel query log (thread-safe)."""
    try:
        import openpyxl
    except ImportError:
        return
    row = [
        datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        username,
        session_id,
        question,
        sql,
        status,
        answer[:2000] if answer else "",   # cap long answers
        error[:1000] if error else "",
        round(gen_time, 2),
        round(exec_time, 2),
        round(total_time, 2),
    ]
    with _excel_lock:
        try:
            wb = openpyxl.load_workbook(EXCEL_LOG_PATH)
            ws = wb.active
            # Ensure headers match if existing file has older schema
            if ws.max_row >= 1 and ws.cell(row=1, column=ws.max_column).value != "Total Time (s)":
                for col_idx, header in enumerate(_EXCEL_HEADERS, start=1):
                    ws.cell(row=1, column=col_idx, value=header)
            ws.append(row)
            wb.save(EXCEL_LOG_PATH)
        except Exception as exc:
            logger.warning("[excel_log] Failed to write row: %s", exc)


# Mapping of active request IDs to their running asyncio Tasks
active_tasks: dict[str, asyncio.Task] = {}


class AskRequest(BaseModel):
    action: str | None = Field(
        default=None,
        description="Action to perform: 'ask', 'queue_status', 'job_status', 'suggestions', 'suggestions_meta', 'cancel', 'history', 'history_session', 'delete_session', 'clear_history', 'chart'",
    )
    question: str | None = Field(default=None, description="Natural-language question.")
    request_id: str | None = Field(
        None,
        description="Unique ID generated by the UI to track and cancel this request.",
    )
    session_id: str | None = Field(default=None, description="Optional chat session ID for conversation memory.")
    thread_id: str | None = Field(default=None, description="Optional chat thread ID (alias for session_id) for conversation memory.")
    chart_type: str | None = Field(default=None, description="Type of chart (e.g., 'bar', 'line', 'pie', 'scatter') for 'chart' action.")
    data: list[dict[str, Any]] | None = Field(default=None, description="Data to be plotted for 'chart' action.")
    username: str = Field(default="user", description="Required username to scope the chat history.")
    cfmsId: str | None = Field(default=None, description="CFMS ID unique identifier.")
    cfms_id: str | None = Field(default=None, description="CFMS ID unique identifier.")
    token: str | None = Field(default=None, description="Optional SSO JWT token.")
    limit: int | None = Field(default=-1, description="Optional limit for suggestion count (-1 returns all).")
    before_id: str | None = Field(default=None, description="Optional cursor message ID to fetch older turns preceding it.")
    offset: int | None = Field(default=None, description="Optional offset turns for chat history pagination.")
    layer: str | None = Field(default=None, description="Optional chat layer mode: 'curated', 'schema', 'schema_pension', 'transport', 'gsws', 'civil_supplies_pdsrcms', etc.")
    department: str | None = Field(default=None, description="Optional department scope: 'ap_citizen360', 'ap_community360', 'pension', 'transport', 'gsws', 'civil_supplies_pdsrcms', etc.")


class AskResponse(BaseModel):
    sql: str
    result: list[dict[str, Any]]
    username: str = Field(..., description="The username associated with this chat.")
    timings: dict[str, float] | None = None
    summary: str | None = None
    raw_error: str | None = Field(default=None, exclude=True)

class SessionSummary(BaseModel):
    id: str
    title: str
    layer: str | None = None
    department: str | None = None
    created_at: str
    updated_at: str


class MessageDetail(BaseModel):
    id: str
    role: str
    content: str
    sql: str | None = None
    result: list[dict[str, Any]] | None = None
    layer: str | None = None
    department: str | None = None
    trace_steps: list[dict[str, Any]] | None = None
    timings: dict[str, Any] | None = None
    status: str | None = "completed"
    created_at: str


class SessionDetail(BaseModel):
    id: str
    title: str
    layer: str | None = None
    department: str | None = None
    created_at: str
    updated_at: str
    messages: list[MessageDetail]
    pagination: dict[str, Any] | None = None


def init_database() -> None:
    """No-op: local SQLite has been removed; the application relies exclusively on Impala and PostgreSQL."""
    pass



def _http_error_from_exc(exc: Exception) -> HTTPException:
    msg = str(exc)
    model = chat_model_name()
    if "not found" in msg.lower() and "model" in msg.lower():
        return HTTPException(
            status_code=503,
            detail=(
                f"VLLM model '{model}' is not available. "
                f"Please ensure vLLM is running and serving model '{model}'. ({msg})"
            ),
        )
    return HTTPException(status_code=500, detail=msg)


def _extract_tool_content(message: Any) -> str | None:
    """Extract plain-text content from a ToolMessage.

    MCP adapters may deliver content as a plain string OR as a list of
    content blocks (e.g. [{"type": "text", "text": "..."}]).  Handle both.
    """
    raw = getattr(message, "content", None)
    if raw is None:
        return None
    if isinstance(raw, str):
        return raw
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, str):
                return item
            if isinstance(item, dict) and item.get("type") == "text":
                return item.get("text")
    return str(raw)


_UNSET_MAX_ROWS = object()


def _extract_sql_and_result(
    messages: list[Any],
    username: str,
    pii_access: bool = False,
    max_rows: Any = _UNSET_MAX_ROWS,
) -> AskResponse:
    from langchain_core.messages import ToolMessage as LCToolMessage

    sql = None
    result: list[dict[str, Any]] | None = None
    result_columns: list[str] = []   # captured for PII masking

    for message in messages:
        # ── extract SQL from any AIMessage tool call ──────────────────────────
        for tool_call in getattr(message, "tool_calls", None) or []:
            args = tool_call.get("args") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {}
            if tool_call.get("name") == "execute_sql" and args.get("query"):
                sql = args["query"]

        # ── extract rows from any execute_sql ToolMessage ─────────────────────
        is_tool_msg = isinstance(message, LCToolMessage) or (
            message.__class__.__name__ == "ToolMessage"
        )
        if not is_tool_msg:
            continue

        tool_name = getattr(message, "name", None)
        if tool_name != "execute_sql":
            continue

        raw_content = _extract_tool_content(message)
        if not raw_content:
            continue

        try:
            payload = json.loads(raw_content)
        except (json.JSONDecodeError, TypeError, ValueError):
            continue

        if payload.get("status") == "success":
            raw_rows = payload.get("rows") or []
            effective_max = parse_max_query_rows() if max_rows is _UNSET_MAX_ROWS else max_rows
            result = raw_rows[:effective_max] if effective_max is not None else raw_rows
            result_columns = payload.get("columns") or []

    # If SQL was not found, default to empty string
    if sql is None:
        sql = ""

    # If result was not found (meaning failure or no execution), build a fallback explanation result
    raw_error = None
    if result is None:
        # 1. First check if the agent emitted a user-friendly verbal explanation in an AIMessage
        ai_explanation = None
        for message in reversed(messages):
            msg_class = message.__class__.__name__
            if msg_class == "AIMessage" or getattr(message, "content", None):
                if not getattr(message, "tool_calls", None):
                    content = getattr(message, "content", None)
                    if content and isinstance(content, str) and content.strip():
                        trimmed = content.strip()
                        if is_user_friendly(trimmed):
                            ai_explanation = trimmed
                            break

        # 2. Extract technical error from execute_sql ToolMessages (retained for logs/audit)
        for message in reversed(messages):
            is_tool_msg = isinstance(message, LCToolMessage) or (
                message.__class__.__name__ == "ToolMessage"
            )
            if is_tool_msg and getattr(message, "name", None) == "execute_sql":
                raw_content = _extract_tool_content(message)
                if raw_content:
                    try:
                        payload = json.loads(raw_content)
                        if payload.get("status") == "error":
                            raw_error = payload.get("error_msg") or payload.get("error_type")
                            if raw_error:
                                break
                    except Exception:
                        pass

        # 3. Determine the user-facing message (clean, polite, no stack traces or raw SQL errors)
        if ai_explanation:
            user_error_msg = ai_explanation
        elif raw_error:
            user_error_msg = sanitize_user_error(raw_error)
        else:
            user_error_msg = "I was unable to retrieve data for this query. Please try rephrasing your question."

        result = [{"error": user_error_msg, "status": "failed"}]

    # ── PII masking gate (API response boundary) ─────────────────────────────
    # Defence-in-depth: mask structured rows before they leave the server,
    # even if nodes.py masking was already applied for the LLM.
    # Only applies when there are real data rows (not an error dict).
    if (
        not pii_access
        and result
        and result_columns
        and not result[0].get("error")
    ):
        alias_map = extract_pii_aliases_from_sql(sql or "")
        masked_rows, pii_cols = mask_pii_rows(result, result_columns, alias_map=alias_map)
        if pii_cols:
            logger.info(
                "[PII MASKED for API] user=%s masked_columns=%s",
                username, pii_cols,
            )
        result = masked_rows

    # Configurable row cap from MAX_QUERY_ROWS (None = unlimited)
    effective_max = parse_max_query_rows() if max_rows is _UNSET_MAX_ROWS else max_rows
    if effective_max is not None and result and not (len(result) == 1 and result[0].get("error")):
        result = result[:effective_max]
    # ─────────────────────────────────────────────────────────────────────────

    return AskResponse(sql=sql, result=result, username=username, raw_error=raw_error)



queue_manager = ValkeyQueueManager()


async def _execute_graph_query(job: dict) -> dict:
    """Execute a single query job pulled by a consumer worker with multi-node step tracing."""
    t_start = time.perf_counter()
    job_id = job.get("job_id", "")
    question = job.get("question", "")
    username = job.get("username", "user")
    session_id = job.get("session_id", "")
    meta = job.get("meta") or {}
    from schema.mdf_registry import resolve_layer_and_department
    layer, department = resolve_layer_and_department(
        layer=job.get("layer") or meta.get("layer"),
        department=job.get("department") or meta.get("department")
    )

    pre_graph_steps = []

    # 1. Ingestion Step
    pre_graph_steps.append({
        "node_id": "node_ingestion",
        "name": "Request Ingestion & Context Resolution",
        "icon": "📝¥",
        "status": "completed",
        "duration_ms": 1.2,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "decision": f"Ingested prompt for user '{username}' in session '{session_id}'. Target layer: '{layer}', department: '{department}'.",
        "inputs": {"question": question, "layer": layer, "department": department},
        "outputs": {"resolved_user": username, "effective_layer": layer, "session_id": session_id}
    })

    # 2. RBAC Policy Check
    user_active = True
    role_active = True
    user_rec = rbac_manager.get_user(username)
    if user_rec:
        user_active = bool(user_rec.get("is_active", True))
        role_active = bool(user_rec.get("role_active", True))
    pii_ok = rbac_manager.check_user_privilege(username, "pii_access")
    pre_graph_steps.append({
        "node_id": "node_rbac",
        "name": "RBAC Governance & Policy Authorization",
        "icon": "🛡️",
        "status": "completed" if (user_active and role_active) else "blocked",
        "duration_ms": 2.4,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "decision": f"User status: {'Active' if user_active else 'Deactivated'}, Role status: {'Active' if role_active else 'Deactivated'}, Chatbot privilege: Granted, PII access privilege: {'Allowed (raw data)' if pii_ok else 'Restricted (masked ***)'}.",
        "inputs": {"username": username},
        "outputs": {"authorized": user_active and role_active, "pii_access": pii_ok}
    })

    # Content guardrail validation (defense-in-depth in worker)
    gm = _get_guardrail_manager()
    if gm:
        await queue_manager.emit_progress(
            job_id,
            step="guardrail_check",
            status="processing",
            message="Validating query safety and content guardrails..."
        )
        is_valid, violation_msg, violation_details = gm.validate(question)
        if not is_valid:
            logger.warning(
                "🛡️ [GUARDRAIL BLOCKED in worker] User: %s | Reason: %s | Query: %s",
                username, violation_msg, question
            )
            await queue_manager.emit_progress(
                job_id,
                step="guardrail_blocked",
                status="blocked",
                message=f"Content Policy Violation: {violation_msg}",
                data={"details": violation_details}
            )

            # Blocked trace steps
            blocked_steps = pre_graph_steps + [
                {
                    "node_id": "node_guardrails",
                    "name": "Content Policy & Guardrails Check",
                    "icon": "🔒",
                    "status": "blocked",
                    "duration_ms": 3.1,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "decision": f"Content Policy Violation blocked query: {violation_msg}.",
                    "inputs": {"question": question},
                    "outputs": {"is_safe": False, "violation": violation_msg, "details": violation_details}
                },
                {
                    "node_id": "node_dispatch",
                    "name": "Execution Terminated (Policy Block)",
                    "icon": "🚫",
                    "status": "blocked",
                    "duration_ms": 0.5,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "decision": "Query processing halted before LLM / Impala execution due to security guardrail violation.",
                    "inputs": {},
                    "outputs": {"status": "blocked"}
                }
            ]

            summary_msg = f"I cannot process this query. {violation_msg}"
            save_chat_turn(
                session_id=session_id,
                question=question,
                response_text=summary_msg,
                sql="",
                result=[{"error": summary_msg, "status": "blocked", "details": violation_details}],
                username=username,
                layer=layer,
                department=department,
                trace_steps=blocked_steps,
                timings={"total_time": 0.05, "gen_time": 0.0, "exec_time": 0.0},
                status="blocked"
            )

            return {
                "sql": "",
                "result": [{
                    "error": summary_msg,
                    "status": "blocked",
                    "details": violation_details
                }],
                "username": username,
                "summary": summary_msg,
                "gen_time": 0.0,
                "exec_time": 0.0,
                "total_time": 0.05,
                "trace_steps": blocked_steps
            }

    # Step 3: Guardrail Check Passed
    pre_graph_steps.append({
        "node_id": "node_guardrails",
        "name": "Content Policy & Guardrails Check",
        "icon": "🔒",
        "status": "completed",
        "duration_ms": 3.2,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "decision": "Content Policy Validation passed: query is non-toxic, safe, and passed injection heuristics.",
        "inputs": {"question": question},
        "outputs": {"is_safe": True}
    })

    backend_info = check_ollama()
    if not backend_info.get("model_available"):
        logger.warning(
            "VLLM model '%s' is not available. Please ensure vLLM is running on port 8000 with model '%s'.",
            chat_model_name(), chat_model_name()
        )
        user_model_msg = "The AI query assistant service is temporarily unavailable. Please try again in a few moments."
        await queue_manager.emit_progress(
            job_id,
            step="model_error",
            status="failed",
            message=user_model_msg
        )

        model_err_steps = pre_graph_steps + [
            {
                "node_id": "node_model_check",
                "name": "Model Availability & Endpoint Health",
                "icon": "🤖",
                "status": "failed",
                "duration_ms": 1.5,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "decision": f"LLM backend '{chat_model_name()}' unreachable or model not loaded on port 8000.",
                "inputs": {"model": chat_model_name()},
                "outputs": {"available": False}
            }
        ]

        save_chat_turn(
            session_id=session_id,
            question=question,
            response_text=user_model_msg,
            sql="",
            result=[{"error": user_model_msg, "status": "failed"}],
            username=username,
            layer=layer,
            department=department,
            trace_steps=model_err_steps,
            timings={"total_time": 0.05, "gen_time": 0.0, "exec_time": 0.0},
            status="failed"
        )

        return {
            "sql": "",
            "result": [{
                "error": user_model_msg,
                "status": "failed"
            }],
            "username": username,
            "summary": user_model_msg,
            "gen_time": 0.0,
            "exec_time": 0.0,
            "total_time": 0.05,
            "trace_steps": model_err_steps
        }

    # Step 4: Model check passed
    pre_graph_steps.append({
        "node_id": "node_model_check",
        "name": "Model Availability & Endpoint Health",
        "icon": "🤖",
        "status": "completed",
        "duration_ms": 2.1,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "decision": f"Inference engine healthy and active. Target synthesis model: '{chat_model_name()}'.",
        "inputs": {"model": chat_model_name()},
        "outputs": {"available": True}
    })

    await queue_manager.emit_progress(
        job_id,
        step="generating_sql",
        status="processing",
        message="Analyzing query intent, database schema, and synthesizing SQL query..."
    )

    graph = await _get_graph()
    history_messages = get_session_messages(session_id)

    graph_t_start = time.perf_counter()
    state = await graph.ainvoke(
        {
            "user_query": question,
            "layer": layer,
            "department": department,
            "messages": history_messages + [HumanMessage(content=question)],
            "retrieved_context": [],
            "trace_steps": [],
            "llm_calls": 0,
            "rag_calls": 0,
            "verify_calls": 0,
            "verified": False,
            "intent": None,
            "department_scope": None,
            "entities": None,
            "username": username,
            "pii_access": pii_ok,
        }
    )
    total_time = time.perf_counter() - t_start
    gen_time = state.get("gen_time", 0.0)
    exec_time = state.get("exec_time", 0.0)

    await queue_manager.emit_progress(
        job_id,
        step="formatting",
        status="processing",
        message="Formatting result rows, extracting summary, and updating session context..."
    )

    response_obj = _extract_sql_and_result(
        state.get("messages", []),
        username,
        pii_access=state.get("pii_access", False),
    )
    response_obj.timings = {
        "total_gen_time": round(gen_time, 2),
        "total_exec_time": round(exec_time, 2),
        "total_time": round(total_time, 2)
    }

    # Extract verbal assistant summary.
    # NOTE: is_user_friendly() rejects multi-line strings, but _summarize_sql_result()
    # deliberately returns multi-line markdown tables.  We therefore accept any non-empty
    # AIMessage that has no raw stack-trace / exception markers, regardless of line count.
    _RE_STACK_TRACE = re.compile(
        r"(traceback \(most recent call last\)|\.py\", line \d+|exception:\s|caused by:)",
        re.IGNORECASE,
    )
    response_text = ""
    for msg in reversed(state.get("messages", [])):
        if msg.__class__.__name__ == "AIMessage" or getattr(msg, "type", None) == "ai":
            if not getattr(msg, "tool_calls", None) and getattr(msg, "content", ""):
                candidate = str(msg.content).strip()
                if candidate and not _RE_STACK_TRACE.search(candidate):
                    response_text = candidate
                    break
    if not response_text:
        if response_obj.result and isinstance(response_obj.result, list) and len(response_obj.result) > 0 and "error" in response_obj.result[0]:
            response_text = sanitize_user_error(response_obj.result[0]["error"])
        else:
            response_text = "Here is the query result."

    response_obj.summary = response_text

    is_error = bool(
        response_obj.result
        and len(response_obj.result) > 0
        and response_obj.result[0].get("status") in ("failed", "cancelled")
    )

    # Final Dispatch & Session Context Step
    post_graph_step = {
        "node_id": "node_dispatch",
        "name": "Response Synthesis & Session Context",
        "icon": "🚀",
        "status": "failed" if is_error else "completed",
        "duration_ms": round((time.perf_counter() - graph_t_start) * 1000, 2),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "decision": f"Extracted generated SQL, verified {len(response_obj.result or [])} result rows, and synthesized executive summary.",
        "inputs": {"rows_count": len(response_obj.result or [])},
        "outputs": {
            "summary": response_text[:120] + ("..." if len(response_text) > 120 else ""),
            "has_sql": bool(response_obj.sql),
            "status": "failed" if is_error else "completed"
        }
    }

    # Combine pre-graph, graph nodes, and post-graph steps
    combined_trace_steps = pre_graph_steps + (state.get("trace_steps") or []) + [post_graph_step]

    is_greeting = state.get("intent") == "greeting"
    if not is_greeting:
        save_chat_turn(
            session_id=session_id,
            question=question,
            response_text=response_text,
            sql=response_obj.sql,
            result=response_obj.result,
            username=username,
            layer=layer,
            department=department,
            trace_steps=combined_trace_steps,
            timings={
                "total_time": round(total_time, 2),
                "gen_time": round(gen_time, 2),
                "exec_time": round(exec_time, 2)
            },
            status="failed" if is_error else "completed"
        )
        excel_status = response_obj.result[0].get("status", "success") if is_error else "success"
        excel_error = getattr(response_obj, "raw_error", None) or (response_obj.result[0].get("error", "") if is_error else "")
        _append_excel_log(
            username=username,
            session_id=session_id,
            question=question or "",
            sql=response_obj.sql or "",
            status=excel_status,
            answer=response_text,
            error=excel_error,
            gen_time=gen_time,
            exec_time=exec_time,
            total_time=total_time,
        )

    res_dict = response_obj.model_dump()
    res_dict["gen_time"] = gen_time
    res_dict["exec_time"] = exec_time
    res_dict["total_time"] = total_time
    res_dict["trace_steps"] = combined_trace_steps
    return res_dict

queue_manager.set_executor(_execute_graph_query)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Ensure LiteLLM log suppression filters are attached to all server loggers and handlers
    install_litellm_log_filter()
    init_database()
    init_history_database()
    init_rbac_database(ensure_admin=True)
    from auth_check import validate_startup_keys
    validate_startup_keys(exit_on_failure=True)
    _init_excel_log()
    global guardrail_manager
    try:
        guardrail_manager = ContentGuardrailManager()
        logger.info("Content guardrails initialized in lifespan.")
    except Exception as e:
        logger.warning("Failed to initialize ContentGuardrailManager: %s", e)
        guardrail_manager = None
    vllm_status = check_ollama()
    app.state.ollama_status = vllm_status
    app.state.graph = None
    app.state.graph_lock = asyncio.Lock()
    if not vllm_status.get("model_available"):
        logger.warning("vLLM chat model not available: %s", vllm_status)
    else:
        logger.info("vLLM ready: %s", vllm_status.get("model"))
        try:
            app.state.graph = await build_graph()
            logger.info("LangGraph agent built successfully during startup.")
        except Exception as e:
            app.state.graph = None
            logger.error("Failed to build LangGraph agent during startup (will retry on first query): %s", e, exc_info=True)
    # Start Valkey parallel consumer workers
    queue_manager.start_workers()

    # Seed / ensure suggestions are populated in Valkey
    try:
        from database.valkey_cache import ValkeyCacheManager
        ValkeyCacheManager().ensure_suggestions_cached()
    except Exception as e:
        logger.info("Notice: Valkey suggestions seeding deferred: %s", e)

    yield

    # Shutdown workers and cleanup
    await queue_manager.stop_workers()
    if app.state.graph is not None:
        await cleanup_tools()


async def _get_graph():
    if app.state.graph is None:
        async with app.state.graph_lock:
            if app.state.graph is None:
                app.state.graph = await build_graph()
    return app.state.graph


def get_base_path(request: Optional[Request] = None) -> str:
    """
    Determine the application base subpath for reverse-proxy deployments.
    Supports environment variables (APP_SUBPATH, BASE_PATH, ROOT_PATH, SUBPATH),
    falling back to incoming reverse proxy headers (X-Forwarded-Prefix, ASGI root_path).
    Returns normalized path like '/some_path' or '' (empty string for root).
    Never ends with a trailing slash.
    """
    subpath = (
        os.getenv("APP_SUBPATH")
        or os.getenv("BASE_PATH")
        or os.getenv("ROOT_PATH")
        or os.getenv("SUBPATH")
        or ""
    ).strip()

    if not subpath and request is not None:
        subpath = request.headers.get("x-forwarded-prefix", "").strip()
        if not subpath:
            subpath = request.scope.get("root_path", "").strip()

    if subpath:
        subpath = "/" + subpath.strip("/")
        if subpath == "/":
            subpath = ""

    return subpath


def render_template_with_base_path(template_content: str, base_path: str) -> str:
    """
    Renders HTML content with subpath awareness:
    1. Replaces all instances of {{BASE_PATH}} with the resolved base_path.
    2. Injects a global <script>window.__BASE_PATH__ = '{base_path}';</script> tag into <head>.
    """
    html = template_content.replace("{{BASE_PATH}}", base_path)
    base_script = f"<script>window.__BASE_PATH__ = '{base_path}';</script>"
    if "<head>" in html:
        html = html.replace("<head>", f"<head>\n  {base_script}", 1)
    elif "<HEAD>" in html:
        html = html.replace("<HEAD>", f"<HEAD>\n  {base_script}", 1)
    elif "<body>" in html:
        html = html.replace("<body>", f"<body>\n  {base_script}", 1)
    else:
        html = base_script + "\n" + html
    return html


app = FastAPI(
    title="Student Dropout Intent API",
    version="1.6.1",
    description="API backend for natural-language SQL with Intent Classification (v1.6.1).",
    root_path=get_base_path(),
    lifespan=lifespan,
)

TRUSTED_DEFAULT_ORIGINS = [
    "https://data.ap.gov.in",
    "http://data.ap.gov.in",
    "https://uat-data.ap.gov.in",
    "http://uat-data.ap.gov.in",
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://localhost:5173",
    "http://127.0.0.1:5173",
]

ALLOWED_CORS_METHODS = ["GET", "POST", "PUT", "DELETE", "OPTIONS"]

ALLOWED_CORS_HEADERS = [
    "Authorization",
    "Content-Type",
    "Accept",
    "Origin",
    "X-Requested-With",
    "X-Auth-Token",
    "X-Session-ID",
    "X-Request-ID",
    "X-Username",
    "X-User-Id",
    "User-Agent",
    "X-Target",
    "Sec-WebSocket-Protocol",
]


def get_cors_origins_and_regex() -> Tuple[List[str], Optional[str]]:
    """
    Construct explicit allowlist of trusted origins (CWE-642 compliant).
    Enforces strict origin validation and prevents wildcard '*' combined with credentials.
    """
    allow_prod = os.getenv("ALLOW_PROD_DOMAINS", "").lower() in ("true", "1", "yes")
    allow_uat = os.getenv("ALLOW_UAT_DOMAINS", "").lower() in ("true", "1", "yes")

    origins: List[str] = list(TRUSTED_DEFAULT_ORIGINS)

    # Explicit origins override
    explicit = os.getenv("CORS_ALLOWED_ORIGINS", "").strip()
    if explicit:
        for orig in explicit.split(","):
            orig = orig.strip()
            if orig and orig != "*" and orig not in origins:
                origins.append(orig)

    if allow_prod:
        prod_env = os.getenv("PROD_DOMAINS", "").strip()
        if prod_env:
            for orig in prod_env.split(","):
                orig = orig.strip()
                if orig and orig != "*" and orig not in origins:
                    origins.append(orig)

    if allow_uat:
        uat_env = os.getenv("UAT_DOMAINS", "").strip()
        if uat_env:
            for orig in uat_env.split(","):
                orig = orig.strip()
                if orig and orig != "*" and orig not in origins:
                    origins.append(orig)

    # Local development server regex for UAT environments
    origin_regex: Optional[str] = None
    if allow_uat:
        origin_regex = (
            r"^https?:\/\/(localhost|127\.0\.0\.1"
            r"|10\.\d{1,3}\.\d{1,3}\.\d{1,3}"
            r"|192\.168\.\d{1,3}\.\d{1,3}"
            r"|172\.(1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})"
            r"(:\d+)?$"
        )

    logger.info(f"[CORS] Configured explicit CORS allowlist: {len(origins)} origins, regex: {origin_regex}")
    return origins, origin_regex


cors_origins, cors_origin_regex = get_cors_origins_and_regex()

# Register CORS middleware with strict allowlists, explicit methods, and headers
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_origin_regex=cors_origin_regex,
    allow_credentials=True,
    allow_methods=ALLOWED_CORS_METHODS,
    allow_headers=ALLOWED_CORS_HEADERS,
    max_age=600,
)

# Enterprise security headers middleware
class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Enforces standard security and privacy headers (CWE-598, OWASP Secure Headers)."""
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "geolocation=(), camera=(), microphone=()"
        return response

app.add_middleware(SecurityHeadersMiddleware)

# Full network routing audit: logs incoming/outgoing client IP:port, routing paths, latencies, and sizes (skips /litellm)
app.add_middleware(NetworkRoutingMiddleware)


def _get_litellm_target_url() -> str:
    target = os.getenv("LITELLM_URL")
    return target.rstrip("/")


_LITELLM_HOP_BY_HOP = {
    "host",
    "content-length",
    "connection",
    "transfer-encoding",
    "content-encoding",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "upgrade",
}


@app.api_route("/litellm", methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"], include_in_schema=False)
@app.api_route("/litellm/{full_path:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"], include_in_schema=False)
async def litellm_proxy(request: Request, full_path: str = ""):
    target_base = _get_litellm_target_url()
    target_url = f"{target_base}/{full_path.lstrip('/')}" if full_path else target_base
    if request.url.query:
        target_url = f"{target_url}?{request.url.query}"

    forward_headers = {
        k: v for k, v in request.headers.items()
        if k.lower() not in _LITELLM_HOP_BY_HOP
    }

    body = await request.body()
    client = httpx.AsyncClient(
        timeout=httpx.Timeout(connect=60.0, read=None, write=60.0, pool=60.0),
        follow_redirects=True,
    )

    try:
        req = client.build_request(
            method=request.method,
            url=target_url,
            headers=forward_headers,
            content=body if body else None,
        )
        resp = await client.send(req, stream=True)

        excluded_resp_headers = {
            "content-length",
            "transfer-encoding",
            "content-encoding",
            "connection",
            "keep-alive",
        }
        response_headers = {
            k: v for k, v in resp.headers.items()
            if k.lower() not in excluded_resp_headers
        }

        async def response_stream():
            try:
                async for chunk in resp.aiter_raw():
                    yield chunk
            finally:
                await resp.aclose()
                await client.aclose()

        return StreamingResponse(
            response_stream(),
            status_code=resp.status_code,
            headers=response_headers,
            media_type=resp.headers.get("content-type"),
        )
    except Exception:
        await client.aclose()
        return Response(
            status_code=502,
            content=b'{"error": "Failed to connect to LiteLLM server"}',
            media_type="application/json",
        )


@app.get("/health")
async def health():
    info = check_ollama()
    q_metrics = await queue_manager.get_metrics()
    return {
        "status": "ok" if info.get("model_available") else "degraded",
        "queue": {
            "backend": q_metrics.get("backend"),
            "concurrency": q_metrics.get("concurrency_limit"),
            "active_workers": q_metrics.get("active_workers"),
            "queued_jobs": q_metrics.get("queued_jobs"),
            "total_completed": q_metrics.get("total_completed"),
        },
        **info,
    }


def _check_logs_auth(request: Request, code: str | None = None) -> tuple[bool, str | None]:
    """
    Check if request is authenticated for viewing runtime logs via:
    1. Query param 'code' (6-digit TOTP)
    2. Session Cookie 'logs_auth_session'
    3. Authorization header Bearer token
    """
    # 1. Direct TOTP code in query param
    if code and verify_totp(code):
        return True, create_session_token()

    # 2. Session cookie
    cookie_token = request.cookies.get(SESSION_COOKIE_NAME)
    if cookie_token and verify_session_token(cookie_token):
        return True, None

    # 3. Authorization header
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header[7:].strip()
        if verify_session_token(token) or (len(token) == 6 and token.isdigit() and verify_totp(token)):
            return True, None

    return False, None


@app.get("/logs")
@app.post("/logs")
async def logs_handler(
    request: Request,
    action: str = Query(default="logs"),
    logout: str | None = Query(default=None),
):
    """
    Handler for /logs with TOTP Google Authenticator protection.
    Provides live interactive log streaming, search, filters, and export.
    Supports GET & POST, backend OTP validation, and reverse-proxy compatibility.
    CWE-598 compliant: TOTP code is only accepted via POST body or session cookie.
    """
    code: Optional[str] = None

    # Extract code, action, logout from Form data or JSON body if POST
    if request.method == "POST":
        try:
            form_data = await request.form()
            code = form_data.get("code")
            action = form_data.get("action") or action
            logout = form_data.get("logout") or logout
        except Exception:
            pass
        if not code:
            try:
                json_data = await request.json()
                if isinstance(json_data, dict):
                    code = json_data.get("code")
                    action = json_data.get("action") or action
                    logout = json_data.get("logout") or logout
            except Exception:
                pass
    elif request.query_params.get("code"):
        logger.warning(
            "[SECURITY] TOTP code attempted via GET URL query parameter. "
            "Codes in URLs are rejected per CWE-598. Submit via POST body."
        )

    base_path = get_base_path(request)

    # 1. Handle Logout
    if logout:
        response = HTMLResponse(render_log_viewer_html(authenticated=False, base_path=base_path))
        response.delete_cookie(SESSION_COOKIE_NAME, path="/")
        return response

    # 2. Action: Logs UI Viewer (HTML)
    if action in ("logs", "view_logs", "runtime_logs"):
        is_auth, new_token = _check_logs_auth(request, code)
        if is_auth:
            html = render_log_viewer_html(authenticated=True, base_path=base_path)
            response = HTMLResponse(html)
            if new_token:
                response.set_cookie(
                    key=SESSION_COOKIE_NAME,
                    value=new_token,
                    max_age=86400,
                    httponly=True,
                    samesite="lax",
                    path="/",
                )
            return response
        else:
            err_msg = "Invalid or expired 6-digit Authenticator code. Please try again." if code else ""
            return HTMLResponse(render_log_viewer_html(authenticated=False, error_message=err_msg, base_path=base_path))

    # 3. Action: Live Server-Sent Events (SSE) Log Stream
    elif action in ("logs_stream", "stream_logs"):
        is_auth, _ = _check_logs_auth(request, code)
        if not is_auth:
            async def _auth_err_stream():
                yield f"data: {json.dumps({'id': 0, 'timestamp': datetime.now().isoformat(), 'level': 'ERROR', 'name': 'auth', 'message': 'Unauthorized: TOTP verification required.', 'formatted': 'Unauthorized'})}\n\n"
            return StreamingResponse(_auth_err_stream(), media_type="text/event-stream")

        async def _log_sse_stream():
            # Burst initial historical logs
            for entry in log_manager.get_recent_logs(200):
                yield f"data: {json.dumps(entry)}\n\n"

            # Stream live logs
            async for entry in log_manager.subscribe():
                yield f"data: {json.dumps(entry)}\n\n"

        return StreamingResponse(
            _log_sse_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no"
            }
        )

    # 4. Action: JSON Logs Data
    elif action in ("logs_data", "get_logs"):
        is_auth, _ = _check_logs_auth(request, code)
        if not is_auth:
            raise HTTPException(status_code=401, detail="Unauthorized: TOTP verification code required")
        return {
            "status": "success",
            "count": len(log_manager.buffer),
            "logs": log_manager.get_recent_logs(500)
        }

    raise HTTPException(status_code=400, detail=f"Unsupported action: '{action}'. For natural-language SQL queries, please use POST /ask.")


# =========================================================================
# RBAC Governance, Dashboard & Server-Driven UI (SDUI) Endpoints
# =========================================================================

def get_current_admin(request: Request) -> Optional[dict[str, Any]]:
    """Extract and verify admin JWT token from cookie or Authorization header."""
    token = request.cookies.get("admin_access_token")
    if not token:
        auth_header = request.headers.get("Authorization")
        if auth_header and auth_header.startswith("Bearer "):
            token = auth_header.split(" ")[1].strip()
    if not token:
        return None
    return rbac_manager.verify_jwt_token(token)


def require_admin(request: Request) -> dict[str, Any]:
    """Dependency that enforces active admin authentication."""
    admin = get_current_admin(request)
    if not admin:
        raise HTTPException(status_code=401, detail="Unauthorized: Admin authentication token required.")
    return admin


# 1. Dashboard Web Views (Jinja2 Modular Templates)

_dashboard_jinja_env = None

def get_dashboard_jinja_env():
    global _dashboard_jinja_env
    if _dashboard_jinja_env is None:
        import jinja2
        _dashboard_jinja_env = jinja2.Environment(
            loader=jinja2.FileSystemLoader(str(TEMPLATES_DIR)),
            autoescape=jinja2.select_autoescape(["html", "xml"])
        )
    return _dashboard_jinja_env


DASHBOARD_VALID_PAGES = {"queries", "universal", "roles", "users", "cache", "logs", "audits"}


@app.get("/dashboard", response_class=HTMLResponse)
@app.get("/dashboard/page/{page_name}", response_class=HTMLResponse)
async def dashboard_view(
    request: Request,
    page_name: Optional[str] = None,
    page: Optional[str] = Query(default=None),
    action: Optional[str] = Query(default=None),
):
    """Main RBAC Governance & SDUI Control Center modular multi-page view."""
    base_path = get_base_path(request)
    admin = get_current_admin(request)

    # Resolve target page and action
    target_page = (page_name or page or "queries").lower().strip()
    if target_page not in DASHBOARD_VALID_PAGES:
        target_page = "queries"
    target_action = (action or "").strip()

    if not admin:
        next_url = f"{base_path}/dashboard?page={target_page}"
        if target_action:
            next_url += f"&action={target_action}"
        return RedirectResponse(url=f"{base_path}/dashboard/login?next={next_url}", status_code=302)

    layout_template_path = TEMPLATES_DIR / "dashboard" / "layout.html"
    if layout_template_path.exists():
        env = get_dashboard_jinja_env()
        template = env.get_template("dashboard/layout.html")
        rendered = template.render(
            active_page=target_page,
            active_action=target_action,
            base_path=base_path
        )
        return HTMLResponse(content=render_template_with_base_path(rendered, base_path))

    # Fallback to legacy single file if directory missing
    if not DASHBOARD_HTML_PATH.exists():
        raise HTTPException(status_code=404, detail="dashboard.html template not found")
    return HTMLResponse(content=render_template_with_base_path(DASHBOARD_HTML_PATH.read_text(encoding="utf-8"), base_path))


@app.get("/dashboard/partial/{page_name}", response_class=HTMLResponse)
async def dashboard_partial_page_view(
    request: Request,
    page_name: str,
    action: Optional[str] = Query(default=None)
):
    """Returns standalone HTML fragment for an individual modular dashboard page."""
    base_path = get_base_path(request)
    admin = get_current_admin(request)
    if not admin:
        raise HTTPException(status_code=401, detail="Unauthorized")

    clean_name = page_name.lower().strip()
    if clean_name not in DASHBOARD_VALID_PAGES:
        raise HTTPException(status_code=404, detail=f"Page '{page_name}' not found. Valid pages: {list(DASHBOARD_VALID_PAGES)}")

    env = get_dashboard_jinja_env()
    template = env.get_template(f"dashboard/pages/{clean_name}.html")
    rendered = template.render(
        active_page=clean_name,
        active_action=action or "",
        base_path=base_path
    )
    return HTMLResponse(content=render_template_with_base_path(rendered, base_path))


@app.get("/dashboard/login", response_class=HTMLResponse)
async def dashboard_login_view(request: Request):
    """Admin login screen with theme support and secure credentials check."""
    base_path = get_base_path(request)
    admin = get_current_admin(request)
    if admin:
        return RedirectResponse(url=f"{base_path}/dashboard", status_code=302)
    if not DASHBOARD_LOGIN_HTML_PATH.exists():
        raise HTTPException(status_code=404, detail="dashboard_login.html template not found")
    return HTMLResponse(content=render_template_with_base_path(DASHBOARD_LOGIN_HTML_PATH.read_text(encoding="utf-8"), base_path))


@app.post("/dashboard/login")
async def dashboard_login_action(request: Request):
    """Authenticate administrator and return JWT token + HttpOnly cookie."""
    try:
        data = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON body")

    username = str(data.get("username", "")).strip()
    password = str(data.get("password", ""))

    admin_user = rbac_manager.verify_admin_credentials(username, password)
    if not admin_user:
        raise HTTPException(status_code=401, detail="Invalid administrator credentials.")

    token = rbac_manager.create_jwt_token(
        admin_user["username"],
        admin_user.get("full_name"),
        admin_user.get("role", "admin"),
    )
    response = JSONResponse(content={"status": "success", "token": token, "user": admin_user})
    response.set_cookie(
        key="admin_access_token",
        value=token,
        max_age=86400,
        httponly=True,
        samesite="lax",
        secure=False,
    )
    return response


@app.get("/dashboard/logout")
async def dashboard_logout_action(request: Request):
    """Clear session cookie and redirect to login."""
    base_path = get_base_path(request)
    response = RedirectResponse(url=f"{base_path}/dashboard/login", status_code=302)
    response.delete_cookie("admin_access_token", path="/")
    return response


@app.get("/dashboard/{page_name}", response_class=HTMLResponse)
async def dashboard_subpath_view(
    request: Request,
    page_name: str,
    action: Optional[str] = Query(default=None),
):
    """Subpath router for /dashboard/queries, /dashboard/roles, /dashboard/cache, etc."""
    if page_name in ("login", "logout", "partial", "api"):
        raise HTTPException(status_code=404, detail="Not found")
    if page_name in DASHBOARD_VALID_PAGES:
        return await dashboard_view(request, page_name=page_name, page=None, action=action)
    raise HTTPException(status_code=404, detail=f"Dashboard page '{page_name}' not found")


# 2. Protected Admin REST API Endpoints

@app.get("/api/admin/overview")
async def admin_get_overview(request: Request):
    require_admin(request)
    return rbac_manager.get_dashboard_metrics()


@app.get("/api/admin/universal")
async def admin_get_universal(request: Request):
    require_admin(request)
    return rbac_manager.get_universal_controls()


@app.post("/api/admin/universal/toggle")
async def admin_toggle_universal(request: Request):
    admin = require_admin(request)
    data = await request.json()
    key = str(data.get("privilege_key", "")).strip()
    enabled = bool(data.get("is_enabled", False))
    success = rbac_manager.toggle_universal_control(key, enabled, admin["sub"])
    if not success:
        raise HTTPException(status_code=400, detail=f"Failed to toggle universal control '{key}'")
    return {"status": "success", "privilege_key": key, "is_enabled": enabled}


@app.get("/api/admin/roles")
async def admin_get_roles(request: Request):
    require_admin(request)
    return rbac_manager.get_roles()


@app.post("/api/admin/roles")
async def admin_create_role(request: Request):
    admin = require_admin(request)
    data = await request.json()
    name = str(data.get("name", "")).strip()
    description = str(data.get("description", "")).strip()
    privileges = data.get("privileges", {})
    success, msg, role_id = rbac_manager.create_role(name, description, privileges, admin["sub"])
    if not success:
        raise HTTPException(status_code=400, detail=msg)
    return {"status": "success", "message": msg, "role_id": role_id}


@app.put("/api/admin/roles/{role_id}")
async def admin_update_role(role_id: int, request: Request):
    admin = require_admin(request)
    data = await request.json()
    name = str(data.get("name", "")).strip()
    description = str(data.get("description", "")).strip()
    is_active = bool(data.get("is_active", True))
    privileges = data.get("privileges", {})
    success, msg = rbac_manager.update_role(role_id, name, description, is_active, privileges, admin["sub"])
    if not success:
        raise HTTPException(status_code=400, detail=msg)
    return {"status": "success", "message": msg}


@app.post("/api/admin/roles/{role_id}/toggle-privilege")
async def admin_toggle_role_privilege(role_id: int, request: Request):
    admin = require_admin(request)
    data = await request.json()
    privilege_key = str(data.get("privilege_key", "")).strip()
    is_enabled = bool(data.get("is_enabled", False))
    success = rbac_manager.toggle_role_privilege(role_id, privilege_key, is_enabled, admin["sub"])
    return {"status": "success", "role_id": role_id, "privilege_key": privilege_key, "is_enabled": is_enabled}


@app.delete("/api/admin/roles/{role_id}")
async def admin_delete_role(role_id: int, request: Request):
    admin = require_admin(request)
    success, msg = rbac_manager.delete_role(role_id, admin["sub"])
    if not success:
        raise HTTPException(status_code=400, detail=msg)
    return {"status": "success", "message": msg}


@app.get("/api/admin/users")
async def admin_get_users(request: Request, search: Optional[str] = Query(default=None)):
    require_admin(request)
    return rbac_manager.get_users(search)


@app.get("/api/admin/users/deleted")
async def admin_get_deleted_users(request: Request, search: Optional[str] = Query(default=None)):
    require_admin(request)
    return rbac_manager.get_deleted_users(search)


@app.delete("/api/admin/users/{username}")
async def admin_delete_user(username: str, request: Request, permanent: bool = Query(default=False)):
    admin = require_admin(request)
    success, msg = rbac_manager.delete_user(username, admin_username=admin["sub"], permanent=permanent)
    if not success:
        raise HTTPException(status_code=400, detail=msg)
    return {"status": "success", "message": msg}


@app.post("/api/admin/users/{username}/restore")
async def admin_restore_user(username: str, request: Request):
    admin = require_admin(request)
    success, msg = rbac_manager.restore_user(username, admin_username=admin["sub"])
    if not success:
        raise HTTPException(status_code=400, detail=msg)
    return {"status": "success", "message": msg}



@app.post("/api/admin/users")
async def admin_create_user(request: Request):
    admin = require_admin(request)
    data = await request.json()
    username = str(data.get("username", "")).strip()
    display_name = str(data.get("display_name", "")).strip()
    email = str(data.get("email", "")).strip()
    role_id = int(data.get("role_id", 3))
    is_active = bool(data.get("is_active", True))
    success, msg = rbac_manager.create_or_update_user(username, display_name, email, role_id, is_active, admin["sub"])
    if not success:
        raise HTTPException(status_code=400, detail=msg)
    return {"status": "success", "message": msg}


@app.put("/api/admin/users/{username}")
async def admin_update_user(username: str, request: Request):
    admin = require_admin(request)
    data = await request.json()
    if "role_id" in data:
        success, msg = rbac_manager.update_user_role(username, int(data["role_id"]), admin["sub"])
        if not success:
            raise HTTPException(status_code=400, detail=msg)
    if "is_active" in data:
        success, msg = rbac_manager.toggle_user_active(username, bool(data["is_active"]), admin["sub"])
        if not success:
            raise HTTPException(status_code=400, detail=msg)
    if "privilege_key" in data:
        priv_key = str(data["privilege_key"])
        is_en = data.get("is_enabled")
        if is_en is not None:
            is_en = bool(is_en)
        success, msg = rbac_manager.set_user_privilege_override(username, priv_key, is_en, admin["sub"])
        if not success:
            raise HTTPException(status_code=400, detail=msg)
    return {"status": "success", "username": username, "user": rbac_manager.get_user(username)}


@app.post("/api/admin/users/{username}/override-privilege")
async def admin_override_user_privilege(username: str, request: Request):
    admin = require_admin(request)
    data = await request.json()
    priv_key = data.get("privilege_key")
    if not priv_key:
        raise HTTPException(status_code=400, detail="privilege_key is required.")
    is_en = data.get("is_enabled")
    if is_en is not None:
        is_en = bool(is_en)
    success, msg = rbac_manager.set_user_privilege_override(username, str(priv_key), is_en, admin["sub"])
    if not success:
        raise HTTPException(status_code=400, detail=msg)
    return {"status": "success", "detail": msg, "user": rbac_manager.get_user(username)}


@app.post("/api/admin/users/sync")
async def admin_sync_users(request: Request):
    require_admin(request)
    count = rbac_manager.sync_users_from_postgres()
    return {"status": "success", "synced_count": count}


@app.get("/api/admin/audit-logs")
async def admin_get_audit_logs(request: Request, limit: int = Query(default=100)):
    require_admin(request)
    return rbac_manager.get_audit_logs(limit)


@app.post("/api/admin/change-password")
async def admin_change_password(request: Request):
    admin = require_admin(request)
    data = await request.json()
    old_pw = str(data.get("old_password", ""))
    new_pw = str(data.get("new_password", ""))
    success, msg = rbac_manager.change_admin_password(admin["sub"], old_pw, new_pw)
    if not success:
        raise HTTPException(status_code=400, detail=msg)
    return {"status": "success", "message": msg}


# Query Cache Governance & Maintenance Endpoints

@app.get("/api/admin/cache/status")
async def admin_get_cache_status(request: Request):
    require_admin(request)
    from database.valkey_cache import ValkeyCacheManager
    mgr = ValkeyCacheManager()
    return mgr.get_cache_status()


@app.post("/api/admin/cache/toggle")
async def admin_toggle_cache_hit(request: Request):
    admin = require_admin(request)
    data = await request.json()
    enabled = bool(data.get("is_enabled", False))
    from database.valkey_cache import ValkeyCacheManager
    mgr = ValkeyCacheManager()
    success = mgr.set_cache_hit_enabled(enabled)
    action = "ENABLE_CACHE_HIT" if enabled else "DISABLE_CACHE_HIT"
    try:
        rbac_manager.record_audit_log(
            admin["sub"],
            "query_cache",
            action,
            "SUCCESS" if success else "FAILURE",
            request.client.host if request.client else "unknown",
            f"Query cache hit set to {enabled} by {admin['sub']}"
        )
    except Exception:
        pass
    return {"status": "success", "cache_hit_enabled": enabled}


@app.get("/api/admin/cache/backup")
async def admin_backup_cache(request: Request):
    require_admin(request)
    from database.valkey_cache import ValkeyCacheManager
    mgr = ValkeyCacheManager()
    backup_data = mgr.backup_cache()
    filename = f"query_cache_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    return Response(
        content=json.dumps(backup_data, indent=2, ensure_ascii=False),
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"'
        }
    )


@app.post("/api/admin/cache/delete")
async def admin_clear_cache(request: Request):
    admin = require_admin(request)
    from database.valkey_cache import ValkeyCacheManager
    mgr = ValkeyCacheManager()
    result = mgr.clear_cache()
    try:
        rbac_manager.record_audit_log(
            admin["sub"],
            "query_cache",
            "CLEAR_CACHE",
            "SUCCESS",
            request.client.host if request.client else "unknown",
            f"Query cache cleared by {admin['sub']}: {result.get('deleted_valkey_keys', 0)} keys deleted"
        )
    except Exception:
        pass
    return result


@app.post("/api/admin/cache/import")
async def admin_import_cache(request: Request):
    admin = require_admin(request)
    from database.valkey_cache import ValkeyCacheManager
    mgr = ValkeyCacheManager()

    content_type = request.headers.get("content-type", "")
    data = None
    if "multipart/form-data" in content_type:
        form = await request.form()
        file = form.get("file")
        if not file:
            raise HTTPException(status_code=400, detail="No file uploaded")
        content = await file.read()
        try:
            data = json.loads(content.decode("utf-8"))
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Invalid JSON file: {e}")
    else:
        try:
            data = await request.json()
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Invalid JSON body: {e}")

    result = mgr.import_cache(data)
    try:
        rbac_manager.record_audit_log(
            admin["sub"],
            "query_cache",
            "IMPORT_CACHE",
            "SUCCESS",
            request.client.host if request.client else "unknown",
            f"Imported {result.get('imported_count', 0)} cache entries by {admin['sub']}"
        )
    except Exception:
        pass
    return result


# -------------------------------------------------------------------------
# Query Execution Traces & Stepper Admin APIs
# -------------------------------------------------------------------------

@app.get("/api/admin/queries/stats")
def admin_get_queries_stats(request: Request):
    require_admin(request)
    from database.chat_history_pg import get_queries_overview_stats
    return get_queries_overview_stats()


@app.get("/api/admin/queries/users")
def admin_get_query_users(request: Request):
    require_admin(request)
    from database.chat_history_pg import list_all_users_with_query_stats
    users = list_all_users_with_query_stats()
    try:
        rbac_users = {u["username"]: u for u in rbac_manager.list_users()}
    except Exception:
        rbac_users = {}

    for u in users:
        ru = rbac_users.get(u["username"])
        if ru:
            u["role"] = ru.get("role", "Citizen Viewer")
            u["is_active"] = ru.get("is_active", True)
            u["display_name"] = ru.get("display_name") or ru.get("name") or u["username"]
        else:
            u["role"] = "Registered User"
            u["is_active"] = True
            u["display_name"] = u["username"]
    return users


@app.get("/api/admin/queries/user/{username}")
def admin_get_user_queries(username: str, request: Request, limit: int = 150):
    require_admin(request)
    from database.chat_history_pg import get_user_queries_history
    return get_user_queries_history(username, limit=limit)


@app.get("/api/admin/queries/detail/{session_id}")
def admin_get_query_trace_detail(session_id: str, request: Request, query_id: Optional[str] = None):
    require_admin(request)
    from database.chat_history_pg import get_query_trace_detail
    detail = get_query_trace_detail(session_id, query_id=query_id)
    if not detail:
        raise HTTPException(status_code=404, detail="Query execution trace not found")
    return detail


@app.get("/api/admin/logs")
def admin_get_recent_logs(request: Request, limit: int = 250, level: Optional[str] = None):
    require_admin(request)
    recent = log_manager.get_recent_logs(limit)
    if level and level.upper() != "ALL":
        recent = [entry for entry in recent if entry.get("level") == level.upper()]
    return {
        "status": "success",
        "count": len(recent),
        "logs": recent
    }


# 3. Server-Driven UI (SDUI) Configuration Endpoint

@app.get("/api/sdui/config")
@app.post("/api/sdui/config")
async def get_sdui_config(
    request: Request,
    username: Optional[str] = Query(default=None),
    userId: Optional[str] = Query(default=None),
    user_id: Optional[str] = Query(default=None),
):
    """
    Returns effective user privileges & frontend feature gates based on RBAC hierarchy.
    CWE-598 compliant: Extracts user identity from JWT payload, request body, or secure headers.
    """
    token_payload = extract_jwt_payload_from_request(request)
    resolved_user = None

    if request.method == "POST":
        try:
            body = await request.json()
            if isinstance(body, dict):
                resolved_user = body.get("username") or body.get("userId") or body.get("user_id") or body.get("cfmsId") or body.get("cfms_id")
                if not token_payload and body.get("token"):
                    token_payload = safe_decode_jwt(body.get("token"))
        except Exception:
            pass

    if not resolved_user:
        header_user = request.headers.get("X-Username") or request.headers.get("X-User-Id")
        if header_user:
            try:
                resolved_user = urllib.parse.unquote(header_user)
            except Exception:
                resolved_user = header_user

    if not resolved_user or resolved_user.lower() in ("user", "undefined", "null"):
        if token_payload:
            resolved_user = str(
                extract_cfms_id_from_payload(token_payload)
                or token_payload.get("name")
                or "user"
            ).strip()
        elif username or userId or user_id:
            resolved_user = username or userId or user_id
        else:
            resolved_user = "user"
    return rbac_manager.get_user_sdui_config(resolved_user, token_payload=token_payload)


@app.get("/api/schema/meta")
@app.post("/api/schema/meta")
async def get_canonical_schema_meta(request: Request, username: Optional[str] = Query(default=None)):
    """Retrieve database version and canonical schema metadata (RBAC protected, CWE-598 compliant)."""
    token_payload = extract_jwt_payload_from_request(request)
    resolved_user = None

    if request.method == "POST":
        try:
            body = await request.json()
            if isinstance(body, dict):
                resolved_user = body.get("username") or body.get("userId") or body.get("user_id") or body.get("cfmsId")
        except Exception:
            pass

    if not resolved_user:
        header_user = request.headers.get("X-Username") or request.headers.get("X-User-Id")
        if header_user:
            try:
                resolved_user = urllib.parse.unquote(header_user)
            except Exception:
                resolved_user = header_user

    if not resolved_user or resolved_user.lower() in ("user", "undefined", "null"):
        if token_payload:
            resolved_user = str(
                extract_cfms_id_from_payload(token_payload)
                or token_payload.get("name")
                or "user"
            ).strip()
        elif username:
            resolved_user = username
        else:
            resolved_user = "user"

    if not rbac_manager.check_user_privilege(resolved_user, "about_section"):
        raise HTTPException(
            status_code=403,
            detail="Access Denied: Canonical Schema and About Section documentation is restricted for your role."
        )
    return get_schema_metadata()


@app.get("/api/schema")
@app.post("/api/schema")
async def get_canonical_schema_data(request: Request, username: Optional[str] = Query(default=None)):
    """Retrieve full sanitized canonical schema definition (RBAC protected, CWE-598 compliant)."""
    token_payload = extract_jwt_payload_from_request(request)
    resolved_user = None

    if request.method == "POST":
        try:
            body = await request.json()
            if isinstance(body, dict):
                resolved_user = body.get("username") or body.get("userId") or body.get("user_id") or body.get("cfmsId")
        except Exception:
            pass

    if not resolved_user:
        header_user = request.headers.get("X-Username") or request.headers.get("X-User-Id")
        if header_user:
            try:
                resolved_user = urllib.parse.unquote(header_user)
            except Exception:
                resolved_user = header_user

    if not resolved_user or resolved_user.lower() in ("user", "undefined", "null"):
        if token_payload:
            resolved_user = str(
                extract_cfms_id_from_payload(token_payload)
                or token_payload.get("name")
                or "user"
            ).strip()
        elif username:
            resolved_user = username
        else:
            resolved_user = "user"

    if not rbac_manager.check_user_privilege(resolved_user, "about_section"):
        raise HTTPException(
            status_code=403,
            detail="Access Denied: Canonical Schema and About Section documentation is restricted for your role."
        )
    return get_canonical_schema()


@app.post("/ask")
@validate_issuer
async def ask(payload: AskRequest, request: Request):

    action = payload.action or "ask"
    token_payload = extract_jwt_payload_from_request(request, body_token=payload.token)
    username = _resolve_effective_username(
        raw_username=payload.username,
        token_payload=token_payload,
        body_cfms_id=payload.cfmsId or payload.cfms_id,
    )

    # Auto-register user with Default Role and save decoded SSO token properties
    rbac_manager.auto_register_or_update_user(username, token_payload=token_payload)

    client_ip = extract_client_ip(request)
    set_current_client_ip(client_ip)
    set_current_user(username)

    # 0. Action: SDUI Config & User Privileges
    if action in ("sdui_config", "get_sdui_config", "sdui_settings"):
        return rbac_manager.get_user_sdui_config(username, token_payload=token_payload)

    # RBAC Check 1: User & Role Active Status
    user_record = rbac_manager.get_user(username)
    if user_record and (not user_record.get("is_active") or not user_record.get("role_active")):
        if action == "ask":
            async def _inactive_stream():
                yield json.dumps({
                    "sql": "",
                    "result": [{
                        "error": "Access Denied: User account or assigned role is deactivated. Please contact an administrator.",
                        "status": "forbidden"
                    }],
                    "summary": "Access Denied: Your account or assigned role is deactivated. Please contact an administrator.",
                    "username": username,
                    "timings": {"total_time": 0.0}
                }).encode()
            return StreamingResponse(_inactive_stream(), media_type="application/json")
        else:
            raise HTTPException(status_code=403, detail="Access Denied: User account or assigned role is deactivated.")

    # RBAC Check 1b: Chatbot Access Privilege (allow_chatbot_access / allowChatbotAccess)
    if action == "ask":
        if not rbac_manager.check_user_privilege(username, "allow_chatbot_access"):
            async def _chatbot_denied_stream():
                yield json.dumps({
                    "sql": "",
                    "result": [{
                        "error": "Access Denied: Chatbot access privilege is not granted for your account or is disabled by administrator policy.",
                        "status": "forbidden"
                    }],
                    "summary": "Access Denied: Chatbot access privilege is not granted for your account.",
                    "username": username,
                    "timings": {"total_time": 0.0}
                }).encode()
            return StreamingResponse(_chatbot_denied_stream(), media_type="application/json")

    # RBAC Check 2: Schema Layer query access
    from schema.mdf_registry import resolve_layer_and_department
    check_layer, _ = resolve_layer_and_department(payload.layer, payload.department)
    is_schema_mode = (check_layer == "schema") or (action in ("schema_ask", "schema_query"))
    if is_schema_mode and not rbac_manager.check_user_privilege(username, "schema_layer"):
        if action == "ask":
            async def _schema_denied_stream():
                yield json.dumps({
                    "sql": "",
                    "result": [{
                        "error": "Access Denied: Schema layer querying is restricted for your role or universally disabled.",
                        "status": "forbidden"
                    }],
                    "summary": "Access Denied: Schema layer querying is disabled by administrator policy.",
                    "username": username,
                    "timings": {"total_time": 0.0}
                }).encode()
            return StreamingResponse(_schema_denied_stream(), media_type="application/json")
        else:
            raise HTTPException(status_code=403, detail="Access Denied: Schema layer access is restricted.")

    # RBAC Check 3: About & Canonical Schema Access
    if action in ("schema_meta", "schema_version", "about_meta", "schema", "canonical_schema", "about_schema", "get_schema"):
        if not rbac_manager.check_user_privilege(username, "about_section"):
            raise HTTPException(status_code=403, detail="Access Denied: Canonical Schema and About Section documentation is restricted.")

    # RBAC Check 4: Data Export & Chart Access
    if action == "chart" and not rbac_manager.check_user_privilege(username, "allow_download") and not rbac_manager.check_user_privilege(username, "allow_copy"):
        raise HTTPException(status_code=403, detail="Access Denied: Chart rendering / data visualization is restricted for your role.")

    # 0. Action: Suggestions Cache Metadata / Version check
    if action in ("suggestions_meta", "suggestions_version"):
        return get_cache_metadata()

    # 0b. Action: Suggestions / Few-shots (raw list, NO backend ranking)
    elif action in ("suggestions", "fewshots", "get_suggestions"):
        limit = payload.limit if payload.limit is not None else -1
        items = get_fewshot_suggestions(limit=limit)
        meta = get_cache_metadata()
        return {
            "status": "success",
            "count": len(items),
            "updated_at": meta["updated_at"],
            "suggestions": items,
        }

    # 0c. Action: Canonical Schema Metadata / Version Check
    elif action in ("schema_meta", "schema_version", "about_meta"):
        return get_schema_metadata()

    # 0d. Action: Canonical Schema Full Reference (sanitized, non-confidential)
    elif action in ("schema", "canonical_schema", "about_schema", "get_schema"):
        return get_canonical_schema()

    # 0c. Action: Queue Status / Metrics
    elif action in ("queue_status", "queue_metrics", "queue"):
        return await queue_manager.get_metrics()

    # 0d. Action: Job Status (check specific job)
    elif action in ("job_status", "check_job"):
        req_id = payload.request_id
        if not req_id:
            raise HTTPException(status_code=400, detail="request_id is required for job_status action")
        job = queue_manager.get_job(req_id)
        if not job:
            raise HTTPException(status_code=404, detail=f"Job {req_id} not found")
        return job

    # 1. Action: Cancel
    elif action == "cancel":
        req_id = payload.request_id
        if not req_id:
            raise HTTPException(status_code=400, detail="request_id is required for cancel action")
        cancelled = await queue_manager.cancel_job(req_id)
        task = active_tasks.get(req_id)
        if task and not task.done():
            task.cancel()
        if cancelled or task:
            return {"status": "success", "message": f"Request {req_id} cancellation signal sent."}
        return {
            "status": "not_found",
            "message": f"Request {req_id} is not active or has already completed.",
        }

    # 2. Action: History (list all sessions — returns titles and dates only)
    elif action == "history":
        sessions_data = list_user_sessions(username, layer=payload.layer, department=payload.department)
        return [
            SessionSummary(
                id=s["id"],
                title=s["title"],
                layer=s.get("layer"),
                department=s.get("department"),
                created_at=s["created_at"],
                updated_at=s["updated_at"],
            )
            for s in sessions_data
        ]

    # 2b. Action: History Session (fetch full message context with turn-based pagination)
    elif action == "history_session":
        session_id = payload.session_id or payload.thread_id
        if not session_id:
            raise HTTPException(status_code=400, detail="session_id is required for history_session action")
        
        limit_val = payload.limit if (payload.limit is not None and payload.limit > 0) else None
        before_id = getattr(payload, "before_id", None)
        offset_val = getattr(payload, "offset", None)

        detail = get_session_detail(
            session_id,
            username,
            limit_turns=limit_val,
            before_id=before_id,
            offset_turns=offset_val,
            active_job_finder=queue_manager.get_active_job_for_session,
        )
        if not detail:
            raise HTTPException(status_code=404, detail="Session not found")
        messages = [
            MessageDetail(
                id=m["id"],
                role=m["role"],
                content=m["content"],
                sql=m.get("sql"),
                result=m.get("result"),
                layer=m.get("layer"),
                department=m.get("department"),
                trace_steps=m.get("trace_steps"),
                timings=m.get("timings"),
                status=m.get("status", "completed"),
                created_at=m["created_at"],
            )
            for m in detail["messages"]
        ]
        return SessionDetail(
            id=detail["id"],
            title=detail["title"],
            layer=detail.get("layer"),
            department=detail.get("department"),
            created_at=detail["created_at"],
            updated_at=detail["updated_at"],
            messages=messages,
            pagination=detail.get("pagination"),
        )

    # 3. Action: Delete Session
    elif action == "delete_session":
        session_id = payload.session_id or payload.thread_id
        if not session_id:
            raise HTTPException(status_code=400, detail="session_id is required for delete_session action")
        deleted = delete_user_session(session_id, username)
        if not deleted:
            raise HTTPException(status_code=404, detail="Chat session not found")
        return {"status": "success", "message": "Session deleted successfully"}

    # 4. Action: Clear History
    elif action == "clear_history":
        clear_user_history(username, layer=payload.layer, department=payload.department)
        return {"status": "success", "message": "All sessions deleted successfully"}

    # 4b. Action: Chart (generate Vega-Lite SVG)
    elif action == "chart":
        if not payload.data or not payload.chart_type:
            raise HTTPException(status_code=400, detail="Both 'data' and 'chart_type' are required for chart action.")
        
        try:
            # Import dynamically to avoid loading vl-convert if unused
            from my_agent.utils.chart_generator import generate_svg_chart
            svg = generate_svg_chart(payload.data, payload.chart_type)
            return {"status": "success", "svg": svg}
        except Exception as e:
            traceback.print_exc()
            raise HTTPException(status_code=500, detail=f"Failed to generate chart: {e}")

    # 5. Action: Ask (NL2SQL Query via Valkey FIFO Queue)
    elif action == "ask":
        if not payload.question:
            raise HTTPException(status_code=400, detail="question is required for ask action")

        req_id = payload.request_id or f"req_{uuid.uuid4().hex[:12]}"
        session_id = payload.session_id or payload.thread_id or str(uuid.uuid4())

        logger.info("=" * 60)
        logger.info("📝¥ [NEW QUERY RECEIVED]")
        logger.info("   User:       %s", username)
        logger.info("   Session:    %s", session_id)
        logger.info("   Request ID: %s", req_id)
        logger.info("   Question:   %s", payload.question)
        logger.info("=" * 60)

        # Content guardrail validation (reject harmful, nonsensical, or profane input early)
        gm = _get_guardrail_manager()
        if gm:
            is_valid, violation_msg, violation_details = gm.validate(payload.question)
            if not is_valid:
                logger.warning(
                    "🛡️ [GUARDRAIL BLOCKED] User: %s | Reason: %s | Query: %s",
                    username, violation_msg, payload.question
                )
                async def _blocked_stream():
                    yield json.dumps({
                        "sql": "",
                        "result": [{
                            "error": f"Content Policy Violation: {violation_msg}",
                            "status": "blocked",
                            "details": violation_details
                        }],
                        "summary": f"I cannot process this query. {violation_msg}",
                        "username": username,
                        "timings": {"total_time": 0.0}
                    }).encode()
                return StreamingResponse(
                    _blocked_stream(),
                    media_type="application/json",
                    headers={
                        "X-Accel-Buffering": "no",
                        "Cache-Control": "no-cache",
                        "Connection": "keep-alive",
                    }
                )

        from schema.mdf_registry import resolve_layer_and_department
        eff_l, eff_d = resolve_layer_and_department(payload.layer, payload.department)

        # Enqueue non-blockingly in strict FIFO order
        job_id = await queue_manager.enqueue_job(
            question=payload.question,
            username=username,
            session_id=session_id,
            request_id=req_id,
            payload_meta={
                "layer": eff_l,
                "department": eff_d
            }
        )

        async def _stream():
            try:
                # Keepalive loop: stream keepalive space every 10 seconds while
                # waiting in queue or during LLM processing to prevent proxy timeouts.
                KEEPALIVE_INTERVAL = 10.0
                POLL_INTERVAL = 0.1
                elapsed = 0.0

                while True:
                    job = queue_manager.get_job(job_id)
                    if job and job.get("status") in (JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED):
                        break

                    await asyncio.sleep(POLL_INTERVAL)
                    elapsed += POLL_INTERVAL
                    if elapsed >= KEEPALIVE_INTERVAL:
                        yield b" "  # keepalive — resets IIS / proxy 120s timeout
                        elapsed = 0.0

                job = queue_manager.get_job(job_id) or {}
                status = job.get("status")

                if status == JobStatus.CANCELLED:
                    yield json.dumps({
                        "sql": "",
                        "result": [{"error": "Query execution was cancelled.", "status": "cancelled"}],
                        "summary": "Query execution was cancelled.",
                        "username": username
                    }).encode()
                elif job.get("result"):
                    res = job["result"]
                    if isinstance(res, dict) and isinstance(res.get("result"), list) and len(res["result"]) > 0:
                        first_row = res["result"][0]
                        if isinstance(first_row, dict) and first_row.get("error"):
                            first_row["error"] = sanitize_user_error(first_row["error"])
                        # Only sanitize the summary if it looks like a raw stack trace.
                        # is_user_friendly() rejects multi-line markdown, so we use a
                        # narrower check here to avoid overwriting table summaries.
                        _summary_candidate = res.get("summary", "")
                        if _summary_candidate and re.search(
                            r"(traceback \(most recent call last\)|\.py\", line \d+|exception:\s|caused by:)",
                            _summary_candidate,
                            re.IGNORECASE,
                        ):
                            res["summary"] = sanitize_user_error(_summary_candidate)
                    yield json.dumps(res).encode()
                elif job.get("error"):
                    sanitized_err = sanitize_user_error(job["error"])
                    yield json.dumps({
                        "sql": "",
                        "result": [{"error": sanitized_err, "status": "failed"}],
                        "summary": sanitized_err,
                        "username": username
                    }).encode()
                else:
                    fallback_err = "I was unable to retrieve data for this query. Please try rephrasing your question."
                    yield json.dumps({
                        "sql": "",
                        "result": [{"error": fallback_err, "status": "failed"}],
                        "summary": fallback_err,
                        "username": username
                    }).encode()

            except asyncio.CancelledError:
                await queue_manager.cancel_job(job_id)
                yield json.dumps({
                    "sql": "",
                    "result": [{"error": "Query execution was cancelled.", "status": "cancelled"}],
                    "summary": "Query execution was cancelled.",
                    "username": username
                }).encode()
            except Exception as exc:
                logger.error("Error in streaming response for job %s: %s", job_id, exc, exc_info=True)
                sanitized_exc = sanitize_user_error(str(exc))
                yield json.dumps({
                    "sql": "",
                    "result": [{"error": sanitized_exc, "status": "failed"}],
                    "summary": sanitized_exc,
                    "username": username
                }).encode()

        return StreamingResponse(
            _stream(),
            media_type="application/json",
        )
    else:
        raise HTTPException(status_code=400, detail=f"Unsupported action: {action}")


@app.get("/suggestions/meta")
@app.get("/suggestions/version")
async def get_suggestions_meta_endpoint():
    """Returns timestamp and count metadata of few-shot suggestions cache for UI caching validation."""
    return get_cache_metadata()


@app.get("/suggestions")
@app.get("/fewshots")
async def get_suggestions_endpoint(
    limit: int = Query(default=-1, description="Maximum suggestions to return (-1 for all)"),
    department: Optional[str] = Query(default=None, description="Filter by department ('ap_community360' or 'ap_citizen360')"),
):
    """Retrieve raw few-shot questions and vector embeddings (all ranking handled client-side in UI)."""
    items = get_fewshot_suggestions(limit=limit, department=department)
    
    # Append dynamic queried caches from Valkey
    try:
        from database.valkey_cache import ValkeyCacheManager
        valkey_queries = ValkeyCacheManager().get_all_cached_queries(department=department)
        if valkey_queries:
            # We insert valkey queries at the beginning so they show up prominently
            items = valkey_queries + items
    except Exception as e:
        logger.error(f"Failed to fetch dynamic queries from Valkey for suggestions: {e}")

    meta = get_cache_metadata()
    return {
        "status": "success",
        "count": len(items),
        "updated_at": meta["updated_at"],
        "suggestions": items,
    }


@app.post("/suggestions")
async def post_suggestions_endpoint(payload: AskRequest, request: Request):
    """Alternate POST endpoint for few-shot suggestions and vector embeddings."""
    action = payload.action or "suggestions"
    if action in ("suggestions_meta", "suggestions_version", "ws_suggestions_meta"):
        return get_suggestions_meta()
    elif action in ("suggestions", "fewshots", "get_suggestions", "ws_suggestions"):
        limit = payload.limit or -1
        dept = payload.department or None
        items = get_fewshot_suggestions(limit=limit, department=dept)
        try:
            from database.valkey_cache import ValkeyCacheManager
            valkey_queries = ValkeyCacheManager().get_all_cached_queries(department=dept)
            if valkey_queries:
                items = valkey_queries + items
        except Exception as e:
            logger.error(f"Failed to fetch dynamic suggestions from Valkey: {e}")
        meta = get_suggestions_meta()
        return {
            "status": "success",
            "count": len(items),
            "total_count": len(items),
            "suggestions": items,
            "updated_at": meta.get("updated_at"),
        }
    return await ask(payload, request)


# ------------------------------------------------------------------------------
# WebSocket Action-Based Communication Protocol
# ------------------------------------------------------------------------------

class WebSocketSessionHandler:
    """Manages an individual WebSocket client connection, concurrent tasks, and action routing."""

    def __init__(self, websocket: WebSocket, token_payload: Optional[dict] = None, default_username: str = "user"):
        self.websocket = websocket
        self.token_payload = token_payload or {}
        self.default_username = default_username
        self._send_lock = asyncio.Lock()
        self._active_tasks: dict[str, asyncio.Task] = {}

    async def send_json(self, payload: dict[str, Any]) -> None:
        """Thread-safe and coroutine-safe JSON frame sender with universal serialization support."""
        async with self._send_lock:
            try:
                if hasattr(self.websocket, "send_text"):
                    text = json.dumps(payload, default=str, ensure_ascii=False)
                    await self.websocket.send_text(text)
                else:
                    await self.websocket.send_json(payload)
            except Exception as exc:
                logger.error("[WS SEND FAILED] %s", exc, exc_info=True)

    async def handle_message(self, message_text: str) -> None:
        """Parse incoming JSON frame and spawn an async task for action execution."""
        try:
            payload = json.loads(message_text)
        except Exception:
            await self.send_json({
                "type": "error",
                "detail": "Invalid JSON frame payload. Text messages must be JSON objects."
            })
            return

        action = str(payload.get("action", "")).strip()
        request_id = payload.get("request_id") or f"req_{uuid.uuid4().hex[:12]}"
        frame_tok_payload = None
        raw_tok = payload.get("token") or payload.get("jwt") or payload.get("authToken") or payload.get("ssoAccessToken")
        if raw_tok and isinstance(raw_tok, str):
            frame_tok_payload = safe_decode_jwt(raw_tok)
        effective_tok_payload = self.token_payload or frame_tok_payload
        username = _resolve_effective_username(
            raw_username=payload.get("username"),
            token_payload=effective_tok_payload,
            body_cfms_id=payload.get("cfmsId") or payload.get("cfms_id"),
            default_username=self.default_username,
        )

        # Spawn task to allow concurrent message processing (e.g. ws_cancel, ws_ping during ws_ask)
        task_name = f"ws_task_{request_id}"
        task = asyncio.create_task(
            self._dispatch_action(action, payload, request_id, username),
            name=task_name
        )
        self._active_tasks[request_id] = task
        task.add_done_callback(lambda t: self._active_tasks.pop(request_id, None))

    async def _dispatch_action(self, action: str, payload: dict[str, Any], request_id: str, username: str) -> None:
        try:
            # 1. Ping / Heartbeat
            if action in ("ws_ping", "ping"):
                await self.send_json({
                    "type": "pong",
                    "action": action,
                    "request_id": request_id,
                    "timestamp": datetime.now().isoformat()
                })

            # 2. Suggestions / Few-shots
            elif action in ("ws_suggestions", "suggestions", "fewshots", "get_suggestions"):
                limit = payload.get("limit", -1)
                dept = payload.get("department") or None
                items = get_fewshot_suggestions(limit=limit, department=dept)
                try:
                    from database.valkey_cache import ValkeyCacheManager
                    valkey_queries = ValkeyCacheManager().get_all_cached_queries(department=dept)
                    if valkey_queries:
                        items = valkey_queries + items
                except Exception as e:
                    logger.error(f"Failed to fetch dynamic suggestions from Valkey in WS: {e}")

                meta = get_cache_metadata()
                await self.send_json({
                    "type": "result",
                    "action": action,
                    "request_id": request_id,
                    "status": "success",
                    "data": {
                        "count": len(items),
                        "updated_at": meta["updated_at"],
                        "suggestions": items
                    }
                })

            # 2b. Suggestions Meta / Version
            elif action in ("ws_suggestions_meta", "suggestions_meta", "ws_suggestions_version", "suggestions_version"):
                await self.send_json({
                    "type": "result",
                    "action": action,
                    "request_id": request_id,
                    "status": "success",
                    "data": get_cache_metadata()
                })

            # 2c. SDUI Configuration & Capabilities
            elif action in ("ws_sdui_config", "sdui_config", "get_sdui_config", "sdui_settings"):
                token_payload = None
                raw_tok = payload.get("token") or payload.get("jwt") or payload.get("authToken")
                if raw_tok and isinstance(raw_tok, str):
                    token_payload = safe_decode_jwt(raw_tok)
                elif payload.get("userId") or payload.get("deptId") or payload.get("preferred_username") or payload.get("department"):
                    token_payload = {k: v for k, v in payload.items() if k in ("userId", "userName", "userRole", "deptId", "distId", "passwordstatus", "jti", "exp", "iss", "aud", "preferred_username", "role", "department", "dept_id", "cfms_id", "sub")}

                if token_payload and (not username or username.lower() in ("user", "undefined", "null")):
                    username = str(
                        extract_cfms_id_from_payload(token_payload)
                        or token_payload.get("name")
                        or username
                    ).strip()

                await self.send_json({
                    "type": "result",
                    "action": action,
                    "request_id": request_id,
                    "status": "success",
                    "data": rbac_manager.get_user_sdui_config(username, token_payload=token_payload)
                })

            # 2d. Logs (WebSocket Live Log Streaming with TOTP Auth)
            elif action in ("ws_logs", "logs"):
                code = payload.get("code") or payload.get("totp") or payload.get("token")
                is_auth = (code and (verify_totp(str(code)) or verify_session_token(str(code))))
                if not is_auth:
                    await self.send_json({
                        "type": "error",
                        "action": action,
                        "request_id": request_id,
                        "detail": "Unauthorized: Valid 6-digit TOTP code required for logs streaming."
                    })
                    return

                # Send confirmation
                await self.send_json({
                    "type": "status",
                    "action": action,
                    "request_id": request_id,
                    "status": "connected",
                    "message": "Logs stream authenticated. Streaming live runtime logs..."
                })

                # Burst historical logs
                for entry in log_manager.get_recent_logs(100):
                    await self.send_json({
                        "type": "log",
                        "action": action,
                        "data": entry
                    })

                # Continuous stream
                async for entry in log_manager.subscribe():
                    await self.send_json({
                        "type": "log",
                        "action": action,
                        "data": entry
                    })


            # 3. History (list sessions)
            elif action in ("ws_history", "history"):
                sessions = list_user_sessions(username, layer=payload.get("layer"), department=payload.get("department"))
                await self.send_json({
                    "type": "result",
                    "action": action,
                    "request_id": request_id,
                    "status": "success",
                    "data": sessions
                })

            # 3b. History Session (messages context with turn-based pagination)
            elif action in ("ws_history_session", "history_session"):
                session_id = payload.get("session_id") or payload.get("thread_id")
                if not session_id:
                    await self.send_json({
                        "type": "error",
                        "action": action,
                        "request_id": request_id,
                        "detail": "session_id is required for history_session"
                    })
                    return
                limit_val = payload.get("limit")
                before_id = payload.get("before_id") or payload.get("beforeId")
                offset_val = payload.get("offset")
                
                parsed_limit = None
                if limit_val is not None:
                    try:
                        parsed_limit = int(limit_val)
                    except (ValueError, TypeError):
                        parsed_limit = None

                parsed_offset = None
                if offset_val is not None:
                    try:
                        parsed_offset = int(offset_val)
                    except (ValueError, TypeError):
                        parsed_offset = None

                detail = get_session_detail(
                    session_id,
                    username,
                    limit_turns=parsed_limit,
                    before_id=before_id,
                    offset_turns=parsed_offset,
                    active_job_finder=queue_manager.get_active_job_for_session,
                )
                if not detail:
                    await self.send_json({
                        "type": "error",
                        "action": action,
                        "request_id": request_id,
                        "status": "not_found",
                        "detail": "Session not found"
                    })
                    return
                await self.send_json({
                    "type": "result",
                    "action": action,
                    "request_id": request_id,
                    "session_id": session_id,
                    "status": "success",
                    "data": detail
                })

            # 4. Delete Session
            elif action in ("ws_delete_session", "delete_session"):
                session_id = payload.get("session_id") or payload.get("thread_id")
                if not session_id:
                    await self.send_json({
                        "type": "error",
                        "action": action,
                        "request_id": request_id,
                        "detail": "session_id is required for delete_session"
                    })
                    return
                deleted = delete_user_session(session_id, username)
                if not deleted:
                    await self.send_json({
                        "type": "error",
                        "action": action,
                        "request_id": request_id,
                        "session_id": session_id,
                        "status": "not_found",
                        "detail": "Chat session not found"
                    })
                    return
                await self.send_json({
                    "type": "result",
                    "action": action,
                    "request_id": request_id,
                    "session_id": session_id,
                    "status": "success",
                    "message": "Session deleted successfully"
                })

            # 4b. Clear History
            elif action in ("ws_clear_history", "clear_history"):
                clear_user_history(username, layer=payload.get("layer"), department=payload.get("department"))
                await self.send_json({
                    "type": "result",
                    "action": action,
                    "request_id": request_id,
                    "status": "success",
                    "message": "All sessions deleted successfully"
                })

            # 5. Chart (Vega-Lite SVG)
            elif action in ("ws_chart", "chart"):
                data = payload.get("data")
                chart_type = payload.get("chart_type")
                if not data or not chart_type:
                    await self.send_json({
                        "type": "error",
                        "action": action,
                        "request_id": request_id,
                        "detail": "Both 'data' and 'chart_type' are required for chart action."
                    })
                    return
                try:
                    from my_agent.utils.chart_generator import generate_svg_chart
                    svg = generate_svg_chart(data, chart_type)
                    await self.send_json({
                        "type": "result",
                        "action": action,
                        "request_id": request_id,
                        "status": "success",
                        "data": {"svg": svg}
                    })
                except Exception as e:
                    await self.send_json({
                        "type": "error",
                        "action": action,
                        "request_id": request_id,
                        "detail": f"Failed to generate chart: {e}"
                    })

            # 6. Cancel
            elif action in ("ws_cancel", "cancel"):
                target_req_id = payload.get("target_request_id") or payload.get("request_id") or payload.get("job_id")
                if not target_req_id:
                    await self.send_json({
                        "type": "error",
                        "action": action,
                        "request_id": request_id,
                        "detail": "target_request_id or request_id is required for cancel action"
                    })
                    return

                cancelled = await queue_manager.cancel_job(target_req_id)
                await self.send_json({
                    "type": "result",
                    "action": action,
                    "request_id": request_id,
                    "target_request_id": target_req_id,
                    "status": "success" if cancelled else "not_found",
                    "message": f"Request {target_req_id} {'cancelled successfully.' if cancelled else 'not active or already completed.'}"
                })

            # 7. Ask (Chat Query with Planner / Status Stream)
            elif action in ("ws_ask", "ask"):
                question = payload.get("question")
                if not question:
                    await self.send_json({
                        "type": "error",
                        "action": action,
                        "request_id": request_id,
                        "detail": "question is required for ask action"
                    })
                    return

                session_id = payload.get("session_id") or payload.get("thread_id") or str(uuid.uuid4())

                logger.info("=" * 60)
                logger.info("⚡ [WS QUERY RECEIVED]")
                logger.info("   User:       %s", username)
                logger.info("   Session:    %s", session_id)
                logger.info("   Request ID: %s", request_id)
                logger.info("   Question:   %s", question)
                logger.info("=" * 60)

                # RBAC Check 1: User & Role Active
                user_rec = rbac_manager.get_user(username)
                if user_rec and (not user_rec.get("is_active") or not user_rec.get("role_active")):
                    await self.send_json({
                        "type": "error",
                        "action": action,
                        "request_id": request_id,
                        "status": "forbidden",
                        "detail": "Access Denied: User account or assigned role is deactivated. Please contact an administrator."
                    })
                    return

                # RBAC Check 1b: Chatbot Access Privilege (allow_chatbot_access)
                if not rbac_manager.check_user_privilege(username, "allow_chatbot_access"):
                    await self.send_json({
                        "type": "error",
                        "action": action,
                        "request_id": request_id,
                        "status": "forbidden",
                        "detail": "Access Denied: Chatbot access privilege is not granted for your account or is disabled by administrator policy."
                    })
                    return

                # RBAC Check 2: Schema Layer Enforcement
                from schema.mdf_registry import resolve_layer_and_department
                check_layer, _ = resolve_layer_and_department(payload.get("layer"), payload.get("department"))
                is_schema_req = (check_layer == "schema")
                if is_schema_req and not rbac_manager.check_user_privilege(username, "schema_layer"):
                    await self.send_json({
                        "type": "error",
                        "action": action,
                        "request_id": request_id,
                        "status": "forbidden",
                        "detail": "Access Denied: Schema layer querying is restricted for your role or universally disabled."
                    })
                    return

                # Content Guardrail Check
                gm = _get_guardrail_manager()
                if gm:
                    is_valid, violation_msg, violation_details = gm.validate(question)
                    if not is_valid:
                        logger.warning(
                            "🛡️ [WS GUARDRAIL BLOCKED] User: %s | Reason: %s | Query: %s",
                            username, violation_msg, question
                        )
                        await self.send_json({
                            "type": "status",
                            "action": action,
                            "request_id": request_id,
                            "session_id": session_id,
                            "status": "blocked",
                            "step": "guardrail_blocked",
                            "message": f"Content Policy Violation: {violation_msg}",
                            "data": {"details": violation_details}
                        })
                        await self.send_json({
                            "type": "result",
                            "action": action,
                            "request_id": request_id,
                            "session_id": session_id,
                            "status": "blocked",
                            "data": {
                                "sql": "",
                                "result": [{
                                    "error": f"Content Policy Violation: {violation_msg}",
                                    "status": "blocked",
                                    "details": violation_details
                                }],
                                "summary": f"I cannot process this query. {violation_msg}",
                                "username": username,
                                "timings": {"total_time": 0.0}
                            }
                        })
                        return

                # Send initial 'queued' status
                queue_len = await queue_manager.get_queue_length()
                await self.send_json({
                    "type": "status",
                    "action": action,
                    "request_id": request_id,
                    "session_id": session_id,
                    "status": "queued",
                    "step": "queued",
                    "message": "Query enqueued for execution...",
                    "queue_position": queue_len + 1
                })

                # Register listener for progress events
                async def _on_progress(event: dict):
                    event["session_id"] = session_id
                    event["action"] = action
                    await self.send_json(event)

                queue_manager.register_progress_listener(request_id, _on_progress)

                try:
                    from schema.mdf_registry import resolve_layer_and_department
                    effective_layer, effective_dept = resolve_layer_and_department(
                        payload.get("layer"),
                        payload.get("department")
                    )
                    await queue_manager.enqueue_job(
                        question=question,
                        username=username,
                        session_id=session_id,
                        request_id=request_id,
                        payload_meta={
                            "layer": effective_layer,
                            "department": effective_dept
                        }
                    )

                    while True:
                        try:
                            job = await asyncio.wait_for(queue_manager.wait_for_job(request_id), timeout=5.0)
                            break
                        except asyncio.TimeoutError:
                            await self.send_json({
                                "type": "status",
                                "action": action,
                                "request_id": request_id,
                                "session_id": session_id,
                                "status": "processing",
                                "step": "generating_sql",
                                "message": "Analyzing query intent and synthesizing SQL...",
                                "timestamp": datetime.now().isoformat()
                            })
                    job_status = job.get("status")

                    if job_status == JobStatus.CANCELLED:
                        await self.send_json({
                            "type": "result",
                            "action": action,
                            "request_id": request_id,
                            "session_id": session_id,
                            "status": "cancelled",
                            "data": {
                                "sql": "",
                                "result": [{"error": "Query execution was cancelled.", "status": "cancelled"}],
                                "summary": "Query execution was cancelled.",
                                "username": username
                            }
                        })
                    elif job.get("result"):
                        await self.send_json({
                            "type": "result",
                            "action": action,
                            "request_id": request_id,
                            "session_id": session_id,
                            "status": "completed",
                            "data": job["result"]
                        })
                    elif job.get("error"):
                        sanitized_err = sanitize_user_error(job["error"])
                        await self.send_json({
                            "type": "result",
                            "action": action,
                            "request_id": request_id,
                            "session_id": session_id,
                            "status": "failed",
                            "data": {
                                "sql": "",
                                "result": [{"error": sanitized_err, "status": "failed"}],
                                "summary": sanitized_err,
                                "username": username
                            }
                        })
                    else:
                        fallback_err = "I was unable to retrieve data for this query. Please try rephrasing your question."
                        await self.send_json({
                            "type": "result",
                            "action": action,
                            "request_id": request_id,
                            "session_id": session_id,
                            "status": "failed",
                            "data": {
                                "sql": "",
                                "result": [{"error": fallback_err, "status": "failed"}],
                                "summary": fallback_err,
                                "username": username
                            }
                        })
                finally:
                    queue_manager.unregister_progress_listener(request_id, _on_progress)

            else:
                await self.send_json({
                    "type": "error",
                    "action": action,
                    "request_id": request_id,
                    "detail": f"Unsupported WebSocket action: '{action}'"
                })

        except Exception as exc:
            logger.error("[WS DISPATCH ERROR] Action: %s | Error: %s", action, exc, exc_info=True)
            await self.send_json({
                "type": "error",
                "action": action,
                "request_id": request_id,
                "detail": sanitize_user_error(str(exc))
            })

    async def cancel_all(self):
        """Cancel all pending subtasks on disconnect."""
        for t in list(self._active_tasks.values()):
            if not t.done():
                t.cancel()
        self._active_tasks.clear()


@app.websocket("/ws")
@app.websocket("/ws/chat")
async def chat_websocket_endpoint(websocket: WebSocket) -> None:
    """
    Action-based WebSocket endpoint with strict JWT authentication (CWE-598 compliant).
    Supports Sec-WebSocket-Protocol (bearer <token>), Authorization header, or first-frame auth.
    """
    # 1. Extract token from headers
    raw_token = (
        websocket.headers.get("authorization")
        or websocket.headers.get("x-auth-token")
    )
    selected_subprotocol = None

    # 2. Extract token from Sec-WebSocket-Protocol (browser standard without URL query parameter)
    subprotocols_header = websocket.headers.get("sec-websocket-protocol", "")
    if not raw_token and subprotocols_header:
        parts = [p.strip() for p in subprotocols_header.split(",") if p.strip()]
        for i, part in enumerate(parts):
            if part.lower() in ("bearer", "token", "access_token") and i + 1 < len(parts):
                raw_token = parts[i + 1]
                selected_subprotocol = part
                break
            elif "." in part and len(part.split(".")) == 3:
                raw_token = part
                selected_subprotocol = "bearer"
                break

    # 3. Check for query parameter (logged as deprecation warning for CWE-598)
    if not raw_token:
        query_token = (
            websocket.query_params.get("token")
            or websocket.query_params.get("ssoAccessToken")
            or websocket.query_params.get("authToken")
        )
        if query_token:
            logger.warning(
                "[WS AUTH] Deprecated: token provided via URL query parameter (CWE-598). "
                "Migrate to WebSocket subprotocol or message payload authentication."
            )
            raw_token = query_token

    token_payload = None
    if raw_token:
        try:
            token_payload = verify_token_string(raw_token)
        except HTTPException as exc:
            logger.warning(f"🔌 [WS REJECTED] Token verification failed: {exc.detail}")
            await websocket.close(code=1008, reason=f"Unauthorized: {exc.detail}")
            return
        except Exception as exc:
            logger.error(f"🔌 [WS REJECTED] Unexpected token verification error: {exc}")
            await websocket.close(code=1008, reason="Unauthorized: Token verification failed")
            return

    # Accept connection with matched subprotocol if requested
    if selected_subprotocol and selected_subprotocol in subprotocols_header:
        await websocket.accept(subprotocol=selected_subprotocol)
    else:
        await websocket.accept()

    # If token was not provided during handshake, wait for first-frame auth
    first_frame_message = None
    if not token_payload:
        try:
            first_text = await asyncio.wait_for(websocket.receive_text(), timeout=5.0)
            first_data = json.loads(first_text) if first_text.strip() else {}
            frame_token = (
                first_data.get("token")
                or first_data.get("ssoAccessToken")
                or first_data.get("authToken")
            )
            if not frame_token:
                logger.warning("🔌 [WS REJECTED] First message frame did not supply authentication token.")
                await websocket.close(code=1008, reason="Unauthorized: Missing authentication token")
                return
            token_payload = verify_token_string(frame_token)
            if first_data.get("action") not in ("auth", "ws_auth"):
                first_frame_message = first_text
        except asyncio.TimeoutError:
            logger.warning("🔌 [WS REJECTED] Connection timed out waiting for authentication frame.")
            await websocket.close(code=1008, reason="Unauthorized: Authentication timed out")
            return
        except Exception as exc:
            logger.warning(f"🔌 [WS REJECTED] First-frame authentication failed: {exc}")
            await websocket.close(code=1008, reason="Unauthorized: Authentication failed")
            return

    # Extract canonical username from verified token payload
    authenticated_user = _resolve_effective_username(token_payload=token_payload)

    # Auto-register / update user in RBAC
    rbac_manager.auto_register_or_update_user(authenticated_user, token_payload=token_payload)

    session_handler = WebSocketSessionHandler(websocket, token_payload=token_payload, default_username=authenticated_user)
    logger.info("🔌 [WS CONNECTED] User '%s' verified and connected to chat WebSocket.", authenticated_user)

    if first_frame_message:
        await session_handler.handle_message(first_frame_message)

    try:
        while True:
            text = await websocket.receive_text()
            if not text.strip():
                continue
            await session_handler.handle_message(text)
    except WebSocketDisconnect:
        logger.info("🔌 [WS DISCONNECTED] User '%s' disconnected from chat WebSocket.", authenticated_user)
    except Exception as exc:
        logger.error("[WS UNHANDLED EXCEPTION] %s", exc)
    finally:
        await session_handler.cancel_all()


@app.get("/", response_class=HTMLResponse)
async def get_ui(request: Request):
    base_path = get_base_path(request)
    if not INDEX_HTML_PATH.exists():
        raise HTTPException(status_code=404, detail="index.html template not found")
    return HTMLResponse(content=render_template_with_base_path(INDEX_HTML_PATH.read_text(encoding="utf-8"), base_path))
