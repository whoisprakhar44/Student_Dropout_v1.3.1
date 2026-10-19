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
| `action` | `string` | **Optional.** One of: `"ask"` (default), `"cancel"`, `"history"`, `"history_session"`, `"delete_session"`, `"clear_history"`, `"chart"`, `"sdui_config"`, `"schema_meta"`, `"canonical_schema"`. |
| `layer` | `string` | **Optional.** Conversation layer mode: `"curated"` (default), `"schema"`, `"schema_citizen360"`, or `"schema_pension"`. Scopes memory, prompt instructions, and session isolation. |
| `department` | `string` | **Optional.** Target department schema scope: `"ap_citizen360"` (default) or `"pension"`. Scopes schema RAG retrieval, few-shot retrieval, and conversation history memory. |
| `question` | `string` | **Required only for `"ask"` action.** The natural-language database question. |
| `request_id` | `string` | **Optional.** Custom identifier to track/cancel a running request. |
| `session_id` | `string` | **Optional.** Chat session ID for conversation memory (used in `"ask"`, `"history_session"`, and `"delete_session"`). |
| `thread_id` | `string` | **Optional.** Alias for `session_id`. |
| `chart_type` | `string` | **Required only for `"chart"` action.** Type of chart (e.g., `"bar"`, `"line"`, `"pie"`, `"scatter"`). |
| `data` | `list[dict]` | **Required only for `"chart"` action.** The JSON result array to plot. |

---

### 1. Action: `"ask"` (Default)

Executes a natural-language SQL query and returns a streaming response. Supports department scoping (`ap_citizen360` vs `pension`) and conversation layers (`curated` vs `schema`).

Request:
```json
{
  "action": "ask",
  "question": "How many active pension beneficiaries are in district Guntur?",
  "username": "test_user",
  "layer": "schema_pension",
  "department": "pension",
  "request_id": "req_12345",
  "session_id": "session_abc"
}
```

Response:
```json
{
  "sql": "SELECT COUNT(*) AS total_beneficiaries FROM dim_pension_beneficiary WHERE district_name = 'Guntur' AND status = 'Active'",
  "result": [
    {
      "total_beneficiaries": 24500
    }
  ],
  "username": "test_user"
}
```

#### Failures / Fallback Response
If SQL generation or execution fails, a `failed` status will be included in the results object rather than throwing an HTTP 500 error:
```json
{
  "sql": "",
  "result": [
    {
      "error": "The agent did not return an executed SQL query.",
      "status": "failed"
    }
  ],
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

Retrieves session summaries scoped to the provided username, optionally filtered by `layer` and `department`.

Request:
```json
{
  "action": "history",
  "username": "test_user",
  "layer": "schema_pension",
  "department": "pension"
}
```

Response:
```json
[
  {
    "id": "session_abc",
    "title": "How many active pension beneficiaries in Guntur?",
    "layer": "schema_pension",
    "department": "pension",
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
  "title": "How many active pension beneficiaries in Guntur?",
  "layer": "schema_pension",
  "department": "pension",
  "created_at": "2026-06-13T03:40:00.123456",
  "updated_at": "2026-06-13T03:41:30.987654",
  "messages": [
    {
      "id": "msg_001",
      "role": "user",
      "content": "How many active pension beneficiaries in Guntur?",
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

Clears session histories associated with a username. Supports optionally scoping deletion to a specific `layer` and/or `department`.

Request (clear all):
```json
{
  "action": "clear_history",
  "username": "test_user"
}
```

Request (clear specific department/layer):
```json
{
  "action": "clear_history",
  "username": "test_user",
  "layer": "schema_pension",
  "department": "pension"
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

### 7. Action: `"schema_meta"` (or `GET /api/schema/meta`)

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

### 8. Action: `"canonical_schema"` (or `GET /api/schema`)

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

#### User Identity & Token Verification Contract
- **Unique Username / User ID**: When verifying and decoding JWT tokens, the unique user identifier is strictly `cfmsId` (accepts `cfms_id`, `cmfs_id`, `cmfsId`, `CFMSID`). Other claims (such as `preferred_username`, `userId`, `sub`, etc.) are **not** used as the unique identifier.
- **Display Name**: Display name is strictly resolved from `name` (e.g. `"name": "Kishore"`).
- All chat history sessions, RBAC directory entries, and activity logs are mapped to the unique `cfmsId`.

Request (POST /ask with Bearer token or payload token):
```json
{
  "action": "sdui_config",
  "username": "10023456",
  "cfmsId": "10023456"
}
```

Or via direct HTTP GET:
```http
GET /api/sdui/config?cfmsId=10023456&username=10023456
Authorization: Bearer <SSO_JWT_TOKEN>
```

Response:
```json
{
  "status": "success",
  "username": "10023456",
  "cfmsId": "10023456",
  "cfms_id": "10023456",
  "name": "Kishore",
  "display_name": "Kishore",
  "role": "Citizen Viewer",
  "is_active": 1,
  "isSchemaEnabled": false,
  "showAboutSection": false,
  "allowTableExport": false,
  "allowCsvExport": false,
  "allowExcelExport": false,
  "allowCopyTable": false,
  "copyProtection": true,
  "devToolsProtection": true,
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
- `GET /api/admin/users`: List users with search and role filters.
- `POST /api/admin/users`: Create or update an end-user and assign role.
- `PUT /api/admin/users/{username}/role`: Assign/reassign role to a user.
- `POST /api/admin/users/{username}/toggle-active`: Activate or suspend user account.
- `POST /api/admin/users/sync`: Discover and register users from `database/chat_history.db`.
- `GET /api/admin/audit-logs`: Paginated administrative audit logs.
- `POST /api/admin/change-password`: Update admin credentials.

---

## 11. WebSocket Protocol (`/ws/chat` & `/ws`)

In addition to the multiplexed HTTP POST `/ask` endpoint, the backend provides a persistent, full-duplex WebSocket connection for real-time status streaming, live planner updates, and conversation memory.

### Connection Endpoints
- Local development: `ws://localhost:8000/ws/chat` (or `ws://localhost:8000/ws`)
- Production (SSL): `wss://<host>:8000/ws/chat`

### Client Action Payloads

#### `ws_ask`
Executes an NL-to-SQL query with live planner progress frames and session memory:
```json
{
  "action": "ws_ask",
  "question": "How many active pension beneficiaries are in district Guntur?",
  "username": "test_user",
  "layer": "schema_pension",
  "department": "pension",
  "session_id": "session_abc",
  "request_id": "req_12345"
}
```

Server Streams:
1. Status frames (`type: "status"`):
   - `step: "generating_sql"` (analyzing schema, intent, synthesizing SQL)
   - `step: "formatting"` (formatting result rows, summary)
2. Result frame (`type: "result"`):
   - Contains `sql`, `result`, `summary`, `timings`, and `username`.

#### `ws_history`
Lists user session summaries, filtered by `layer` and `department`:
```json
{
  "action": "ws_history",
  "username": "test_user",
  "layer": "schema_pension",
  "department": "pension"
}
```

#### `ws_history_session`
Retrieves complete message thread history for a session:
```json
{
  "action": "ws_history_session",
  "username": "test_user",
  "session_id": "session_abc"
}
```

#### `ws_clear_history`
Clears chat sessions, optionally scoped to a `layer` and `department`:
```json
{
  "action": "ws_clear_history",
  "username": "test_user",
  "layer": "schema_pension",
  "department": "pension"
}
```

---

## CORS

CORS is open for integration testing:
```text
allow_origins=["*"]
```

