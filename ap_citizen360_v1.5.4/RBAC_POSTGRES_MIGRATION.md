# AP Citizen 360 — RBAC PostgreSQL 16 Migration & Startup Guide

## 1. Overview & Motivation

In previous versions, Role-Based Access Control (RBAC), end users, universal kill-switches, and audit logs were persisted in a local SQLite file (`database/rbac.db`). During application code deployments, git pulls, or container rebuilds on Server 103, local file system updates were causing `rbac.db` to be overwritten or deleted, resulting in lost configuration, reset roles, and purged user directories.

To resolve this, the RBAC subsystem has been migrated to save centrally in **PostgreSQL 16** (`citizen360` database on Server 30), sharing the same reliable database infrastructure used by Chat History and Session Memory.

---

## 2. Key Changes Summary

| Component | File | Changes Made |
| :--- | :--- | :--- |
| **Environment** | `.env` | Added `USE_POSTGRES_FOR_RBAC=true` to lines 48–56 alongside PostgreSQL 16 settings. |
| **RBAC Manager** | `database/rbac_manager.py` | Migrated from SQLite-only queries to unified PostgreSQL/SQLite database adapter. Added automatic table detection, PostgreSQL DDL provisioning, sequence management, and automatic data migration from `rbac.db`. |
| **Application Startup** | `run.py` | Created production startup script that verifies/creates PostgreSQL tables, ensures default credentials (`admin`/`admin`), and starts the FastAPI server. |
| **Shell Scripts** | `run.sh`, `run.bat` | Cross-platform one-click launch scripts for Linux (RHEL) and Windows. |
| **Standalone Migration** | `database/migrate_rbac_to_postgres.py` | Standalone CLI utility to inspect, provision, and migrate data from SQLite to PostgreSQL. |
| **FastAPI Lifespan** | `app.py` | Added `init_rbac_database(ensure_admin=True)` in `lifespan(app)` to ensure tables and admin credentials are automatically verified on any uvicorn launch. |
| **Architecture Docs** | `RBAC_ARCHITECTURE.md` | Updated Section 7 to reflect PostgreSQL 16 schema, sequences, and fallback behavior. |

---

## 3. Environment Configuration (`.env`)

The PostgreSQL connection parameters under lines 48–56 are used for both Chat History and RBAC:

```env
# ── PostgreSQL 16 (Server 30 via Port 8000 router - RBAC, Chat History & Memory)
POSTGRES_HOST=10.96.172.30
POSTGRES_PORT=8000
POSTGRES_USER=prakhars
POSTGRES_PASSWORD=Welcome@123
POSTGRES_DB=citizen360
POSTGRES_ADMIN_DB=postgres
POSTGRES_URL=postgresql://prakhars:Welcome%40123@10.96.172.30:8000/citizen360
USE_POSTGRES_FOR_RBAC=true
```

- When `USE_POSTGRES_FOR_RBAC=true`, `RBACManager` connects to PostgreSQL on startup.
- If PostgreSQL is temporarily unreachable (e.g., local offline development without VPN access to Server 30), it gracefully falls back to `database/rbac.db` with a warning log, ensuring developers can test offline without application crashes.

---

## 4. PostgreSQL Relational Schema

Seven relational tables are managed in the `citizen360` database:

