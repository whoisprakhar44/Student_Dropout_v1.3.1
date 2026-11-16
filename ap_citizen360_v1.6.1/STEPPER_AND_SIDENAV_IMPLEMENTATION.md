# Citizen 360 Admin Dashboard: All Queries Stepper UI & Expanding Side Navigation

## Executive Overview
This document details the architecture, design, and implementation of the **All User Queries Stepper UI** and **Expanding Side Navigation** implemented in `ap_citizen360_v1.5.4`.

The feature enables administrators to:
1. Navigate between **Universal Controls**, **Roles & Privileges Matrix**, **Users Directory**, **Query Cache**, **Live System Logs**, **Audit Trail Logs**, and **All User Queries** via an expanding side navigation bar (compact 68px icon-only by default, expanding to 260px on hover with full labels and subtitles).
2. Inspect queries received from every user in real-time.
3. Review user prompts, generated SQL, row counts, execution durations, and full responses.
4. Inspect deep, internal stage-by-stage execution paths using an interactive **Stepper UI** where **each query dynamically contains $N$ execution nodes** reflecting the exact graph path taken.
5. Review detailed **Internal Engine Decisions** for every node (e.g. why a cache hit or miss occurred, which routing branch was chosen, intent classification confidence, and SQL verification status).
6. Expand and inspect raw JSON inputs and outputs for any stage.
7. Distinguish historical turns with clear notice banners (*"Detailed multi-node execution step traces were not recorded for this past query. Real-time step recording has now been activated for all subsequent queries."*) while recording full multi-step traces for all new queries.

---

## 1. Architectural Changes

### 1.1 State Schema Enhancement (`my_agent/utils/state.py`)
Added an accumulator field `trace_steps` to `AgentState` using Python's `operator.add` so that graph nodes seamlessly append their execution details to the state without overwriting prior node records:

```python
class AgentState(TypedDict):
    # Existing fields...
    trace_steps: NotRequired[Annotated[List[Dict[str, Any]], operator.add]]
```

### 1.2 Graph Node Tracing Wrappers (`my_agent/agent.py`)
All LangGraph nodes are wrapped with latency tracking and decision logging:
- `valkey_cache_check_node`: Evaluates exact match in Valkey and cosine similarity in Milvus. If Cache Hit is turned off, logs candidate distances and decisions.
- `intent_node`: Classifies query intent (statistical query, citizen 360 lookup, general guidance) and evaluates fast-path criteria.
- `initialize_node`: Resolves database schema layer, user role, and session metadata.
- `llm_node`: Synthesizes Postgres SQL with deep reasoning prompts and measures generation duration.
- `verify_node`: Verifies SQL safety, syntax, table access permissions, and read-only constraints.
- `doc_search_node`: Semantic retrieval over knowledge base embeddings.
- `synthesize_node`: Formats executive summary and chart visualization parameters.
- `greeting_node`: Handles conversational pleasantries and guidance.
- `deterministic_search_node`: Fast regex/pattern matching for canonical queries.
- `eval_fast_path_node`: Evaluates and executes deterministic shortcuts.
- `summarization_node`: Condenses conversation history for long-running sessions.
- `wrapped_tool_node`: Executes database queries against Postgres/SQLite with execution timing.

Each node produces a structured trace item:
```json
{
  "step_num": 1,
  "node": "valkey_cache_check_node",
  "title": "Query Cache Inspection",
  "duration_ms": 14,
  "status": "miss",
  "decision": "Checked Valkey exact match and Milvus semantic distance. Nearest distance 0.42 > 0.15 threshold. Routed to LLM synthesis.",
  "inputs": { "prompt": "..." },
  "outputs": { "cache_hit": false }
}
```

### 1.3 Database Storage & Persistence (`database/chat_history_pg.py`)
- Added `trace_steps TEXT`, `timings TEXT`, and `status TEXT DEFAULT 'completed'` columns to `messages` in both PostgreSQL and SQLite.
- Transparent SQLite fallback: Added `_last_pg_fail_time` with a 30-second cache window to avoid 3-second network timeouts when developing locally without direct Postgres connectivity.
- Implemented admin query extraction routines:
  - `list_all_users_with_query_stats()`: Returns distinct users, query counts, and timestamps.
  - `get_user_queries_history(username, limit=150)`: Returns user queries with parsed `trace_steps` JSON arrays, execution timings, and historical indicators.
  - `get_queries_overview_stats()`: Aggregates total queries, distinct users, recorded traces, and success rate.

