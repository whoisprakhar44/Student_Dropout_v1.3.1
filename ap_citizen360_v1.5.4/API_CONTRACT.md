# API Contract

This project exposes one API server for a separately hosted frontend.

## Base URL

Local development:

```text
http://localhost:8000
```

Remote testing from Bruno or another server:

```text
http://<server-host>:8000
```

Interactive docs:

```http
GET /docs
```

## Endpoints

Only the following endpoints are supported.

### Health

```http
GET /health
```

Returns service status and Ollama model availability.

### Ask (Unified Endpoint)

```http
POST /ask
Content-Type: application/json
```

All interactions (executing NL-to-SQL queries, canceling queries, listing history, deleting sessions, and clearing history) are multiplexed through the `/ask` endpoint using the `action` field.

#### Fields

| Field | Type | Description |
| :--- | :--- | :--- |
| `username` | `string` | **Required.** Scopes all operations. |
| `action` | `string` | **Optional.** One of: `"ask"` (default), `"queue_status"`, `"job_status"`, `"cancel"`, `"history"`, `"history_session"`, `"delete_session"`, `"clear_history"`, `"suggestions"`, `"suggestions_meta"`, `"chart"`, `"speech_to_text"`, `"sdui_config"`. |
| `question` | `string` | **Required only for `"ask"` action.** The natural-language database question. Enqueued in Valkey FIFO queue for parallel worker execution. |
| `request_id` | `string` | **Optional.** Custom identifier to track/cancel a running or queued request. |
| `session_id` | `string` | **Optional.** Chat session ID for conversation memory (used in `"ask"`, `"history_session"`, and `"delete_session"`). |
| `thread_id` | `string` | **Optional.** Alias for `session_id`. |
| `chart_type` | `string` | **Required only for `"chart"` action.** Type of chart (e.g., `"bar"`, `"line"`, `"pie"`, `"scatter"`). |
| `data` | `list[dict]` | **Required only for `"chart"` action.** The JSON result array to plot. |

---

### 1. Action: `"ask"` (Default)

Executes a natural-language SQL query and returns a streaming response.

Request:
```json
{
  "action": "ask",
  "question": "How many students are in the database?",
  "username": "test_user",
  "request_id": "req_12345",
  "session_id": "session_abc"
}
```

Response:
```json
{
  "sql": "SELECT COUNT(*) AS total_students FROM citizen_student",
  "result": [
    {
      "total_students": 1000
    }
  ],
  "username": "test_user"
}
```

#### Failures / Fallback Response
If SQL generation or execution fails, a `failed` status with a sanitized, user-friendly error sentence will be included in the results object rather than exposing raw engine stack traces or throwing an HTTP 500 error:
```json
{
  "sql": "",
  "result": [
    {
      "error": "The requested information or attributes could not be located in the current database schema. Please try rephrasing your question or specifying different criteria.",
      "status": "failed"
    }
  ],
  "summary": "The requested information or attributes could not be located in the current database schema. Please try rephrasing your question or specifying different criteria.",
  "username": "test_user"
}
```

---

### 2. Action: `"cancel"`

Cancels an active running query matching the provided `request_id`.

Request:
```json
{
  "action": "cancel",
  "username": "test_user",
  "request_id": "req_12345"
}
```

Response (if active):
```json
{
  "status": "success",
  "message": "Request req_12345 cancellation signal sent."
}
```

Response (if not found or completed):
```json
{
  "status": "not_found",
  "message": "Request req_12345 is not active or has already completed."
}
```

---

### 3. Action: `"history"`

Retrieves all session summaries (titles and creation/update times only) scoped to the provided username.

Request:
```json
{
  "action": "history",
  "username": "test_user"
}
```

Response:
```json
[
  {
    "id": "session_abc",
    "title": "How many students are in the database?",
    "created_at": "2026-06-13T03:40:00.123456",
    "updated_at": "2026-06-13T03:41:30.987654"
  }
]
```

---

### 3b. Action: `"history_session"`

Retrieves the full message context and history details for a specific session ID scoped to a username.

Request:
```json
{
  "action": "history_session",
  "username": "test_user",
  "session_id": "session_abc"
}
```

Response:
```json
{
  "id": "session_abc",
  "title": "How many students are in the database?",
  "created_at": "2026-06-13T03:40:00.123456",
  "updated_at": "2026-06-13T03:41:30.987654",
  "messages": [
    {
      "id": "msg_001",
      "role": "user",
      "content": "How many students are in the database?",
      "sql": null,
      "result": null,
      "created_at": "2026-06-13T03:40:00.123456"
    },
    {
      "id": "msg_002",
      "role": "assistant",
      "content": "There are **1,000** total students in the database.",
      "sql": "SELECT COUNT(*) AS total_students FROM citizen_student",
      "result": [
        {
          "total_students": 1000
        }
      ],
      "created_at": "2026-06-13T03:40:05.654321"
    }
  ]
}
```

---

### 4. Action: `"delete_session"`