```sql
-- 1. Administrative Users (Dashboard Login)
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

-- 2. Universal Controls (Master Kill-Switches)
CREATE TABLE IF NOT EXISTS universal_controls (
    privilege_key VARCHAR(128) PRIMARY KEY,
    name VARCHAR(255) NOT NULL,
    category VARCHAR(128) NOT NULL,
    description TEXT,
    is_enabled INTEGER DEFAULT 1,
    updated_at TEXT NOT NULL,
    updated_by VARCHAR(255) DEFAULT 'admin'
);

-- 3. Defined System & Custom Roles
CREATE TABLE IF NOT EXISTS roles (
    id SERIAL PRIMARY KEY,
    name VARCHAR(255) UNIQUE NOT NULL,
    description TEXT,
    is_system INTEGER DEFAULT 0,
    is_active INTEGER DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 4. Role-to-Privilege Mappings
CREATE TABLE IF NOT EXISTS role_privileges (
    role_id INTEGER NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
    privilege_key VARCHAR(128) NOT NULL REFERENCES universal_controls(privilege_key) ON DELETE CASCADE,
    is_enabled INTEGER DEFAULT 1,
    PRIMARY KEY (role_id, privilege_key)
);

-- 5. End Users & SSO Directory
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

-- 6. Per-User Privilege Overrides
CREATE TABLE IF NOT EXISTS user_privileges (
    username VARCHAR(255) NOT NULL REFERENCES users(username) ON DELETE CASCADE,
    privilege_key VARCHAR(128) NOT NULL REFERENCES universal_controls(privilege_key) ON DELETE CASCADE,
    is_enabled INTEGER NOT NULL,
    updated_at TEXT NOT NULL,
    updated_by VARCHAR(255) DEFAULT 'admin',
    PRIMARY KEY (username, privilege_key)
);

-- 7. Administrative Audit Logs
CREATE TABLE IF NOT EXISTS audit_logs (
    id SERIAL PRIMARY KEY,
    timestamp TEXT NOT NULL,
    admin_username VARCHAR(255) NOT NULL,
    action VARCHAR(128) NOT NULL,
    target_type VARCHAR(128) NOT NULL,
    target_id TEXT,
    details TEXT
);

-- Optimized Performance Indexes
CREATE INDEX IF NOT EXISTS idx_users_role_id ON users(role_id);
CREATE INDEX IF NOT EXISTS idx_users_is_deleted ON users(is_deleted);
CREATE INDEX IF NOT EXISTS idx_audit_logs_timestamp ON audit_logs(timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_role_privileges_role_id ON role_privileges(role_id);
CREATE INDEX IF NOT EXISTS idx_user_privileges_username ON user_privileges(username);
```

---

## 5. Automatic Data Migration & Default Admin Setup

### Seamless SQLite to PostgreSQL Data Ingestion
When the application starts against PostgreSQL for the first time:
1. `RBACManager._init_db()` checks if the `roles` table is empty.
2. If empty and `database/rbac.db` exists, it automatically migrates all rows from SQLite into PostgreSQL (`admin_users`, `universal_controls`, `roles`, `role_privileges`, `users`, `user_privileges`, `audit_logs`).
3. Resynchronizes primary key serial sequences (`roles_id_seq`, `admin_users_id_seq`, `audit_logs_id_seq`).

### Default Dashboard Access
On every startup:
- The system checks for the presence of the `admin` user.
- If missing, it creates `admin` with password `admin`, role `admin`, and `is_active = 1`.
- If present, it verifies password hash and active state, ensuring dashboard login (`admin`/`admin`) is always accessible at `/admin/login`.

---

## 6. How to Run & Verify

### Standard Production Launch
```bash
python run.py
```
*(On Linux: `bash run.sh` | On Windows: `run.bat`)*

Sample output on startup:
```text
======================================================================
AP CITIZEN 360 & COMMUNITY 360 -- APPLICATION STARTUP
======================================================================

[1/3] Checking & Provisioning RBAC Database Tables...
======================================================================
  * Storage Backend in Use:      POSTGRES
  * PostgreSQL Connection:       10.96.172.30:8000/citizen360 (Active)
  * Verified RBAC Tables:        admin_users, universal_controls, roles,
                                 role_privileges, users, user_privileges, audit_logs
  * Active Users in Directory:   20 / 20
  * Configured System Roles:     5
  * Master Universal Controls:   7 / 8 enabled
  * Default Dashboard User:      username='admin', password='admin' [VERIFIED & ACTIVE]

[2/3] Checking Chat History PostgreSQL Database...
======================================================================
  * Chat History Tables:         sessions, messages [VERIFIED & ACTIVE]

[3/3] Starting AP Citizen 360 FastAPI Server on 0.0.0.0:8000...
======================================================================
  * Citizen 360 Web UI:          http://localhost:8000/
  * RBAC Admin Dashboard:        http://localhost:8000/admin/dashboard
  * Admin Login:                 http://localhost:8000/admin/login (admin / admin)
  * API Health Check:            http://localhost:8000/health
======================================================================
```

### Table Check Only (No Web Server Launch)
To verify database connectivity and provision tables without starting Uvicorn:
```bash
python run.py --check-only
```

### Standalone Migration Utility
To manually run or re-sync data from SQLite `rbac.db` into PostgreSQL:
```bash
python database/migrate_rbac_to_postgres.py
```

