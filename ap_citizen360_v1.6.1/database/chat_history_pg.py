"""
PostgreSQL 16 Chat History & Query Execution Trace Manager
===========================================================
Manages chat session history, user queries, and detailed multi-node
backend execution step traces for the admin dashboard stepper UI.
Operates exclusively on PostgreSQL 16 (Server 30 citizen360 database).

Tables:
- sessions: Stores conversation threads, title, username, layer, and department.
- messages: Stores user prompts, assistant answers, executed SQL, result rows,
            detailed execution stepper trace_steps JSON, and execution timings.
"""

import os
import json
import logging
import uuid
from datetime import datetime, timezone, timedelta
from typing import Any, List, Dict, Optional
from urllib.parse import quote_plus

try:
    import psycopg
    from psycopg.rows import dict_row
    PSYCOPG_AVAILABLE = True
except ImportError:
    psycopg = None
    dict_row = None
    PSYCOPG_AVAILABLE = False

from langchain_core.messages import AIMessage, HumanMessage

logger = logging.getLogger("app")

# ── Row Capping & Performance Configuration ──────────────────────────────────
# Maximum query result rows stored into chat history database (PostgreSQL)
# Note: Live API & WebSocket responses still return 100% of rows from MCP to the user
MAX_STORED_HISTORY_ROWS = int(os.getenv("CHAT_HISTORY_MAX_STORED_ROWS", "20"))
# Default turns per page for paginated chat history loading (1 turn = 1 user prompt + 1 agent reply)
CHAT_HISTORY_PAGE_SIZE = int(os.getenv("CHAT_HISTORY_PAGE_SIZE", "10"))

# ── Environment & Connection Configuration ────────────────────────────────────
POSTGRES_HOST = os.getenv("POSTGRES_HOST", "10.96.172.30")
POSTGRES_PORT = int(os.getenv("POSTGRES_PORT", "8000"))
POSTGRES_USER = os.getenv("POSTGRES_USER", "prakhars")
POSTGRES_PASSWORD = os.getenv("POSTGRES_PASSWORD", "Welcome@123")
POSTGRES_DB = os.getenv("POSTGRES_DB", "citizen360")
POSTGRES_ADMIN_DB = os.getenv("POSTGRES_ADMIN_DB", "postgres")

_DEFAULT_URL = (
    f"postgresql://{POSTGRES_USER}:{quote_plus(POSTGRES_PASSWORD)}"
    f"@{POSTGRES_HOST}:{POSTGRES_PORT}/{POSTGRES_DB}"
)
POSTGRES_URL = os.getenv("POSTGRES_URL", _DEFAULT_URL)


def get_pg_connection(dbname: Optional[str] = None):
    """Obtain a direct connection to PostgreSQL with 3s timeout."""
    if not PSYCOPG_AVAILABLE or psycopg is None:
        raise RuntimeError("PostgreSQL driver (psycopg) is not installed in the current environment.")
    if dbname:
        return psycopg.connect(
            host=POSTGRES_HOST,
            port=POSTGRES_PORT,
            user=POSTGRES_USER,
            password=POSTGRES_PASSWORD,
            dbname=dbname,
            connect_timeout=3,
        )
    return psycopg.connect(POSTGRES_URL, connect_timeout=3)