Deletes a specific session history thread for a username.

Request:
```json
{
  "action": "delete_session",
  "username": "test_user",
  "session_id": "session_abc"
}
```

Response:
```json
{
  "status": "success",
  "message": "Session deleted successfully"
}
```

---

### 5. Action: `"clear_history"`

Clears all session histories associated with a username.

Request:
```json
{
  "action": "clear_history",
  "username": "test_user"
}
```

Response:
```json
{
  "status": "success",
  "message": "All sessions deleted successfully"
}
```

## 6. Action: `"chart"`

Generates an SVG chart from the provided data using Vega-Lite. 
The backend automatically determines the optimal X and Y axes using a fast LLM call.

Request:
```json
{
  "action": "chart",
  "username": "test_user",
  "chart_type": "bar",
  "data": [
    {"district_name": "Srikakulam", "total_students": 500},
    {"district_name": "Visakhapatnam", "total_students": 1200}
  ]
}
```

Response:
```json
{
  "status": "success",
  "svg": "<svg xmlns=\"http://www.w3.org/2000/svg\" ...></svg>"
}
```

---

## 7. Action: `"queue_status"`

Retrieves live metrics of the Valkey FIFO queue and parallel consumer workers.

Request:
```json
{
  "action": "queue_status",
  "username": "test_user"
}
```

Response:
```json
{
  "status": "healthy",
  "backend": "valkey",
  "concurrency_limit": 3,
  "active_workers": 1,
  "queued_jobs": 0,
  "total_enqueued": 42,
  "total_completed": 40,
  "total_failed": 2,
  "total_cancelled": 0,
  "recent_jobs": [
    {
      "job_id": "req_12345",
      "username": "test_user",
      "question": "How many students are in the database?",
      "status": "completed",
      "enqueued_at": "2026-09-02T10:15:00.123456",
      "total_time": 2.45,
      "worker_id": "worker-1"
    }
  ],
  "timestamp": "2026-09-02T10:15:05.123456"
}
```

---

## 8. Action: `"job_status"`

Checks the real-time execution status of a specific job by `request_id`.

Request:
```json
{
  "action": "job_status",
  "username": "test_user",
  "request_id": "req_12345"
}
```

Response:
```json
{
  "job_id": "req_12345",
  "question": "How many students are in the database?",
  "username": "test_user",
  "session_id": "session_abc",
  "status": "completed",
  "enqueued_at": "2026-09-02T10:15:00.123456",
  "started_at": "2026-09-02T10:15:00.150000",
  "completed_at": "2026-09-02T10:15:02.600000",
  "worker_id": "worker-1",
  "gen_time": 1.20,
  "exec_time": 0.15,
  "total_time": 2.45,
  "wait_time": 0.02,
  "result": {
    "sql": "SELECT COUNT(*) FROM citizen_student",
    "result": [{"COUNT(*)": 1000}],
    "username": "test_user"
  },
  "error": null
}
```

---

## 9. Action: `"schema_meta"` (or `GET /api/schema/meta`)

Retrieves the latest canonical schema version and table counts to verify cache freshness before fetching full definitions.

Request:
```json
{
  "action": "schema_meta",
  "username": "test_user"
}
```

Response:
```json
{
  "status": "success",
  "version": "3.0.0",
  "database_name": "ap_citizen360",
  "table_count": 46,
  "total_field_count": 605,
  "groups_count": 20,
  "effective_date": "2026-08-13",
  "updated_at": "2026-08-13"
}
```

---

## 10. Action: `"canonical_schema"` (or `GET /api/schema`)

Retrieves the sanitized, non-confidential AP Citizen 360° canonical data model reference with all domain groups, tables, descriptions, primary keys, and column field types.

Request:
```json
{
  "action": "canonical_schema",
  "username": "test_user"
}
```

Response:
```json
{
  "title": "AP Citizen 360° Canonical Data Model",
  "description": "Comprehensive canonical data model reference for the AP Citizen 360° platform. Every field carries a plain-language description of what it holds and how it is used.",
  "version": "3.0.0",
  "effectiveDate": "2026-08-13",
  "databaseName": "ap_citizen360",
  "tableCount": 46,
  "totalFieldCount": 605,
  "groups": [
    "GEOGRAPHY",
    "PERSON / HOUSEHOLD / IDENTITY",
    "EMPLOYMENT / OCCUPATION",
    "EDUCATION"
  ],
  "tables": {
    "dim_state": {
      "group": "GEOGRAPHY",
      "tableType": "dimension",
      "primaryKey": "state_id",
      "partitionedBy": null,
      "description": "One row per state per effective-dated period...",
      "fieldCount": 24,
      "fields": {
        "state_id": { "type": "STRING", "description": "Canonical state code, e.g. 'ap'." },
        "population": { "type": "BIGINT", "description": "Total state population." }
      }
    }
  }
}
```

---

### 9. Action: `"sdui_config"` (or `GET /api/sdui/config`)

