try:
    import sys
    import pysqlite3
    sys.modules["sqlite3"] = pysqlite3
except ImportError:
    pass

# Patch watchfiles DefaultFilter so database writes, Excel logs, and sqlite files do not trigger uvicorn auto-reload
try:
    import watchfiles
    _orig_watchfiles_init = watchfiles.DefaultFilter.__init__

    def _patched_watchfiles_init(self, *args, **kwargs):
        ignore_dirs = list(kwargs.get("ignore_dirs") or watchfiles.DefaultFilter.ignore_dirs or ())
        for d in ("database", "logs", "milvus_schemas.db", ".agents", "graphify-out"):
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
import sqlite3
import threading
import traceback
import uuid
import logging
from datetime import datetime
import time
import re
import httpx
from fastapi import Request
from auth_check import validate_issuer, safe_decode_jwt


def extract_cfms_id_from_payload(payload: Optional[dict]) -> Optional[str]:
    """
    Extract unique user identifier strictly from CFMS ID claims.
    Supported variations: cfmsId, cfms_id, cmfs_id, cmfsId, CFMSID, CFMS_ID.
    DO NOT fall back to other claims (preferred_username, userId, sub, etc.) as the unique id.
    """
    if not payload or not isinstance(payload, dict):
        return None
    for key in ("cfmsId", "cfms_id", "cmfs_id", "cmfsId", "CFMSID", "CFMS_ID", "cfmsID"):
        val = payload.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    return None


def extract_display_name_from_payload(payload: Optional[dict], fallback: str = "User") -> str:
    """
    Extract user display name strictly prioritizing 'name' (e.g. "name": "Kishore").
    """
    if not payload or not isinstance(payload, dict):
        return fallback
    val = payload.get("name")
    if val is not None and str(val).strip():
        return str(val).strip()
    for key in ("displayName", "fullName", "full_name", "preferred_username", "userName"):
        val = payload.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    return fallback


def extract_jwt_payload_from_request(request: Request, body_token: Optional[str] = None) -> Optional[dict]:
    """Extract and decode SSO JWT token claims without enforcing issuer verification."""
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

    tok = (
        request.query_params.get("token")
        or request.query_params.get("jwt")
        or request.query_params.get("authToken")
        or request.headers.get("X-Auth-Token")
    )
    if tok:
        payload = safe_decode_jwt(tok)
        if payload:
            return payload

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
from create_schema import create_database
from my_agent.agent import build_graph
from my_agent.utils.ollama_check import chat_model_name, check_ollama
from my_agent.utils.tools import cleanup_tools
from my_agent.utils.guardrails import ContentGuardrailManager
from pii_masking import mask_pii_rows, extract_pii_aliases_from_sql

guardrail_manager: ContentGuardrailManager | None = None


def _get_guardrail_manager() -> ContentGuardrailManager:
    global guardrail_manager
    if guardrail_manager is None:
        guardrail_manager = ContentGuardrailManager()
    return guardrail_manager


DB_PATH = os.path.join(os.path.dirname(__file__), "database", "schema.db")
HISTORY_DB_PATH = os.path.join(os.path.dirname(__file__), "database", "chat_history.db")
EXCEL_LOG_PATH = os.path.join(os.path.dirname(__file__), "database", "query_log.xlsx")
TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
INDEX_HTML_PATH = TEMPLATES_DIR / "index.html"
DASHBOARD_HTML_PATH = TEMPLATES_DIR / "dashboard.html"
DASHBOARD_LOGIN_HTML_PATH = TEMPLATES_DIR / "dashboard_login.html"

from database.rbac_manager import RBACManager
rbac_manager = RBACManager()
try:
    rbac_manager.sync_users_from_chat_history(Path(HISTORY_DB_PATH))
except Exception:
    pass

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
    for issuer in os.getenv("ALLOWED_ISSUERS", "sso-platform,YourIssuer,ap-citizen360-web").split(",")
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
        print(f"Excel query log initialized at {EXCEL_LOG_PATH}")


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
            print(f"[excel_log] Failed to write row: {exc}")


# Mapping of active request IDs to their running asyncio Tasks
active_tasks: dict[str, asyncio.Task] = {}