def init_history_database() -> bool:
    """
    Idempotently initialize PostgreSQL schema on Server 30.
    Ensures tables, indexes, and execution stepper columns exist.
    Also executes automatic legacy result row trimming on startup.
    """
    if not PSYCOPG_AVAILABLE:
        logger.error("[PostgreSQL] psycopg driver not found. Chat history disabled.")
        return False

    # 1. Create database if not exists
    try:
        admin_conn = get_pg_connection(dbname=POSTGRES_ADMIN_DB)
        admin_conn.autocommit = True
        with admin_conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_database WHERE datname = %s;", (POSTGRES_DB,))
            if not cur.fetchone():
                cur.execute(f'CREATE DATABASE "{POSTGRES_DB}";')
                logger.info(f"Created PostgreSQL database '{POSTGRES_DB}' on {POSTGRES_HOST}:{POSTGRES_PORT}")
        admin_conn.close()
    except Exception as e:
        logger.debug(f"[PostgreSQL] Admin DB check: {e}")

    # 2. Initialize schema and tables
    try:
        conn = get_pg_connection()
        with conn.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    username TEXT,
                    layer TEXT DEFAULT 'curated',
                    department TEXT DEFAULT 'curated',
                    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
                    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
                );

                CREATE TABLE IF NOT EXISTS messages (
                    id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    sql TEXT,
                    result TEXT,
                    layer TEXT,
                    department TEXT,
                    trace_steps TEXT,
                    timings TEXT,
                    status TEXT DEFAULT 'completed',
                    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
                );

                -- Migrations for legacy tables before indexing
                ALTER TABLE sessions ADD COLUMN IF NOT EXISTS layer TEXT DEFAULT 'curated';
                ALTER TABLE sessions ADD COLUMN IF NOT EXISTS department TEXT DEFAULT 'curated';
                ALTER TABLE messages ADD COLUMN IF NOT EXISTS layer TEXT;
                ALTER TABLE messages ADD COLUMN IF NOT EXISTS department TEXT;
                ALTER TABLE messages ADD COLUMN IF NOT EXISTS trace_steps TEXT;
                ALTER TABLE messages ADD COLUMN IF NOT EXISTS timings TEXT;
                ALTER TABLE messages ADD COLUMN IF NOT EXISTS status TEXT DEFAULT 'completed';

                CREATE INDEX IF NOT EXISTS idx_sessions_user_layer_dept ON sessions(username, layer, department);
                CREATE INDEX IF NOT EXISTS idx_messages_session_id ON messages(session_id);
                CREATE INDEX IF NOT EXISTS idx_sessions_updated_at ON sessions(updated_at DESC);
                CREATE INDEX IF NOT EXISTS idx_messages_role_created ON messages(role, created_at DESC);
            """)
        conn.commit()
        conn.close()
        logger.info(f"[PostgreSQL] Chat history schema verified on {POSTGRES_HOST}:{POSTGRES_PORT}/{POSTGRES_DB}")

        # Auto-trim any legacy oversized result rows in history
        try:
            trim_stored_messages_history(max_rows=MAX_STORED_HISTORY_ROWS)
        except Exception as trim_err:
            logger.warning(f"Notice: Initial chat history trim deferred: {trim_err}")

        return True
    except Exception as e:
        logger.error(f"[PostgreSQL] Failed to initialize chat history schema: {e}")
        return False


def trim_stored_messages_history(
    max_rows: Optional[int] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """
    Scans existing chat history messages in PostgreSQL,
    and trims oversized 'result' JSON arrays down to max_rows.
    
    Returns a summary dict with counts of scanned, trimmed, and bytes saved.
    """
    limit = max_rows if (max_rows is not None and max_rows > 0) else MAX_STORED_HISTORY_ROWS
    stats = {
        "max_rows": limit,
        "dry_run": dry_run,
        "pg": {"scanned": 0, "trimmed": 0, "bytes_saved": 0, "status": "skipped"},
    }

    if not PSYCOPG_AVAILABLE:
        stats["pg"]["status"] = "error: psycopg driver missing"
        return stats

    try:
        conn = get_pg_connection()
        with conn.cursor() as cur:
            cur.execute("SELECT id, result FROM messages WHERE result IS NOT NULL AND length(result) > 2;")
            pg_rows = cur.fetchall()
            stats["pg"]["scanned"] = len(pg_rows)

            updates = []
            bytes_saved = 0
            for row in pg_rows:
                msg_id = row[0] if isinstance(row, (tuple, list)) else row.get("id")
                raw_res = row[1] if isinstance(row, (tuple, list)) else row.get("result")
                if not raw_res:
                    continue
                try:
                    parsed = json.loads(raw_res)
                    if isinstance(parsed, list) and len(parsed) > limit:
                        trimmed = parsed[:limit]
                        trimmed_json = json.dumps(trimmed, default=str)
                        bytes_saved += max(0, len(raw_res) - len(trimmed_json))
                        updates.append((trimmed_json, msg_id))
                except Exception:
                    continue

            stats["pg"]["trimmed"] = len(updates)
            stats["pg"]["bytes_saved"] = bytes_saved

            if not dry_run and updates:
                cur.executemany("UPDATE messages SET result = %s WHERE id = %s;", updates)
                conn.commit()
            stats["pg"]["status"] = "success"
        conn.close()
        if stats["pg"]["trimmed"] > 0:
            logger.info(
                f"[History Trim] PostgreSQL: Scanned {stats['pg']['scanned']} messages, "
                f"trimmed {stats['pg']['trimmed']} records (> {limit} rows), "
                f"saved ~{stats['pg']['bytes_saved'] / 1024:.1f} KB."
            )
    except Exception as e:
        stats["pg"]["status"] = f"error: {e}"
        logger.warning(f"[History Trim] PostgreSQL trimming error: {e}")

    return stats


def get_session_messages(session_id: str) -> List[Any]:
    """
    Load recent messages from PostgreSQL and convert them to LangGraph message list.
    """
    try:
        conn = get_pg_connection()
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT role, content, sql 
                FROM messages 
                WHERE session_id = %s 
                ORDER BY created_at DESC, CASE WHEN role = 'assistant' THEN 0 ELSE 1 END ASC, id DESC 
                LIMIT 10
                """,
                (session_id,),
            )
            rows = cur.fetchall()
        conn.close()

        rows.reverse()
        messages = []
        for row in rows:
            if row["role"] == "user":
                messages.append(HumanMessage(content=row["content"]))
            elif row["role"] == "assistant":
                content = row["content"] or ""
                if row.get("sql"):
                    content = f"{content}\n\n[SQL used: `{row['sql']}`]"
                messages.append(AIMessage(content=content))
        return messages
    except Exception as e:
        logger.warning(f"Error reading session messages from PostgreSQL: {e}")
        return []