### 1.4 API Endpoints (`app.py`)
Added dedicated admin REST endpoints:
- `GET /api/admin/queries/stats`: Returns system-wide query statistics.
- `GET /api/admin/queries/users`: Returns all users who have issued queries with turn counts.
- `GET /api/admin/queries/user/{username}`: Returns complete query history and traces for a specific user.
- `GET /api/admin/queries/detail/{session_id}`: Returns single-turn deep trace metadata.
- `GET /api/admin/logs?limit=300&level=ALL`: Returns live server log entries with level filtering.

---

## 2. Frontend & UI Implementation (`templates/dashboard.html`)

### 2.1 Expanding Side Navigation
- **Normal State**: Compact 68px width displaying icon-only navigation buttons with rounded indicators and high-contrast SVGs.
- **Hover State**: Expands smoothly to 260px with `transition: width 0.28s cubic-bezier(0.4, 0, 0.2, 1)`, revealing category title and descriptive subtitle.
- **Nav Buttons**:
  - `All User Queries` (`queries`): Stepper & Trace Flow
  - `Universal Controls` (`universal`): Master Kill-Switch
  - `Roles & Privileges` (`roles`): RBAC Matrix
  - `Users Directory` (`users`): SDUI Overrides
  - `Query Cache` (`cache`): Valkey & Milvus Hit Switch
  - `Live System Logs` (`logs`): Console & Execution Trace
  - `Audit Trail Logs` (`audits`): Security Action Log

### 2.2 Split-Column Workspace Layout
- **Left Column**: Users directory list with real-time text filter (`#qUserSearchInput`), user role badges, and turn counts.
- **Middle Sub-Column**: Queries/prompts list for the selected user with search filter (`#qPromptSearchInput`), execution timestamps, latency badges, and historical indicators.
- **Right Sub-Column**:
  - **Prompt Card**: Full prompt text, copy button, session ID, layer, department, execution timestamp, and total latency.
  - **Executive Summary & SQL Card**: Natural language response, formatted SQL query with syntax styling, copy SQL button, row count, and generation vs. execution timings.
  - **Dynamic Stepper Flow**:
    - For new queries with recorded traces: Dynamic timeline showing $N$ nodes in exact order of execution.
    - For historical queries: Displays the yellow information banner explaining that step recording is active for all new queries, alongside canonical architectural stages.
    - Each node contains step index pill, title, node name, duration pill, status badge, rich decision narrative box, and collapsible drawer with formatted JSON inputs and outputs.
    - Header controls include an **"Expand All / Collapse All"** button.

### 2.3 Live System Logs Console
- Terminal-styled window (`.logs-console-window`) with monospace font and dark blue background.
- Color-coded badges for `[INFO]`, `[WARNING]`, and `[ERROR]`.
- Toolbar with level filters (`ALL`, `INFO`, `WARNING`, `ERROR`), real-time search filter, auto-scroll toggle, pause/resume, clear console, and export to text file.

---

## 3. Verification & Testing

1. **Python Compilation**:
   ```powershell
   python -m py_compile ap_citizen360_v1.5.4/app.py ap_citizen360_v1.5.4/my_agent/agent.py ap_citizen360_v1.5.4/database/chat_history_pg.py
   ```
   *Result*: Code compiles cleanly with zero syntax or import errors.

2. **Persistence Test**:
   - Saved a synthetic multi-node query turn with 5 distinct nodes into `save_chat_turn`.
   - Retrieved through `get_user_queries_history` and verified that `trace_steps` was parsed into a 5-item list with correct decisions, inputs, outputs, and latencies.
   - Verified that `get_queries_overview_stats` accurately incremented recorded trace counts.
   - Cleaned up test records from local database.

3. **Frontend Integration**:
   - `dashboard.html` loaded cleanly with verified DOM IDs (`tab-queries`, `tab-logs`, `qUsersList`, `qPromptsList`, `stepperTimeline`, `logsConsoleWindow`).
   - Synchronized `switchTab(target)` connects top tab bar and side navigation bar.

4. **Upstream Commit Synchronization**:
   - Merged commit `52db5100bb1e2c88a20959870dd08c0f46c5a743` (*"feat: add support for vllm and openai embedding models and handle empty embeddings in valkey cache"*) cleanly into `main` via fast-forward merge.
   - All custom Stepper UI, Side Navigation, and Tracing enhancements remain fully preserved on top of `52db510`.

