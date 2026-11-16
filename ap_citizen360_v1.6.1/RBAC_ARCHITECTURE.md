# Role-Based Access Control (RBAC) & SDUI Governance Architecture
## AP Citizen 360 NL2SQL Intelligence Platform

> **Version:** 1.5.2 & 1.5.4  
> **Status:** Production Architecture & Specification  
> **Scope:** Enterprise Security, Role-Based Access Control, Universal Master Controls, Server-Driven UI (SDUI) Synchronization, and Dual-Layer API Enforcement.

---

## 1. Executive Summary & Goals

The AP Citizen 360 NL2SQL platform provides natural language access to 38+ tables of government data across citizen identity, welfare schemes, land, property, health, and education. To prevent unauthorized data exposure, control schema visibility, and govern analytical capabilities, this document defines the **Role-Based Access Control (RBAC)** architecture and **Server-Driven UI (SDUI)** contract.

### Core Objectives
1. **Universal Controls (Master Kill-Switch)**: Provide global toggles that allow administrators to instantly enable or disable any feature system-wide in an emergency or during maintenance. When a feature is disabled universally, no user or role can access it, regardless of their individual permissions.
2. **Role & Privilege Hierarchy**: Enable fine-grained role creation with modular privilege bundles, allowing granular privilege toggling, editing, and deletion.
3. **User Management & Role Assignment**: Assign roles to end-users with real-time status control (Active vs. Suspended), with automatic user discovery from chat history sessions.
4. **Dual-Layer Enforcement**:
   - **SDUI Layer**: Broadcasts real-time privilege states to the frontend widget to dynamically show/hide buttons, switch layers, toggle copy protection, and activate devtools guards.
   - **API Enforcement Layer**: Validates user and role privileges directly inside API endpoints (`/ask`, `/api/schema`, `/api/schema/meta`, and WebSocket `/ws/chat`), rejecting unauthorized actions even if the frontend UI is bypassed or manipulated.
5. **Admin Dashboard**: A secure, high-density, dark-first administration portal (`/dashboard`) rendered via Python templates, authenticated using JWT tokens with bcrypt password verification, styled with the official AP Citizen 360 navy and gold design system.

---

## 2. Privilege Matrix & Definitions

The system governs **6 Core Privileges** across the application:

| Privilege Key | Display Name | Category | Description | Default Universal State |
|---|---|---|---|:---:|
| `schema_layer` | Schema Layer Access | Data Access | Controls access to switch between Curated and Schema Chat mode and query underlying schema tables. | **Enabled** (`1`) |
| `about_section` | About & Canonical Reference | Documentation | Controls visibility and API access to canonical schema metadata, entity definitions, and data dictionary. | **Enabled** (`1`) |
| `allow_download` | Data Export (CSV & Excel) | Data Export | Allows downloading query results and data tables as CSV or Excel (.xlsx) files. | **Enabled** (`1`) |
| `allow_copy` | Copy Results & SQL | Clipboard | Allows users to copy tabular data, SQL statements, and AI answers to their clipboard. | **Enabled** (`1`) |
| `content_copy_protection` | Content Protection | Security Guard | Enforces frontend selection blocking, right-click context menu lock, and text copy suppression. | **Enabled** (`1`) |
| `devtools_protection` | DevTools Guard | Security Guard | Detects and blocks browser developer console shortcuts (`F12`, `Ctrl+Shift+I`, `Ctrl+U`). | **Enabled** (`1`) |

---

## 3. Hierarchy & Permission Evaluation Engine

Permission evaluation follows a strict **fail-safe hierarchical pipeline**:

```
                  ┌─────────────────────────────────────┐
                  │    Incoming Request / SDUI Fetch    │
                  │        (username, privilege)        │
                  └──────────────────┬──────────────────┘
                                     │
                                     ▼
                  ┌─────────────────────────────────────┐
                  │   1. Universal Control Active?      │
                  │      (Global Master Kill-Switch)    │
                  └──────────┬──────────────────────────┘
                             │
                     No ─────┴───── Yes
                     │              │
                     ▼              ▼
           ┌────────────────┐ ┌─────────────────────────────────────┐
           │ DENIED / FALSE │ │      2. User Exists & Active?       │
           └────────────────┘ └──────────────┬──────────────────────┘
                                             │
                                     No ─────┴───── Yes
                                     │              │
                                     ▼              ▼
                           ┌────────────────┐ ┌─────────────────────────────────────┐
                           │ DENIED / FALSE │ │      3. Role Exists & Active?       │
                           └────────────────┘ └──────────────┬──────────────────────┘
                                                             │
                                                     No ─────┴───── Yes
                                                     │              │
                                                     ▼              ▼
                                           ┌────────────────┐ ┌─────────────────────────────────────┐
                                           │ DENIED / FALSE │ │ 4. Role Has Privilege Enabled?      │
                                           └────────────────┘ └──────────────┬──────────────────────┘
                                                                             │
                                                                     No ─────┴───── Yes
                                                                     │              │
                                                                     ▼              ▼
                                                           ┌────────────────┐ ┌───────────────────┐
                                                           │ DENIED / FALSE │ │  GRANTED / TRUE   │
                                                           └────────────────┘ └───────────────────┘
```

