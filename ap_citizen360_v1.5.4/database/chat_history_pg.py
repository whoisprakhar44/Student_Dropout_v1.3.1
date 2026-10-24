"""
PostgreSQL 16 Chat History & Session Memory Manager
===================================================
Replaces SQLite (chat_history.db) with PostgreSQL 16 on Server 30.
Accessed via Server 30 port 8000 multiplexer proxy from Server 103.

Tables:
- sessions: Stores conversation threads, title, username, layer, and department.
- messages: Stores user prompts, assistant answers, executed SQL, and result rows.
"""

import os
import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, List, Dict, Optional
from urllib.parse import quote_plus

import psycopg
from psycopg.rows import dict_row
from langchain_core.messages import AIMessage, HumanMessage

logger = logging.getLogger("app")

# â”€â”€ Environment & Connection Configuration â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
POSTGRES_HOST = os.getenv("POSTGRES_HOST", "10.96.172.30")
POSTGRES_PORT = int(os.getenv("POSTGRES_PORT", "8000"))
POSTGRES_USER = os.getenv("POSTGRES_USER", "prakhars")
POSTGRES_PASSWORD = os.getenv("POSTGRES_PASSWORD", "Welcome@123")
POSTGRES_DB = os.getenv("POSTGRES_DB", "citizen360")
POSTGRES_ADMIN_DB = os.getenv("POSTGRES_ADMIN_DB", "postgres")

# Default connection URL using encoded credentials
_DEFAULT_URL = (
    f"postgresql://{POSTGRES_USER}:{quote_plus(POSTGRES_PASSWORD)}"
    f"@{POSTGRES_HOST}:{POSTGRES_PORT}/{POSTGRES_DB}"
)
POSTGRES_URL = os.getenv("POSTGRES_URL", _DEFAULT_URL)


def get_connection(dbname: Optional[str] = None):
    """Obtain a direct psycopg (v3) connection to PostgreSQL."""
    if dbname:
        return psycopg.connect(
            host=POSTGRES_HOST,
            port=POSTGRES_PORT,
            user=POSTGRES_USER,
            password=POSTGRES_PASSWORD,
            dbname=dbname,
            connect_timeout=5,
        )
    return psycopg.connect(POSTGRES_URL, connect_timeout=5)


