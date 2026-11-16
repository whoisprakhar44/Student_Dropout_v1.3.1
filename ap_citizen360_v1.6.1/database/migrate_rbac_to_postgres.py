#!/usr/bin/env python3
"""
AP Citizen 360 -- SQLite to PostgreSQL RBAC Migration Utility
============================================================
Connects to SQLite database/rbac.db and migrates all existing:
  1. admin_users
  2. universal_controls
  3. roles
  4. role_privileges
  5. users
  6. user_privileges
  7. audit_logs
into the central PostgreSQL 16 database (citizen360) on Server 30.
"""

import os
import sys
try:
    import sqlite3
except (ImportError, Exception):
    sqlite3 = None
from pathlib import Path
from dotenv import load_dotenv

APP_DIR = Path(__file__).resolve().parent.parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

# Load .env
env_file = APP_DIR / ".env"
if env_file.exists():
    load_dotenv(env_file)

from database.rbac_manager import (
    POSTGRES_HOST,
    POSTGRES_PORT,
    POSTGRES_USER,
    POSTGRES_PASSWORD,
    POSTGRES_DB,
    POSTGRES_ADMIN_DB,
    POSTGRES_URL,
    RBAC_DB_PATH,
    PSYCOPG_AVAILABLE,
)

if PSYCOPG_AVAILABLE:
    import psycopg
else:
    print("[ERROR] psycopg driver is required. Run: pip install psycopg[binary]")
    sys.exit(1)