### Mathematical Formulation
For any user $U$, role $R = \text{Role}(U)$, and privilege $P$:

$$\text{EffectivePrivilege}(U, P) = \text{UniversalControl}(P) \land \text{IsActive}(U) \land \text{IsActive}(R) \land \text{RolePrivilege}(R, P)$$

> [!IMPORTANT]
> If $\text{UniversalControl}(P) = \text{False}$, then $\text{EffectivePrivilege}(U, P) = \text{False}$ **under all circumstances**, even for Super Admins. This guarantees immediate incident containment across production.

---

## 4. Default Seeded Roles

The database is pre-seeded with 4 standard roles:

| Role Name | System Role | Schema Layer | About Section | Allow Download | Allow Copy | Content Protection | DevTools Protection | Intended Audience |
|---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|---|
| **Super Admin** | Yes (Locked) |  Yes |  Yes |  Yes |  Yes | ❌ No | ❌ No | Lead Data Engineers & DBAs |
| **Data Analyst** | No |  Yes |  Yes |  Yes |  Yes | ❌ No | ❌ No | Analytics & BI teams |
| **Department Officer** | No | ❌ No |  Yes |  Yes |  Yes |  Yes |  Yes | Secretariat & District Officers |
| **Citizen Viewer** | No | ❌ No | ❌ No | ❌ No | ❌ No |  Yes |  Yes | Public or unauthenticated users |

---

## 5. Server-Driven UI (SDUI) Contract

The frontend chat widget queries SDUI settings upon initialization:
- **HTTP**: `POST /ask` with `action: "sdui_config"` or `GET /api/sdui/config?username=...`
- **WebSocket**: Action frame `ws_sdui_config`

### JSON Response Payload
```json
{
  "status": "success",
  "username": "analyst_john",
  "role": "Data Analyst",
  "is_active": true,
  "isSchemaEnabled": true,
  "showAboutSection": true,
  "allowTableExport": true,
  "allowCsvExport": true,
  "allowExcelExport": true,
  "allowCopyTable": true,
  "copyProtection": false,
  "devToolsProtection": false,
  "universal_overrides": {
    "schema_layer": true,
    "about_section": true,
    "allow_download": true,
    "allow_copy": true,
    "content_copy_protection": true,
    "devtools_protection": true
  }
}
```

---

## 6. Backend API-Level Enforcement

In addition to frontend SDUI rendering restrictions, the backend strictly intercepts and enforces privilege checks:

1. **User Active Check**:
   - If a user or their assigned role is suspended/inactive, all `/ask` requests and `/ws/chat` messages are immediately rejected with `403 Forbidden` (`status: "forbidden"`).
2. **Schema Layer Enforcement**:
   - If a user sends a query with `layer: "schema"` or requests schema table DDLs while `schema_layer` is disabled, the agent rejects query execution and returns:
     ```json
     {
       "sql": "",
       "result": [{ "error": "Access Denied: Schema layer querying is restricted for your role.", "status": "forbidden" }],
       "summary": "I cannot query the schema layer because your account or role does not have permission.",
       "username": "citizen_user"
     }
     ```
3. **About Section & Canonical Schema Enforcement**:
   - Endpoints `GET /api/schema`, `GET /api/schema/meta`, and `/ask` actions `schema`, `canonical_schema`, `schema_meta`, `about_schema`, `about_meta` check `EffectivePrivilege(username, 'about_section')`.
   - If restricted, returns `403 Forbidden` with `"Access Denied: Canonical Schema and About documentation is restricted."`
4. **Data Export & Download Enforcement**:
   - If `allow_download` is restricted, any export action is rejected on the API level.

---

## 7. Database Architecture (PostgreSQL 16 & SQLite Fallback)

RBAC tables and permissions are persisted centrally in **PostgreSQL 16** (`citizen360` database) via the Server 30 port 8000 multiplexer proxy. This ensures all administrative users, universal switches, configured roles, per-user overrides, and audit trails remain permanently preserved across code deployments and application updates.