Retrieves the effective Role-Based Access Control (RBAC) and Server-Driven UI (SDUI) governance flags for a given user. Checks user assignment, role privileges, and universal master kill-switch status.

Request (POST /ask):
```json
{
  "action": "sdui_config",
  "username": "analyst"
}
```

Or via direct HTTP GET:
```http
GET /api/sdui/config?username=analyst
```

Response:
```json
{
  "status": "success",
  "username": "analyst",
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

### 10. RBAC Administration & Control Center Dashboard (`/dashboard`)

A dedicated administrative interface and REST API for system administrators to manage roles, privileges, universal kill-switches, and user directory.

#### Web Views
- `GET /dashboard`: Main Control Center (Dark/Light theme, 4 tabs: Universal Controls, Roles Matrix, Users Directory, Audit Logs). Requires authentication.
- `GET /dashboard/login`: Admin Login Card.
- `POST /dashboard/login`: Authenticate admin (`username`, `password`), returns JWT and sets `admin_access_token` HttpOnly cookie. Default: `admin` / `admin`.
- `GET /dashboard/logout`: Clears session cookie and redirects to login.

#### Protected Admin REST APIs (Bearer Token or `admin_access_token` cookie)
- `GET /api/admin/overview`: Summary metrics (user counts, role counts, kill-switch status, audit count).
- `GET /api/admin/universal`: List all 6 universal master controls.
- `POST /api/admin/universal/toggle`: Global kill-switch toggle (`privilege_key`, `is_enabled`).
- `GET /api/admin/roles`: List all system and custom roles with their privilege matrix.
- `POST /api/admin/roles`: Create a new custom role.
- `PUT /api/admin/roles/{role_id}`: Edit role name, description, and privilege assignments.
- `DELETE /api/admin/roles/{role_id}`: Delete custom role.
- `POST /api/admin/roles/{role_id}/toggle-privilege`: Toggle a single privilege within a role.
- `GET /api/admin/users`: List active users with search and role filters.
- `POST /api/admin/users`: Create or update an end-user and assign role.
- `PUT /api/admin/users/{username}/role`: Assign/reassign role to a user.
- `POST /api/admin/users/{username}/toggle-active`: Activate or suspend user account.
- `DELETE /api/admin/users/{username}`: Soft-delete user and move them to the removed/deleted list at the bottom.
- `POST /api/admin/users/{username}/restore`: Restore a previously removed or quarantined user to the active list.
- `DELETE /api/admin/users/{username}?permanent=true`: Permanently purge a user and their overrides from the database.
- `GET /api/admin/users/deleted`: List removed and security-quarantined users with deletion timestamp and reason.
- `POST /api/admin/users/sync`: Discover and register users from `database/chat_history.db`.
- `GET /api/admin/audit-logs`: Paginated administrative audit logs.
- `POST /api/admin/change-password`: Update admin credentials.

---

## 11. Enterprise CORS & Security

CORS is strictly environment-driven with zero hardcoded code fallbacks:

```text
ALLOW_PROD_DOMAINS=true
ALLOW_UAT_DOMAINS=true
PROD_DOMAINS=https://data.ap.gov.in,http://data.ap.gov.in
UAT_DOMAINS=https://uat-data.ap.gov.in,http://uat-data.ap.gov.in,http://localhost:3000,http://127.0.0.1:3000
CORS_ALLOWED_ORIGINS=
```

- **Production Domains**: When `ALLOW_PROD_DOMAINS=true`, only origins configured in `PROD_DOMAINS` are allowed.
- **UAT & Testing Domains**: When `ALLOW_UAT_DOMAINS=true`, origins in `UAT_DOMAINS` and LAN IPs (`localhost`, `127.0.0.1`, `10.*`, `192.168.*`, `172.16-31.*`) via regex are permitted.
- **Strict Lockdown**: Wildcard `*` origins are completely disallowed when CORS tier restrictions are active.

---

## 12. JWT Authentication & Cryptographic Verification

All protected API endpoints require a valid JWT Bearer token: `Authorization: Bearer <token>`.

1. **Header Algorithm Extraction**: The algorithm is extracted strictly from the token header (`alg`). If missing, empty, or `"none"`, the request is immediately rejected with HTTP 401. Multi-algorithm brute-forcing is prohibited.
2. **Issuer & Client Secrets Matching**: `ALLOWED_ISSUERS` and `CLIENT_SECRETS` are matched 1-to-1 by index on split and trim.
3. **Cryptographic Signature Verification**: Validated using `verify_jwt_signature()` only when a secret key is configured for that issuer. If empty, signature check is safely skipped while checking token structure and user claims.
4. **Token Expiration**: Checked via `check_token_expiration()`. Configurable via `ALLOW_EXPIRED_TOKENS` (set to `true` for testing/sandbox environments, `false` for production enforcement).
5. **Username Sanitization & SQL Injection Protection**: Usernames must satisfy standard alphanumeric rules (`3-64` chars). Non-conforming or SQL injection syntax attempts are automatically quarantined directly into the deleted users list with a security flag.