5. **PostgreSQL Parameter Type Inference Fixes (`::text` Casting)**:
   - Fixed PostgreSQL indeterminate data type errors where parameter `$3` (e.g. in `CASE WHEN ... AND $3 IS NOT NULL` and `WHERE u.username = $3`) could not resolve type context.
   - Explicitly cast string parameters with `%s::text` across `rbac_manager.py` (`auto_register_or_update_user`, `check_user_privilege`, `update_user_role`, `toggle_user_active`, `get_users` LIKE search, `user_privileges`) and `chat_history_pg.py`.
   - Enhanced `SQLiteCursorWrapper` with `_convert_sql` to transparently strip PostgreSQL `::\w+` type annotations (`re.sub(r"::\w+", "", sql)`), ensuring dual PostgreSQL 16 and SQLite engine compatibility without SQL syntax errors.

---

## 4. Modular Multi-Page Dashboard Architecture

To maintain high maintainability and code modularity, the monolithic `dashboard.html` template has been decomposed into dedicated partials and client-side modules under `templates/dashboard/`:

### 4.1 Modular File Structure
```
ap_citizen360_v1.5.4/templates/dashboard/
├── layout.html           # Main HTML shell, global CSS, layout skeleton
├── sidebar.html          # Expanding side navigation
├── navbar.html           # Top navigation bar & theme toggle
├── metrics.html          # Overview status cards (Users, Roles, Audits, Universal)
├── tabs_bar.html         # Top navigation tabs bar
├── modals.html           # Modals (Role create/edit, Add user, Password, Claims, Overrides)
├── pages/                # Individual page & tab views
│   ├── queries.html      # Stepper UI, User Directory & Multi-Node Inspector
│   ├── universal.html    # Universal Master Controls & Kill-Switches
│   ├── roles.html        # Roles & Privileges Matrix
│   ├── users.html        # Users Directory & SDUI Overrides
│   ├── cache.html        # Query Cache Governance & Operations
│   ├── logs.html         # Live System Runtime Logs Console
│   └── audits.html       # Security Audit Trail Logs
└── js/                   # Modular client-side controllers
    ├── core.js           # Base path, theme, modals, toast, router & URL sync
    ├── queries.js        # Queries directory, prompt inspector, dynamic N-nodes stepper
    ├── universal.js      # Universal master controls loader & switch toggles
    ├── roles.js          # Roles matrix loader, role CRUD operations
    ├── users.js          # Users directory, SSO claim inspector, SDUI overrides
    ├── cache.js          # Cache hit toggle, backup, import, clear operations
    ├── logs.js           # Live system logs console, polling, filtering, export
    ├── audits.js         # Audit trail event stream & CSV export
    └── init.js           # Bootstrap lifecycle & initial action dispatcher
```

### 4.2 Multi-Page Endpoints & Deep-Linking (`app.py`)
Administrators can navigate directly via subpaths or query parameters:
- **Subpath URLs**:
  - `/dashboard/queries` ─ All User Queries & Execution Stepper
  - `/dashboard/universal` ─ Universal Master Controls
  - `/dashboard/roles` ─ Roles & Privileges Matrix
  - `/dashboard/users` ─ Users Directory & SDUI Overrides
  - `/dashboard/cache` ─ Query Cache Governance
  - `/dashboard/logs` ─ Live System Logs
  - `/dashboard/audits` ─ Security Audit Trail
- **Query Parameter URLs**:
  - `/dashboard?page=xxx&action=yyy`
  - Examples:
    - `/dashboard?page=roles&action=create_role` (opens Role Creation modal)
    - `/dashboard?page=users&action=add_user` (opens Add User modal)
    - `/dashboard?page=cache&action=import_cache` (opens cache file picker)
    - `/dashboard?page=queries&action=user&user=test_user` (auto-focuses queries by `test_user`)
    - `/dashboard?page=logs&action=pause_logs` (pauses live log feed)
- **Standalone Partial View Endpoint**:
  - `GET /dashboard/partial/{page_name}`: Returns the standalone HTML fragment for that tab view for embedded or AJAX consumers.
- **Client-Side History & State**:
  - Switching tabs in the UI pushes state to the browser history (`history.pushState`).
  - Refreshing the page or clicking browser Back/Forward retains the exact active tab and state.