For offline local development where Server 30 is unreachable, the system automatically falls back to `database/rbac.db` (SQLite with WAL mode).

### PostgreSQL Relational Schema

```sql
-- Admin Users for Dashboard Login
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

-- Universal Controls (Master Kill-Switch)
CREATE TABLE IF NOT EXISTS universal_controls (
    privilege_key VARCHAR(128) PRIMARY KEY,
    name VARCHAR(255) NOT NULL,
    category VARCHAR(128) NOT NULL,
    description TEXT,
    is_enabled INTEGER DEFAULT 1,
    updated_at TEXT NOT NULL,
    updated_by VARCHAR(255) DEFAULT 'admin'
);

-- Defined Roles
CREATE TABLE IF NOT EXISTS roles (
    id SERIAL PRIMARY KEY,
    name VARCHAR(255) UNIQUE NOT NULL,
    description TEXT,
    is_system INTEGER DEFAULT 0,
    is_active INTEGER DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- Role Privileges Mapping
CREATE TABLE IF NOT EXISTS role_privileges (
    role_id INTEGER NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
    privilege_key VARCHAR(128) NOT NULL REFERENCES universal_controls(privilege_key) ON DELETE CASCADE,
    is_enabled INTEGER DEFAULT 1,
    PRIMARY KEY (role_id, privilege_key)
);

-- End Users & Role Assignments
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

-- Per-User Privilege Overrides
CREATE TABLE IF NOT EXISTS user_privileges (
    username VARCHAR(255) NOT NULL REFERENCES users(username) ON DELETE CASCADE,
    privilege_key VARCHAR(128) NOT NULL REFERENCES universal_controls(privilege_key) ON DELETE CASCADE,
    is_enabled INTEGER NOT NULL,
    updated_at TEXT NOT NULL,
    updated_by VARCHAR(255) DEFAULT 'admin',
    PRIMARY KEY (username, privilege_key)
);

-- Administrative Audit Logs
CREATE TABLE IF NOT EXISTS audit_logs (
    id SERIAL PRIMARY KEY,
    timestamp TEXT NOT NULL,
    admin_username VARCHAR(255) NOT NULL,
    action VARCHAR(128) NOT NULL,
    target_type VARCHAR(128) NOT NULL,
    target_id TEXT,
    details TEXT
);
    action TEXT NOT NULL,
    target_type TEXT NOT NULL,
    target_id TEXT,
    details TEXT
);
```

---

## 8. Admin Security & Authentication

- **Initial Admin Credentials**: Username: `admin`, Password: `admin` (pre-hashed with `bcrypt`).
- **Session Security**: Authenticated sessions issue an `admin_access_token` signed with `HS256` and stored in an `HttpOnly`, `SameSite=Lax` cookie with an expiration of 24 hours.
- **Protected Paths**: All `/dashboard` routes (except `/dashboard/login`) and all `/api/admin/*` endpoints strictly require a valid JWT token.
- **Audit Trail**: Every administrative action (toggling a universal control, creating/editing a role, reassigning a user, deleting a role) is immutably logged into `audit_logs`.

---

## 9. Visual Design System

The Admin Dashboard is built upon the **AP Citizen 360 Official Design Language** and adheres to the `frontend-dashboard` skill guidelines:
- **Dark Mode Palette**: Deep Navy background (`#09090b` / `#0b0f19`), Surface Card (`#111827`), Dark Border (`#1f2937`), Accent Navy (`#0b2545`), Gold Accent (`#d97706`), Gold Glow (`#f59e0b`), Emerald Success (`#15803d`).
- **Light Mode Palette**: Canvas (`#f8fafc`), Card (`#ffffff`), Border (`#cbd5e1`), Primary text (`#0f172a`), Muted text (`#475569`).
- **Zero-Dependency Architecture**: Embedded SVGs, modern Vanilla CSS variables, and native JavaScript for instantaneous rendering and complete offline functionality on enterprise RHEL/CentOS intranet servers.

---

## 10. Reverse Proxy & Subpath Deployment Architecture (`APP_SUBPATH`)

When deployed behind enterprise reverse proxies (such as NGINX, Traefik, HAProxy, AWS ALB, or Kubernetes Ingress) where subpath rewriting/routing is configured:

```
External User Request:   https://domain.com/some_path/dashboard
Reverse Proxy Mapping:   http://localhost:8001/dashboard  (proxied to local port)
```