def save_chat_turn(
    session_id: str,
    question: str,
    response_text: str,
    sql: Optional[str] = None,
    result: Optional[List[Dict[str, Any]]] = None,
    username: Optional[str] = None,
    layer: Optional[str] = None,
    department: Optional[str] = None,
    trace_steps: Optional[List[Dict[str, Any]]] = None,
    timings: Optional[Dict[str, Any]] = None,
    status: Optional[str] = "completed",
    max_stored_rows: Optional[int] = None,
) -> str:
    """
    Save a full question/answer turn to PostgreSQL.
    Note: Stored query result rows are capped to max_stored_rows (default MAX_STORED_HISTORY_ROWS)
    to keep chat history lightweight, while the live response sent to the client retains 100% of rows.
    """
    try:
        conn = get_pg_connection()
        title = question[:60] + ("..." if len(question) > 60 else "")
        user_dt = datetime.now(timezone.utc)
        assistant_dt = user_dt + timedelta(milliseconds=1)

        row_limit = max_stored_rows if (max_stored_rows is not None and max_stored_rows > 0) else MAX_STORED_HISTORY_ROWS

        result_json = None
        if result is not None:
            try:
                # Cap the number of rows stored in chat history database
                if isinstance(result, list) and len(result) > row_limit:
                    rows_to_store = result[:row_limit]
                else:
                    rows_to_store = result
                result_json = json.dumps(rows_to_store, default=str)
            except Exception:
                result_json = None

        trace_json = None
        if trace_steps is not None and isinstance(trace_steps, list) and len(trace_steps) > 0:
            try:
                trace_json = json.dumps(trace_steps, default=str)
            except Exception:
                trace_json = None

        timings_json = None
        if timings is not None and isinstance(timings, dict):
            try:
                timings_json = json.dumps(timings, default=str)
            except Exception:
                timings_json = None

        user_msg_id = str(uuid.uuid4())
        assistant_msg_id = str(uuid.uuid4())

        with conn.cursor() as cur:
            # Upsert session
            cur.execute(
                """
                INSERT INTO sessions (id, title, username, layer, department, created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (id) DO UPDATE SET
                    updated_at = EXCLUDED.updated_at,
                    username = COALESCE(EXCLUDED.username, sessions.username),
                    layer = COALESCE(EXCLUDED.layer, sessions.layer),
                    department = COALESCE(EXCLUDED.department, sessions.department)
                """,
                (session_id, title, username, layer, department, user_dt, assistant_dt),
            )

            # Insert user message
            cur.execute(
                """
                INSERT INTO messages (id, session_id, role, content, layer, department, created_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (user_msg_id, session_id, "user", question, layer, department, user_dt),
            )

            # Insert assistant message with execution trace and timings
            cur.execute(
                """
                INSERT INTO messages (id, session_id, role, content, sql, result, layer, department, trace_steps, timings, status, created_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (assistant_msg_id, session_id, "assistant", response_text, sql, result_json, layer, department, trace_json, timings_json, status, assistant_dt),
            )
        conn.commit()
        conn.close()

        return session_id
    except Exception as e:
        logger.warning(f"Error saving chat turn to PostgreSQL: {e}", exc_info=True)
        return session_id


def list_user_sessions(
    username: str,
    layer: Optional[str] = None,
    department: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """List all chat sessions for a specific username from PostgreSQL."""
    try:
        conn = get_pg_connection()
        with conn.cursor(row_factory=dict_row) as cur:
            query = "SELECT id, title, layer, department, created_at, updated_at FROM sessions WHERE username = %s::text"
            params: list = [username]
            req_layer = (layer or "").strip().lower()
            if req_layer.startswith("schema"):
                query += " AND (layer = 'schema' OR layer LIKE 'schema%%')"
            elif req_layer == "curated":
                query += " AND (layer = 'curated' OR layer IS NULL)"
            elif layer:
                query += " AND layer = %s::text"
                params.append(layer)

            if department:
                req_dept = str(department).strip().lower()
                if req_layer == "curated" and req_dept in ("curated", "combined", "ap_citizen360", "ap_community360"):
                    pass
                elif req_layer.startswith("schema"):
                    dept_tokens = [
                        d.strip().lower()
                        for d in req_dept.split(",")
                        if d.strip() and d.strip() not in ("all", "schema", "curated", "none", "null")
                    ]
                    if dept_tokens:
                        query += " AND (string_to_array(lower(COALESCE(department, '')), ',') && %s::text[] OR department IS NULL)"
                        params.append(dept_tokens)
                else:
                    query += " AND department = %s::text"
                    params.append(department)
            query += " ORDER BY updated_at DESC"
            cur.execute(query, tuple(params))
            rows = cur.fetchall()
        conn.close()

        return [
            {
                "id": r["id"],
                "title": r["title"],
                "layer": r.get("layer"),
                "department": r.get("department"),
                "created_at": r["created_at"].isoformat() if hasattr(r["created_at"], "isoformat") else str(r["created_at"]),
                "updated_at": r["updated_at"].isoformat() if hasattr(r["updated_at"], "isoformat") else str(r["updated_at"]),
            }
            for r in rows
        ]
    except Exception as e:
        logger.error(f"Error listing user sessions from PostgreSQL: {e}")
        return []


def get_session_detail(
    session_id: str,
    username: str,
    include_trace: bool = False,
    max_rows: Optional[int] = None,
    limit_turns: Optional[int] = None,
    before_id: Optional[str] = None,
    offset_turns: Optional[int] = None,
    active_job_finder: Optional[Any] = None,
) -> Optional[Dict[str, Any]]:
    """
    Fetch full session details and its message context from PostgreSQL with turn-based pagination.
    
    Pagination rules:
    - 1 turn = 1 user prompt + 1 assistant reply (or pending in-flight turn).
    - If limit_turns is None or 0: defaults to CHAT_HISTORY_PAGE_SIZE (10 turns).
    - If limit_turns is -1: returns all turns without capping.
    - If before_id is provided: returns the page of turns immediately preceding before_id.
    - If offset_turns is provided: skips that many recent turns and loads previous page.
    - If an active query job is running in queue for this session, it is appended so the
      user can observe its in-flight 'processing' or 'queued' status.
    - Strictly caps tabular result rows to max_rows (default MAX_STORED_HISTORY_ROWS) to keep loading fast.
    """
    try:
        conn = get_pg_connection()
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                "SELECT id, title, username, layer, department, created_at, updated_at FROM sessions WHERE id = %s::text AND username = %s::text",
                (session_id, username),
            )
            s_row = cur.fetchone()
            if not s_row:
                conn.close()
                return None

            cur.execute(
                "SELECT id, role, content, sql, result, layer, department, trace_steps, timings, status, created_at FROM messages WHERE session_id = %s::text ORDER BY created_at ASC, CASE WHEN role = 'user' THEN 0 ELSE 1 END ASC, id ASC",
                (session_id,),
            )
            raw_msg_rows = cur.fetchall()
        conn.close()

        msg_rows = list(raw_msg_rows)

        # Check for active in-flight job for this session (e.g. running on GPU server or queued in Valkey)
        if active_job_finder and callable(active_job_finder):
            try:
                active_job = active_job_finder(session_id)
                if active_job and active_job.get("status") in ("queued", "processing"):
                    job_q = active_job.get("question")
                    # Only append if not already committed to DB
                    has_matching = any(
                        r.get("content") == job_q for r in msg_rows if r.get("role") == "user"
                    )
                    if not has_matching:
                        job_id = active_job.get("job_id") or active_job.get("request_id") or str(uuid.uuid4())
                        user_dt = datetime.now(timezone.utc)
                        assistant_dt = user_dt + timedelta(milliseconds=1)
                        meta_dict = active_job.get("payload_meta") or active_job.get("meta") or {}
                        msg_rows.append({
                            "id": f"msg_user_{job_id}",
                            "role": "user",
                            "content": job_q,
                            "sql": None,
                            "result": None,
                            "layer": meta_dict.get("layer"),
                            "department": meta_dict.get("department"),
                            "trace_steps": None,
                            "timings": None,
                            "status": "completed",
                            "created_at": user_dt,
                        })
                        msg_rows.append({
                            "id": f"msg_bot_{job_id}",
                            "role": "assistant",
                            "content": active_job.get("message") or "Thinking... Analyzing query and data...",
                            "sql": None,
                            "result": None,
                            "layer": meta_dict.get("layer"),
                            "department": meta_dict.get("department"),
                            "trace_steps": None,
                            "timings": None,
                            "status": active_job.get("status", "processing"),
                            "created_at": assistant_dt,
                        })
            except Exception as job_err:
                logger.debug(f"Error checking active job for session {session_id}: {job_err}")

        # Partition messages into conversation turns (turn starts with role='user')
        turns: List[List[Dict[str, Any]]] = []
        current_turn: List[Dict[str, Any]] = []

        for r in msg_rows:
            if r.get("role") == "user":
                if current_turn:
                    turns.append(current_turn)
                    current_turn = []
            current_turn.append(r)
        if current_turn:
            turns.append(current_turn)

        total_turns = len(turns)
        total_messages = len(msg_rows)

        # Determine page size in turns
        if limit_turns is None or limit_turns == 0:
            page_size = CHAT_HISTORY_PAGE_SIZE
        elif limit_turns == -1:
            page_size = max(1, total_turns)
        else:
            page_size = max(1, limit_turns)

        # Slice target turns based on before_id or offset_turns or default latest page
        if before_id:
            target_idx = None
            for idx, t in enumerate(turns):
                if any(str(m.get("id")) == str(before_id) for m in t):
                    target_idx = idx
                    break
            if target_idx is not None:
                start_idx = max(0, target_idx - page_size)
                selected_turns = turns[start_idx:target_idx]
                has_more = (start_idx > 0)
                next_before_id = selected_turns[0][0]["id"] if (has_more and selected_turns and selected_turns[0]) else None
            else:
                start_idx = max(0, total_turns - page_size)
                selected_turns = turns[start_idx:]
                has_more = (start_idx > 0)
                next_before_id = selected_turns[0][0]["id"] if (has_more and selected_turns and selected_turns[0]) else None
        elif offset_turns is not None and offset_turns > 0:
            end_idx = max(0, total_turns - offset_turns)
            start_idx = max(0, end_idx - page_size)
            selected_turns = turns[start_idx:end_idx]
            has_more = (start_idx > 0)
            next_before_id = selected_turns[0][0]["id"] if (has_more and selected_turns and selected_turns[0]) else None
        else:
            start_idx = max(0, total_turns - page_size)
            selected_turns = turns[start_idx:]
            has_more = (start_idx > 0)
            next_before_id = selected_turns[0][0]["id"] if (has_more and selected_turns and selected_turns[0]) else None

        # Flatten selected turns back to message list
        selected_messages = [msg for turn in selected_turns for msg in turn]

        row_limit = max_rows if (max_rows is not None and max_rows > 0) else MAX_STORED_HISTORY_ROWS
        messages = []
        for r in selected_messages:
            res_val = None
            if r.get("result"):
                try:
                    res_val = json.loads(r["result"]) if isinstance(r["result"], str) else r["result"]
                    # Strictly trim history rows when retrieved for frontend loading
                    if isinstance(res_val, list) and len(res_val) > row_limit:
                        res_val = res_val[:row_limit]
                except Exception:
                    res_val = []

            trace_val = None
            if include_trace and r.get("trace_steps"):
                try:
                    trace_val = json.loads(r["trace_steps"]) if isinstance(r["trace_steps"], str) else r["trace_steps"]
                except Exception:
                    trace_val = None

            timings_val = None
            if r.get("timings"):
                try:
                    timings_val = json.loads(r["timings"]) if isinstance(r["timings"], str) else r["timings"]
                except Exception:
                    timings_val = None

            messages.append({
                "id": str(r["id"]),
                "role": r["role"],
                "content": r["content"],
                "sql": r.get("sql"),
                "result": res_val,
                "layer": r.get("layer"),
                "department": r.get("department"),
                "trace_steps": trace_val,
                "timings": timings_val,
                "status": r.get("status") or "completed",
                "created_at": r["created_at"].isoformat() if hasattr(r["created_at"], "isoformat") else str(r["created_at"]),
            })

        return {
            "id": s_row["id"],
            "title": s_row["title"],
            "layer": s_row.get("layer"),
            "department": s_row.get("department"),
            "created_at": s_row["created_at"].isoformat() if hasattr(s_row["created_at"], "isoformat") else str(s_row["created_at"]),
            "updated_at": s_row["updated_at"].isoformat() if hasattr(s_row["updated_at"], "isoformat") else str(s_row["updated_at"]),
            "messages": messages,
            "pagination": {
                "has_more": has_more,
                "next_before_id": next_before_id,
                "total_turns": total_turns,
                "total_messages": total_messages,
                "returned_turns": len(selected_turns),
                "limit": page_size,
            },
        }
    except Exception as e:
        logger.error(f"Error fetching session detail from PostgreSQL: {e}")
        return None


def delete_user_session(session_id: str, username: str) -> bool:
    """Delete a user chat session (cascades to messages in PostgreSQL)."""
    try:
        conn = get_pg_connection()
        deleted = False
        with conn.cursor() as cur:
            cur.execute("DELETE FROM sessions WHERE id = %s::text AND username = %s::text", (session_id, username))
            deleted = cur.rowcount > 0
        conn.commit()
        conn.close()
        return deleted
    except Exception as e:
        logger.error(f"Error deleting user session from PostgreSQL: {e}")
        return False


def clear_user_history(
    username: str,
    layer: Optional[str] = None,
    department: Optional[str] = None,
) -> int:
    """Clear chat sessions and messages for a user in PostgreSQL (scoped to layer when provided)."""
    try:
        conn = get_pg_connection()
        deleted = 0
        with conn.cursor() as cur:
            query = "DELETE FROM sessions WHERE username = %s::text"
            params: list = [username]
            req_layer = (layer or "").strip().lower()
            if req_layer.startswith("schema"):
                query += " AND (layer = 'schema' OR layer LIKE 'schema%%')"
            elif req_layer == "curated":
                query += " AND (layer = 'curated' OR layer IS NULL)"
            elif layer:
                query += " AND layer = %s::text"
                params.append(layer)
            cur.execute(query, tuple(params))
            deleted = cur.rowcount
        conn.commit()
        conn.close()
        return deleted
    except Exception as e:
        logger.error(f"Error clearing user history in PostgreSQL: {e}")
        return 0


# ── Query Stepper & Admin Tracing APIs ────────────────────────────────────────

def list_all_users_with_query_stats() -> List[Dict[str, Any]]:
    """
    Retrieve all users who have issued queries, along with their query counts,
    success/fail breakdown, and last active timestamp from PostgreSQL.
    """
    try:
        conn = get_pg_connection()
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("""
                SELECT 
                    COALESCE(s.username, 'anonymous') as username,
                    COUNT(m.id) as query_count,
                    MAX(m.created_at) as last_active,
                    SUM(CASE WHEN m.status = 'completed' OR m.status = 'success' OR m.status IS NULL THEN 1 ELSE 0 END) as success_count,
                    SUM(CASE WHEN m.status = 'failed' OR m.status = 'blocked' OR m.status = 'cancelled' THEN 1 ELSE 0 END) as fail_count
                FROM messages m
                JOIN sessions s ON s.id = m.session_id
                WHERE m.role = 'assistant'
                GROUP BY s.username
                ORDER BY last_active DESC
            """)
            rows = cur.fetchall()
        conn.close()

        result = []
        for r in rows:
            u_name = str(r["username"] or "anonymous").strip()
            result.append({
                "username": u_name,
                "query_count": int(r["query_count"] or 0),
                "last_active": r["last_active"].isoformat() if hasattr(r.get("last_active"), "isoformat") else str(r.get("last_active") or ""),
                "success_count": int(r["success_count"] or 0),
                "fail_count": int(r["fail_count"] or 0),
            })
        return result
    except Exception as e:
        logger.error(f"Error fetching users with query stats from PostgreSQL: {e}")
        return []


def get_user_queries_history(username: str, limit: int = 150) -> List[Dict[str, Any]]:
    """
    Retrieve all conversation turns (user prompt + assistant response + internal stepper trace)
    for a given user from PostgreSQL.
    """
    try:
        conn = get_pg_connection()
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT 
                    m.id, m.session_id, m.role, m.content, m.sql, m.result, 
                    m.layer, m.department, m.trace_steps, m.timings, m.status, 
                    m.created_at, s.title as session_title
                FROM messages m
                JOIN sessions s ON s.id = m.session_id
                WHERE s.username = %s::text
                ORDER BY m.session_id, m.created_at ASC
                """,
                (username,),
            )
            raw_msgs = cur.fetchall()
        conn.close()

        # Pair into conversational turns: (prompt -> response)
        turns: List[Dict[str, Any]] = []
        last_user_msg = None

        for m in raw_msgs:
            if m["role"] == "user":
                last_user_msg = m
            elif m["role"] == "assistant":
                # Parse result rows count
                row_count = 0
                if m.get("result"):
                    try:
                        parsed_res = json.loads(m["result"])
                        if isinstance(parsed_res, list):
                            row_count = len(parsed_res)
                    except Exception:
                        row_count = 0

                timings_obj = {}
                if m.get("timings"):
                    try:
                        timings_obj = json.loads(m["timings"]) if isinstance(m["timings"], str) else m["timings"]
                    except Exception:
                        timings_obj = {}

                trace_obj = None
                is_historical = True
                if m.get("trace_steps"):
                    try:
                        parsed_trace = json.loads(m["trace_steps"]) if isinstance(m["trace_steps"], str) else m["trace_steps"]
                        if isinstance(parsed_trace, list) and len(parsed_trace) > 0:
                            trace_obj = parsed_trace
                            is_historical = False
                    except Exception:
                        trace_obj = None

                created_at_str = m["created_at"].isoformat() if hasattr(m["created_at"], "isoformat") else str(m["created_at"])
                q_text = (last_user_msg["content"] if last_user_msg else m.get("session_title") or "Historical Prompt")

                turns.append({
                    "id": m["id"],
                    "session_id": m["session_id"],
                    "username": username,
                    "question": q_text,
                    "response_text": m["content"] or "",
                    "sql": m.get("sql") or "",
                    "row_count": row_count,
                    "status": m.get("status") or ("completed" if m.get("sql") else "info"),
                    "layer": m.get("layer") or "curated",
                    "department": m.get("department") or "ap_citizen360",
                    "timings": timings_obj,
                    "trace_steps": trace_obj,
                    "is_historical": is_historical,
                    "nodes_count": len(trace_obj) if trace_obj else 0,
                    "created_at": created_at_str,
                })
                last_user_msg = None

        # Sort newest queries first
        turns.sort(key=lambda t: t["created_at"], reverse=True)
        return turns[:limit]
    except Exception as e:
        logger.error(f"Error fetching user queries history from PostgreSQL: {e}")
        return []


def get_query_trace_detail(session_id: str, query_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """
    Retrieve full details for a single query turn from PostgreSQL, including raw inputs,
    decision logs, generated SQL, timings, and stepper nodes.
    """
    try:
        conn = get_pg_connection()
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT id, title, username, layer, department, created_at FROM sessions WHERE id = %s::text", (session_id,))
            s_row = cur.fetchone()
            cur.execute(
                "SELECT id, session_id, role, content, sql, result, layer, department, trace_steps, timings, status, created_at FROM messages WHERE session_id = %s::text ORDER BY created_at ASC, CASE WHEN role = 'user' THEN 0 ELSE 1 END ASC, id ASC",
                (session_id,),
            )
            msgs = cur.fetchall()
        conn.close()

        if not msgs:
            return None

        # Find target assistant message
        target_assistant = None
        target_user = None
        last_u = None

        for m in msgs:
            if m["role"] == "user":
                last_u = m
            elif m["role"] == "assistant":
                if not query_id or m["id"] == query_id:
                    target_assistant = m
                    target_user = last_u
                    break

        if not target_assistant and msgs:
            # Fallback to the latest assistant message
            for m in reversed(msgs):
                if m["role"] == "assistant":
                    target_assistant = m
                    break

        if not target_assistant:
            return None

        trace_steps = None
        is_historical = True
        if target_assistant.get("trace_steps"):
            try:
                parsed = json.loads(target_assistant["trace_steps"]) if isinstance(target_assistant["trace_steps"], str) else target_assistant["trace_steps"]
                if isinstance(parsed, list) and len(parsed) > 0:
                    trace_steps = parsed
                    is_historical = False
            except Exception:
                trace_steps = None

        timings = {}
        if target_assistant.get("timings"):
            try:
                timings = json.loads(target_assistant["timings"]) if isinstance(target_assistant["timings"], str) else target_assistant["timings"]
            except Exception:
                timings = {}

        return {
            "id": target_assistant["id"],
            "session_id": session_id,
            "username": (s_row.get("username") if s_row else "anonymous"),
            "question": (target_user["content"] if target_user else s_row.get("title", "") if s_row else ""),
            "response_text": target_assistant["content"] or "",
            "sql": target_assistant.get("sql") or "",
            "status": target_assistant.get("status", "completed"),
            "layer": target_assistant.get("layer") or (s_row.get("layer") if s_row else "curated"),
            "department": target_assistant.get("department") or (s_row.get("department") if s_row else "ap_citizen360"),
            "timings": timings,
            "trace_steps": trace_steps,
            "is_historical": is_historical,
            "nodes_count": len(trace_steps) if trace_steps else 0,
            "created_at": target_assistant["created_at"].isoformat() if hasattr(target_assistant["created_at"], "isoformat") else str(target_assistant["created_at"]),
        }
    except Exception as e:
        logger.error(f"Error fetching query trace detail from PostgreSQL: {e}")
        return None


def get_queries_overview_stats() -> Dict[str, Any]:
    """Retrieve macro execution statistics for the dashboard overview cards from PostgreSQL."""
    try:
        conn = get_pg_connection()
        stats = {
            "total_queries": 0,
            "total_users": 0,
            "success_rate": 100.0,
            "recorded_traces_count": 0,
            "avg_latency": 0.0,
        }
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("""
                SELECT 
                    COUNT(m.id) as total_queries,
                    COUNT(DISTINCT s.username) as total_users,
                    SUM(CASE WHEN m.trace_steps IS NOT NULL THEN 1 ELSE 0 END) as recorded_traces,
                    SUM(CASE WHEN m.status = 'completed' OR m.status = 'success' OR m.status IS NULL THEN 1 ELSE 0 END) as success_cnt
                FROM messages m
                JOIN sessions s ON s.id = m.session_id
                WHERE m.role = 'assistant'
            """)
            row = cur.fetchone()
            if row:
                t_q = int(row["total_queries"] or 0)
                succ = int(row["success_count"] or row.get("success_cnt") or 0)
                stats["total_queries"] = t_q
                stats["total_users"] = int(row["total_users"] or 0)
                stats["recorded_traces_count"] = int(row["recorded_traces"] or 0)
                if t_q > 0:
                    stats["success_rate"] = round((succ / t_q) * 100, 1)
        conn.close()

        return stats
    except Exception as e:
        logger.error(f"Error fetching queries overview stats from PostgreSQL: {e}")
        return {
            "total_queries": 0,
            "total_users": 0,
            "success_rate": 100.0,
            "recorded_traces_count": 0,
            "avg_latency": 0.0,
        }
