"""
AP Citizen 360 — Role-Based Access Control (RBAC) & SDUI Governance Manager
Persists RBAC configuration, roles, users, and audit logs to PostgreSQL 16
(citizen360 database) on Server 30, with automatic SQLite fallback for local offline development.
"""

from __future__ import annotations

import os
import re
import json
try:
    import sqlite3
except (ImportError, Exception):
    sqlite3 = None
import threading
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote_plus

import bcrypt
import jwt

logger = logging.getLogger("rbac_manager")
if not logger.handlers:
    logging.basicConfig(level=logging.INFO)

# ── Optional PostgreSQL Driver Import ─────────────────────────────────────────
try:
    import psycopg
    from psycopg.rows import dict_row
    PSYCOPG_AVAILABLE = True
except ImportError:
    try:
        import psycopg2 as psycopg
        from psycopg2.extras import RealDictCursor as dict_row
        PSYCOPG_AVAILABLE = True
    except ImportError:
        psycopg = None
        dict_row = None
        PSYCOPG_AVAILABLE = False

# Paths & Settings
DB_DIR = Path(__file__).resolve().parent
RBAC_DB_PATH = DB_DIR / "rbac.db"
JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY", "ap-citizen360-rbac-super-secret-key-2026")
JWT_ALGORITHM = "HS256"
JWT_EXPIRATION_HOURS = 24

# PostgreSQL Settings from .env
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
USE_POSTGRES_FOR_RBAC = os.getenv("USE_POSTGRES_FOR_RBAC", "true").strip().lower() in ("true", "1", "yes")

_lock = threading.Lock()

# SQL injection patterns and common safe username regex:
SAFE_USERNAME_PATTERN = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._@-]{1,63}$")
SUSPICIOUS_SQLI_PATTERN = re.compile(
    r"(\b(SELECT|UNION|INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|TRUNCATE|EXEC|EXECUTE)\b"
    r"|--|/\*|\*/|;|\||`|'|\"|\bOR\s+\d+=\d+|\bAND\s+\d+=\d+"
    r"|\bINFORMATION_SCHEMA\b|\bBENCHMARK\b|\bSLEEP\b|\bWAITFOR\b"
    r"|\bCHAR\s*\(|\bHEX\s*\(|\bCONCAT\s*\()",
    re.IGNORECASE,
)


def validate_username_syntax(username: str) -> Tuple[bool, Optional[str]]:
    """
    Validate username against standard rules and check for suspicious SQL injection syntax.
    Returns (True, None) if valid, or (False, reason_message) if suspicious/invalid.
    """
    if not username or not isinstance(username, str):
        return False, "Username cannot be empty."

    trimmed = username.strip()
    if len(trimmed) < 2 or len(trimmed) > 64:
        return False, "Suspicious username syntax not following common rules (potential SQL injection attempt)"

    if not SAFE_USERNAME_PATTERN.match(trimmed):
        return False, "Suspicious username syntax not following common rules (potential SQL injection attempt)"

    if SUSPICIOUS_SQLI_PATTERN.search(trimmed):
        return False, "Suspicious username syntax not following common rules (potential SQL injection attempt)"

    return True, None


# Standard Privileges Specification
CORE_PRIVILEGES = [
    {
        "key": "allow_chatbot_access",
        "name": "Show Chatbot",
        "category": "Interface Access",
        "description": "Controls visibility of the Chatbot launcher toggle icon and access to the conversational AI query interface.",
        "default_enabled": 1,
    },
    {
        "key": "schema_layer",
        "name": "Schema Layer Access",
        "category": "Data Access",
        "description": "Allows switching between Curated and Schema Chat mode and querying underlying canonical tables.",
        "default_enabled": 1,
    },
    {
        "key": "about_section",
        "name": "About & Canonical Reference",
        "category": "Documentation",
        "description": "Controls visibility and API access to canonical schema metadata, entity definitions, and data dictionary.",
        "default_enabled": 1,
    },
    {
        "key": "allow_download",
        "name": "Data Export (CSV & Excel)",
        "category": "Data Export",
        "description": "Allows downloading query results and data tables as CSV or Excel (.xlsx) files.",
        "default_enabled": 1,
    },
    {
        "key": "allow_copy",
        "name": "Copy Results & SQL",
        "category": "Clipboard",
        "description": "Allows users to copy tabular data, SQL statements, and AI answers to their clipboard.",
        "default_enabled": 1,
    },
    {
        "key": "content_copy_protection",
        "name": "Content Copy Protection",
        "category": "Security Guard",
        "description": "Enforces frontend text selection blocking, right-click context menu lock, and text copy suppression.",
        "default_enabled": 1,
    },
    {
        "key": "devtools_protection",
        "name": "Developer Tools Protection",
        "category": "Security Guard",
        "description": "Detects and blocks browser developer console shortcuts (F12, Ctrl+Shift+I, Ctrl+U).",
        "default_enabled": 1,
    },
    {
        "key": "pii_access",
        "name": "PII Data Access",
        "category": "Data Privacy",
        "description": "Controls access to personally identifiable information (PII). When disabled, sensitive citizen columns are masked.",
        "default_enabled": 0,
    },
]

# Standard Seeded Roles
DEFAULT_ROLES = [
    {
        "name": "Super Admin",
        "description": "Unrestricted administrative role with access to all data layers, tools, and configurations.",
        "is_system": 1,
        "is_active": 1,
        "privileges": {
            "allow_chatbot_access": 1,
            "schema_layer": 1,
            "about_section": 1,
            "allow_download": 1,
            "allow_copy": 1,
            "content_copy_protection": 0,
            "devtools_protection": 0,
            "pii_access": 1,
        },
    },
    {
        "name": "Data Analyst",
        "description": "Authorized analytics role with full query capabilities, schema exploration, and data export.",
        "is_system": 0,
        "is_active": 1,
        "privileges": {
            "allow_chatbot_access": 1,
            "schema_layer": 1,
            "about_section": 1,
            "allow_download": 1,
            "allow_copy": 1,
            "content_copy_protection": 0,
            "devtools_protection": 0,
            "pii_access": 0,
        },
    },
    {
        "name": "Department Officer",
        "description": "Executive/Secretariat user with curated query and reporting access. Protected interface.",
        "is_system": 0,
        "is_active": 1,
        "privileges": {
            "allow_chatbot_access": 1,
            "schema_layer": 0,
            "about_section": 1,
            "allow_download": 1,
            "allow_copy": 1,
            "content_copy_protection": 1,
            "devtools_protection": 1,
            "pii_access": 0,
        },
    },
    {
        "name": "Citizen Viewer",
        "description": "Restricted public viewer. Curated questions only, strictly prohibited from downloading or copying.",
        "is_system": 0,
        "is_active": 1,
        "privileges": {
            "allow_chatbot_access": 1,
            "schema_layer": 0,
            "about_section": 0,
            "allow_download": 0,
            "allow_copy": 0,
            "content_copy_protection": 1,
            "devtools_protection": 1,
            "pii_access": 0,
        },
    },
    {
        "name": "Default Role",
        "description": "Default role assigned to newly authenticated SSO users with preset restricted configuration. Can be edited by administrator.",
        "is_system": 0,
        "is_active": 1,
        "privileges": {
            "allow_chatbot_access": 1,
            "schema_layer": 0,
            "about_section": 0,
            "allow_download": 0,
            "allow_copy": 0,
            "content_copy_protection": 1,
            "devtools_protection": 1,
            "pii_access": 0,
        },
    },
]


# ── Smart Row & Database Abstraction ─────────────────────────────────────────

class SmartRow(dict):
    """Dictionary subclass supporting both key access row['col'] and index access row[0]."""
    def __init__(self, mapping, seq):
        super().__init__(mapping)
        self._seq = tuple(seq)

    def __getitem__(self, key):
        if isinstance(key, int):
            return self._seq[key]
        return super().__getitem__(key)


def smart_row_factory(cursor):
    """psycopg row factory that constructs SmartRow instances."""
    names = [c.name for c in cursor.description] if cursor.description else []
    def make_row(values):
        return SmartRow(zip(names, values), values)
    return make_row


class PGCursorWrapper:
    """Wraps psycopg cursor to provide uniform execute, fetchone, fetchall."""
    def __init__(self, cur):
        self.cur = cur

    def execute(self, sql: str, params: Optional[Any] = None):
        if params is not None:
            return self.cur.execute(sql, tuple(params))
        return self.cur.execute(sql)

    def executescript(self, sql_script: str):
        return self.cur.execute(sql_script)

    def executemany(self, sql: str, seq_of_params):
        return self.cur.executemany(sql, seq_of_params)

    def fetchone(self) -> Optional[SmartRow]:
        return self.cur.fetchone()

    def fetchall(self) -> List[SmartRow]:
        return self.cur.fetchall()

    @property
    def rowcount(self) -> int:
        return self.cur.rowcount

    @property
    def description(self):
        return self.cur.description


class PGConnectionWrapper:
    def __init__(self, conn):
        self.conn = conn

    def cursor(self) -> PGCursorWrapper:
        return PGCursorWrapper(self.conn.cursor(row_factory=smart_row_factory))

    def commit(self):
        self.conn.commit()

    def rollback(self):
        self.conn.rollback()

    def close(self):
        self.conn.close()


class SQLiteCursorWrapper:
    """Wraps sqlite3 cursor, converting PostgreSQL %s placeholders to ? and stripping PostgreSQL type casts."""
    def __init__(self, cur):
        self.cur = cur

    def _convert_sql(self, sql: str) -> str:
        # Strip PostgreSQL ::text, ::jsonb, ::int etc. casts for SQLite compatibility
        return re.sub(r"::\w+", "", sql).replace("%s", "?")

    def execute(self, sql: str, params: Optional[Any] = None):
        sqlite_sql = self._convert_sql(sql)
        if params is not None:
            return self.cur.execute(sqlite_sql, tuple(params))
        statements = [s.strip() for s in sqlite_sql.split(";") if s.strip()]
        if len(statements) > 1:
            return self.cur.executescript(sqlite_sql)
        return self.cur.execute(sqlite_sql)

    def executescript(self, sql_script: str):
        sqlite_sql = self._convert_sql(sql_script)
        return self.cur.executescript(sqlite_sql)

    def executemany(self, sql: str, seq_of_params):
        sqlite_sql = self._convert_sql(sql)
        return self.cur.executemany(sqlite_sql, seq_of_params)

    def fetchone(self) -> Optional[SmartRow]:
        row = self.cur.fetchone()
        if row is None:
            return None
        return SmartRow(dict(row), tuple(row))

    def fetchall(self) -> List[SmartRow]:
        rows = self.cur.fetchall()
        return [SmartRow(dict(r), tuple(r)) for r in rows]

    @property
    def rowcount(self) -> int:
        return self.cur.rowcount

    @property
    def description(self):
        return self.cur.description