### 10.1 The Subpath Routing Problem
When the application is mapped to a subpath like `/some_path/`:
1. **Server Redirects**: Standard FastAPI redirects like `RedirectResponse(url="/dashboard/login?next=/dashboard")` instruct the browser to navigate to `https://domain.com/dashboard/login`, stripping the reverse-proxy `/some_path/` prefix and resulting in 404 Not Found errors or infinite login loops.
2. **Client Fetch Calls**: Hardcoded frontend calls like `fetch('/api/admin/roles')` or `fetch('/dashboard/login')` hit the domain root `https://domain.com/api/...`, bypassing the proxy route.
3. **Form Submissions**: Hardcoded `<form action="/dashboard/login">` bypasses the subpath prefix on submission.

### 10.2 Dual-Layer Adaptive Solution

The platform implements a comprehensive dual-layer subpath adaptation architecture:

```
┌────────────────────────────────────────────────────────────────────────┐
│                        Incoming HTTP Request                           │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │
         ┌──────────────────────────┴──────────────────────────┐
         ▼                                                     ▼
┌─────────────────────────────────┐           ┌──────────────────────────────────┐
│  1. Server-Side Normalization   │           │ 2. Template Injection & Client   │
│  - APP_SUBPATH / BASE_PATH env  │           │    Autonomous Detection          │
│  - X-Forwarded-Prefix fallback  │           │ - window.__BASE_PATH__ injected  │
│  - FastAPI root_path configured │           │ - Dynamic fallback from pathname │
│  - RedirectResponse rewritten   │           │ - All fetch & form URLs prefixed │
└─────────────────────────────────┘           └──────────────────────────────────┘
```

1. **Server-Side Subpath Normalization (`get_base_path`)**:
   - Reads environment variables `APP_SUBPATH`, `BASE_PATH`, `ROOT_PATH`, or `SUBPATH`.
   - If not set in `.env`, automatically inspects the standard `X-Forwarded-Prefix` HTTP header and ASGI `root_path`.
   - Guarantees normalized format: `/some_path` (leading slash, no trailing slash, or `""` for root).
   - FastAPI is initialized with `root_path=get_base_path()`.
   - All server-side redirects dynamically prepend `base_path`:
     - `RedirectResponse(url=f"{base_path}/dashboard/login?next={base_path}/dashboard", status_code=302)`
     - `RedirectResponse(url=f"{base_path}/dashboard", status_code=302)`
     - `RedirectResponse(url=f"{base_path}/dashboard/login", status_code=302)`

2. **Template Injection (`render_template_with_base_path`)**:
   - Replaces all `{{BASE_PATH}}` tokens in HTML templates.
   - Automatically injects `<script>window.__BASE_PATH__ = '{base_path}';</script>` into the `<head>` of all rendered pages (`dashboard.html`, `dashboard_login.html`, `index.html`, `logs.html`, `logs_login.html`).

3. **Autonomous Client-Side Resolution (`getBasePath`)**:
   - Every template implements `getBasePath()`:
     ```javascript
     const getBasePath = () => {
       if (typeof window.__BASE_PATH__ === 'string') {
         return window.__BASE_PATH__.replace(/\/+$/, '');
       }
       const pathname = window.location.pathname;
       const idx = pathname.indexOf('/dashboard');
       if (idx > 0) {
         return pathname.substring(0, idx).replace(/\/+$/, '');
       }
       return '';
     };
     const BASE_PATH = getBasePath();
     ```
   - All AJAX/Fetch calls, form submissions, and redirects prepend `${BASE_PATH}`:
     - `fetch(`${BASE_PATH}/api/admin/overview`)`
     - `fetch(`${BASE_PATH}/dashboard/login`)`
     - `fetch(`${BASE_PATH}/ask`, ...)`
     - `<form id="loginForm" method="POST" action="">` (empty action posts to current URL preserving subpath)
     - `window.location.href = `${BASE_PATH}/dashboard/login``

---

## 11. Enterprise CORS & Environment-Driven Domain Isolation

To secure enterprise deployments and strictly prevent unauthorized cross-origin requests, CORS origins and regex patterns are managed purely through environment variables in `.env` with zero hardcoded code fallbacks:

```text
ALLOW_PROD_DOMAINS=true
ALLOW_UAT_DOMAINS=true
PROD_DOMAINS=https://data.ap.gov.in,http://data.ap.gov.in
UAT_DOMAINS=https://uat-data.ap.gov.in,http://uat-data.ap.gov.in,http://localhost:3000,http://127.0.0.1:3000
CORS_ALLOWED_ORIGINS=
```