def init_history_database() -> bool:
    """
    Idempotently initialize the PostgreSQL database and tables.
    If database 'citizen360' does not exist yet, connects to default 'postgres'
    database and executes CREATE DATABASE.
    """
    # 1. Provision target database if missing
    try:
        admin_conn = get_connection(dbname=POSTGRES_ADMIN_DB)
        admin_conn.autocommit = True
        with admin_conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_database WHERE datname = %s;", (POSTGRES_DB,))
            if not cur.fetchone():
                cur.execute(f'CREATE DATABASE "{POSTGRES_DB}";')
                logger.info(f"Created PostgreSQL database '{POSTGRES_DB}' on {POSTGRES_HOST}:{POSTGRES_PORT}")
        admin_conn.close()
    except Exception as e:
        logger.warning(f"PostgreSQL admin DB check/creation skipped: {e}")

    # 2. Provision tables and indexes
    try:
        conn = get_connection()
        with conn.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    username TEXT,
                    layer TEXT DEFAULT 'curated',
                    department TEXT DEFAULT 'ap_citizen360',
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
                    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
                );

                CREATE INDEX IF NOT EXISTS idx_sessions_user_layer_dept ON sessions(username, layer, department);
                CREATE INDEX IF NOT EXISTS idx_messages_session_id ON messages(session_id);
                CREATE INDEX IF NOT EXISTS idx_sessions_updated_at ON sessions(updated_at DESC);
            """)
        conn.commit()
        conn.close()
        logger.info(f"PostgreSQL chat history schema verified on {POSTGRES_HOST}:{POSTGRES_PORT}/{POSTGRES_DB}")
        return True
    except Exception as e:
        logger.error(f"Failed to initialize PostgreSQL chat history schema: {e}")
        return False


def get_session_messages(session_id: str) -> List[Any]:
    """
    Load recent messages from PostgreSQL and convert them to LangGraph message list.
    Injects user prompt, assistant response, and executed SQL query for context.
    """
    try:
        conn = get_connection()
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                """
                SELECT role, content, sql 
                FROM messages 
                WHERE session_id = %s 
                ORDER BY created_at DESC 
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
) -> str:
    """
    Save a question/answer turn to PostgreSQL, upserting the session record.
    """
    try:
        conn = get_connection()
        title = question[:60] + ("..." if len(question) > 60 else "")
        now = datetime.now(timezone.utc)

        result_json = None
        if result is not None:
            try:
                result_json = json.dumps(result, default=str)
            except Exception:
                result_json = None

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
                (session_id, title, username, layer, department, now, now),
            )

            # Insert user message
            cur.execute(
                """
                INSERT INTO messages (id, session_id, role, content, layer, department, created_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (user_msg_id, session_id, "user", question, layer, department, now),
            )

            # Insert assistant message
            cur.execute(
                """
                INSERT INTO messages (id, session_id, role, content, sql, result, layer, department, created_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (assistant_msg_id, session_id, "assistant", response_text, sql, result_json, layer, department, now),
            )

        conn.commit()
        conn.close()
        return session_id
    except Exception as e:
        logger.warning(f"Error saving chat turn to PostgreSQL: {e}")
        return session_id


def list_user_sessions(
    username: str,
    layer: Optional[str] = None,
    department: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """List all chat sessions for a specific username."""
    try:
        conn = get_connection()
        with conn.cursor(row_factory=dict_row) as cur:
            query = "SELECT id, title, layer, department, created_at, updated_at FROM sessions WHERE username = %s"
            params: list = [username]
            if layer:
                query += " AND layer = %s"
                params.append(layer)
            if department:
                query += " AND department = %s"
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


def get_session_detail(session_id: str, username: str) -> Optional[Dict[str, Any]]:
    """Fetch full session details and its message context."""
    try:
        conn = get_connection()
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                "SELECT id, title, username, layer, department, created_at, updated_at FROM sessions WHERE id = %s AND username = %s",
                (session_id, username),
            )
            s_row = cur.fetchone()
            if not s_row:
                conn.close()
                return None

            cur.execute(
                "SELECT id, role, content, sql, result, layer, department, created_at FROM messages WHERE session_id = %s ORDER BY created_at ASC",
                (session_id,),
            )
            msg_rows = cur.fetchall()
        conn.close()

        messages = []
        for r in msg_rows:
            res_val = None
            if r.get("result"):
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
                "layer": r.get("layer"),
                "department": r.get("department"),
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
        }
    except Exception as e:
        logger.error(f"Error fetching session detail from PostgreSQL: {e}")
        return None


def delete_user_session(session_id: str, username: str) -> bool:
    """Delete a user chat session (cascades to messages)."""
    try:
        conn = get_connection()
        with conn.cursor() as cur:
            cur.execute("DELETE FROM sessions WHERE id = %s AND username = %s", (session_id, username))
            deleted = cur.rowcount > 0
        conn.commit()
        conn.close()
        return deleted
    except Exception as e:
        logger.error(f"Error deleting user session from PostgreSQL: {e}")
        return False


def clear_user_history(username: str) -> int:
    """Clear all chat sessions and messages for a user."""
    try:
        conn = get_connection()
        with conn.cursor() as cur:
            cur.execute("DELETE FROM sessions WHERE username = %s", (username,))
            deleted = cur.rowcount
        conn.commit()
        conn.close()
        return deleted
    except Exception as e:
        logger.error(f"Error clearing user history from PostgreSQL: {e}")
        return 0