def migrate():
    print("=" * 70)
    print("RBAC Migration: SQLite (rbac.db) -> PostgreSQL 16 (citizen360)")
    print("=" * 70)

    if not RBAC_DB_PATH.exists():
        print(f"[ERROR] SQLite file {RBAC_DB_PATH} not found.")
        sys.exit(1)

    print(f"Source SQLite DB:      {RBAC_DB_PATH}")
    print(f"Target PostgreSQL:     {POSTGRES_HOST}:{POSTGRES_PORT}/{POSTGRES_DB}")

    # 1. Connect to PostgreSQL
    try:
        pg_conn = psycopg.connect(POSTGRES_URL, connect_timeout=5)
        print("[OK] Connected to PostgreSQL successfully!")
    except Exception as e:
        print(f"[ERROR] Failed to connect to PostgreSQL at {POSTGRES_URL}: {e}")
        print("Note: Ensure you are on the internal network or VPN that has access to 10.96.172.30:8000.")
        sys.exit(1)

    if sqlite3 is None:
        print("[ERROR] SQLite is not available in this environment. Cannot read SQLite source.")
        sys.exit(1)

    s_conn = sqlite3.connect(str(RBAC_DB_PATH))
    s_conn.row_factory = sqlite3.Row
    s_cur = s_conn.cursor()

    with pg_conn.cursor() as cur:
        # Create Tables in PostgreSQL
        print("\n[1/3] Ensuring RBAC tables exist in PostgreSQL...")
        cur.execute("""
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
        """)
        pg_conn.commit()

        # 2. Transfer Data
        print("\n[2/3] Copying data records...")

        # admin_users
        s_cur.execute("SELECT id, username, password_hash, full_name, role, is_active, created_at, last_login FROM admin_users")
        admin_rows = s_cur.fetchall()
        for r in admin_rows:
            cur.execute(
                """
                INSERT INTO admin_users (id, username, password_hash, full_name, role, is_active, created_at, last_login)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (username) DO UPDATE SET
                    password_hash = EXCLUDED.password_hash,
                    is_active = EXCLUDED.is_active
                """,
                (r["id"], r["username"], r["password_hash"], r["full_name"], r["role"], r["is_active"], r["created_at"], r["last_login"]),
            )
        print(f"  * admin_users:         {len(admin_rows)} rows migrated")

        # universal_controls
        s_cur.execute("SELECT privilege_key, name, category, description, is_enabled, updated_at, updated_by FROM universal_controls")
        uc_rows = s_cur.fetchall()
        for r in uc_rows:
            cur.execute(
                """
                INSERT INTO universal_controls (privilege_key, name, category, description, is_enabled, updated_at, updated_by)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (privilege_key) DO UPDATE SET
                    is_enabled = EXCLUDED.is_enabled,
                    updated_at = EXCLUDED.updated_at
                """,
                (r["privilege_key"], r["name"], r["category"], r["description"], r["is_enabled"], r["updated_at"], r["updated_by"]),
            )
        print(f"  * universal_controls:   {len(uc_rows)} rows migrated")

        # roles
        s_cur.execute("SELECT id, name, description, is_system, is_active, created_at, updated_at FROM roles")
        role_rows = s_cur.fetchall()
        for r in role_rows:
            cur.execute(
                """
                INSERT INTO roles (id, name, description, is_system, is_active, created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (id) DO UPDATE SET
                    description = EXCLUDED.description,
                    is_active = EXCLUDED.is_active,
                    updated_at = EXCLUDED.updated_at
                """,
                (r["id"], r["name"], r["description"], r["is_system"], r["is_active"], r["created_at"], r["updated_at"]),
            )
        print(f"  * roles:                {len(role_rows)} rows migrated")

        # role_privileges
        s_cur.execute("SELECT role_id, privilege_key, is_enabled FROM role_privileges")
        rp_rows = s_cur.fetchall()
        for r in rp_rows:
            cur.execute(
                """
                INSERT INTO role_privileges (role_id, privilege_key, is_enabled)
                VALUES (%s, %s, %s)
                ON CONFLICT (role_id, privilege_key) DO UPDATE SET is_enabled = EXCLUDED.is_enabled
                """,
                (r["role_id"], r["privilege_key"], r["is_enabled"]),
            )
        print(f"  * role_privileges:     {len(rp_rows)} rows migrated")

        # users
        s_cur.execute("PRAGMA table_info(users)")
        cols = {c["name"] for c in s_cur.fetchall()}
        if "is_deleted" in cols and "token_data" in cols:
            s_cur.execute("SELECT username, display_name, email, role_id, is_active, token_data, is_deleted, deleted_at, delete_reason, created_at, updated_at FROM users")
            user_rows = s_cur.fetchall()
            for r in user_rows:
                cur.execute(
                    """
                    INSERT INTO users (username, display_name, email, role_id, is_active, token_data, is_deleted, deleted_at, delete_reason, created_at, updated_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (username) DO UPDATE SET
                        display_name = EXCLUDED.display_name,
                        role_id = EXCLUDED.role_id,
                        is_active = EXCLUDED.is_active,
                        token_data = COALESCE(EXCLUDED.token_data, users.token_data),
                        updated_at = EXCLUDED.updated_at
                    """,
                    (r["username"], r["display_name"], r["email"], r["role_id"], r["is_active"], r["token_data"], r["is_deleted"], r["deleted_at"], r["delete_reason"], r["created_at"], r["updated_at"]),
                )
        else:
            s_cur.execute("SELECT username, display_name, email, role_id, is_active, created_at, updated_at FROM users")
            user_rows = s_cur.fetchall()
            for r in user_rows:
                cur.execute(
                    """
                    INSERT INTO users (username, display_name, email, role_id, is_active, is_deleted, created_at, updated_at)
                    VALUES (%s, %s, %s, %s, %s, 0, %s, %s)
                    ON CONFLICT (username) DO NOTHING
                    """,
                    (r["username"], r["display_name"], r["email"], r["role_id"], r["is_active"], r["created_at"], r["updated_at"]),
                )
        print(f"  * users:                {len(user_rows)} rows migrated")

        # user_privileges
        s_cur.execute("SELECT username, privilege_key, is_enabled, updated_at, updated_by FROM user_privileges")
        up_rows = s_cur.fetchall()
        for r in up_rows:
            cur.execute(
                """
                INSERT INTO user_privileges (username, privilege_key, is_enabled, updated_at, updated_by)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (username, privilege_key) DO UPDATE SET is_enabled = EXCLUDED.is_enabled
                """,
                (r["username"], r["privilege_key"], r["is_enabled"], r["updated_at"], r["updated_by"]),
            )
        print(f"  * user_privileges:      {len(up_rows)} rows migrated")

        # audit_logs
        s_cur.execute("SELECT id, timestamp, admin_username, action, target_type, target_id, details FROM audit_logs")
        log_rows = s_cur.fetchall()
        for r in log_rows:
            cur.execute(
                """
                INSERT INTO audit_logs (id, timestamp, admin_username, action, target_type, target_id, details)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (id) DO NOTHING
                """,
                (r["id"], r["timestamp"], r["admin_username"], r["action"], r["target_type"], r["target_id"], r["details"]),
            )
        print(f"  * audit_logs:           {len(log_rows)} rows migrated")

        # 3. Synchronize auto-increment sequences
        print("\n[3/3] Synchronizing primary key sequences...")
        cur.execute("SELECT setval(pg_get_serial_sequence('roles', 'id'), COALESCE((SELECT MAX(id) FROM roles), 1));")
        cur.execute("SELECT setval(pg_get_serial_sequence('admin_users', 'id'), COALESCE((SELECT MAX(id) FROM admin_users), 1));")
        cur.execute("SELECT setval(pg_get_serial_sequence('audit_logs', 'id'), COALESCE((SELECT MAX(id) FROM audit_logs), 1));")
        pg_conn.commit()
        print("  * Sequences synchronized successfully.")

    s_conn.close()
    pg_conn.close()

    print("\n" + "=" * 70)
    print("[SUCCESS] Migration to PostgreSQL Completed Successfully!")
    print("=" * 70)


if __name__ == "__main__":
    migrate()