### 11.1 Security Guarantees
- **Tier-Specific Whitelisting**: Production (`data.ap.gov.in`) and UAT/Testing (`uat-data.ap.gov.in`, `localhost:3000`, `127.0.0.1:3000`) domains are independently toggled via boolean flags.
- **Local Network Dynamic Matching**: When `ALLOW_UAT_DOMAINS=true`, a strict regex pattern dynamically matches local developer ports and enterprise private IP subnets (`10.0.0.0/8`, `192.168.0.0/16`, `172.16.0.0/12`) without permitting external unauthorized domains.
- **No Wildcard Fallbacks**: The wildcard origin `*` is strictly disallowed when CORS restrictions are active.

---

## 12. Cryptographic JWT Verification & Algorithm Header Enforcement

Token verification enforces cryptographic integrity before any request reaches application handlers or the LLM agent:

### 12.1 Header Algorithm Enforcement (`alg`)
- The algorithm is extracted strictly from the JWT header (`jwt.get_unverified_header(token)["alg"]`).
- **No Brute-Forcing**: The server does NOT iterate through or brute-force candidate algorithms. Only the specific algorithm declared in the header is passed to `jwt.decode(..., algorithms=[alg])`.
- **Immediate Rejection**: Tokens missing `alg`, tokens with an empty `alg`, or tokens using the insecure `"none"` algorithm are immediately rejected with HTTP 401.

### 12.2 Issuer & Secret Key Index Matching
- `ALLOWED_ISSUERS` and `CLIENT_SECRETS` are parsed from `.env` as comma-separated lists and matched 1-to-1 by index on split and trim.
- **Empty Secret Support**: If an issuer has an empty string in `CLIENT_SECRETS` (e.g. `CLIENT_SECRETS=,,,`), cryptographic signature verification is skipped for that issuer, while structure and claim validation remain active. If a secret key is present, signature verification is strictly enforced.

### 12.3 Expiry Verification (`ALLOW_EXPIRED_TOKENS`)
- The `exp` claim is validated against current epoch time via `check_token_expiration()`.
- Controlled via `ALLOW_EXPIRED_TOKENS` in `.env`:
  - `false` (Production): Expired tokens are rejected with HTTP 401.
  - `true` (Testing/Sandbox): Allows expired tokens with an audit log warning for dev convenience.

---

## 13. Username Sanitization & SQL Injection Quarantine Protection

To protect the RBAC database against injection attacks originating from untrusted client inputs or compromised identity providers:

### 13.1 Username Validation Rules
The function `validate_username_syntax(username)` enforces:
- Length between 3 and 64 characters.
- Permitted characters: alphanumeric (`a-z`, `A-Z`, `0-9`), underscores (`_`), hyphens (`-`), dots (`.`), and `@`.
- Blocked patterns: SQL control characters (`'`, `"`, `;`, `--`, `/*`, `*/`), SQL keywords (`SELECT`, `INSERT`, `UPDATE`, `DELETE`, `DROP`, `UNION`, `EXEC`, `XP_`), and script tags (`<script>`).

### 13.2 Automatic Security Quarantine
If an incoming request, auto-registration, or chat history sync detects a non-compliant or suspicious username:
1. The user is **NOT** inserted into the active users directory.
2. The user is stored directly in the database with `is_deleted = 1` and `delete_reason = "Suspicious username syntax not following common rules (potential SQL injection attempt)"`.
3. An audit event `QUARANTINE_SUSPICIOUS_USER` is permanently logged.
4. Quarantined accounts are displayed in the bottom Deleted/Quarantined section of `/dashboard` with an explicit danger badge and alert icon.

---

## 14. User Lifecycle Management & High-Density UI Enhancements

The administrative dashboard (`/dashboard`) provides complete user lifecycle governance:

### 14.1 User Lifecycle Operations
- **Soft Deletion (`DELETE /api/admin/users/{username}`)**: Removes user from the active directory and sets `is_deleted = 1`. Quarantines the user to the bottom list.
- **Restoration (`POST /api/admin/users/{username}/restore`)**: Re-activates a deleted or quarantined user back into active directory (`is_deleted = 0`).
- **Permanent Purge (`DELETE /api/admin/users/{username}?permanent=true`)**: Completely purges the user and their associated privilege overrides from the database.
- **Deleted Users Feed (`GET /api/admin/users/deleted`)**: Returns list of all removed and quarantined accounts with deletion timestamp and reason.

### 14.2 High-Density Table Scrolling
- Both Roles Matrix and Users Directory tables are wrapped inside `.table-scroll-wrapper` containers.
- Supports smooth horizontal and vertical scrolling (`max-height: 520px`) with custom slim scrollbars.
- `th` headers are styled with `position: sticky; top: 0; z-index: 10` so column headers remain visible during extensive scrolling.
- A dedicated "Removed / Deleted Users & Security Quarantine" panel at the bottom provides complete visibility into quarantined injection attempts and deleted user history without cluttering the active user directory.