class SQLiteConnectionWrapper:
    def __init__(self, conn):
        self.conn = conn

    def cursor(self) -> SQLiteCursorWrapper:
        return SQLiteCursorWrapper(self.conn.cursor())

    def commit(self):
        self.conn.commit()

    def rollback(self):
        self.conn.rollback()

    def close(self):
        self.conn.close()


class DBConnectionContext:
    """Context manager yielding a database connection wrapper."""
    def __init__(self, backend: str, pg_url: Optional[str] = None, sqlite_path: Optional[Path] = None):
        self.backend = backend
        self.pg_url = pg_url
        self.sqlite_path = sqlite_path
        self.conn = None

    def __enter__(self):
        if self.backend == "postgres":
            if not PSYCOPG_AVAILABLE:
                raise RuntimeError("psycopg driver is required for PostgreSQL RBAC backend.")
            self.conn = psycopg.connect(self.pg_url, connect_timeout=5)
            return PGConnectionWrapper(self.conn)
        else:
            if sqlite3 is None:
                raise RuntimeError("SQLite is not available in this environment. Please configure and rely on PostgreSQL.")
            self.conn = sqlite3.connect(str(self.sqlite_path), timeout=20.0)
            self.conn.row_factory = sqlite3.Row
            self.conn.execute("PRAGMA journal_mode=WAL;")
            self.conn.execute("PRAGMA foreign_keys=ON;")
            return SQLiteConnectionWrapper(self.conn)

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self.conn:
            try:
                if exc_type is None:
                    self.conn.commit()
                else:
                    self.conn.rollback()
            except Exception:
                pass
            finally:
                self.conn.close()


# ── RBAC Manager Implementation ──────────────────────────────────────────────