class AskRequest(BaseModel):
    action: str | None = Field(
        default=None,
        description="Action to perform: 'ask', 'suggestions', 'suggestions_meta', 'cancel', 'history', 'history_session', 'delete_session', 'clear_history', 'chart'",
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
    layer: str | None = Field(default=None, description="Optional chat layer mode: 'curated', 'schema', 'schema_citizen360', 'schema_pension'")
    department: str | None = Field(default=None, description="Optional department scope: 'ap_citizen360', 'pension', etc.")


class AskResponse(BaseModel):
    sql: str
    result: list[dict[str, Any]]
    username: str = Field(..., description="The username associated with this chat.")
    timings: dict[str, float] | None = None
    summary: str | None = None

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
    created_at: str


class SessionDetail(BaseModel):
    id: str
    title: str
    layer: str | None = None
    department: str | None = None
    created_at: str
    updated_at: str
    messages: list[MessageDetail]


def init_database() -> None:
    """Initialize curated sample database if missing or still on the old schema."""
    should_create = not os.path.exists(DB_PATH)
    if not should_create:
        try:
            conn = sqlite3.connect(DB_PATH)
            tables = {
                row[0]
                for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            conn.close()
            should_create = "citizen_student" not in tables or "students" in tables
        except sqlite3.Error:
            should_create = True

    if should_create:
        create_database(DB_PATH, replace=True)
        print(f"Curated database initialized at {DB_PATH}")


def init_history_database() -> None:
    """Initialize SQLite database for chat history and sessions."""
    os.makedirs(os.path.dirname(HISTORY_DB_PATH), exist_ok=True)
    conn = sqlite3.connect(HISTORY_DB_PATH)
    try:
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sessions (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                username TEXT,
                layer TEXT,
                department TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                sql TEXT,
                result TEXT,
                layer TEXT,
                department TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
            );
        """)
        try:
            conn.execute("ALTER TABLE sessions ADD COLUMN username TEXT;")
        except sqlite3.OperationalError:
            pass
        try:
            conn.execute("ALTER TABLE sessions ADD COLUMN layer TEXT DEFAULT 'curated';")
        except sqlite3.OperationalError:
            pass
        try:
            conn.execute("ALTER TABLE sessions ADD COLUMN department TEXT DEFAULT 'ap_citizen360';")
        except sqlite3.OperationalError:
            pass
        try:
            conn.execute("ALTER TABLE messages ADD COLUMN layer TEXT;")
        except sqlite3.OperationalError:
            pass
        try:
            conn.execute("ALTER TABLE messages ADD COLUMN department TEXT;")
        except sqlite3.OperationalError:
            pass
        try:
            conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_user_layer_dept ON sessions(username, layer, department);")
        except sqlite3.OperationalError:
            pass
        conn.commit()
        print(f"Chat history database initialized at {HISTORY_DB_PATH}")
    except sqlite3.Error as e:
        print(f"Error initializing chat history database: {e}")
    finally:
        conn.close()



def get_session_messages(session_id: str) -> list[Any]:
    """Load messages from db and convert them to LangGraph message list.
    
    Injects ONLY the user prompt, verbal summary, and executed SQL query for
    context efficiency. Raw database rows are deliberately excluded.
    """
    conn = sqlite3.connect(HISTORY_DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT role, content, sql FROM messages WHERE session_id = ? ORDER BY created_at DESC, rowid DESC LIMIT 10",
            (session_id,)
        )
        rows = cursor.fetchall()
        rows.reverse()
        messages = []
        for row in rows:
            if row["role"] == "user":
                user_text = (row["content"] or "").strip()
                if user_text:
                    messages.append(HumanMessage(content=user_text))
            elif row["role"] == "assistant":
                summary = (row["content"] or "").strip()
                # Strip think tags if any slipped into stored summary
                summary = re.sub(r"<think>.*?</think>", "", summary, flags=re.DOTALL).strip()
                sql = (row["sql"] or "").strip()
                if summary and sql:
                    content = f"{summary}\n\n[SQL used: `{sql}`]"
                elif sql:
                    content = f"[SQL used: `{sql}`]"
                else:
                    content = summary or "Here is the query result."
                messages.append(AIMessage(content=content))
        return messages
    except sqlite3.Error as e:
        print(f"Database error while reading session messages: {e}")
        return []
    finally:
        conn.close()



def save_chat_turn(
    session_id: str,
    question: str,
    response_text: str,
    sql: str | None,
    result: list[dict[str, Any]] | None,
    username: str | None = None,
    layer: str | None = "curated",
    department: str | None = "ap_citizen360",
) -> str:
    """Save user and assistant messages, update session updated_at, return session_id."""
    conn = sqlite3.connect(HISTORY_DB_PATH)
    now = datetime.now().isoformat()
    try:
        cursor = conn.cursor()
        
        # Check if session exists
        cursor.execute("SELECT id FROM sessions WHERE id = ?", (session_id,))
        session_exists = cursor.fetchone() is not None
        
        if not session_exists:
            # Generate a title from the first question (first 60 chars)
            title = question[:60] + ("..." if len(question) > 60 else "")
            cursor.execute(
                "INSERT INTO sessions (id, title, username, layer, department, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (session_id, title, username, layer or "curated", department or "ap_citizen360", now, now)
            )
        else:
            # Update updated_at, layer, department
            cursor.execute(
                "UPDATE sessions SET updated_at = ?, layer = COALESCE(layer, ?), department = COALESCE(department, ?) WHERE id = ?",
                (now, layer or "curated", department or "ap_citizen360", session_id)
            )
            if username:
                cursor.execute(
                    "UPDATE sessions SET username = ? WHERE id = ? AND username IS NULL",
                    (username, session_id)
                )
            
        # Save user message
        user_msg_id = str(uuid.uuid4())
        cursor.execute(
            "INSERT INTO messages (id, session_id, role, content, layer, department, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (user_msg_id, session_id, "user", question, layer, department, now)
        )
        
        # Save assistant message
        assistant_msg_id = str(uuid.uuid4())
        try:
            result_json = json.dumps(result, default=str) if result is not None else None
        except Exception:
            result_json = None
        cursor.execute(
            "INSERT INTO messages (id, session_id, role, content, sql, result, layer, department, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (assistant_msg_id, session_id, "assistant", response_text, sql, result_json, layer, department, now)
        )
        
        conn.commit()
        return session_id
    except Exception as e:
        logger.warning(f"Error while saving chat turn: {e}")
        return session_id
    finally:
        conn.close()



def _http_error_from_exc(exc: Exception) -> HTTPException:
    msg = str(exc)
    model = chat_model_name()
    backend = os.getenv("LLM_BACKEND", "vllm").strip().lower()
    if "not found" in msg.lower() and "model" in msg.lower():
        hint = (
            f"Please ensure {backend} is running and serving model '{model}'."
            if backend == "vllm"
            else f"Run: ollama pull {model} - then restart uvicorn."
        )
        return HTTPException(
            status_code=503,
            detail=(
                f"{backend.upper()} model '{model}' is not available. {hint} ({msg})"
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


def _extract_sql_and_result(
    messages: list[Any],
    username: str,
    pii_access: bool = False,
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
            result = payload.get("rows") or []
            result_columns = payload.get("columns") or []

    # If SQL was not found, default to empty string
    if sql is None:
        sql = ""

    # If result was not found (meaning failure or no execution), build a fallback explanation result
    if result is None:
        error_msg = None
        # Try to find an error status in execute_sql ToolMessages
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
                            error_msg = payload.get("error_msg") or payload.get("error_type")
                            if error_msg:
                                break
                    except Exception:
                        pass

        # If no tool error, look for any final explanation AIMessage
        if not error_msg:
            for message in reversed(messages):
                msg_class = message.__class__.__name__
                if msg_class == "AIMessage" or getattr(message, "content", None):
                    # Make sure it's not a tool call message
                    if not getattr(message, "tool_calls", None):
                        content = getattr(message, "content", None)
                        if content and isinstance(content, str) and content.strip():
                            error_msg = content.strip()
                            break

        if not error_msg:
            error_msg = "The agent did not return an executed SQL query."

        result = [{"error": error_msg, "status": "failed"}]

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
    # ─────────────────────────────────────────────────────────────────────────

    return AskResponse(sql=sql, result=result, username=username)



@asynccontextmanager
async def lifespan(app: FastAPI):
    # Ensure LiteLLM log suppression filters are attached to all server loggers and handlers
    install_litellm_log_filter()
    init_database()
    init_history_database()
    _init_excel_log()
    global guardrail_manager
    try:
        guardrail_manager = ContentGuardrailManager()
        logger.info("Content guardrails initialized in lifespan.")
    except Exception as e:
        logger.warning("Failed to initialize ContentGuardrailManager: %s", e)
        guardrail_manager = None
    ollama_status = check_ollama()
    app.state.ollama_status = ollama_status
    app.state.graph = None
    app.state.graph_lock = asyncio.Lock()
    backend_label = ollama_status.get("backend", "vllm").upper()
    if not ollama_status.get("model_available"):
        print(f"WARNING: {backend_label} chat model not available:", ollama_status)
    else:
        print(f"{backend_label} ready:", ollama_status.get("model"))
        try:
            app.state.graph = await build_graph()
            print("LangGraph agent built successfully during startup.")
        except Exception as e:
            app.state.graph = None
            print(f"Failed to build LangGraph agent during startup: {e}")
            traceback.print_exc()

    yield
    if app.state.graph is not None:
        await cleanup_tools()


async def _get_graph():
    if app.state.graph is None:
        async with app.state.graph_lock:
            if app.state.graph is None:
                app.state.graph = await build_graph()
    return app.state.graph


# Global lock to serialize requests and prevent concurrency crashes in Milvus/MCP
request_lock = asyncio.Lock()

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
    version="1.4.0",
    description="API backend for natural-language SQL with Intent Classification (v1.4).",
    root_path=get_base_path(),
    lifespan=lifespan,
)

def get_cors_origins_and_regex() -> Tuple[List[str], Optional[str]]:
    allow_prod = os.getenv("ALLOW_PROD_DOMAINS", "").lower() in ("true", "1", "yes")
    allow_uat = os.getenv("ALLOW_UAT_DOMAINS", "").lower() in ("true", "1", "yes")

    origins: List[str] = []

    # Optional explicit origins override
    explicit = os.getenv("CORS_ALLOWED_ORIGINS", "").strip()
    if explicit:
        for orig in explicit.split(","):
            orig = orig.strip()
            if orig and orig not in origins:
                origins.append(orig)

    if allow_prod:
        prod_env = os.getenv("PROD_DOMAINS", "").strip()
        if prod_env:
            for orig in prod_env.split(","):
                orig = orig.strip()
                if orig and orig not in origins:
                    origins.append(orig)

    if allow_uat:
        uat_env = os.getenv("UAT_DOMAINS", "").strip()
        if uat_env:
            for orig in uat_env.split(","):
                orig = orig.strip()
                if orig and orig not in origins:
                    origins.append(orig)

    # Allow local IP and port 3000 / dev server via regex if UAT is enabled
    origin_regex: Optional[str] = None
    if allow_uat:
        # Matches http(s)://localhost(:port), 127.0.0.1(:port), and private LAN IPs (10.x, 192.168.x, 172.16-31.x)
        origin_regex = (
            r"^https?:\/\/(localhost|127\.0\.0\.1"
            r"|10\.\d{1,3}\.\d{1,3}\.\d{1,3}"
            r"|192\.168\.\d{1,3}\.\d{1,3}"
            r"|172\.(1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})"
            r"(:\d+)?$"
        )

    logger.info(f"[CORS] Configured CORS origins: {origins}, regex: {origin_regex}")
    return origins, origin_regex


cors_origins, cors_origin_regex = get_cors_origins_and_regex()
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_origin_regex=cors_origin_regex,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS", "PATCH"],
    allow_headers=["*"],
)

# Full network routing audit: logs incoming/outgoing client IP:port, routing paths, latencies, and sizes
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
    return {
        "status": "ok" if info.get("model_available") else "degraded",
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
    code: str | None = Query(default=None),
    logout: str | None = Query(default=None),
):
    """
    Handler for /logs with TOTP Google Authenticator protection.
    Provides live interactive log streaming, search, filters, and export.
    Supports GET & POST, backend OTP validation, and reverse-proxy compatibility.
    """
    # Extract code, action, logout from Form data or JSON body if POST
    if request.method == "POST":
        try:
            form_data = await request.form()
            code = form_data.get("code") or code
            action = form_data.get("action") or action
            logout = form_data.get("logout") or logout
        except Exception:
            pass
        if not code:
            try:
                json_data = await request.json()
                if isinstance(json_data, dict):
                    code = json_data.get("code") or code
                    action = json_data.get("action") or action
                    logout = json_data.get("logout") or logout
            except Exception:
                pass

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


# 1. Dashboard Web Views (Jinja2 / HTML templates)

@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard_view(request: Request):
    """Main RBAC Governance & SDUI Control Center view."""
    base_path = get_base_path(request)
    admin = get_current_admin(request)
    if not admin:
        return RedirectResponse(url=f"{base_path}/dashboard/login?next={base_path}/dashboard", status_code=302)
    if not DASHBOARD_HTML_PATH.exists():
        raise HTTPException(status_code=404, detail="dashboard.html template not found")
    return HTMLResponse(content=render_template_with_base_path(DASHBOARD_HTML_PATH.read_text(encoding="utf-8"), base_path))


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
    count = rbac_manager.sync_users_from_chat_history(Path(HISTORY_DB_PATH))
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


# 3. Server-Driven UI (SDUI) Configuration Endpoint

@app.get("/api/sdui/config")
async def get_sdui_config(
    request: Request,
    username: Optional[str] = Query(default=None),
    userId: Optional[str] = Query(default=None),
    user_id: Optional[str] = Query(default=None),
    cfmsId: Optional[str] = Query(default=None),
    cfms_id: Optional[str] = Query(default=None),
):
    """Returns effective user privileges & frontend feature gates based on RBAC hierarchy."""
    token_payload = extract_jwt_payload_from_request(request)
    
    # Priority: token's cfms_id / cfmsId is strictly the unique username (do not take others)
    token_cfms = extract_cfms_id_from_payload(token_payload)
    if token_cfms:
        resolved_user = token_cfms
    else:
        resolved_user = cfmsId or cfms_id or username or userId or user_id
        if not resolved_user or resolved_user.lower() in ("user", "undefined", "null"):
            resolved_user = "user"

    return rbac_manager.get_user_sdui_config(resolved_user, token_payload=token_payload)


@app.post("/ask")
@validate_issuer
async def ask(payload: AskRequest, request: Request):
    action = payload.action or "ask"
    token_payload = extract_jwt_payload_from_request(request, body_token=payload.token)

    # Strictly verify/decode token and extract unique username: cfmsId / cfms_id only (do not take others)
    token_cfms = extract_cfms_id_from_payload(token_payload)
    if token_cfms:
        username = token_cfms
    else:
        username = payload.cfmsId or payload.cfms_id or payload.username or "user"
        if not username or username.lower() in ("user", "undefined", "null"):
            username = "user"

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
    is_schema_mode = (payload.layer == "schema") or (action in ("schema_ask", "schema_query"))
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

    # 1. Action: Cancel
    elif action == "cancel":
        req_id = payload.request_id
        if not req_id:
            raise HTTPException(status_code=400, detail="request_id is required for cancel action")
        task = active_tasks.get(req_id)
        if task:
            task.cancel()
            return {"status": "success", "message": f"Request {req_id} cancellation signal sent."}
        return {
            "status": "not_found",
            "message": f"Request {req_id} is not active or has already completed.",
        }

    # 2. Action: History (list all sessions — returns titles and dates only)
    elif action == "history":
        conn = sqlite3.connect(HISTORY_DB_PATH)
        conn.row_factory = sqlite3.Row
        try:
            cursor = conn.cursor()
            req_layer = payload.layer
            req_dept = payload.department
            if req_layer == "schema_pension" and not req_dept:
                req_dept = "pension"
            elif req_layer in ("schema_citizen360", "schema") and not req_dept:
                req_dept = "ap_citizen360"

            query_sql = "SELECT id, title, layer, department, created_at, updated_at FROM sessions WHERE username = ?"
            params = [username]
            if req_layer:
                query_sql += " AND (layer = ? OR (layer IS NULL AND ? = 'curated'))"
                params.extend([req_layer, req_layer])
            if req_dept:
                query_sql += " AND (department = ? OR (department IS NULL AND ? = 'ap_citizen360'))"
                params.extend([req_dept, req_dept])
            query_sql += " ORDER BY updated_at DESC"

            cursor.execute(query_sql, params)
            session_rows = cursor.fetchall()
            sessions = [
                SessionSummary(
                    id=row["id"],
                    title=row["title"],
                    layer=row["layer"] if "layer" in row.keys() else "curated",
                    department=row["department"] if "department" in row.keys() else "ap_citizen360",
                    created_at=row["created_at"],
                    updated_at=row["updated_at"],
                )
                for row in session_rows
            ]
            return sessions
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to fetch chat history: {e}")
        finally:
            conn.close()

    # 2b. Action: History Session (fetch full message context for a given session_id)
    elif action == "history_session":
        session_id = payload.session_id or payload.thread_id
        if not session_id:
            raise HTTPException(status_code=400, detail="session_id is required for history_session action")
        conn = sqlite3.connect(HISTORY_DB_PATH)
        conn.row_factory = sqlite3.Row
        try:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT id, title, username, layer, department, created_at, updated_at FROM sessions WHERE id = ? AND username = ?",
                (session_id, username)
            )
            s_row = cursor.fetchone()
            if not s_row:
                raise HTTPException(status_code=404, detail="Session not found")

            cursor.execute(
                "SELECT id, role, content, sql, result, created_at FROM messages WHERE session_id = ? ORDER BY created_at ASC",
                (session_id,)
            )
            msg_rows = cursor.fetchall()
            messages = []
            for r in msg_rows:
                res_val = None
                if r["result"]:
                    try:
                        res_val = json.loads(r["result"])
                    except Exception:
                        res_val = []
                messages.append(
                    MessageDetail(
                        id=r["id"],
                        role=r["role"],
                        content=r["content"],
                        sql=r["sql"],
                        result=res_val,
                        created_at=r["created_at"],
                    )
                )
            return SessionDetail(
                id=s_row["id"],
                title=s_row["title"],
                layer=s_row["layer"] if "layer" in s_row.keys() else "curated",
                department=s_row["department"] if "department" in s_row.keys() else "ap_citizen360",
                created_at=s_row["created_at"],
                updated_at=s_row["updated_at"],
                messages=messages,
            )
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to fetch session context: {e}")
        finally:
            conn.close()

    # 3. Action: Delete Session
    elif action == "delete_session":
        session_id = payload.session_id or payload.thread_id
        if not session_id:
            raise HTTPException(status_code=400, detail="session_id is required for delete_session action")
        conn = sqlite3.connect(HISTORY_DB_PATH)
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT username FROM sessions WHERE id = ?", (session_id,))
            row = cursor.fetchone()
            if not row or row[0] != username:
                raise HTTPException(status_code=404, detail="Chat session not found")

            cursor.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
            cursor.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
            conn.commit()
            return {"status": "success", "message": "Session deleted successfully"}
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to delete session: {e}")
        finally:
            conn.close()

    # 4. Action: Clear History
    elif action == "clear_history":
        conn = sqlite3.connect(HISTORY_DB_PATH)
        try:
            cursor = conn.cursor()
            req_layer = payload.layer
            req_dept = payload.department
            if req_layer or req_dept:
                del_sess = "DELETE FROM sessions WHERE username = ?"
                del_msg = "DELETE FROM messages WHERE session_id IN (SELECT id FROM sessions WHERE username = ?"
                params = [username]
                if req_layer:
                    del_sess += " AND (layer = ? OR (layer IS NULL AND ? = 'curated'))"
                    del_msg += " AND (layer = ? OR (layer IS NULL AND ? = 'curated'))"
                    params.extend([req_layer, req_layer])
                if req_dept:
                    del_sess += " AND (department = ? OR (department IS NULL AND ? = 'ap_citizen360'))"
                    del_msg += " AND (department = ? OR (department IS NULL AND ? = 'ap_citizen360'))"
                    params.extend([req_dept, req_dept])
                del_msg += ")"
                cursor.execute(del_msg, params)
                cursor.execute(del_sess, params)
            else:
                cursor.execute("DELETE FROM messages WHERE session_id IN (SELECT id FROM sessions WHERE username = ?)", (username,))
                cursor.execute("DELETE FROM sessions WHERE username = ?", (username,))
            conn.commit()
            return {"status": "success", "message": "Sessions deleted successfully"}
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Failed to clear sessions: {e}")
        finally:
            conn.close()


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

    # 5. Action: Ask (NL2SQL Query)
    elif action == "ask":
        if not payload.question:
            raise HTTPException(status_code=400, detail="question is required for ask action")
        
        req_id = payload.request_id or f"req_{asyncio.get_running_loop().time()}"
        session_id = payload.session_id or payload.thread_id or str(uuid.uuid4())
        history_messages = get_session_messages(session_id)

        client_ip = extract_client_ip(request)
        set_current_client_ip(client_ip)
        set_current_user(username)

        logger.info("=" * 60)
        logger.info("📥 [NEW QUERY RECEIVED]")
        logger.info("   User:      %s", username)
        logger.info("   Client IP: %s", client_ip)
        logger.info("   Session:   %s", session_id)
        logger.info("   Question:  %s", payload.question)
        logger.info("=" * 60)

        # Content guardrail validation (reject harmful, nonsensical, or profane input early)
        gm = _get_guardrail_manager()
        if gm:
            is_valid, violation_msg, violation_details = gm.validate(payload.question)
            if not is_valid:
                logger.warning(
                    "🛡️ [GUARDRAIL BLOCKED] User: %s | Client IP: %s | Reason: %s | Query: %s",
                    username, client_ip, violation_msg, payload.question
                )
                _append_excel_log(
                    username=username,
                    session_id=session_id,
                    question=payload.question or "",
                    sql="",
                    status="blocked",
                    answer=f"I cannot process this query. {violation_msg}",
                    error=f"Content Policy Violation: {violation_msg}",
                    gen_time=0.0,
                    exec_time=0.0,
                    total_time=0.0,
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

        async def _stream():
            set_current_client_ip(client_ip)
            set_current_user(username)
            graph_task: asyncio.Task | None = None
            try:
                backend_info = check_ollama()
                if not backend_info.get("model_available"):
                    backend_name = backend_info.get("backend", "vllm")
                    hint = (
                        f"Please ensure {backend_name} is running on port 8000 with model '{chat_model_name()}'."
                        if backend_name == "vllm"
                        else f"Run: ollama pull {chat_model_name()} — then restart uvicorn."
                    )
                    yield json.dumps({
                        "sql": "",
                        "result": [{"error": (
                            f"{backend_name.upper()} model '{chat_model_name()}' is not available. {hint}"
                        ), "status": "failed"}],
                    }).encode()
                    return

                graph = await _get_graph()

                effective_layer = payload.layer or "curated"
                effective_dept = payload.department or ("pension" if effective_layer == "schema_pension" else "ap_citizen360")

                # Run the graph inside the request lock in a background task so we
                # can send periodic keepalive bytes while it works.  IIS (and any
                # reverse proxy) resets its idle-connection timer on every byte
                # received, so this prevents the 502 from triggering before the
                # graph finishes.
                async def _run_graph():
                    async with request_lock:
                        return await graph.ainvoke(
                            {
                                "user_query": payload.question,
                                "username": username,
                                "layer": effective_layer,
                                "department": effective_dept,
                                "pii_access": rbac_manager.check_user_privilege(username, "pii_access"),
                                "messages": history_messages + [HumanMessage(content=payload.question)],
                                "retrieved_context": [],
                                "llm_calls": 0,
                                "rag_calls": 0,
                                "verify_calls": 0,
                                "verified": False,
                                "guardrail_verified": True,
                                # intent_node will populate these during the run
                                "intent": None,
                                "department_scope": [effective_dept] if effective_dept else None,
                                "entities": None,
                            }
                        )

                t_start = time.perf_counter()
                graph_task = asyncio.ensure_future(_run_graph())
                active_tasks[req_id] = graph_task

                # Keepalive loop: check if the graph task is done every 0.1 seconds.
                # Every 10 seconds, send a keepalive space to reset IIS proxy timeouts.
                KEEPALIVE_INTERVAL = 10.0
                POLL_INTERVAL = 0.1
                elapsed = 0.0
                while not graph_task.done():
                    await asyncio.sleep(POLL_INTERVAL)
                    elapsed += POLL_INTERVAL
                    if elapsed >= KEEPALIVE_INTERVAL:
                        yield b" "  # keepalive — resets IIS 120 s proxy timeout
                        elapsed = 0.0

                # Retrieve result (re-raises any exception from inside the task)
                state = graph_task.result()
                total_time = time.perf_counter() - t_start

                response_obj = _extract_sql_and_result(
                    state.get("messages", []),
                    username,
                    pii_access=state.get("pii_access", False),
                )

                # Attach timings
                gen_time = state.get("gen_time", 0.0)
                exec_time = state.get("exec_time", 0.0)
                response_obj.timings = {
                    "total_gen_time": round(gen_time, 2),
                    "total_exec_time": round(exec_time, 2),
                    "total_time": round(total_time, 2)
                }
                logger.info("=" * 60)
                logger.info("📤 [QUERY COMPLETED]")
                logger.info("   User:      %s", username)
                logger.info("   Client IP: %s", client_ip)
                logger.info("   SQL:       %s", response_obj.sql or "None")
                logger.info("   Results:   %d rows", len(response_obj.result) if response_obj.result else 0)
                logger.info("   Timings:   Gen: %.2fs | Exec: %.2fs | Total: %.2fs", gen_time, exec_time, total_time)
                logger.info("=" * 60)

                # Extract response text (the final assistant verbal summary)
                response_text = ""
                for msg in reversed(state.get("messages", [])):
                    if msg.__class__.__name__ == "AIMessage" or getattr(msg, "type", None) == "ai":
                        if not getattr(msg, "tool_calls", None) and getattr(msg, "content", ""):
                            response_text = msg.content
                            break
                if response_text:
                    response_text = re.sub(r"<think>.*?</think>", "", response_text, flags=re.DOTALL).strip()
                if not response_text:
                    if response_obj.result and isinstance(response_obj.result, list) and len(response_obj.result) > 0 and "error" in response_obj.result[0]:
                        response_text = response_obj.result[0]["error"]
                    else:
                        response_text = "Here is the query result."

                response_obj.summary = response_text
                
                is_greeting = state.get("intent") == "greeting"
                
                if not is_greeting:
                    # Save user query and assistant response to chat history database
                    save_chat_turn(
                        session_id=session_id,
                        question=payload.question,
                        response_text=response_text,
                        sql=response_obj.sql,
                        result=response_obj.result,
                        username=username,
                        layer=effective_layer,
                        department=effective_dept
                    )
    
                    # Determine status and error for Excel log
                    is_error = (
                        response_obj.result
                        and len(response_obj.result) > 0
                        and response_obj.result[0].get("status") in ("failed", "cancelled")
                    )
                    excel_status = response_obj.result[0].get("status", "success") if is_error else "success"
                    excel_error = response_obj.result[0].get("error", "") if is_error else ""
                    _append_excel_log(
                        username=username,
                        session_id=session_id,
                        question=payload.question or "",
                        sql=response_obj.sql or "",
                        status=excel_status,
                        answer="",
                        error=excel_error,
                        gen_time=gen_time,
                        exec_time=exec_time,
                        total_time=total_time,
                    )

                response_obj.username = username

                yield json.dumps(response_obj.model_dump()).encode()

            except BaseException as exc:
                exc_total_time = time.perf_counter() - t_start if 't_start' in locals() else 0.0
                cancelled = (
                    (graph_task is not None and graph_task.cancelled())
                    or isinstance(exc, asyncio.CancelledError)
                )
                if cancelled:
                    print(f"Request {req_id} was explicitly cancelled.")
                    _append_excel_log(
                        username=username,
                        session_id=session_id,
                        question=payload.question or "",
                        sql="",
                        status="cancelled",
                        answer="",
                        error="Request cancelled by user.",
                        total_time=exc_total_time,
                    )
                    yield json.dumps({"sql": "", "result": [{"error": "Request cancelled.", "status": "cancelled"}]}).encode()
                else:
                    traceback.print_exc()
                    _append_excel_log(
                        username=username,
                        session_id=session_id,
                        question=payload.question or "",
                        sql="",
                        status="error",
                        answer="",
                        error=str(exc),
                        total_time=exc_total_time,
                    )
                    yield json.dumps({"sql": "", "result": [{"error": str(exc), "status": "failed"}]}).encode()

            finally:
                active_tasks.pop(req_id, None)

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

    def __init__(self, websocket: WebSocket):
        self.websocket = websocket
        self._send_lock = asyncio.Lock()
        self._active_tasks: dict[str, asyncio.Task] = {}
        # Pre-extract token from websocket query parameters or headers
        tok = (
            websocket.query_params.get("token")
            or websocket.query_params.get("jwt")
            or websocket.query_params.get("authToken")
            or websocket.headers.get("X-Auth-Token")
        )
        auth = websocket.headers.get("Authorization")
        if auth and auth.startswith("Bearer "):
            tok = auth.replace("Bearer ", "").strip()
        self.conn_token_payload = safe_decode_jwt(tok) if tok else None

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
        
        # Check token in message frame or connection
        msg_tok = payload.get("token") or payload.get("jwt") or payload.get("authToken")
        frame_token_payload = safe_decode_jwt(msg_tok) if msg_tok else None
        token_payload = frame_token_payload or self.conn_token_payload

        token_cfms = extract_cfms_id_from_payload(token_payload)
        if token_cfms:
            username = token_cfms
        else:
            username = payload.get("cfmsId") or payload.get("cfms_id") or payload.get("username", "user")
            if not username or str(username).lower() in ("user", "undefined", "null"):
                username = "user"
        username = str(username).strip()

        # Auto-register / sync user with token payload if available
        if token_payload:
            rbac_manager.auto_register_or_update_user(username, token_payload=token_payload)

        client_ip = extract_client_ip(self.websocket)
        set_current_client_ip(client_ip)
        set_current_user(username)

        # Spawn task to allow concurrent message processing (e.g. ws_cancel, ws_ping during ws_ask)
        task_name = f"ws_task_{request_id}"
        task = asyncio.create_task(
            self._dispatch_action(action, payload, request_id, username, token_payload=token_payload),
            name=task_name
        )
        self._active_tasks[request_id] = task
        task.add_done_callback(lambda t: self._active_tasks.pop(request_id, None))

    async def _dispatch_action(self, action: str, payload: dict[str, Any], request_id: str, username: str, token_payload: Optional[dict] = None) -> None:
        client_ip = extract_client_ip(self.websocket)
        set_current_client_ip(client_ip)
        set_current_user(username)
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
                conn = sqlite3.connect(HISTORY_DB_PATH)
                conn.row_factory = sqlite3.Row
                try:
                    cursor = conn.cursor()
                    req_layer = payload.get("layer")
                    req_dept = payload.get("department")

                    query_sql = "SELECT id, title, layer, department, created_at, updated_at FROM sessions WHERE username = ?"
                    params = [username]
                    if req_layer:
                        query_sql += " AND (layer = ? OR (layer IS NULL AND ? = 'curated'))"
                        params.extend([req_layer, req_layer])
                    if req_dept:
                        query_sql += " AND (department = ? OR (department IS NULL AND ? = 'ap_citizen360'))"
                        params.extend([req_dept, req_dept])
                    query_sql += " ORDER BY updated_at DESC"

                    cursor.execute(query_sql, params)
                    rows = cursor.fetchall()
                    sessions = [
                        {
                            "id": row["id"],
                            "title": row["title"],
                            "layer": row["layer"] if "layer" in row.keys() else "curated",
                            "department": row["department"] if "department" in row.keys() else "ap_citizen360",
                            "created_at": row["created_at"],
                            "updated_at": row["updated_at"],
                        }
                        for row in rows
                    ]
                    await self.send_json({
                        "type": "result",
                        "action": action,
                        "request_id": request_id,
                        "status": "success",
                        "data": sessions
                    })
                finally:
                    conn.close()

            # 3b. History Session (messages context)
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

                conn = sqlite3.connect(HISTORY_DB_PATH)
                conn.row_factory = sqlite3.Row
                try:
                    cursor = conn.cursor()
                    cursor.execute(
                        "SELECT id, title, username, layer, department, created_at, updated_at FROM sessions WHERE id = ? AND username = ?",
                        (session_id, username)
                    )
                    s_row = cursor.fetchone()
                    if not s_row:
                        await self.send_json({
                            "type": "error",
                            "action": action,
                            "request_id": request_id,
                            "session_id": session_id,
                            "status": "not_found",
                            "detail": "Session not found"
                        })
                        return

                    cursor.execute(
                        "SELECT id, role, content, sql, result, created_at FROM messages WHERE session_id = ? ORDER BY created_at ASC",
                        (session_id,)
                    )
                    msg_rows = cursor.fetchall()
                    messages = []
                    for r in msg_rows:
                        res_val = None
                        if r["result"]:
                            try:
                                res_val = json.loads(r["result"])
                            except Exception:
                                res_val = []
                        messages.append({
                            "id": r["id"],
                            "role": r["role"],
                            "content": r["content"],
                            "sql": r["sql"],
                            "result": res_val,
                            "created_at": r["created_at"],
                        })

                    await self.send_json({
                        "type": "result",
                        "action": action,
                        "request_id": request_id,
                        "session_id": session_id,
                        "status": "success",
                        "data": {
                            "id": s_row["id"],
                            "title": s_row["title"],
                            "layer": s_row["layer"] if "layer" in s_row.keys() else "curated",
                            "department": s_row["department"] if "department" in s_row.keys() else "ap_citizen360",
                            "created_at": s_row["created_at"],
                            "updated_at": s_row["updated_at"],
                            "messages": messages,
                        }
                    })
                finally:
                    conn.close()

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

                conn = sqlite3.connect(HISTORY_DB_PATH)
                try:
                    cursor = conn.cursor()
                    cursor.execute("SELECT username FROM sessions WHERE id = ?", (session_id,))
                    row = cursor.fetchone()
                    if not row or row[0] != username:
                        await self.send_json({
                            "type": "error",
                            "action": action,
                            "request_id": request_id,
                            "session_id": session_id,
                            "status": "not_found",
                            "detail": "Chat session not found"
                        })
                        return

                    cursor.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
                    cursor.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
                    conn.commit()
                    await self.send_json({
                        "type": "result",
                        "action": action,
                        "request_id": request_id,
                        "session_id": session_id,
                        "status": "success",
                        "message": "Session deleted successfully"
                    })
                finally:
                    conn.close()

            # 4b. Clear History
            elif action in ("ws_clear_history", "clear_history"):
                conn = sqlite3.connect(HISTORY_DB_PATH)
                try:
                    cursor = conn.cursor()
                    req_layer = payload.get("layer")
                    req_dept = payload.get("department")
                    if req_layer or req_dept:
                        del_sess = "DELETE FROM sessions WHERE username = ?"
                        del_msg = "DELETE FROM messages WHERE session_id IN (SELECT id FROM sessions WHERE username = ?"
                        params = [username]
                        if req_layer:
                            del_sess += " AND (layer = ? OR (layer IS NULL AND ? = 'curated'))"
                            del_msg += " AND (layer = ? OR (layer IS NULL AND ? = 'curated'))"
                            params.extend([req_layer, req_layer])
                        if req_dept:
                            del_sess += " AND (department = ? OR (department IS NULL AND ? = 'ap_citizen360'))"
                            del_msg += " AND (department = ? OR (department IS NULL AND ? = 'ap_citizen360'))"
                            params.extend([req_dept, req_dept])
                        del_msg += ")"
                        cursor.execute(del_msg, params)
                        cursor.execute(del_sess, params)
                    else:
                        cursor.execute(
                            "DELETE FROM messages WHERE session_id IN (SELECT id FROM sessions WHERE username = ?)",
                            (username,)
                        )
                        cursor.execute("DELETE FROM sessions WHERE username = ?", (username,))
                    conn.commit()
                    await self.send_json({
                        "type": "result",
                        "action": action,
                        "request_id": request_id,
                        "status": "success",
                        "message": "All sessions deleted successfully"
                    })
                finally:
                    conn.close()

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
                target_req_id = payload.get("target_request_id") or payload.get("request_id")
                if not target_req_id:
                    await self.send_json({
                        "type": "error",
                        "action": action,
                        "request_id": request_id,
                        "detail": "target_request_id or request_id is required for cancel action"
                    })
                    return

                task = active_tasks.get(target_req_id)
                cancelled = False
                if task and not task.done():
                    task.cancel()
                    cancelled = True

                await self.send_json({
                    "type": "result",
                    "action": action,
                    "request_id": request_id,
                    "target_request_id": target_req_id,
                    "status": "success" if cancelled else "not_found",
                    "message": f"Request {target_req_id} {'cancellation signal sent.' if cancelled else 'not active or already completed.'}"
                })

            # 7. Ask (Chat Query with Status Stream)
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

                client_ip = extract_client_ip(self.websocket)
                set_current_client_ip(client_ip)
                set_current_user(username)

                logger.info("=" * 60)
                logger.info("⚡ [WS QUERY RECEIVED]")
                logger.info("   User:       %s", username)
                logger.info("   Client IP:  %s", client_ip)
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
                if payload.get("layer") == "schema" and not rbac_manager.check_user_privilege(username, "schema_layer"):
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
                            "🛡️ [WS GUARDRAIL BLOCKED] User: %s | Client IP: %s | Reason: %s | Query: %s",
                            username, client_ip, violation_msg, question
                        )
                        _append_excel_log(
                            username=username,
                            session_id=session_id,
                            question=question or "",
                            sql="",
                            status="blocked",
                            answer=f"I cannot process this query. {violation_msg}",
                            error=f"Content Policy Violation: {violation_msg}",
                            gen_time=0.0,
                            exec_time=0.0,
                            total_time=0.0,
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

                backend_info = check_ollama()
                if not backend_info.get("model_available"):
                    backend_name = backend_info.get("backend", "vllm")
                    hint = (
                        f"Please ensure {backend_name} is running with model '{chat_model_name()}'."
                        if backend_name == "vllm"
                        else f"Run: ollama pull {chat_model_name()} — then restart uvicorn."
                    )
                    await self.send_json({
                        "type": "status",
                        "action": action,
                        "request_id": request_id,
                        "session_id": session_id,
                        "status": "failed",
                        "step": "model_error",
                        "message": f"{backend_name.upper()} model '{chat_model_name()}' is not available."
                    })
                    await self.send_json({
                        "type": "result",
                        "action": action,
                        "request_id": request_id,
                        "session_id": session_id,
                        "status": "failed",
                        "data": {
                            "sql": "",
                            "result": [{"error": f"{backend_name.upper()} model '{chat_model_name()}' is not available. {hint}", "status": "failed"}],
                            "username": username,
                            "summary": f"{backend_name.upper()} model not available."
                        }
                    })
                    return

                await self.send_json({
                    "type": "status",
                    "action": action,
                    "request_id": request_id,
                    "session_id": session_id,
                    "status": "processing",
                    "step": "generating_sql",
                    "message": "Analyzing query intent, database schema, and synthesizing SQL query...",
                    "timestamp": datetime.now().isoformat()
                })

                graph = await _get_graph()
                history_messages = get_session_messages(session_id)

                effective_layer = payload.get("layer") or "curated"
                effective_dept = payload.get("department") or ("pension" if effective_layer == "schema_pension" else "ap_citizen360")

                async def _run_graph():
                    async with request_lock:
                        return await graph.ainvoke({
                            "user_query": question,
                            "username": username,
                            "layer": effective_layer,
                            "department": effective_dept,
                            "pii_access": rbac_manager.check_user_privilege(username, "pii_access"),
                            "messages": history_messages + [HumanMessage(content=question)],
                            "retrieved_context": [],
                            "llm_calls": 0,
                            "rag_calls": 0,
                            "verify_calls": 0,
                            "verified": False,
                            "guardrail_verified": True,
                            "intent": None,
                            "department_scope": [effective_dept] if effective_dept else None,
                            "entities": None,
                        })

                t_start = time.perf_counter()
                graph_task = asyncio.ensure_future(_run_graph())
                active_tasks[request_id] = graph_task

                try:
                    while not graph_task.done():
                        try:
                            await asyncio.wait_for(asyncio.shield(graph_task), timeout=5.0)
                        except asyncio.TimeoutError:
                            if not graph_task.done():
                                await self.send_json({
                                    "type": "status",
                                    "action": action,
                                    "request_id": request_id,
                                    "session_id": session_id,
                                    "status": "processing",
                                    "step": "generating_sql",
                                    "message": "Analyzing query intent and synthesizing SQL...",
                                    "elapsed": round(time.perf_counter() - t_start, 1),
                                    "timestamp": datetime.now().isoformat()
                                })

                    state = await graph_task
                    total_time = time.perf_counter() - t_start
                    gen_time = state.get("gen_time", 0.0)
                    exec_time = state.get("exec_time", 0.0)

                    await self.send_json({
                        "type": "status",
                        "action": action,
                        "request_id": request_id,
                        "session_id": session_id,
                        "status": "processing",
                        "step": "formatting",
                        "message": "Formatting result rows, extracting summary, and updating session context...",
                        "timestamp": datetime.now().isoformat()
                    })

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

                    response_text = ""
                    for msg in reversed(state.get("messages", [])):
                        if msg.__class__.__name__ == "AIMessage" or getattr(msg, "type", None) == "ai":
                            if not getattr(msg, "tool_calls", None) and getattr(msg, "content", ""):
                                response_text = msg.content
                                break
                    if response_text:
                        response_text = re.sub(r"<think>.*?</think>", "", response_text, flags=re.DOTALL).strip()
                    if not response_text:
                        if response_obj.result and isinstance(response_obj.result, list) and len(response_obj.result) > 0 and "error" in response_obj.result[0]:
                            response_text = response_obj.result[0]["error"]
                        else:
                            response_text = "Here is the query result."

                    response_obj.summary = response_text
                    is_greeting = state.get("intent") == "greeting"

                    if not is_greeting:
                        save_chat_turn(
                            session_id=session_id,
                            question=question,
                            response_text=response_text,
                            sql=response_obj.sql,
                            result=response_obj.result,
                            username=username,
                            layer=effective_layer,
                            department=effective_dept
                        )
                        is_error = (
                            response_obj.result
                            and len(response_obj.result) > 0
                            and response_obj.result[0].get("status") in ("failed", "cancelled")
                        )
                        excel_status = response_obj.result[0].get("status", "success") if is_error else "success"
                        excel_error = response_obj.result[0].get("error", "") if is_error else ""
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

                    logger.info("=" * 60)
                    logger.info("📤 [WS QUERY COMPLETED]")
                    logger.info("   User:       %s", username)
                    logger.info("   Client IP:  %s", client_ip)
                    logger.info("   SQL:        %s", response_obj.sql or "None")
                    logger.info("   Results:    %d rows", len(response_obj.result) if response_obj.result else 0)
                    logger.info("   Timings:    Gen: %.2fs | Exec: %.2fs | Total: %.2fs", gen_time, exec_time, total_time)
                    logger.info("=" * 60)

                    response_obj.username = username
                    res_dict = response_obj.model_dump(mode="json")

                    await self.send_json({
                        "type": "status",
                        "action": action,
                        "request_id": request_id,
                        "session_id": session_id,
                        "status": "completed",
                        "step": "completed",
                        "message": "Query processing finished successfully.",
                        "timestamp": datetime.now().isoformat()
                    })

                    await self.send_json({
                        "type": "result",
                        "action": action,
                        "request_id": request_id,
                        "session_id": session_id,
                        "status": "completed",
                        "data": res_dict
                    })

                except asyncio.CancelledError:
                    await self.send_json({
                        "type": "result",
                        "action": action,
                        "request_id": request_id,
                        "session_id": session_id,
                        "status": "cancelled",
                        "data": {
                            "sql": "",
                            "result": [{"error": "Request cancelled.", "status": "cancelled"}],
                            "username": username
                        }
                    })
                except Exception as exc:
                    logger.error("[WS QUERY ERROR] %s", exc, exc_info=True)
                    await self.send_json({
                        "type": "result",
                        "action": action,
                        "request_id": request_id,
                        "session_id": session_id,
                        "status": "failed",
                        "data": {
                            "sql": "",
                            "result": [{"error": str(exc), "status": "failed"}],
                            "username": username
                        }
                    })
                finally:
                    active_tasks.pop(request_id, None)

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
                "detail": str(exc)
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
    """Action-based WebSocket endpoint for complete chat communication."""
    await websocket.accept()
    client_ip = extract_client_ip(websocket)
    set_current_client_ip(client_ip)
    session_handler = WebSocketSessionHandler(websocket)
    logger.info("🔌 [WS CONNECTED] Client connected from %s to chat WebSocket.", client_ip)

    try:
        while True:
            text = await websocket.receive_text()
            if not text.strip():
                continue
            await session_handler.handle_message(text)
    except WebSocketDisconnect:
        logger.info("🔌 [WS DISCONNECTED] Client %s disconnected from chat WebSocket.", client_ip)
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