class RBACManager:
    """
    Singleton manager for Role-Based Access Control, Universal Controls, and Audit Logs.
    Persists data to PostgreSQL 16 (citizen360) on Server 30, with graceful SQLite fallback.
    """

    _instance: Optional[RBACManager] = None

    def __new__(cls, db_path: Optional[Path] = None) -> RBACManager:
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._db_path = db_path or RBAC_DB_PATH
            cls._instance._backend = "sqlite"
            cls._instance._init_db()
        return cls._instance

    @property
    def backend(self) -> str:
        return self._backend

    def _get_connection(self) -> DBConnectionContext:
        """Obtain a managed database connection context for current backend."""
        return DBConnectionContext(
            backend=self._backend,
            pg_url=POSTGRES_URL,
            sqlite_path=self._db_path,
        )

    def _init_db(self) -> None:
        """
        Check database connectivity, create RBAC tables if not available,
        migrate existing SQLite data if fresh PostgreSQL, and ensure default admin/admin.
        """
        with _lock:
            # 1. Determine storage backend: PostgreSQL first, SQLite fallback
            if USE_POSTGRES_FOR_RBAC and PSYCOPG_AVAILABLE:
                try:
                    # Provision target database if needed
                    try:
                        admin_conn = psycopg.connect(
                            host=POSTGRES_HOST,
                            port=POSTGRES_PORT,
                            user=POSTGRES_USER,
                            password=POSTGRES_PASSWORD,
                            dbname=POSTGRES_ADMIN_DB,
                            connect_timeout=3,
                        )
                        admin_conn.autocommit = True
                        with admin_conn.cursor() as cur:
                            cur.execute("SELECT 1 FROM pg_database WHERE datname = %s;", (POSTGRES_DB,))
                            if not cur.fetchone():
                                cur.execute(f'CREATE DATABASE "{POSTGRES_DB}";')
                                logger.info(f"[RBAC] Created PostgreSQL database '{POSTGRES_DB}'")
                        admin_conn.close()
                    except Exception as adm_err:
                        logger.debug(f"[RBAC] Admin DB check: {adm_err}")

                    # Test target citizen360 database
                    test_conn = psycopg.connect(POSTGRES_URL, connect_timeout=4)
                    test_conn.close()
                    self._backend = "postgres"
                    logger.info(f"[RBAC] Using PostgreSQL storage at {POSTGRES_HOST}:{POSTGRES_PORT}/{POSTGRES_DB}")
                except Exception as pg_err:
                    self._backend = "sqlite"
                    logger.warning(
                        f"[RBAC] PostgreSQL unavailable ({pg_err}). Falling back to local SQLite: {self._db_path}"
                    )
            else:
                self._backend = "sqlite"

            if self._backend == "sqlite":
                os.makedirs(self._db_path.parent, exist_ok=True)

            # 2. Provision Schema
            with self._get_connection() as conn:
                cursor = conn.cursor()

                if self._backend == "postgres":
                    # PostgreSQL Schema
                    cursor.execute("""
                        CREATE TABLE IF NOT EXISTS admin_users (
                            id SERIAL PRIMARY KEY,
                            username VARCHAR(255) UNIQUE NOT NULL,
                            password_hash TEXT NOT NULL,
                            full_name TEXT,
                            role VARCHAR(64) DEFAULT 'admin',
                            is_active INTEGER DEFAULT 1,
                            created_at TEXT NOT NULL,
                            last_login TEXT
                        );

                        CREATE TABLE IF NOT EXISTS universal_controls (
                            privilege_key VARCHAR(128) PRIMARY KEY,
                            name VARCHAR(255) NOT NULL,
                            category VARCHAR(128) NOT NULL,
                            description TEXT,
                            is_enabled INTEGER DEFAULT 1,
                            updated_at TEXT NOT NULL,
                            updated_by VARCHAR(255) DEFAULT 'admin'
                        );

                        CREATE TABLE IF NOT EXISTS roles (
                            id SERIAL PRIMARY KEY,
                            name VARCHAR(255) UNIQUE NOT NULL,
                            description TEXT,
                            is_system INTEGER DEFAULT 0,
                            is_active INTEGER DEFAULT 1,
                            created_at TEXT NOT NULL,
                            updated_at TEXT NOT NULL
                        );

                        CREATE TABLE IF NOT EXISTS role_privileges (
                            role_id INTEGER NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
                            privilege_key VARCHAR(128) NOT NULL REFERENCES universal_controls(privilege_key) ON DELETE CASCADE,
                            is_enabled INTEGER DEFAULT 1,
                            PRIMARY KEY (role_id, privilege_key)
                        );

                        CREATE TABLE IF NOT EXISTS users (
                            username VARCHAR(255) PRIMARY KEY,
                            display_name TEXT,
                            email TEXT,
                            role_id INTEGER NOT NULL REFERENCES roles(id),
                            is_active INTEGER DEFAULT 1,
                            token_data TEXT,
                            is_deleted INTEGER DEFAULT 0,
                            deleted_at TEXT,
                            delete_reason TEXT,
                            created_at TEXT NOT NULL,
                            updated_at TEXT NOT NULL
                        );

                        CREATE TABLE IF NOT EXISTS user_privileges (
                            username VARCHAR(255) NOT NULL REFERENCES users(username) ON DELETE CASCADE,
                            privilege_key VARCHAR(128) NOT NULL REFERENCES universal_controls(privilege_key) ON DELETE CASCADE,
                            is_enabled INTEGER NOT NULL,
                            updated_at TEXT NOT NULL,
                            updated_by VARCHAR(255) DEFAULT 'admin',
                            PRIMARY KEY (username, privilege_key)
                        );

                        CREATE TABLE IF NOT EXISTS audit_logs (
                            id SERIAL PRIMARY KEY,
                            timestamp TEXT NOT NULL,
                            admin_username VARCHAR(255) NOT NULL,
                            action VARCHAR(128) NOT NULL,
                            target_type VARCHAR(128) NOT NULL,
                            target_id TEXT,
                            details TEXT
                        );

                        CREATE INDEX IF NOT EXISTS idx_users_role_id ON users(role_id);
                        CREATE INDEX IF NOT EXISTS idx_users_is_deleted ON users(is_deleted);
                        CREATE INDEX IF NOT EXISTS idx_audit_logs_timestamp ON audit_logs(timestamp DESC);
                        CREATE INDEX IF NOT EXISTS idx_role_privileges_role_id ON role_privileges(role_id);
                        CREATE INDEX IF NOT EXISTS idx_user_privileges_username ON user_privileges(username);
                    """)
                else:
                    # SQLite Schema
                    cursor.execute("""
                        CREATE TABLE IF NOT EXISTS admin_users (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            username TEXT UNIQUE NOT NULL,
                            password_hash TEXT NOT NULL,
                            full_name TEXT,
                            role TEXT DEFAULT 'admin',
                            is_active INTEGER DEFAULT 1,
                            created_at TEXT NOT NULL,
                            last_login TEXT
                        );

                        CREATE TABLE IF NOT EXISTS universal_controls (
                            privilege_key TEXT PRIMARY KEY,
                            name TEXT NOT NULL,
                            category TEXT NOT NULL,
                            description TEXT,
                            is_enabled INTEGER DEFAULT 1,
                            updated_at TEXT NOT NULL,
                            updated_by TEXT DEFAULT 'admin'
                        );

                        CREATE TABLE IF NOT EXISTS roles (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            name TEXT UNIQUE NOT NULL,
                            description TEXT,
                            is_system INTEGER DEFAULT 0,
                            is_active INTEGER DEFAULT 1,
                            created_at TEXT NOT NULL,
                            updated_at TEXT NOT NULL
                        );

                        CREATE TABLE IF NOT EXISTS role_privileges (
                            role_id INTEGER NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
                            privilege_key TEXT NOT NULL REFERENCES universal_controls(privilege_key) ON DELETE CASCADE,
                            is_enabled INTEGER DEFAULT 1,
                            PRIMARY KEY (role_id, privilege_key)
                        );

                        CREATE TABLE IF NOT EXISTS users (
                            username TEXT PRIMARY KEY,
                            display_name TEXT,
                            email TEXT,
                            role_id INTEGER NOT NULL REFERENCES roles(id),
                            is_active INTEGER DEFAULT 1,
                            token_data TEXT,
                            is_deleted INTEGER DEFAULT 0,
                            deleted_at TEXT,
                            delete_reason TEXT,
                            created_at TEXT NOT NULL,
                            updated_at TEXT NOT NULL
                        );

                        CREATE TABLE IF NOT EXISTS user_privileges (
                            username TEXT NOT NULL REFERENCES users(username) ON DELETE CASCADE,
                            privilege_key TEXT NOT NULL REFERENCES universal_controls(privilege_key) ON DELETE CASCADE,
                            is_enabled INTEGER NOT NULL,
                            updated_at TEXT NOT NULL,
                            updated_by TEXT DEFAULT 'admin',
                            PRIMARY KEY (username, privilege_key)
                        );

                        CREATE TABLE IF NOT EXISTS audit_logs (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            timestamp TEXT NOT NULL,
                            admin_username TEXT NOT NULL,
                            action TEXT NOT NULL,
                            target_type TEXT NOT NULL,
                            target_id TEXT,
                            details TEXT
                        );
                    """)

                conn.commit()

                # 3. If PostgreSQL and newly created, migrate existing SQLite rbac.db data
                if self._backend == "postgres":
                    cursor.execute("SELECT COUNT(*) FROM roles")
                    role_cnt = cursor.fetchone()[0]
                    if role_cnt == 0 and RBAC_DB_PATH.exists():
                        self._migrate_sqlite_to_postgres(cursor)
                        conn.commit()

                # 4. Guarantee Default Admin (admin / admin) for Dashboard Access
                self.ensure_default_admin(cursor)
                conn.commit()

                # 5. Seed Universal Controls if missing
                now = datetime.now(timezone.utc).isoformat()
                for priv in CORE_PRIVILEGES:
                    cursor.execute("SELECT privilege_key FROM universal_controls WHERE privilege_key = %s", (priv["key"],))
                    if not cursor.fetchone():
                        cursor.execute(
                            """
                            INSERT INTO universal_controls (privilege_key, name, category, description, is_enabled, updated_at, updated_by)
                            VALUES (%s, %s, %s, %s, %s, %s, 'system')
                            """,
                            (priv["key"], priv["name"], priv["category"], priv["description"], priv["default_enabled"], now),
                        )

                # 6. Seed Default Roles and Privileges if roles table is still empty
                for role_data in DEFAULT_ROLES:
                    cursor.execute("SELECT id FROM roles WHERE name = %s", (role_data["name"],))
                    row = cursor.fetchone()
                    if not row:
                        cursor.execute(
                            """
                            INSERT INTO roles (name, description, is_system, is_active, created_at, updated_at)
                            VALUES (%s, %s, %s, %s, %s, %s)
                            RETURNING id
                            """,
                            (role_data["name"], role_data["description"], role_data["is_system"], role_data["is_active"], now, now),
                        )
                        role_id = cursor.fetchone()["id"]
                        for priv_key, is_en in role_data["privileges"].items():
                            cursor.execute(
                                """
                                INSERT INTO role_privileges (role_id, privilege_key, is_enabled)
                                VALUES (%s, %s, %s)
                                ON CONFLICT (role_id, privilege_key) DO UPDATE SET is_enabled = EXCLUDED.is_enabled
                                """,
                                (role_id, priv_key, is_en),
                            )
                    else:
                        role_id = row["id"]
                        for priv_key, is_en in role_data["privileges"].items():
                            cursor.execute(
                                "SELECT is_enabled FROM role_privileges WHERE role_id = %s AND privilege_key = %s",
                                (role_id, priv_key),
                            )
                            if not cursor.fetchone():
                                cursor.execute(
                                    """
                                    INSERT INTO role_privileges (role_id, privilege_key, is_enabled)
                                    VALUES (%s, %s, %s)
                                    ON CONFLICT (role_id, privilege_key) DO UPDATE SET is_enabled = EXCLUDED.is_enabled
                                    """,
                                    (role_id, priv_key, is_en),
                                )

                # 7. Seed standard sample end users if users table is empty
                cursor.execute("SELECT COUNT(*) FROM users")
                if cursor.fetchone()[0] == 0:
                    cursor.execute("SELECT id, name FROM roles")
                    role_map = {r["name"]: r["id"] for r in cursor.fetchall()}

                    sample_users = [
                        ("super_admin", "Super Admin User", "admin@ap.gov.in", role_map.get("Super Admin", 1)),
                        ("analyst", "Senior Analytics Officer", "analyst@ap.gov.in", role_map.get("Data Analyst", 2)),
                        ("officer", "District Collectorate Officer", "officer@ap.gov.in", role_map.get("Department Officer", 3)),
                        ("citizen", "Public Portal Citizen", "citizen@ap.gov.in", role_map.get("Citizen Viewer", 4)),
                        ("test_user", "Integration Test User", "test@ap.gov.in", role_map.get("Data Analyst", 2)),
                    ]

                    for u_name, d_name, email, r_id in sample_users:
                        cursor.execute(
                            """
                            INSERT INTO users (username, display_name, email, role_id, is_active, is_deleted, created_at, updated_at)
                            VALUES (%s, %s, %s, %s, 1, 0, %s, %s)
                            ON CONFLICT (username) DO NOTHING
                            """,
                            (u_name, d_name, email, r_id, now, now),
                        )

                conn.commit()

    def _migrate_sqlite_to_postgres(self, pg_cursor) -> None:
        """Migrate all data from SQLite rbac.db into PostgreSQL if SQLite is available."""
        if sqlite3 is None or not RBAC_DB_PATH.exists():
            return
        try:
            logger.info(f"[RBAC] Migrating data from SQLite ({RBAC_DB_PATH}) to PostgreSQL...")
            s_conn = sqlite3.connect(str(RBAC_DB_PATH))
            s_conn.row_factory = sqlite3.Row
            s_cur = s_conn.cursor()

            # 1. Admin Users
            s_cur.execute("SELECT id, username, password_hash, full_name, role, is_active, created_at, last_login FROM admin_users")
            for r in s_cur.fetchall():
                pg_cursor.execute(
                    """
                    INSERT INTO admin_users (id, username, password_hash, full_name, role, is_active, created_at, last_login)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (username) DO NOTHING
                    """,
                    (r["id"], r["username"], r["password_hash"], r["full_name"], r["role"], r["is_active"], r["created_at"], r["last_login"]),
                )

            # 2. Universal Controls
            s_cur.execute("SELECT privilege_key, name, category, description, is_enabled, updated_at, updated_by FROM universal_controls")
            for r in s_cur.fetchall():
                pg_cursor.execute(
                    """
                    INSERT INTO universal_controls (privilege_key, name, category, description, is_enabled, updated_at, updated_by)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (privilege_key) DO UPDATE SET
                        is_enabled = EXCLUDED.is_enabled,
                        updated_at = EXCLUDED.updated_at
                    """,
                    (r["privilege_key"], r["name"], r["category"], r["description"], r["is_enabled"], r["updated_at"], r["updated_by"]),
                )

            # 3. Roles
            s_cur.execute("SELECT id, name, description, is_system, is_active, created_at, updated_at FROM roles")
            for r in s_cur.fetchall():
                pg_cursor.execute(
                    """
                    INSERT INTO roles (id, name, description, is_system, is_active, created_at, updated_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (id) DO NOTHING
                    """,
                    (r["id"], r["name"], r["description"], r["is_system"], r["is_active"], r["created_at"], r["updated_at"]),
                )

            # Reset serial sequence for roles
            pg_cursor.execute("SELECT setval(pg_get_serial_sequence('roles', 'id'), COALESCE((SELECT MAX(id) FROM roles), 1));")
            pg_cursor.execute("SELECT setval(pg_get_serial_sequence('admin_users', 'id'), COALESCE((SELECT MAX(id) FROM admin_users), 1));")

            # 4. Role Privileges
            s_cur.execute("SELECT role_id, privilege_key, is_enabled FROM role_privileges")
            for r in s_cur.fetchall():
                pg_cursor.execute(
                    """
                    INSERT INTO role_privileges (role_id, privilege_key, is_enabled)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (role_id, privilege_key) DO UPDATE SET is_enabled = EXCLUDED.is_enabled
                    """,
                    (r["role_id"], r["privilege_key"], r["is_enabled"]),
                )

            # 5. Users
            s_cur.execute("PRAGMA table_info(users)")
            u_cols = {col["name"] for col in s_cur.fetchall()}
            has_is_deleted = "is_deleted" in u_cols
            has_token_data = "token_data" in u_cols

            if has_is_deleted and has_token_data:
                s_cur.execute("SELECT username, display_name, email, role_id, is_active, token_data, is_deleted, deleted_at, delete_reason, created_at, updated_at FROM users")
                for r in s_cur.fetchall():
                    pg_cursor.execute(
                        """
                        INSERT INTO users (username, display_name, email, role_id, is_active, token_data, is_deleted, deleted_at, delete_reason, created_at, updated_at)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (username) DO NOTHING
                        """,
                        (r["username"], r["display_name"], r["email"], r["role_id"], r["is_active"], r["token_data"], r["is_deleted"], r["deleted_at"], r["delete_reason"], r["created_at"], r["updated_at"]),
                    )
            else:
                s_cur.execute("SELECT username, display_name, email, role_id, is_active, created_at, updated_at FROM users")
                for r in s_cur.fetchall():
                    pg_cursor.execute(
                        """
                        INSERT INTO users (username, display_name, email, role_id, is_active, is_deleted, created_at, updated_at)
                        VALUES (%s, %s, %s, %s, %s, 0, %s, %s)
                        ON CONFLICT (username) DO NOTHING
                        """,
                        (r["username"], r["display_name"], r["email"], r["role_id"], r["is_active"], r["created_at"], r["updated_at"]),
                    )

            # 6. User Privileges
            s_cur.execute("SELECT username, privilege_key, is_enabled, updated_at, updated_by FROM user_privileges")
            for r in s_cur.fetchall():
                pg_cursor.execute(
                    """
                    INSERT INTO user_privileges (username, privilege_key, is_enabled, updated_at, updated_by)
                    VALUES (%s, %s, %s, %s, %s)
                    ON CONFLICT (username, privilege_key) DO UPDATE SET is_enabled = EXCLUDED.is_enabled
                    """,
                    (r["username"], r["privilege_key"], r["is_enabled"], r["updated_at"], r["updated_by"]),
                )

            # 7. Audit Logs
            s_cur.execute("SELECT id, timestamp, admin_username, action, target_type, target_id, details FROM audit_logs")
            for r in s_cur.fetchall():
                pg_cursor.execute(
                    """
                    INSERT INTO audit_logs (id, timestamp, admin_username, action, target_type, target_id, details)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (id) DO NOTHING
                    """,
                    (r["id"], r["timestamp"], r["admin_username"], r["action"], r["target_type"], r["target_id"], r["details"]),
                )

            pg_cursor.execute("SELECT setval(pg_get_serial_sequence('audit_logs', 'id'), COALESCE((SELECT MAX(id) FROM audit_logs), 1));")
            s_conn.close()
            logger.info("[RBAC] Successfully migrated SQLite RBAC data to PostgreSQL.")
        except Exception as mig_err:
            logger.error(f"[RBAC] Error migrating SQLite data to PostgreSQL: {mig_err}")

    def ensure_default_admin(self, cursor=None) -> None:
        """Ensure default administrator user 'admin' exists with password 'admin' and active status."""
        admin_hash = bcrypt.hashpw(b"admin", bcrypt.gensalt()).decode("utf-8")
        now = datetime.now(timezone.utc).isoformat()

        def _run(cur):
            cur.execute("SELECT id, password_hash, is_active FROM admin_users WHERE username = %s::text", ("admin",))
            row = cur.fetchone()
            if not row:
                cur.execute(
                    """
                    INSERT INTO admin_users (username, password_hash, full_name, role, is_active, created_at)
                    VALUES (%s::text, %s::text, %s::text, %s::text, 1, %s::text)
                    """,
                    ("admin", admin_hash, "System Administrator", "admin", now),
                )
                logger.info("[RBAC] Created default admin credentials: admin / admin")
            else:
                current_hash = row["password_hash"]
                pw_valid = False
                try:
                    pw_valid = bcrypt.checkpw(b"admin", current_hash.encode("utf-8"))
                except Exception:
                    pw_valid = False
                if not pw_valid or not row["is_active"]:
                    cur.execute(
                        "UPDATE admin_users SET password_hash = %s::text, is_active = 1, role = 'admin' WHERE username = %s::text",
                        (admin_hash, "admin"),
                    )
                    logger.info("[RBAC] Verified / refreshed default admin credentials: admin / admin")

        if cursor:
            _run(cursor)
        else:
            with self._get_connection() as conn:
                _run(conn.cursor())
                conn.commit()

    # =========================================================================
    # Admin Authentication & JWT Security
    # =========================================================================

    def verify_admin_credentials(self, username: str, password: str) -> Optional[Dict[str, Any]]:
        """Verify admin login credentials using bcrypt. Returns user dict on success, None on failure."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT id, username, password_hash, full_name, role, is_active FROM admin_users WHERE username = %s::text",
                (username.strip(),),
            )
            row = cursor.fetchone()
            if not row or not row["is_active"]:
                return None

            pw_bytes = password.encode("utf-8")
            hash_bytes = row["password_hash"].encode("utf-8")
            if bcrypt.checkpw(pw_bytes, hash_bytes):
                now = datetime.now(timezone.utc).isoformat()
                cursor.execute("UPDATE admin_users SET last_login = %s::text WHERE id = %s", (now, row["id"]))
                conn.commit()
                return {
                    "id": row["id"],
                    "username": row["username"],
                    "full_name": row["full_name"],
                    "role": row["role"],
                }
        return None

    def change_admin_password(self, username: str, old_password: str, new_password: str) -> Tuple[bool, str]:
        """Change admin password securely with verification."""
        user = self.verify_admin_credentials(username, old_password)
        if not user:
            return False, "Current password is incorrect or user is inactive."

        new_hash = bcrypt.hashpw(new_password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
        with self._get_connection() as conn:
            conn.cursor().execute("UPDATE admin_users SET password_hash = %s::text WHERE username = %s::text", (new_hash, username))
            conn.commit()
            self.log_audit_event(username, "CHANGE_ADMIN_PASSWORD", "admin_users", username, "Password updated successfully")
        return True, "Password updated successfully."

    def create_jwt_token(self, username: str, full_name: Optional[str] = None, role: str = "admin") -> str:
        """Create an HS256 JWT access token with 24-hour expiration."""
        now = datetime.now(timezone.utc)
        payload = {
            "sub": username,
            "name": full_name or username,
            "role": role,
            "iat": now,
            "exp": now + timedelta(hours=JWT_EXPIRATION_HOURS),
        }
        return jwt.encode(payload, JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)

    def verify_jwt_token(self, token: str) -> Optional[Dict[str, Any]]:
        """Verify and decode HS256 JWT access token."""
        try:
            return jwt.decode(token, JWT_SECRET_KEY, algorithms=[JWT_ALGORITHM])
        except (jwt.ExpiredSignatureError, jwt.InvalidTokenError):
            return None

    # =========================================================================
    # Universal Master Controls (Kill-Switches)
    # =========================================================================

    def get_universal_controls(self) -> List[Dict[str, Any]]:
        """Fetch all universal privilege controls with their current states."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT privilege_key, name, category, description, is_enabled, updated_at, updated_by FROM universal_controls ORDER BY category, name"
            )
            return [dict(row) for row in cursor.fetchall()]

    @staticmethod
    def _normalize_privilege_key(privilege_key: str) -> str:
        k = (privilege_key or "").strip()
        if k in (
            "allowChatbotAccess",
            "canAccessChatbot",
            "allow_chatbot",
            "showChatbot",
            "show_chatbot",
            "chatbot_access",
            "allow_chatbot_access",
        ):
            return "allow_chatbot_access"
        return k

    def get_universal_status(self, privilege_key: str) -> bool:
        """Return True if universal control allows this privilege, False if globally restricted."""
        privilege_key = self._normalize_privilege_key(privilege_key)
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT is_enabled FROM universal_controls WHERE privilege_key = %s", (privilege_key,))
            row = cursor.fetchone()
            if row is not None:
                return bool(row["is_enabled"])
            return True

    def toggle_universal_control(self, privilege_key: str, is_enabled: bool, admin_username: str = "admin") -> bool:
        """Toggle a universal master control on or off and log the audit trail."""
        privilege_key = self._normalize_privilege_key(privilege_key)
        now = datetime.now(timezone.utc).isoformat()
        with _lock:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    """
                    UPDATE universal_controls
                    SET is_enabled = %s, updated_at = %s::text, updated_by = %s::text
                    WHERE privilege_key = %s::text
                    """,
                    (1 if is_enabled else 0, now, admin_username, privilege_key),
                )
                affected = cursor.rowcount
                conn.commit()

        if affected > 0:
            action_desc = "ENABLE_UNIVERSAL_CONTROL" if is_enabled else "DISABLE_UNIVERSAL_CONTROL"
            self.log_audit_event(
                admin_username,
                action_desc,
                "universal_controls",
                privilege_key,
                f"Universal control '{privilege_key}' set to {is_enabled}",
            )
            return True
        return False

    # =========================================================================
    # Roles Management & Privileges Matrix
    # =========================================================================

    def get_roles(self) -> List[Dict[str, Any]]:
        """Return list of all roles with their assigned privileges and assigned user count."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT 
                    r.id, r.name, r.description, r.is_system, r.is_active, r.created_at, r.updated_at,
                    COUNT(u.username) AS user_count
                FROM roles r
                LEFT JOIN users u ON u.role_id = r.id AND (u.is_deleted = 0 OR u.is_deleted IS NULL)
                GROUP BY r.id, r.name, r.description, r.is_system, r.is_active, r.created_at, r.updated_at
                ORDER BY r.is_system DESC, r.id ASC
            """)
            roles_list = []
            for row in cursor.fetchall():
                role_dict = dict(row)
                cursor.execute(
                    "SELECT privilege_key, is_enabled FROM role_privileges WHERE role_id = %s",
                    (role_dict["id"],),
                )
                role_dict["privileges"] = {p["privilege_key"]: bool(p["is_enabled"]) for p in cursor.fetchall()}

                cursor.execute(
                    """
                    SELECT username, display_name, email, is_active, token_data, created_at
                    FROM users
                    WHERE role_id = %s AND (is_deleted = 0 OR is_deleted IS NULL)
                    ORDER BY created_at DESC
                    """,
                    (role_dict["id"],),
                )
                assigned_users = []
                for u_row in cursor.fetchall():
                    u_dict = dict(u_row)
                    raw_td = u_dict.get("token_data")
                    if raw_td:
                        try:
                            u_dict["token_props"] = json.loads(raw_td)
                        except Exception:
                            u_dict["token_props"] = {}
                    else:
                        u_dict["token_props"] = {}
                    tp = u_dict["token_props"]
                    cfms_val = tp.get("cfmsId") or tp.get("cfms_id") or u_dict["username"]
                    name_val = tp.get("name") or u_dict.get("display_name") or ""
                    u_dict["cfms_id"] = cfms_val
                    u_dict["cfmsId"] = cfms_val
                    u_dict["name"] = name_val
                    u_dict["display_name"] = name_val or u_dict.get("display_name") or u_dict["username"]
                    u_dict["preferred_username"] = tp.get("preferred_username") or name_val or u_dict["username"]
                    u_dict["department"] = tp.get("department") or tp.get("dept_id") or tp.get("deptId") or ""
                    u_dict["token_role"] = tp.get("role") or tp.get("userRole") or ""
                    assigned_users.append(u_dict)
                role_dict["assigned_users"] = assigned_users
                roles_list.append(role_dict)
            return roles_list

    def get_role(self, role_id: int) -> Optional[Dict[str, Any]]:
        """Get single role details by ID."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT id, name, description, is_system, is_active, created_at, updated_at FROM roles WHERE id = %s",
                (role_id,),
            )
            row = cursor.fetchone()
            if not row:
                return None
            role_dict = dict(row)
            cursor.execute(
                "SELECT privilege_key, is_enabled FROM role_privileges WHERE role_id = %s",
                (role_id,),
            )
            role_dict["privileges"] = {p["privilege_key"]: bool(p["is_enabled"]) for p in cursor.fetchall()}
            return role_dict

    def create_role(
        self,
        name: str,
        description: str,
        privileges: Dict[str, bool],
        admin_username: str = "admin",
    ) -> Tuple[bool, str, Optional[int]]:
        """Create a new role with assigned privileges."""
        name = name.strip()
        if not name:
            return False, "Role name cannot be empty.", None

        now = datetime.now(timezone.utc).isoformat()
        with _lock:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT id FROM roles WHERE name = %s", (name,))
                if cursor.fetchone():
                    return False, f"Role with name '{name}' already exists.", None

                cursor.execute(
                    """
                    INSERT INTO roles (name, description, is_system, is_active, created_at, updated_at)
                    VALUES (%s, %s, 0, 1, %s, %s)
                    RETURNING id
                    """,
                    (name, description, now, now),
                )
                role_id = cursor.fetchone()["id"]

                # Insert privilege mappings
                for priv in CORE_PRIVILEGES:
                    priv_key = priv["key"]
                    is_en = 1 if privileges.get(priv_key, False) else 0
                    cursor.execute(
                        """
                        INSERT INTO role_privileges (role_id, privilege_key, is_enabled)
                        VALUES (%s, %s, %s)
                        ON CONFLICT (role_id, privilege_key) DO UPDATE SET is_enabled = EXCLUDED.is_enabled
                        """,
                        (role_id, priv_key, is_en),
                    )

                conn.commit()

        self.log_audit_event(
            admin_username,
            "CREATE_ROLE",
            "roles",
            str(role_id),
            f"Created role '{name}' with privileges: {privileges}",
        )
        return True, f"Role '{name}' created successfully.", role_id

    def update_role(
        self,
        role_id: int,
        name: str,
        description: str,
        is_active: bool,
        privileges: Dict[str, bool],
        admin_username: str = "admin",
    ) -> Tuple[bool, str]:
        """Update an existing role's metadata and privileges."""
        name = name.strip()
        now = datetime.now(timezone.utc).isoformat()
        with _lock:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT id, is_system, name FROM roles WHERE id = %s", (role_id,))
                role = cursor.fetchone()
                if not role:
                    return False, "Role not found."

                final_name = role["name"] if role["is_system"] else name
                cursor.execute(
                    """
                    UPDATE roles
                    SET name = %s, description = %s, is_active = %s, updated_at = %s
                    WHERE id = %s
                    """,
                    (final_name, description, 1 if is_active else 0, now, role_id),
                )

                for priv in CORE_PRIVILEGES:
                    priv_key = priv["key"]
                    if priv_key in privileges:
                        is_en = 1 if privileges[priv_key] else 0
                        cursor.execute(
                            """
                            INSERT INTO role_privileges (role_id, privilege_key, is_enabled)
                            VALUES (%s, %s, %s)
                            ON CONFLICT (role_id, privilege_key) DO UPDATE SET is_enabled = EXCLUDED.is_enabled
                            """,
                            (role_id, priv_key, is_en),
                        )

                conn.commit()

        self.log_audit_event(
            admin_username,
            "UPDATE_ROLE",
            "roles",
            str(role_id),
            f"Updated role '{final_name}' (active={is_active})",
        )
        return True, f"Role '{final_name}' updated successfully."

    def toggle_role_privilege(
        self, role_id: int, privilege_key: str, is_enabled: bool, admin_username: str = "admin"
    ) -> bool:
        """Toggle an individual privilege in a role."""
        privilege_key = self._normalize_privilege_key(privilege_key)
        with _lock:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    """
                    INSERT INTO role_privileges (role_id, privilege_key, is_enabled)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (role_id, privilege_key) DO UPDATE SET is_enabled = EXCLUDED.is_enabled
                    """,
                    (role_id, privilege_key, 1 if is_enabled else 0),
                )
                now = datetime.now(timezone.utc).isoformat()
                cursor.execute("UPDATE roles SET updated_at = %s WHERE id = %s", (now, role_id))
                conn.commit()

        self.log_audit_event(
            admin_username,
            "TOGGLE_ROLE_PRIVILEGE",
            "role_privileges",
            f"{role_id}:{privilege_key}",
            f"Role {role_id} privilege '{privilege_key}' set to {is_enabled}",
        )
        return True

    def delete_role(self, role_id: int, admin_username: str = "admin") -> Tuple[bool, str]:
        """Delete a custom role. System roles and roles with assigned active users cannot be deleted."""
        with _lock:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT id, name, is_system FROM roles WHERE id = %s", (role_id,))
                role = cursor.fetchone()
                if not role:
                    return False, "Role not found."
                if role["is_system"]:
                    return False, f"Role '{role['name']}' is a protected system role and cannot be deleted."

                cursor.execute("SELECT COUNT(*) FROM users WHERE role_id = %s AND (is_deleted = 0 OR is_deleted IS NULL)", (role_id,))
                user_count = cursor.fetchone()[0]
                if user_count > 0:
                    return False, f"Cannot delete role '{role['name']}' because {user_count} user(s) are assigned to it. Reassign users first."

                cursor.execute("DELETE FROM roles WHERE id = %s", (role_id,))
                conn.commit()

        self.log_audit_event(
            admin_username,
            "DELETE_ROLE",
            "roles",
            str(role_id),
            f"Deleted role '{role['name']}'",
        )
        return True, f"Role '{role['name']}' deleted successfully."

    # =========================================================================
    # Users Management & Role Assignment
    # =========================================================================

    def get_users(self, search: Optional[str] = None) -> List[Dict[str, Any]]:
        """Return list of active managed users with their assigned role and effective privileges.
        Uses single-connection bulk resolution to avoid N+1 query overhead.
        """
        with self._get_connection() as conn:
            cursor = conn.cursor()

            # 1. Bulk pre-fetch universal controls
            cursor.execute("SELECT privilege_key, is_enabled FROM universal_controls")
            univ_map = {
                self._normalize_privilege_key(r["privilege_key"]): bool(r["is_enabled"])
                for r in cursor.fetchall()
            }

            # 2. Bulk pre-fetch role privileges
            cursor.execute("SELECT role_id, privilege_key, is_enabled FROM role_privileges")
            role_priv_map: Dict[Tuple[int, str], bool] = {
                (r["role_id"], self._normalize_privilege_key(r["privilege_key"])): bool(r["is_enabled"])
                for r in cursor.fetchall()
            }

            # 3. Bulk pre-fetch per-user privilege overrides
            cursor.execute("SELECT username, privilege_key, is_enabled FROM user_privileges")
            user_priv_map: Dict[str, Dict[str, bool]] = {}
            for r in cursor.fetchall():
                un = r["username"]
                pk = self._normalize_privilege_key(r["privilege_key"])
                if un not in user_priv_map:
                    user_priv_map[un] = {}
                user_priv_map[un][pk] = bool(r["is_enabled"])

            # 4. Fetch managed users
            query = """
                SELECT 
                    u.username, u.display_name, u.email, u.is_active, u.token_data, u.created_at, u.updated_at,
                    u.is_deleted, u.deleted_at, u.delete_reason,
                    r.id AS role_id, r.name AS role_name, r.is_active AS role_active
                FROM users u
                JOIN roles r ON r.id = u.role_id
                WHERE (u.is_deleted = 0 OR u.is_deleted IS NULL)
            """
            params: List[Any] = []
            if search:
                query += " AND (u.username LIKE %s::text OR u.display_name LIKE %s::text OR u.email LIKE %s::text OR u.token_data::text LIKE %s::text)"
                like_term = f"%{search.strip()}%"
                params = [like_term, like_term, like_term, like_term]

            query += " ORDER BY u.created_at DESC"
            cursor.execute(query, params)

            users_list = []
            for row in cursor.fetchall():
                user_dict = dict(row)
                raw_td = user_dict.get("token_data")
                if raw_td:
                    try:
                        user_dict["token_props"] = json.loads(raw_td)
                    except Exception:
                        user_dict["token_props"] = {}
                else:
                    user_dict["token_props"] = {}

                tp = user_dict["token_props"]
                cfms_val = tp.get("cfmsId") or tp.get("cfms_id") or user_dict["username"]
                name_val = tp.get("name") or user_dict.get("display_name") or ""
                user_dict["cfms_id"] = cfms_val
                user_dict["cfmsId"] = cfms_val
                user_dict["name"] = name_val
                user_dict["display_name"] = name_val or user_dict.get("display_name") or user_dict["username"]
                user_dict["preferred_username"] = tp.get("preferred_username") or name_val or user_dict["username"]
                user_dict["department"] = tp.get("department") or tp.get("dept_id") or tp.get("deptId") or ""
                user_dict["dept_id"] = tp.get("dept_id") or tp.get("deptId") or tp.get("department") or ""
                user_dict["token_role"] = tp.get("role") or tp.get("userRole") or ""

                u_name = user_dict["username"]
                r_id = user_dict["role_id"]
                u_active = bool(user_dict.get("is_active", 1))
                r_active = bool(user_dict.get("role_active", 1))

                # In-memory resolution (instant)
                overrides = user_priv_map.get(u_name, {})
                user_dict["privilege_overrides"] = overrides

                effective = {}
                for priv in CORE_PRIVILEGES:
                    pkey = priv["key"]
                    if not univ_map.get(pkey, True):
                        effective[pkey] = False
                    elif not u_active or not r_active:
                        effective[pkey] = False
                    elif pkey in overrides:
                        effective[pkey] = overrides[pkey]
                    else:
                        effective[pkey] = role_priv_map.get((r_id, pkey), False)

                user_dict["effective_privileges"] = effective
                users_list.append(user_dict)
            return users_list

    def get_deleted_users(self, search: Optional[str] = None) -> List[Dict[str, Any]]:
        """Return list of removed/deleted and quarantined users with their reason and deletion timestamp."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            query = """
                SELECT 
                    u.username, u.display_name, u.email, u.is_active, u.token_data, u.created_at, u.updated_at,
                    u.is_deleted, u.deleted_at, u.delete_reason,
                    r.id AS role_id, r.name AS role_name, r.is_active AS role_active
                FROM users u
                JOIN roles r ON r.id = u.role_id
                WHERE u.is_deleted = 1
            """
            params: List[Any] = []
            if search:
                query += " AND (u.username LIKE %s::text OR u.display_name LIKE %s::text OR u.email LIKE %s::text OR u.delete_reason LIKE %s::text)"
                like_term = f"%{search.strip()}%"
                params = [like_term, like_term, like_term, like_term]

            query += " ORDER BY u.deleted_at DESC, u.updated_at DESC"
            cursor.execute(query, params)

            deleted_list = []
            for row in cursor.fetchall():
                user_dict = dict(row)
                raw_td = user_dict.get("token_data")
                if raw_td:
                    try:
                        user_dict["token_props"] = json.loads(raw_td)
                    except Exception:
                        user_dict["token_props"] = {}
                else:
                    user_dict["token_props"] = {}

                tp = user_dict["token_props"]
                cfms_val = tp.get("cfmsId") or tp.get("cfms_id") or user_dict["username"]
                name_val = tp.get("name") or user_dict.get("display_name") or ""
                user_dict["cfms_id"] = cfms_val
                user_dict["cfmsId"] = cfms_val
                user_dict["name"] = name_val
                user_dict["display_name"] = name_val or user_dict.get("display_name") or user_dict["username"]
                user_dict["preferred_username"] = tp.get("preferred_username") or name_val or user_dict["username"]
                user_dict["department"] = tp.get("department") or tp.get("dept_id") or tp.get("deptId") or ""
                user_dict["dept_id"] = tp.get("dept_id") or tp.get("deptId") or tp.get("department") or ""
                user_dict["token_role"] = tp.get("role") or tp.get("userRole") or ""
                deleted_list.append(user_dict)
            return deleted_list

    def get_user(self, username: str) -> Optional[Dict[str, Any]]:
        """Get single user information by username including decoded SSO properties and deletion status.
        Uses single connection to avoid opening multiple sub-connections.
        """
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT 
                    u.username, u.display_name, u.email, u.is_active, u.token_data, u.created_at, u.updated_at,
                    u.is_deleted, u.deleted_at, u.delete_reason,
                    r.id AS role_id, r.name AS role_name, r.is_active AS role_active
                FROM users u
                JOIN roles r ON r.id = u.role_id
                WHERE u.username = %s::text
                """,
                (username,),
            )
            row = cursor.fetchone()
            if not row:
                return None
            user_dict = dict(row)
            raw_td = user_dict.get("token_data")
            if raw_td:
                try:
                    user_dict["token_props"] = json.loads(raw_td)
                except Exception:
                    user_dict["token_props"] = {}
            else:
                user_dict["token_props"] = {}
            tp = user_dict["token_props"]
            cfms_val = tp.get("cfmsId") or tp.get("cfms_id") or user_dict["username"]
            name_val = tp.get("name") or user_dict.get("display_name") or ""
            user_dict["cfms_id"] = cfms_val
            user_dict["cfmsId"] = cfms_val
            user_dict["name"] = name_val
            user_dict["display_name"] = name_val or user_dict.get("display_name") or user_dict["username"]
            user_dict["preferred_username"] = tp.get("preferred_username") or name_val or user_dict["username"]
            user_dict["department"] = tp.get("department") or tp.get("dept_id") or tp.get("deptId") or ""
            user_dict["dept_id"] = tp.get("dept_id") or tp.get("deptId") or tp.get("department") or ""
            user_dict["token_role"] = tp.get("role") or tp.get("userRole") or ""

            # Fetch overrides for this user
            cursor.execute("SELECT privilege_key, is_enabled FROM user_privileges WHERE username = %s::text", (username,))
            overrides = {
                self._normalize_privilege_key(r["privilege_key"]): bool(r["is_enabled"])
                for r in cursor.fetchall()
            }
            user_dict["privilege_overrides"] = overrides

            # Fetch universal controls
            cursor.execute("SELECT privilege_key, is_enabled FROM universal_controls")
            univ_map = {
                self._normalize_privilege_key(r["privilege_key"]): bool(r["is_enabled"])
                for r in cursor.fetchall()
            }

            # Fetch role privileges
            role_id = user_dict["role_id"]
            cursor.execute("SELECT privilege_key, is_enabled FROM role_privileges WHERE role_id = %s", (role_id,))
            role_privs = {
                self._normalize_privilege_key(r["privilege_key"]): bool(r["is_enabled"])
                for r in cursor.fetchall()
            }

            u_active = bool(user_dict.get("is_active", 1))
            r_active = bool(user_dict.get("role_active", 1))

            effective = {}
            for priv in CORE_PRIVILEGES:
                pkey = priv["key"]
                if not univ_map.get(pkey, True):
                    effective[pkey] = False
                elif not u_active or not r_active:
                    effective[pkey] = False
                elif pkey in overrides:
                    effective[pkey] = overrides[pkey]
                else:
                    effective[pkey] = role_privs.get(pkey, False)

            user_dict["effective_privileges"] = effective
            return user_dict

    def create_or_update_user(
        self,
        username: str,
        display_name: str,
        email: str,
        role_id: int,
        is_active: bool = True,
        admin_username: str = "admin",
        token_data: Optional[Dict[str, Any]] = None,
    ) -> Tuple[bool, str]:
        """Create or update an end user and assign their role. Enforces username syntax rules."""
        username = username.strip()
        if not username:
            return False, "Username cannot be empty."

        is_valid, syntax_err = validate_username_syntax(username)
        now = datetime.now(timezone.utc).isoformat()
        token_json = json.dumps(token_data) if token_data else None

        if not is_valid:
            quarantine_reason = "Suspicious username syntax not following common rules (potential SQL injection attempt)"
            with _lock:
                with self._get_connection() as conn:
                    cursor = conn.cursor()
                    cursor.execute(
                        """
                        INSERT INTO users (username, display_name, email, role_id, is_active, is_deleted, deleted_at, delete_reason, token_data, created_at, updated_at)
                        VALUES (%s, %s, %s, %s, 0, 1, %s, %s, %s, %s, %s)
                        ON CONFLICT (username) DO UPDATE SET
                            is_deleted = 1,
                            deleted_at = EXCLUDED.deleted_at,
                            delete_reason = EXCLUDED.delete_reason,
                            updated_at = EXCLUDED.updated_at
                        """,
                        (username, display_name or username, email, role_id, now, quarantine_reason, token_json, now, now),
                    )
                    conn.commit()
            self.log_audit_event(
                admin_username,
                "QUARANTINE_SUSPICIOUS_USER",
                "users",
                username,
                f"Quarantined suspicious username '{username}' directly into deleted users: {quarantine_reason}",
            )
            return False, f"Username rejected and quarantined in deleted users: {syntax_err}"

        with _lock:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT id, name FROM roles WHERE id = %s", (role_id,))
                role_row = cursor.fetchone()
                if not role_row:
                    return False, f"Role ID {role_id} does not exist."

                cursor.execute(
                    """
                    INSERT INTO users (username, display_name, email, role_id, is_active, is_deleted, token_data, created_at, updated_at)
                    VALUES (%s, %s, %s, %s, %s, 0, %s, %s, %s)
                    ON CONFLICT (username) DO UPDATE SET
                        display_name = EXCLUDED.display_name,
                        email = EXCLUDED.email,
                        role_id = EXCLUDED.role_id,
                        is_active = EXCLUDED.is_active,
                        is_deleted = 0,
                        deleted_at = NULL,
                        delete_reason = NULL,
                        token_data = COALESCE(EXCLUDED.token_data, users.token_data),
                        updated_at = EXCLUDED.updated_at
                    """,
                    (username, display_name, email, role_id, 1 if is_active else 0, token_json, now, now),
                )
                conn.commit()

        self.log_audit_event(
            admin_username,
            "UPSERT_USER",
            "users",
            username,
            f"Assigned role '{role_row['name']}' to '{username}' (active={is_active})",
        )
        return True, f"User '{username}' saved successfully."

    def delete_user(
        self,
        username: str,
        admin_username: str = "admin",
        permanent: bool = False,
        reason: str = "Deleted by administrator",
    ) -> Tuple[bool, str]:
        """
        Delete a user. If permanent=False, marks user as deleted (soft delete).
        If permanent=True, completely purges the user row and per-user overrides.
        """
        username = (username or "").strip()
        if not username:
            return False, "Username cannot be empty."

        with _lock:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT username, display_name FROM users WHERE username = %s", (username,))
                user_row = cursor.fetchone()
                if not user_row:
                    return False, f"User '{username}' not found."

                if permanent:
                    cursor.execute("DELETE FROM user_privileges WHERE username = %s", (username,))
                    cursor.execute("DELETE FROM users WHERE username = %s", (username,))
                    conn.commit()
                    self.log_audit_event(
                        admin_username,
                        "PERMANENT_DELETE_USER",
                        "users",
                        username,
                        f"Permanently purged user '{username}' from system",
                    )
                    return True, f"User '{username}' was permanently purged from the database."
                else:
                    now_iso = datetime.now(timezone.utc).isoformat()
                    cursor.execute(
                        """
                        UPDATE users SET 
                            is_deleted = 1,
                            deleted_at = %s::text,
                            delete_reason = %s::text
                        WHERE username = %s::text
                        """,
                        (now_iso, reason, username),
                    )
                    conn.commit()
                    self.log_audit_event(
                        admin_username,
                        "SOFT_DELETE_USER",
                        "users",
                        username,
                        f"Moved user '{username}' to removed/deleted users list (Reason: {reason})",
                    )
                    return True, f"User '{username}' removed and moved to deleted users."

    def restore_user(self, username: str, admin_username: str = "admin") -> Tuple[bool, str]:
        """Restore a previously deleted or quarantined user back to the active users list."""
        username = (username or "").strip()
        if not username:
            return False, "Username cannot be empty."

        is_valid, syntax_err = validate_username_syntax(username)
        if not is_valid:
            return False, f"Cannot restore user: {syntax_err}"

        with _lock:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT username FROM users WHERE username = %s", (username,))
                if not cursor.fetchone():
                    return False, f"User '{username}' not found."

                cursor.execute(
                    """
                    UPDATE users SET 
                        is_deleted = 0,
                        deleted_at = NULL,
                        delete_reason = NULL
                    WHERE username = %s::text
                    """,
                    (username,),
                )
                conn.commit()

        self.log_audit_event(
            admin_username,
            "RESTORE_USER",
            "users",
            username,
            f"Restored user '{username}' to active users directory",
        )
        return True, f"User '{username}' restored successfully to active list."

    def auto_register_or_update_user(
        self,
        username: str,
        token_payload: Optional[Dict[str, Any]] = None,
        default_role_name: str = "Default Role",
    ) -> Dict[str, Any]:
        """
        Ensure a user exists in the RBAC users directory with Default Role.
        Saves decoded SSO token claims into token_data.
        """
        username = (username or "").strip()
        if token_payload and isinstance(token_payload, dict):
            token_cfms = token_payload.get("cfmsId") or token_payload.get("cfms_id")
            if token_cfms and str(token_cfms).strip():
                username = str(token_cfms).strip()
        if not username or username.lower() in ("user", "undefined", "null"):
            username = "user"

        now = datetime.now(timezone.utc).isoformat()
        token_json = json.dumps(token_payload) if token_payload else None

        is_valid_syntax, syntax_err = validate_username_syntax(username)
        if not is_valid_syntax:
            quarantine_reason = "Suspicious username syntax not following common rules (potential SQL injection attempt)"
            with _lock:
                with self._get_connection() as conn:
                    cursor = conn.cursor()
                    cursor.execute("SELECT id FROM roles ORDER BY id ASC LIMIT 1")
                    r_row = cursor.fetchone()
                    default_role_id = r_row["id"] if r_row else 1
                    cursor.execute(
                        """
                        INSERT INTO users (username, display_name, email, role_id, is_active, is_deleted, deleted_at, delete_reason, token_data, created_at, updated_at)
                        VALUES (%s, %s, %s, %s, 0, 1, %s, %s, %s, %s, %s)
                        ON CONFLICT (username) DO UPDATE SET
                            is_deleted = 1,
                            deleted_at = EXCLUDED.deleted_at,
                            delete_reason = EXCLUDED.delete_reason,
                            token_data = COALESCE(EXCLUDED.token_data, users.token_data),
                            updated_at = EXCLUDED.updated_at
                        """,
                        (username, username, None, default_role_id, now, quarantine_reason, token_json, now, now),
                    )
                    conn.commit()
            self.log_audit_event(
                "system",
                "SECURITY_ALERT_USERNAME_QUARANTINED",
                "users",
                username,
                f"Quarantined suspicious username '{username}' directly into deleted users: {quarantine_reason}",
            )
            return self.get_user(username) or {"username": username, "is_deleted": 1, "delete_reason": quarantine_reason}

        display_name = username
        email = None
        if token_payload and isinstance(token_payload, dict):
            token_name = token_payload.get("name")
            if token_name and str(token_name).strip():
                display_name = str(token_name).strip()
            token_email = token_payload.get("email")
            if token_email and str(token_email).strip():
                email = str(token_email).strip()

        with _lock:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT id FROM roles WHERE name = %s", (default_role_name,))
                def_role = cursor.fetchone()
                if not def_role:
                    cursor.execute("SELECT id FROM roles WHERE name = 'Citizen Viewer'")
                    def_role = cursor.fetchone()
                if not def_role:
                    cursor.execute("SELECT id FROM roles ORDER BY id ASC LIMIT 1")
                    def_role = cursor.fetchone()
                default_role_id = def_role["id"] if def_role else 1

                cursor.execute("SELECT username, role_id, display_name, token_data, is_deleted FROM users WHERE username = %s", (username,))
                existing = cursor.fetchone()

                if not existing:
                    cursor.execute(
                        """
                        INSERT INTO users (username, display_name, email, role_id, is_active, is_deleted, token_data, created_at, updated_at)
                        VALUES (%s, %s, %s, %s, 1, 0, %s, %s, %s)
                        """,
                        (username, display_name, email, default_role_id, token_json, now, now),
                    )
                    conn.commit()
                    self.log_audit_event(
                        "system",
                        "AUTO_REGISTER_USER",
                        "users",
                        username,
                        f"Auto-registered new user '{username}' with default role '{default_role_name}'",
                    )
                else:
                    if token_json:
                        cursor.execute(
                            """
                            UPDATE users 
                            SET token_data = %s::text,
                                display_name = CASE WHEN %s::text != '' AND %s::text IS NOT NULL THEN %s::text ELSE display_name END,
                                email = CASE WHEN %s::text IS NOT NULL THEN %s::text ELSE email END,
                                updated_at = %s::text
                            WHERE username = %s::text
                            """,
                            (token_json, display_name, display_name, display_name, email, email, now, username),
                        )
                        conn.commit()

        return self.get_user(username) or {}

    def update_user_role(self, username: str, role_id: int, admin_username: str = "admin") -> Tuple[bool, str]:
        """Reassign an existing user to another role."""
        now = datetime.now(timezone.utc).isoformat()
        with _lock:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT name FROM roles WHERE id = %s", (role_id,))
                r_row = cursor.fetchone()
                if not r_row:
                    return False, "Role does not exist."

                cursor.execute(
                    "UPDATE users SET role_id = %s, updated_at = %s::text WHERE username = %s::text",
                    (role_id, now, username),
                )
                if cursor.rowcount == 0:
                    return False, f"User '{username}' not found."
                conn.commit()

        self.log_audit_event(
            admin_username,
            "ASSIGN_USER_ROLE",
            "users",
            username,
            f"Reassigned '{username}' to role '{r_row['name']}'",
        )
        return True, f"User '{username}' assigned to '{r_row['name']}'."

    def toggle_user_active(self, username: str, is_active: bool, admin_username: str = "admin") -> Tuple[bool, str]:
        """Activate or suspend a user account."""
        now = datetime.now(timezone.utc).isoformat()
        with _lock:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "UPDATE users SET is_active = %s, updated_at = %s::text WHERE username = %s::text",
                    (1 if is_active else 0, now, username),
                )
                if cursor.rowcount == 0:
                    return False, f"User '{username}' not found."
                conn.commit()

        action_desc = "ACTIVATE_USER" if is_active else "SUSPEND_USER"
        self.log_audit_event(
            admin_username,
            action_desc,
            "users",
            username,
            f"User '{username}' status set to {'Active' if is_active else 'Suspended'}",
        )
        return True, f"User '{username}' status updated."

    def get_user_privilege_overrides(self, username: str) -> Dict[str, bool]:
        """Fetch explicit per-user privilege overrides."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT privilege_key, is_enabled FROM user_privileges WHERE username = %s::text",
                (username,),
            )
            return {row["privilege_key"]: bool(row["is_enabled"]) for row in cursor.fetchall()}

    def set_user_privilege_override(
        self,
        username: str,
        privilege_key: str,
        is_enabled: Optional[bool],
        admin_username: str = "admin",
    ) -> Tuple[bool, str]:
        """
        Set or clear a per-user privilege override.
        If is_enabled is None: removes the override so the user inherits from role.
        """
        privilege_key = self._normalize_privilege_key(privilege_key)
        now = datetime.now(timezone.utc).isoformat()
        with _lock:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT username FROM users WHERE username = %s", (username,))
                if not cursor.fetchone():
                    self.auto_register_or_update_user(username)

                if is_enabled is None:
                    cursor.execute(
                        "DELETE FROM user_privileges WHERE username = %s::text AND privilege_key = %s::text",
                        (username, privilege_key),
                    )
                    action = "REMOVE_USER_PRIVILEGE_OVERRIDE"
                    detail = f"Cleared privilege override for '{privilege_key}' on user '{username}' (now inherits from role)"
                else:
                    cursor.execute(
                        """
                        INSERT INTO user_privileges (username, privilege_key, is_enabled, updated_at, updated_by)
                        VALUES (%s::text, %s::text, %s, %s::text, %s::text)
                        ON CONFLICT (username, privilege_key) DO UPDATE SET
                            is_enabled = EXCLUDED.is_enabled,
                            updated_at = EXCLUDED.updated_at,
                            updated_by = EXCLUDED.updated_by
                        """,
                        (username, privilege_key, 1 if is_enabled else 0, now, admin_username),
                    )
                    action = "SET_USER_PRIVILEGE_OVERRIDE"
                    detail = f"Set user '{username}' privilege override '{privilege_key}' to {is_enabled}"
                conn.commit()

        self.log_audit_event(
            admin_username,
            action,
            "user_privileges",
            f"{username}:{privilege_key}",
            detail,
        )
        return True, detail

    def toggle_user_privilege(
        self,
        username: str,
        privilege_key: str,
        is_enabled: Optional[bool],
        admin_username: str = "admin",
    ) -> Tuple[bool, str]:
        """Alias for set_user_privilege_override."""
        return self.set_user_privilege_override(username, privilege_key, is_enabled, admin_username)

    def sync_users_from_postgres(self, default_role_name: str = "Department Officer") -> int:
        """Scan sessions table in PostgreSQL and automatically register any new users into RBAC."""
        synced_count = 0
        try:
            from database.chat_history_pg import get_connection
            pg_conn = get_connection()
            with pg_conn.cursor() as cur:
                cur.execute("SELECT DISTINCT username FROM sessions WHERE username IS NOT NULL AND TRIM(username) != ''")
                session_users = [r[0].strip() for r in cur.fetchall() if r[0]]
            pg_conn.close()

            if not session_users:
                return 0

            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT id FROM roles WHERE name = %s::text", (default_role_name,))
                role_row = cursor.fetchone()
                default_role_id = role_row["id"] if role_row else 3

                now = datetime.now(timezone.utc).isoformat()
                for u in session_users:
                    cursor.execute("SELECT username FROM users WHERE username = %s::text", (u,))
                    if not cursor.fetchone():
                        is_valid_u, syntax_err = validate_username_syntax(u)
                        if not is_valid_u:
                            continue

                        cursor.execute(
                            """
                            INSERT INTO users (username, display_name, email, role_id, is_active, is_deleted, created_at, updated_at)
                            VALUES (%s, %s, %s, %s, 1, 0, %s, %s)
                            ON CONFLICT (username) DO NOTHING
                            """,
                            (u, u, None, default_role_id, now, now),
                        )
                        synced_count += 1
                conn.commit()
            return synced_count
        except Exception as e:
            logger.debug(f"[RBAC] Session user sync skipped: {e}")
            return 0

    def sync_users_from_chat_history(
        self, chat_history_db_path: Path, default_role_name: str = "Department Officer"
    ) -> int:
        """Scan sessions table in PostgreSQL or legacy chat history and register new users into RBAC."""
        synced_count = 0
        session_users = []
        try:
            if self._backend == "postgres":
                with self._get_connection() as conn:
                    cursor = conn.cursor()
                    cursor.execute("SELECT DISTINCT username FROM sessions WHERE username IS NOT NULL AND TRIM(username) != ''")
                    session_users = [r["username"].strip() for r in cursor.fetchall() if r.get("username")]
            elif sqlite3 is not None and chat_history_db_path.exists():
                h_conn = sqlite3.connect(str(chat_history_db_path))
                h_cursor = h_conn.cursor()
                h_cursor.execute("SELECT DISTINCT username FROM sessions WHERE username IS NOT NULL AND TRIM(username) != ''")
                session_users = [r[0].strip() for r in h_cursor.fetchall() if r[0]]
                h_conn.close()

            if not session_users:
                return 0

            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT id FROM roles WHERE name = %s::text", (default_role_name,))
                role_row = cursor.fetchone()
                default_role_id = role_row["id"] if role_row else 3

                now = datetime.now(timezone.utc).isoformat()
                for u in session_users:
                    cursor.execute("SELECT username FROM users WHERE username = %s::text", (u,))
                    if not cursor.fetchone():
                        is_valid_u, syntax_err = validate_username_syntax(u)
                        if not is_valid_u:
                            continue
                        cursor.execute(
                            """
                            INSERT INTO users (username, display_name, email, role_id, is_active, is_deleted, created_at, updated_at)
                            VALUES (%s, %s, %s, %s, 1, 0, %s, %s)
                            ON CONFLICT (username) DO NOTHING
                            """,
                            (u, u.capitalize(), None, default_role_id, now, now),
                        )
                        synced_count += 1
                conn.commit()

            if synced_count > 0:
                self.log_audit_event(
                    "system",
                    "SYNC_USERS_FROM_HISTORY",
                    "users",
                    f"{synced_count} users",
                    f"Auto-discovered and registered {synced_count} user(s) from chat history",
                )
        except Exception as e:
            logger.debug(f"[RBAC] Error syncing users from chat history: {e}")

        return synced_count

    # =========================================================================
    # Privilege Resolution Engine & SDUI Synchronization
    # =========================================================================

    def check_user_privilege(self, username: str, privilege_key: str) -> bool:
        """
        Evaluate if a user has access to a specific privilege.
        Hierarchy:
          1. Universal Control (Master Kill-Switch): If disabled universally, ALWAYS False.
          2. User active state: If user is suspended, ALWAYS False.
          3. Role active state: If role is suspended, ALWAYS False.
          4. User privilege override: If set in user_privileges, overrides role.
          5. Role privilege mapping: Returns mapped role value.
        """
        privilege_key = self._normalize_privilege_key(privilege_key)
        if not self.get_universal_status(privilege_key):
            return False

        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT 
                    u.is_active AS user_active,
                    r.is_active AS role_active,
                    up.is_enabled AS user_override_enabled,
                    rp.is_enabled AS role_priv_enabled
                FROM users u
                JOIN roles r ON r.id = u.role_id
                LEFT JOIN user_privileges up ON up.username = u.username AND up.privilege_key = %s::text
                LEFT JOIN role_privileges rp ON rp.role_id = r.id AND rp.privilege_key = %s::text
                WHERE u.username = %s::text
                """,
                (privilege_key, privilege_key, username),
            )
            row = cursor.fetchone()
            if not row:
                self.auto_register_or_update_user(username)
                cursor.execute(
                    """
                    SELECT 
                        u.is_active AS user_active,
                        r.is_active AS role_active,
                        up.is_enabled AS user_override_enabled,
                        rp.is_enabled AS role_priv_enabled
                    FROM users u
                    JOIN roles r ON r.id = u.role_id
                    LEFT JOIN user_privileges up ON up.username = u.username AND up.privilege_key = %s::text
                    LEFT JOIN role_privileges rp ON rp.role_id = r.id AND rp.privilege_key = %s::text
                    WHERE u.username = %s::text
                    """,
                    (privilege_key, privilege_key, username),
                )
                row = cursor.fetchone()
                if not row:
                    return False

            if not row["user_active"] or not row["role_active"]:
                return False

            if row["user_override_enabled"] is not None:
                return bool(row["user_override_enabled"])

            return bool(row["role_priv_enabled"])

    def get_user_effective_privileges(self, username: str) -> Dict[str, bool]:
        """Compute all effective privileges for a user across all core privileges."""
        return {priv["key"]: self.check_user_privilege(username, priv["key"]) for priv in CORE_PRIVILEGES}

    def get_user_sdui_config(self, username: str, token_payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """
        Construct the complete Server-Driven UI (SDUI) configuration payload
        strictly aligned with Frontend DEFAULT_SDUI_PRIVILEGES and chatbotApi.js.
        """
        username = (username or "").strip()
        if token_payload:
            token_cfms = (
                token_payload.get("cfmsId")
                or token_payload.get("cfms_id")
                or token_payload.get("cmfs_id")
                or token_payload.get("cmfsId")
                or token_payload.get("CFMSID")
                or token_payload.get("CFMS_ID")
            )
            if token_cfms and str(token_cfms).strip():
                username = str(token_cfms).strip()
        if not username or username.lower() in ("user", "undefined", "null"):
            username = "user"

        self.auto_register_or_update_user(username, token_payload=token_payload)

        user_info = self.get_user(username)
        effective = self.get_user_effective_privileges(username)
        universal_states = {p["privilege_key"]: bool(p["is_enabled"]) for p in self.get_universal_controls()}

        role_name = user_info["role_name"] if user_info else "Default Role"
        is_active = user_info["is_active"] if user_info else 1
        token_data_dict = user_info.get("token_props", {}) if user_info else {}
        cfms_val = (
            token_data_dict.get("cfmsId")
            or token_data_dict.get("cfms_id")
            or (username if username != "user" else "")
        )
        display_name_val = (
            token_data_dict.get("name")
            or (user_info.get("display_name") if user_info else "")
            or username
        )

        user_priv_overrides = user_info.get("privilege_overrides", {}) if user_info else {}
        is_devtools_override_allowed = user_priv_overrides.get("devtools_protection") == 0 or user_priv_overrides.get("devtools_protection") is False
        is_role_allowed = str(role_name).strip().lower() in ("super admin", "admin", "data analyst")
        dev_tools_protected = bool(effective.get("devtools_protection", True))
        if is_role_allowed or is_devtools_override_allowed:
            dev_tools_protected = False

        return {
            "status": "success",
            "username": username,
            "cfmsId": cfms_val,
            "cfms_id": cfms_val,
            "name": display_name_val,
            "display_name": display_name_val,
            "preferred_username": token_data_dict.get("preferred_username") or display_name_val or username,
            "department": token_data_dict.get("department") or token_data_dict.get("dept_id") or token_data_dict.get("deptId") or "",
            "dept_id": token_data_dict.get("dept_id") or token_data_dict.get("deptId") or "",
            "token_role": token_data_dict.get("role") or token_data_dict.get("userRole") or "",
            "role": role_name,
            "is_active": 1 if is_active else 0,
            "allowChatbotAccess": effective.get("allow_chatbot_access", True),
            "canAccessChatbot": effective.get("allow_chatbot_access", True),
            "showChatbot": effective.get("allow_chatbot_access", True),
            "isSchemaEnabled": effective.get("schema_layer", False),
            "showAboutSection": effective.get("about_section", False),
            "allowTableExport": effective.get("allow_download", False),
            "allowCsvExport": effective.get("allow_download", False),
            "allowExcelExport": effective.get("allow_download", False),
            "allowCopyTable": effective.get("allow_copy", False),
            "copyProtection": bool(effective.get("content_copy_protection", True)),
            "content_copy_protection": bool(effective.get("content_copy_protection", True)),
            "devToolsProtection": dev_tools_protected,
            "devtools_protection": dev_tools_protected,
            "allowDevTools": not dev_tools_protected,
            "allow_devtools": not dev_tools_protected,
            "piiAccess": effective.get("pii_access", False),
            "chatHistoryPageLimit": int(os.getenv("CHAT_HISTORY_PAGE_SIZE", "10")),
            "chatPageLimit": int(os.getenv("CHAT_HISTORY_PAGE_SIZE", "10")),
            "token_props": token_data_dict,
            "user_overrides": user_priv_overrides,
            "universal_overrides": universal_states,
        }

    # =========================================================================
    # Audit Logs & Overview Metrics
    # =========================================================================

    def log_audit_event(
        self,
        admin_username: str,
        action: str,
        target_type: str,
        target_id: Optional[str] = None,
        details: Optional[str] = None,
    ) -> None:
        """Record an administrative audit event."""
        now = datetime.now(timezone.utc).isoformat()
        try:
            with self._get_connection() as conn:
                conn.cursor().execute(
                    """
                    INSERT INTO audit_logs (timestamp, admin_username, action, target_type, target_id, details)
                    VALUES (%s::text, %s::text, %s::text, %s::text, %s::text, %s::text)
                    """,
                    (now, admin_username, action, target_type, target_id or "", details or ""),
                )
                conn.commit()
        except Exception as e:
            logger.debug(f"[RBAC Audit Error]: {e}")

    def get_audit_logs(self, limit: int = 100) -> List[Dict[str, Any]]:
        """Retrieve recent audit logs in descending chronological order."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT id, timestamp, admin_username, action, target_type, target_id, details
                FROM audit_logs
                ORDER BY id DESC
                LIMIT %s
                """,
                (limit,),
            )
            return [dict(row) for row in cursor.fetchall()]

    def get_dashboard_metrics(self) -> Dict[str, Any]:
        """Aggregate statistical metrics for the dashboard header cards."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) FROM users WHERE is_deleted = 0 OR is_deleted IS NULL")
            total_users = cursor.fetchone()[0]

            cursor.execute("SELECT COUNT(*) FROM users WHERE is_active = 1 AND (is_deleted = 0 OR is_deleted IS NULL)")
            active_users = cursor.fetchone()[0]

            cursor.execute("SELECT COUNT(*) FROM roles")
            total_roles = cursor.fetchone()[0]

            cursor.execute("SELECT COUNT(*) FROM universal_controls WHERE is_enabled = 1")
            active_universal = cursor.fetchone()[0]

            cursor.execute("SELECT COUNT(*) FROM universal_controls")
            total_universal = cursor.fetchone()[0]

            cursor.execute("SELECT COUNT(*) FROM audit_logs")
            total_audits = cursor.fetchone()[0]

            return {
                "total_users": total_users,
                "active_users": active_users,
                "total_roles": total_roles,
                "active_universal": active_universal,
                "total_universal": total_universal,
                "universal_all_green": (active_universal == total_universal),
                "total_audits": total_audits,
                "backend": self._backend,
            }


# Singleton Instance
rbac_manager = RBACManager()


def init_rbac_database(ensure_admin: bool = True) -> bool:
    """
    Idempotent check and provisioner for RBAC database.
    Checks if PostgreSQL/SQLite tables are available, creates them if not,
    migrates SQLite data if PostgreSQL is fresh, and verifies default admin/admin.
    """
    try:
        manager = RBACManager()
        if ensure_admin:
            manager.ensure_default_admin()
        logger.info(f"[RBAC] Database verified successfully using '{manager.backend}' backend.")
        return True
    except Exception as exc:
        logger.error(f"[RBAC] Database initialization failed: {exc}")
        return False
