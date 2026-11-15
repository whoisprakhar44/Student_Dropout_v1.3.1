# Release Notes — AP Citizen 360 NL2SQL Intelligence Platform

---

## v1.5.6 — MDF Schema Chunking, Sub-Department Routing & Multi-Department Isolation

**Release Date:** November 2026  
**Codename:** Scalable MDF Ingestion & Strict Isolation  
**Status:** Production-Ready · Stable Release  
**Base:** v1.5.5

---

### What's New in v1.5.6

This release introduces column-aware schema chunking and embedding context window guardrails to resolve context-length overflow errors when ingesting wide MDF tables, deploys the high-performance **Qwen 3.8 27B FP8** model on vLLM serving as a unified generation, guardrail, and summarization engine, adds the newly onboarded **Higher Education (APSCHE & SBTET)** department, introduces native support for sub-department routing (e.g., Higher Education CET boards, directorates, and examination wings) in Milvus Standalone, implements strict multi-department retrieval isolation across RAG tools and the agent, and refines the React frontend to cleanly isolate the Curated layer from the active MDF Schema departments.

#### 1. Column-Aware Schema Chunking & Embedding Context Window Guardrails
- **Root Cause Resolved**: Enterprise MDF source tables with 80–120+ columns (e.g. WDCW beneficiary registers, student enrollment catalogs, or vehicle compliance logs) generated schema embedding texts exceeding 15,000–30,000 characters, crossing the embedding model token context window (e.g. 2,048 tokens in vLLM / Ollama) even with a batch size of 1.
- **Column Slicing**: Tables with more columns than `MDF_CHUNK_COL_LIMIT` (default: 35) are partitioned into deterministic slices of `MDF_CHUNK_SIZE` (default: 30 columns). Each slice receives an informative context header (e.g. `Table X (Part 1/4, columns 1–30 of 105)`).
- **Deterministic Chunk UUIDs**: Chunk IDs are computed with `uuid5(NAMESPACE_DNS, f"{target_schema}_{tbl}_chunk_{c_idx}")`, ensuring idempotent re-runs without orphan vector duplicates.
- **Strict Context Guardrail (`MAX_EMBEDDING_CHARS`)**: Enforced a hard character clamp (default: 4,000 chars) on every embedding string before dispatching to the embedding API, mathematically eliminating token context window overflow.
- **Progressive Batch Ingestion**: Added `--batch-size` CLI flag to `register_mdf.py` (default: 64, configurable down to 1) with real-time throughput metrics and chunk-by-chunk logging.

#### 2. Newly Onboarded Department: Higher Education (`higher_education`)
- **APSCHE & SBTET Integration**: Fully onboarded the **Higher Education** domain into the Multi-Department Framework (MDF). Connects natural language queries to higher education databases spanning candidate counseling admissions, allotment registries, academic certificate verifications, faculty counts, and college seat matrices across Andhra Pradesh.
- **Covered Statutory & Examination Wings**:
  - **APSCHE** (Andhra Pradesh State Council of Higher Education): Common Entrance Tests (CET) counseling, candidate applications, seat allotments, college master profiles, and admission reporting for **EAPCET (Engineering, Agriculture & Pharmacy)**, **ECET**, **ICET**, **PGECET**, and **APPECET**.
  - **SBTET** (State Board of Technical Education and Training): Polytechnic diploma admissions, examination results, grade points, RVRC registrations, CCIC master courses, and TWSH (Typewriting & Shorthand) certification.
- **Dynamic Registry & Routing**: Registered in `schema/mdf_registry.py` and `schema/mdf_registry.json` under database `higher_education_mdf_schema` with comprehensive search aliases (`higher_edu`, `apsche`, `sbtet`, `diploma`, `pharmacy`, `polytechnic`, `eapcet`, `ecet`, `icet`).
- **Frontend & SDUI Integration**: Added to `SCHEMA_DEPARTMENTS` in `chatbotConstants.js` with dedicated styling (color `#7c3aed`, badge `"Higher Edu Data"`), dynamic welcome hero message (`INITIAL_HIGHER_EDUCATION_SCHEMA_WELCOME_MESSAGE`), and tailored starter suggestions (`WELCOME_HIGHER_EDUCATION_SCHEMA_FAQ_QUESTIONS`).

#### 3. Native Sub-Department Support in Milvus (`sub_department`)
- **Multi-Entity Scoping**: Handled complex departments partitioned across multiple operating authorities, examination directorates, and statutory boards:
  - **Higher Education (`higher_education`) Sub-Entities & Examination Boards**:
    - `APSCHE` — State Council of Higher Education (CET admissions, counseling, seat matrix)
    - `SBTET` — State Board of Technical Education & Training (Diplomas, Polytechnic, TWSH, CCIC)
    - State Universities & Autonomous Affiliated Degree Colleges
    - Entrance & Examination Streams: `EAPCET`, `ECET`, `ICET`, `PGECET`, `APPECET`, `Diploma`, `Pharmacy`
- **Milvus Schema Migration**: Added `sub_department` (`VARCHAR(256)`) scalar field to the `mdf_schema_chunks` collection (`mdf_store` partition).
- **Automated Collection Introspection**: `pipeline.py` automatically detects whether the existing Milvus collection contains `sub_department`. If missing, it auto-migrates or recreates the schema seamlessly during `register_mdf.py --recreate`.
- **Granular Entity Filtering**: `MCP/mcp_rag.py` passes `sub_department` and `entity_name` in vector payloads and retrieval headers (e.g. `[DDL: db.table | Dept: higher_education | Sub-Dept: APSCHE]`), enabling the agent to pinpoint exact board or examination tables without cross-entity confusion.

#### 4. Complete MDF Schema Department & Sub-Department Inventory (8 Active Domains)

| # | Department Name | Identifier (`dept_slug`) | Target Database / Schema | Sub-Departments / Operating Entities | Primary Domain Coverage |
|---|---|---|---|---|---|
| 1 | **School Education** | `school_education` | `sims_schattd_mdf_schema` | District / Mandal School Directorates | Student attendance, enrollment, dropout tracking, infrastructure. |
| 2 | **Higher Education** | `higher_education` | `higher_education_mdf_schema` | APSCHE, SBTET, CET Admissions, State Universities | Degree/Polytechnic admissions, allotments, seat matrix, exam results. |
| 3 | **Transport** | `transport` | `vahan_ap_mdf_schema` | RTA Districts, State Transport Authority | Vehicle registrations (VAHAN), driving licences, permits, tax collections. |
| 4 | **Pension** | `pension` | `pensionap_mdf_schema` | Society for Elimination of Rural Poverty (SERP) | YSR Pension Kanuka welfare disbursements, beneficiary verification. |
| 5 | **Civil Supplies** | `civil_supplies_pdsrcms` | `cs_public_mdf_schema` | Public Distribution System (PDS) | Ration cards (Rice cards), fair price shops, monthly foodgrain allocations. |
| 6 | **GSWS** | `gsws` | `gswsonline_mdf_schema` | Grama & Ward Secretariats | Citizen service delivery, volunteer touchpoints, petition/grievance SLAs. |
| 7 | **Public Health** | `public_health` | `apsrdh_mdf_schema` | Civil Registration System (CRS), Health Directorates | Vital statistics (birth/death registrations), maternal health, hospitals. |
| 8 | **WDCW** | `women_development_and_child_welfare` | `wdcw_mdf_schema` | Anganwadi Services & Child Development Project Offices (CDPO) | Early childhood nutrition, pregnant/lactating women welfare programs. |

#### 5. Dual Conversation Layers & Layer Selection: Curated vs. Schema Mode
- **Dual-Layer Architecture**:
  - **Curated Layer**: Designed for high-level macro analytics over unified citizen models (`ap_citizen360`, `ap_community360`). Focuses on holistic citizen profiles, household welfare status, cross-sector demographic breakdowns, and state-level social indicators.
  - **Schema Layer**: Dedicated environment for querying raw relational operational tables across the 8 active state MDF departments (School Education, Higher Education, Transport, Pension, Civil Supplies, GSWS, Public Health, WDCW).
- **Interactive Layer Selection Controls**:
  - **Header Mode Switcher**: A fluid slider toggle in the chat interface allowing users to switch between Curated and Schema modes instantaneously with smooth state transitions.
  - **"Open Curated Chat" Action**: One-click contextual trigger enabling users to switch directly from department-specific queries to citizen-centric analytical models.
  - **Dynamic Welcome & Starters**: Switching conversation layers dynamically updates the hero greeting banner, iconography, and pre-baked FAQ suggestion chips (macro citizen analytics for Curated vs. relational operational SQL patterns for Schema).
- **Multi-Department Schema Dataset Selector**:
  - Popover dataset picker with count badges, "Select All" and "Reset" triggers.
  - Enables single-department or composite multi-department querying with strict RAG scoping.
- **Backend Layer & Department Resolution**:
  - Unified resolution implemented in `schema/mdf_registry.py` (`resolve_layer_and_department()`), normalizing incoming layer and department parameters across HTTP, SSE, and WebSocket protocols.
  - Guarantees strict retrieval isolation: Curated queries search exclusively against the `schema_store` partition in Milvus, while Schema queries strictly apply scalar filters against `mdf_schema_chunks`.

#### 6. Multi-Department Selection & Strict RAG Isolation
- **Elimination of Cross-Query Leakage**: Removed legacy unrestricted keyword fallbacks and cross-query parameters in `MCP/mcp_rag.py`.
- **Strict Milvus Scalar Filtering**: Enforced `dept_name in [...] or target_schema_db in [...]` scalar filtering in Milvus. Retrieval is strictly quarantined to user-selected departments; queries cannot pollute or cross into unselected department tables.
- **Composite Multi-Schema Prompts**: In `my_agent/utils/nodes.py`, the agent injects isolated DDL blocks prefixed with explicit schema qualifications (`schema_name.table_name`), instructing the LLM to write multi-department JOINs across only the authorized schemas.
- **Dynamic Multi-Department Resolution**: Updated `schema/mdf_registry.py` to support comma-separated multi-department resolution (e.g. `transport,school_education`).

#### 7. Server-Side Model Architecture: Qwen 3.8 27B FP8 for Generation, Guardrails & Summarization
- **Unified Backbone via vLLM**: On high-throughput production GPU infrastructure (Server 30), deployed **Qwen 3.8 27B FP8** served through **vLLM** (`VLLM_BASE_URL=http://10.96.172.30:8000/v1`) as a unified multi-task intelligence backbone across three primary nodes in the LangGraph pipeline:
  - **Generation Model (`VLLM_CHAT_MODEL=qwen`)**: Powers natural-language-to-SQL generation, complex multi-schema join reasoning, and dialect-specific query construction across both Curated and operational MDF schemas.
  - **Pre-Execution Guardrail Model (`VLLM_GUARDRAIL_MODEL=qwen`)**: Performs sub-second evaluation of incoming user prompts, intercepting prompt injections, unsafe execution requests, and malicious payload attempts with strict timeout safeguards (`VLLM_GUARDRAIL_TIMEOUT=5.0s`).
  - **Result Summarization Model (`VLLM_SUMMARIZE_MODEL=qwen`)**: Ingests live SQL query execution results, synthesizing clear narrative summaries, highlighting critical metrics, and explaining tabular trends for end users (`VLLM_SUMMARIZE_NUM_CTX=2048`).
- **Hardware-Accelerated FP8 Quantization**:
  - **50% VRAM Reduction**: Cuts GPU memory footprint in half compared to 16-bit precision, enabling larger active batch sizes and expanded context windows (up to 16,384 tokens) without out-of-memory crashes.
  - **High-Throughput Concurrency**: Accelerates token generation throughput across the parallel Valkey worker pool while preserving full precision in SQL syntax, table aliases, and column join constraints.

#### 8. Clean Frontend Separation & Redundancy Removal
- **Curated vs Schema Layer Cleanliness**: Removed redundant `ap_citizen360` ("Citizen 360") from the Schema-mode department list (`SCHEMA_DEPARTMENTS`) and top dashboard banner schema buttons.
  - **Curated Layer**: Strictly maps to `ap_citizen360` / `ap_community360` analytical Iceberg models accessed via the mode switch slider or "Open Curated Chat".
  - **Schema Layer**: Exclusively covers the 8 raw relational MDF schemas: School Education, Higher Education, Transport, Pension, Civil Supplies, GSWS, Public Health, and WDCW.
- **Multi-Department Selector UI**: Added multi-department selection checkboxes, badge counter triggers, and selection clear/apply controls.

#### 9. CLI & Engine Stability
- **Missing Module / Method Safeguards**: Added `import time` import guard in `pipeline.py`, single-string `embed()` helper in `EmbeddingGenerator`, and `search_mdf()` search method in `VectorDBClient`.
- **End-to-End Documentation**: Added comprehensive server migration and ingestion instructions to `README.md`.

---

## v1.5.5 — Chat History Optimization, Memory Trimming & Frontend Stability

**Release Date:** November 2026  
**Codename:** Lean History & High-Performance Retrieval  
**Status:** Production-Ready · Stable Release  
**Base:** v1.5.4

---

### What's New in v1.5.5

This release addresses heavy database storage usage and slow session loading when retrieving chat history, introduces automated and standalone memory trimming for PostgreSQL 16 and SQLite, and provides stability fixes for the React frontend build.

#### 1. Full Live Query Results + Capped History Storage
- **100% Live Results**: Queries executed via MCP/Impala/Hive continue to return all rows live to the user. Users retain full capability to inspect complete tabular datasets, filter rows, generate SVG charts, and export CSV/Excel files.
- **Preview Storage Capping**: To prevent database and memory bloat, `save_chat_turn()` in `database/chat_history_pg.py` now caps stored result sets to `MAX_STORED_HISTORY_ROWS` (default: 20 rows, configurable via `CHAT_HISTORY_MAX_STORED_ROWS` in `.env`).
- **Dramatic Storage Savings**: Reclaims up to 95% of storage per query turn in PostgreSQL 16, preventing multi-megabyte JSON payloads from accumulating in the `messages` table.

#### 2. High-Speed Frontend Session Retrieval
- **Defensive Row Slicing**: When loading the active session or browsing previous conversation threads (`get_session_detail` via HTTP or WebSocket), the backend guarantees returned messages contain at most 20 rows.
- **Trace Stripping for User Chat**: Omitted bulky internal execution trees (`trace_steps`) from regular chat history responses. Internal node traces remain available exclusively in the Admin Stepper Dashboard (`get_query_trace_detail`), dropping session payload sizes from megabytes down to kilobytes.
- **Zero UI Freeze**: Eliminates browser main-thread lag and avoids hitting browser `localStorage` quota limits during session switches.

#### 3. Automated & Standalone History Trimming
- **Automated Startup Migration**: Added `trim_stored_messages_history()` which executes automatically during server startup in `init_history_database()`, identifying legacy oversized messages in PostgreSQL and SQLite and trimming their stored JSON arrays in place.
- **New CLI Tool (`trim_history.py`)**: Added a standalone utility for server administrators:
  ```bash
  # Preview trimming and storage reclamation:
  python3 trim_history.py --dry-run

  # Execute trimming to 20 rows:
  python3 trim_history.py --max-rows 20
  ```

#### 4. Resilient Database Driver Support
- Added graceful fallback in `database/chat_history_pg.py` across `psycopg` (v3) and `psycopg2`, ensuring reliable operation across diverse RHEL and development environments without startup import failures.

#### 5. Frontend Stability & Subpath Alignment
- **Vite Base Path**: Configured Vite build subpath in `vite.config.js` to prevent 404 asset loading failures under reverse proxy subpaths (`/DataLake/Citizen/Chatbot-api/`).
- **Chatbot Access Switch**: Ensured `VITE_ALLOW_CHATBOT_ACCESS=true` so the chatbot toggle renders reliably.
- **Query Debounce Optimization**: Configured suggestion ranking debouncing to 500ms to eliminate excessive keystroke API requests.

---

## v1.5.4 — Frequency-Based Query Cache

**Release Date:** August 2026  
**Codename:** Cache Intelligence  
**Status:** Production-Ready · Internal Release  
**Base:** v1.5.2

---

### What's New in v1.5.4

This release introduces a **2-tier, frequency-based query cache** that sits at the very beginning of the LangGraph agent pipeline — before `intent_node`. For any query that has been successfully executed before, the system now bypasses LLM generation, RAG schema retrieval, intent classification, and SQL verification entirely, returning results directly from the execution layer.

#### 1. Tier-1 Cache — Exact Match via Valkey

- **Technology**: [Valkey](https://valkey.io) — a 100% open-source, drop-in Redis-compatible in-memory store (BSD-3 license, no enterprise lock-in).
- **Mechanism**: Every successfully executed query is normalized (lowercased, whitespace-stripped) and hashed with MD5. The hash is used as a Valkey key storing the full JSON payload: `sql`, `intent`, `department_scope`, and `original_query`.
- **Lookup**: Sub-millisecond. Runs before any other node in the graph.
- **Installation**: Installed natively via system package manager (no Docker required). Runs as a `systemd` service on RHEL/Linux.

#### 2. Tier-2 Cache — Semantic Match via Milvus Standalone

- **Technology**: Milvus Standalone, connecting directly via `MILVUS_URI` to Server 30 with dedicated collection `cached_queries`.
- **Mechanism**: On a Tier-1 miss, the incoming user query is embedded using the same `nomic-embed-text` model already used by the RAG pipeline. The embedding is searched against the `cached_queries` Milvus collection using COSINE similarity.
- **Threshold**: Configurable via `CACHE_SEMANTIC_THRESHOLD` in `.env` (default `0.97`). A score at or above this value is treated as a cache hit and the stored SQL is returned directly.
- **Coverage**: Catches paraphrased queries (e.g., *"how many dropouts in Anantapur"* vs *"dropout count for Anantapur district"*) that have different hashes but the same intent.

#### 3. Cache Admission & Eviction

- **Immediate caching**: Every new query is cached on first successful execution (no hit-count threshold required).
- **Hit tracking**: All queries are tracked in a Valkey `ZSET` (`query_hits`) with a score incremented on every execution. This tracks popularity across sessions.
- **Max 300 entries**: If the cache exceeds 300 stored queries, the entries with the **fewest hits** (`ZPOPMIN`) are evicted from both Valkey and Milvus simultaneously.
- **Indefinite persistence**: Cached queries do not expire automatically. They are evicted only when the 300-entry limit is reached.
- **Department scope stored**: Each cached entry stores `department_scope` (e.g., `["ap_citizen360"]`) alongside `intent` for accurate future query restoration.

#### 4. Graph Integration

- `valkey_cache_check_node` is the **first node** in the LangGraph `StateGraph`, wired as `START → valkey_cache_check_node`.
- On a **cache HIT**: restores `fast_sql`, `intent`, and `department_scope` from the cached payload and routes directly to `tool_node (execute_sql)` → `summarization_node` → `END`. Zero LLM calls. Zero RAG calls. Zero verify loops.
- On a **cache MISS**: falls through to `intent_node` and the normal agentic pipeline.
- `verify_node` now also calls `record_and_cache()` after a successful SQL execution to populate the cache for future hits.

#### 7. Valkey FIFO Query Queue & Multi-Worker Parallel Consumer Pool

- **Non-Blocking Ingestion**: Incoming queries via `POST /ask` are enqueued immediately in strict FIFO order (`valkey:query_queue`) without blocking incoming requests.
- **Concurrent Worker Pool**: Up to $N$ consumer workers process queries in parallel across the LangGraph agent and LLM, configurable via `VALKEY_WORKER_CONCURRENCY` / `MAX_CONCURRENT_WORKERS` in `.env` (default `3`).
- **Continuous Automatic Processing**: Workers continuously drain jobs 1-by-1 in FIFO order until the queue is clear, then seamlessly wait for new incoming queries.
- **Keepalive Streaming**: Emits keepalive tokens (` `) every 10s during queue wait and LLM execution, preventing reverse proxy (IIS, NGINX) 502/504 gateway timeouts.
- **Resilient Auto-Fallback**: Directly connects to Valkey server in production (`VALKEY_URL`), with transparent fallback to an in-memory asynchronous FIFO queue in development when Valkey daemon is offline.
- **In-Flight Query Concurrency Coordination**: Automatically verifies if an identical query (normalized question, department, and layer fingerprint) is already actively running in any other worker. If running, subsequent workers hold execution until the first worker completes, preventing duplicate LLM generation and database lock contention.
- **Comprehensive Logging & Observability**: Full structured logging for every transition (`[QUEUE ENQUEUE]`, `[WORKER START]`, `[WORKER DONE]`, `[WORKER ERROR]`, `[QUEUE CANCEL]`), tracking queue wait times, active workers count, generation times, execution times, and remaining queue depth.
- **New Actions in `POST /ask`**:
  - `action: "queue_status"`: Returns live queue depth, active worker count, and job metrics.
  - `action: "job_status"`: Returns status, timing breakdown, and results for a specific `request_id`.
  - `action: "cancel"`: Signals cancellation of a queued or actively running query.

#### 8. Environment Configuration Updates

Updated `.env` settings:

| Variable | Default | Description |
|---|---|---|
| `VALKEY_URL` | `redis://localhost:6379/0` | Valkey / Redis connection string |
| `VALKEY_WORKER_CONCURRENCY` | `3` | Number of parallel concurrent consumer workers |
| `CACHE_MAX_QUERIES` | `300` | Maximum cache size before LRU eviction |
| `CACHE_SEMANTIC_THRESHOLD` | `0.97` | Cosine similarity cutoff for Tier-2 hits |

#### 9. Enterprise Security Hardening & Admin UI Governance

- **Strict Environment-Driven CORS**: Removed all hardcoded default domains. Production (`PROD_DOMAINS`) and UAT/Testing (`UAT_DOMAINS`) are strictly whitelisted and isolated via `ALLOW_PROD_DOMAINS` and `ALLOW_UAT_DOMAINS`. Wildcard `*` origins are completely disallowed.
- **Cryptographic JWT Signature Verification**: Algorithm is extracted strictly from the token header (`alg`). Tokens with missing `alg` or insecure `"none"` algorithms are immediately rejected. Signature verification uses only the token-specified algorithm without brute force.
- **Issuer & Secret Key Index Matching**: `ALLOWED_ISSUERS` and `CLIENT_SECRETS` are parsed and matched 1-to-1 by index on split and trim. Empty secrets safely skip signature check while checking structure and claims.
- **Token Expiry Management**: `exp` claims are validated with testing override via `ALLOW_EXPIRED_TOKENS`.
- **Username Syntax Validation & SQL Injection Quarantine**: Validates common alphanumeric rules (`3-64` chars). Non-compliant or SQL injection attempts are automatically quarantined into deleted users with a security alert note.
- **High-Density Scrollable Admin Views**: Roles and Users tables support smooth horizontal and vertical scrolling with sticky headers, plus a dedicated bottom table for deleted and quarantined accounts.

---

## v1.5.2 — First Production Release

**Release Date:** August 2026  
**Codename:** Citizen Intelligence Platform  
**Status:** Production-Ready · Internal Release

---

## What Is This?

AP Citizen 360 v1.5.2 is the **first production release** of a conversational natural-language-to-SQL intelligence platform built for the **Andhra Pradesh Citizen 360** unified data warehouse. It enables government analysts, administrators, and domain experts to query a comprehensive 38-table citizen data model using plain English — without writing a single line of SQL.

This release represents the culmination of work across four major phases:

1. Prototyping a student dropout risk monitoring dashboard
2. Evolving the schema into a unified AP Citizen 360 datamodel
3. Building a production-grade NL2SQL agentic backend
4. Integrating Hive/Impala for enterprise database connectivity

---

## Scope & Context

The platform was originally scoped as a **Student Dropout Risk Monitoring System** — a full-stack analytics dashboard combining student-level academic and attendance data with risk scoring and AI-assisted querying. Over its development lifecycle it expanded into a general-purpose citizen intelligence layer:

- The active database grew from a school-specific prototype to a **38-table curated citizen data model** (`ap_citizen360`) spanning education, health, land, property, agriculture, vehicles, welfare, finance, demographics, and event infrastructure.
- The backend evolved from a simple SQLite-backed query interface into a **dual-mode system** supporting both local SQLite development and enterprise Kerberos-authenticated Impala/HiveServer2 production execution.
- The NL2SQL agent evolved from a basic prompt-to-query pipeline into a **multi-node LangGraph agentic system** with intent classification, RAG-assisted schema retrieval, self-correcting SQL generation, and unstructured document retrieval.

---

## Features

### 1. Natural Language to SQL — Agentic Query Engine

The core capability of this release. Ask any data question in plain English and receive verified SQL results.

- **Intent Classification**: The agent automatically classifies incoming queries as either a structured data query (SQL generation path), a policy/document query (document RAG path), or a conversational greeting (handled directly without tool execution).
- **Exact-Match Fast-Path**: Incoming data queries query the `few_shot_store` partition via `search_exact_fewshot`. If a golden question match is found (similarity $\ge 0.99$), the agent directly executes the vetted SQL and routes straight to summarization, eliminating unnecessary LLM generation rounds.
- **Semantic Schema Retrieval**: When a query requires novel generation, the agent retrieves the most relevant table schemas and join relationships using vector similarity search over Milvus. Only the schemas needed for the query are injected into the LLM context.
- **Few-Shot Augmented Generation**: The agent retrieves semantically similar NL→SQL exemplars from the `few_shot_store` partition to guide the LLM toward correct SQL patterns, especially for complex aggregations and joins.
- **Self-Correcting SQL Loop**: Successful SQL executions bypass verification and proceed straight to summarization. If execution fails, `verify_node` captures the error, formats a corrective prompt, and triggers re-retrieval or targeted rewriting.
- **Nudge Logic**: Prevents smaller Ollama models from bypassing tool calls and responding with plain text instead of executing SQL.

### 2. Dual Database Backend — SQLite & Impala/HiveServer2

A single environment flag (`HIVE_MCP_ENABLED`) switches the entire execution stack:

- **SQLite mode** (`false`): `mcp_sql_execution.py` → local SQLite database. Used for development, testing, and offline demonstrations. No external services required beyond Ollama.
- **Impala/Hive mode** (`true`): `mcp_hive_execution.py` → Kerberos-authenticated Impala queries against a live CDP Hadoop cluster. Full enterprise connectivity with session settings, connection pooling, and health checks.

When switching to Hive mode, the LLM system prompt, DDL preprocessing, and SQL dialect rules all switch together — the agent automatically uses the correct `curated_datamodels.table` prefix pattern for production queries.

### 3. MCP (Model Context Protocol) Tool Architecture

All agent–database interactions use MCP as the transport layer:

- **`retrive_schema_rag`** (`mcp_rag.py`): Vector search over `schema_store`. Returns the most relevant table schemas, foreign key joins, and reference exemplars.
- **`search_documents`** (`mcp_rag.py`): Vector search over `document_store`. Returns relevant passages from indexed PDF, DOCX, and TXT policy documents.
- **`search_exact_fewshot`** (`mcp_rag.py`): Dedicated fast-path lookup in `few_shot_store` to retrieve exact golden SQL queries.
- **`get_column_values`** (`mcp_rag.py`): Looks up distinct column values from curated metadata or table samples.
- **`get_current_date`** (`mcp_rag.py`): Resolves current timestamps, academic years (e.g. 2025-26), and financial years.
- **`execute_sql`** (`mcp_sql_execution.py` or `mcp_hive_execution.py`): Executes validated, read-only SELECT queries against SQLite or Impala and returns JSON-formatted rows.

MCP's stdio transport keeps execution servers isolated as separate processes — the agent never directly imports database drivers. Backend swapping is seamless and each execution layer is independently testable.

### 4. Three-Partition Milvus Vector Store

The Milvus collection (`schema_chunks`) uses three named partitions for clean retrieval semantics:

| Partition | Contents | Use |
|---|---|---|
| `schema_store` | Per-table YAML schemas + join relations | Schema RAG for SQL generation |
| `few_shot_store` | NL→SQL exemplar pairs | Few-shot-augmented generation & fast-path |
| `document_store` | Chunked PDF/DOCX/TXT passages | Policy and guideline RAG |

Each partition is independently buildable. The unified ingestion pipeline (`pipeline.py`) can be re-run whenever schemas or exemplars change.

### 5. AP Citizen 360 Curated Data Model — 38 Tables

The release ships with a complete curated schema for the AP Citizen 360 unified data warehouse.

**Dimension Tables (25)**

- `dim_person` — Core citizen identity (name, gender, age, caste, religion, ration card, BPL status, constituency)
- `dim_citizen_identifier` — Aadhaar, PAN, EPFO, driving licence, voter ID tracking
- `dim_driving_licence` — Driving licence details, vehicle categories, and validity dates
- `dim_family_member` — Household family composition and relationships
- `dim_household` — Household attributes (dwelling type, income category, head of household)
- `dim_health_profile` — Health data (Aarogyasri, ABHA ID, blood group, disability, ANC registrations)
- `dim_student` — Education data (APAAR ID, class, attendance, dropout reason, digital literacy)
- `dim_land` — Land holdings (survey number, hissa, acreage, irrigation type, encumbrance status)
- `dim_agriculture_profile` — Farming profile (crop types, FPO membership, PM-KISAN, soil health card)
- `dim_crop_sale` — Paddy and non-paddy sale amounts by financial year
- `dim_property` — Property registration (door number, assessment, construction type, plinth area)
- `dim_property_tax` — Property tax records (demand, arrears, payments, exemptions)
- `dim_vehicle` — Vehicle registration (make, model, fuel type, chassis, engine number)
- `dim_vehicle_compliance` — Insurance, fitness, pollution, HSRP, challan, and green tax status
- `dim_social_welfare` — Welfare scheme membership (BPL, disability, Deepam, Indiramma, PMAY)
- `dim_scheme` — Government scheme registry
- `dim_scheme_main_mapping` — Mapping of scheme aliases and department hierarchies
- `dim_department` — Government department registry
- `dim_department_client` — Department API client credentials and data access scopes
- `dim_occupation` — Employment history (sector, employer, designation, employment status)
- `dim_epfo_contribution` — EPFO provident fund contribution records
- `dim_tax_profile` — Tax records (GST, income tax, IT return status)
- `dim_utility_connection` — Electricity (SC number, DISCOM, monthly units) and gas connections
- `dim_consent` — Data sharing consent records (purposes, validity, revocation)

**Geography Dimensions (4)**

- `dim_state` — State-level demographic and economic aggregates
- `dim_district` — District-level statistics (population, literacy, land, utilities)
- `dim_mandal` — Mandal-level geo hierarchy
- `dim_village` — Village-level geo hierarchy

**Fact Tables (9)**

- `fact_benefit_transaction` — Government benefit disbursement records (scheme, amount, date)
- `fact_entitlement` — Citizen entitlement enrollment records
- `fact_scheme_disbursement` — Scheme-level disbursement aggregates by caste and beneficiary count
- `fact_population_hierarchy` — Population rollup by geo level, gender, and social category
- `fact_event_details` — Detected citizen lifecycle events and resolution tracking
- `fact_event_request_registry` — Outbound department notification requests
- `fact_event_index` — Event correlation and processing status index
- `fact_event_acknowledgement` — Department receipt and acknowledgement records
- `fact_event_status_update` — Event status update audit trail

### 6. Unstructured Document RAG

Beyond SQL schemas, the platform supports indexing and querying unstructured government documents:

- **Supported formats**: PDF (with PyMuPDF font/heading detection), DOCX (with python-docx structure extraction), plain text
- **OCR support**: Automatically extracts text embedded in images within PDFs and DOCX files using `rapidocr-onnxruntime` — no external system dependencies (Tesseract or Ghostscript) required
- **Chunking**: Text is split into overlapping passage chunks with header prefixing for context retention
- **Query routing**: `intent_node` automatically routes policy questions to the document RAG path, bypassing SQL generation entirely
- **Answer synthesis**: Retrieved passages are summarized by the LLM into a coherent response with document attribution

### 7. Session Management & Conversation Memory

- **Multi-session, multi-user**: Each user (`username`) can have multiple named sessions (`session_id`). Sessions are independent conversation threads.
- **Persistent chat history**: All sessions and messages stored in SQLite. Survives server restarts.
- **Excel query log**: All executed queries and results logged to an Excel workbook for audit and review.
- **Session operations via API**: Create, retrieve, and delete sessions; clear full user history — all through the `/ask` unified endpoint.
- **Request cancellation**: In-flight queries can be cancelled by `request_id` before they complete.

### 8. Chart Generation

The `/ask` endpoint with `action: "chart"` generates SVG charts from query result data:

- **LLM-assisted axis selection**: The LLM automatically selects the best X and Y axes based on data shape and column names
- **Chart types**: `bar`, `line`, `pie`, `scatter`
- **Backend**: Vega-Lite spec generation with `vl-convert-python` for server-side SVG rendering — no browser required
- **Integration**: Charts returned as SVG strings for direct embedding in frontend UIs

### 9. Live Speech-to-Text

A WebSocket-based real-time transcription service for voice-driven query input:

- **Model**: Faster-Whisper (configurable size: `tiny`, `base`, `small`, `medium`, `large`)
- **Protocol**: Raw PCM binary chunks streamed over WebSocket
- **Output**: Structured transcription events (text segments with timestamps and confidence)
- **Session management**: Concurrent session limiting with graceful error handling
- **Frontend guide**: Complete integration example (Angular, plain JS) in `speech_to_text/FRONTEND_LIVE_AUDIO.md`

### 10. Hive Infrastructure Validation — 7-Point Startup Check

`MCP/hive_startup_check.py` validates the full Hadoop environment before the server starts in Hive mode:

1. `JAVA_HOME` is set and accessible
2. `HADOOP_HOME` is set and `hadoop` binary is on PATH
3. `HADOOP_CONF_DIR` exists and contains core-site.xml
4. HDFS is reachable (`hdfs dfs -ls /`)
5. Valid Kerberos ticket exists (`klist`)
6. Impala TCP connectivity (port check without Impyla dependency)
7. End-to-end Impala query (`SELECT 1`) executes successfully

Failures are reported with actionable messages. The server will not start in an unhealthy environment.

### 11. Schema Drift Tracking

`schema_drift_tracker.py` compares the curated YAML schema against live production databases:

- Detects columns added, removed, or type-changed in Impala relative to YAML definitions
- Compares SQLite and Impala schemas for divergence
- Generates timestamped drift reports in `schema_drift_snapshots/`
- Prevents silent schema mismatches from breaking query generation

### 12. API Design — Unified Multiplexed Endpoint

All client interactions flow through a single `POST /ask` endpoint using an `action` discriminator. This design:

- Simplifies frontend integration (one endpoint, one auth header, one URL to whitelist)
- Keeps the API surface minimal and predictable
- Supports all operations: NL2SQL querying, history management, chart generation, request cancellation
- Returns structured JSON with `sql`, `result`, and `username` fields for consistent frontend parsing

---

## Technology Stack (v1.5.6 Full-Stack Architecture)

| Layer | Technology | Version | Role |
|---|---|---|---|
| **Agent Framework** | LangGraph | 1.2.9 | Multi-node StateGraph engine, conditional branching, self-correcting verify loops |
| **Agent Orchestration** | LangChain Core | 1.5.1 | Base message schemas, prompt templates, structured output parsing |
| **Agent Integration** | langchain-mcp-adapters | 0.3.1 | LangChain ↔ MCP bridge converting FastMCP tools to LangChain Bindings |
| **State Checkpointing** | langgraph-checkpoint | 4.1.1 | Thread and session state persistence |
| **Tool Execution Layer** | MCP (Model Context Protocol) | 1.29.0 | FastMCP stdio client/server protocol isolating SQL, Hive, and RAG tools |
| **API Gateway** | FastAPI | 0.115.6 | Async REST endpoints, Server-Sent Events (SSE), CORS governance, health checks |
| **ASGI Server** | Uvicorn | 0.32.1 | High-throughput asynchronous ASGI web server runtime |
| **Embeddable Client** | React & Vite | 18.x / 5.4+ | `<ChatbotProvider>` embeddable context, dual-layer mode switcher, SDUI gates |
| **Frontend Styling** | Tailwind CSS & Lucide Icons | 3.4+ / 0.460+ | Responsive layout, theme badges, accessible chat bubbles, and icon sets |
| **Distributed Queue & Concurrency** | Valkey | 8.x / 7.2+ | FIFO distributed query queue, concurrency locking (`is_query_running`), worker pools |
| **2-Tier Query Cache** | Valkey (Tier-1) + Milvus (Tier-2) | 8.x / 2.4+ | Exact MD5 hash cache (Tier-1) + Cosine semantic similarity vector cache (Tier-2) |
| **Vector Database** | Milvus Standalone (Server 30) | >=2.4.0 | High-performance schema vector store (`schema_chunks`, `mdf_schema_chunks` with `sub_department`) |
| **Metadata & RBAC Store** | PostgreSQL 16 | 16.x | Enterprise RBAC policy engine, connection pooling, 20-row history preview capping |
| **Offline Dev Store** | SQLite | 3.x | Graceful local fallback for chat history and offline development |
| **LLM Inference Runtime** | vLLM (Production Server 30) · Ollama (Local Dev) | 0.6.2+ / vLLM | High-throughput GPU model serving with OpenAI-compatible API endpoint |
| **SQL Generation Model** | Qwen 3.8 27B FP8 (`VLLM_CHAT_MODEL=qwen`) | 27B Parameters (FP8) | Primary natural language to SQL generation, schema reasoning & intent classification |
| **Guardrail Safety Model** | Qwen 3.8 27B FP8 (`VLLM_GUARDRAIL_MODEL=qwen`) | 27B Parameters (FP8) | Pre-execution safety evaluation, prompt injection defense, and query scope validation |
| **Summarization Model** | Qwen 3.8 27B FP8 (`VLLM_SUMMARIZE_MODEL=qwen`) | 27B Parameters (FP8) | Tabular insight generation, key metric extraction, and plain-English answer synthesis |
| **Quantization Format** | FP8 (8-bit Floating Point) | FP8-E4M3 / E5M2 | 50% VRAM reduction, double inference throughput, near-lossless SQL reasoning |
| **LLM Bindings** | langchain-ollama / OpenAI Client | 1.1.0 | Asynchronous LangChain model and embedding provider wrappers |
| **Embedding Model** | nomic-embed-text / v1.5 | 768-d | Schema DDL and document vectorization (clamped by `MAX_EMBEDDING_CHARS=4000`) |
| **Enterprise Data Warehouse** | Apache Impala / HiveServer2 | CDP 7.x | Kerberos-authenticated enterprise big data SQL engine |
| **Data Warehouse Drivers** | impyla / thrift_sasl | 0.24.0 | HiveServer2 DB-API 2 client with GSSAPI Kerberos transport |
| **PostgreSQL Drivers** | psycopg / psycopg2 | 3.x / 2.9+ | Resilient connection pool drivers with fallback and type inference |
| **Data Visualization & Charts** | Vega-Lite & vl-convert-python | 5.x / 1.7+ | Server-side SVG chart rendering + client-side interactive SVG charts (`ChatCharts`) |
| **Document Processing & OCR** | PyMuPDF / python-docx / RapidOCR | 1.28.0 / 1.2.0 | PDF/DOCX text parsing with embedded onnxruntime OCR without system deps |
| **Speech-to-Text & Audio** | Faster-Whisper & Web Speech API | — | Real-time streaming PCM binary transcription over WebSocket + TTS read-aloud |
| **Audit & Export** | openpyxl | 3.1.5 | Structured Excel export and query execution logging |
| **Schema Definitions** | PyYAML | 6.0+ | Human-readable declarative schema metadata and join relationship mappings |
| **Package Management** | uv | 0.5+ | Ultra-fast Python virtual environment and dependency lock manager |

---

## Approach & Architecture Decisions

### Why LangGraph?

LangGraph was chosen over a simple prompt-chain or vanilla ReAct loop because the query workflow has **conditional branching** (document vs. data queries), **retry loops** (SQL self-correction), and **multiple specialized nodes** (intent, routing, generation, verification, synthesis). A StateGraph gives explicit control over each transition — the agent's behavior is deterministic and auditable rather than prompt-emergent.

### Why MCP?

The Model Context Protocol decouples the agent from its execution backends. Each MCP server (`mcp_sql_execution.py`, `mcp_hive_execution.py`, `mcp_rag.py`) runs as an independent subprocess over stdio. The agent issues tool calls; the MCP layer handles transport. This means:

- SQLite and Impala backends are interchangeable without modifying the agent code
- Each execution server can be tested in isolation
- Future backends (BigQuery, Spark, etc.) can be added by writing a new MCP server

### Why Milvus Standalone with Three Partitions?

A single vector collection with partitioned namespaces was preferred over separate collections because Milvus Standalone manages partitions within a collection with high query throughput. Partition-targeted search keeps retrieval semantics strict (schema search never pulls document chunks). All three indices share the same embedding model and dimension config.

### Why Dual-Mode SQLite/Impala?

Government data systems often have a long gap between development environments and production Hadoop clusters. Maintaining strict SQLite parity for local development — with a single flag swap to Impala for production — lets the team iterate quickly without constant cluster access. The dialect-aware prompt switching and DDL preprocessing handle SQL differences transparently.

### Why YAML for Schema Definitions?

YAML was chosen over raw SQL DDLs or JSON because schema files are human-readable and reviewable by domain experts (not just engineers). The `description` and `grain` fields in each YAML embed semantic context that gets injected into the RAG index, improving retrieval relevance. Per-table YAML files make schema versioning and incremental updates surgical and diff-friendly. Join relations in separate YAML files allow cross-table join logic to evolve independently of table schemas.

### Why a Unified `/ask` Endpoint?

Multiplexing all operations through a single endpoint with an `action` discriminator simplifies frontend integration significantly — particularly for government system integrations where API contract changes require lengthy approval cycles. One endpoint, one authentication configuration, one URL to whitelist.

---

## Known Limitations (v1.5.2)

| Limitation | Notes |
|---|---|
| **Authentication** | Not implemented. CORS is open (`*`). Production deployment requires an API gateway or authentication middleware. |
| **Session storage** | Conversation history is stored in local SQLite. Multi-instance deployments require an external session store (Redis, PostgreSQL). |
| **Milvus Standalone** | Milvus Standalone runs as an independent cluster/container; verify network connectivity to `MILVUS_URI`. |
| **Ollama availability** | The server requires a running Ollama instance. If unavailable, `/health` reports degraded status and `/ask` will fail. |
| **LLM output variability** | Smaller models (< 7B parameters) may produce inconsistent SQL. The self-correction loop mitigates most failures but cannot guarantee correctness for highly complex multi-join queries. |
| **Timestamptz columns** | Impala cannot natively process `timestamptz` columns. The execution layer auto-rewrites affected columns to string casts. Additional affected columns must be registered in `MCP/hive_config.yaml`. |
| **HAVING clause dialect** | Impala/Hive do not support select-list aliases in `HAVING`. The LLM system prompt instructs against this pattern but occasional generation errors may require a retry. |
| **Rate limiting** | Not implemented. Production deployment should be fronted by a rate-limiting proxy. |
| **HTTPS** | Not configured. Production deployment requires TLS termination at the load balancer or reverse proxy. |

---

## Deployment Checklist

### Local / Development

- [ ] Ollama running with `nomic-embed-text` and chat model pulled
- [ ] `uv venv && source .venv/bin/activate && uv pip install -r requirements.txt`
- [ ] `python create_schema.py` (SQLite schema + sample data)
- [ ] `python pipeline.py --config config.yaml --yaml_dir ./schema/curated_datamodels/tables` (schema → Milvus)
- [ ] `python pipeline.py --config config.yaml --fewshots fewshots/new_fewshots.jsonl` (few-shots → Milvus)
- [ ] `HIVE_MCP_ENABLED=false` in `.env`
- [ ] `python -m uvicorn app:app --host 0.0.0.0 --port 8000`

### Production (Impala/Hive)

- [ ] Hadoop environment variables exported (`JAVA_HOME`, `HADOOP_HOME`, `HADOOP_CONF_DIR`)
- [ ] Valid Kerberos ticket obtained (`kinit`)
- [ ] `python MCP/hive_startup_check.py` passes all 7 checks
- [ ] Ollama running on production host with required models
- [ ] `python pipeline.py --config config.yaml --yaml_dir ./schema/curated_datamodels/tables` (uvicorn stopped)
- [ ] `python pipeline.py --config config.yaml --fewshots fewshots/new_fewshots.jsonl` (uvicorn stopped)
- [ ] `HIVE_MCP_ENABLED=true` in `.env`
- [ ] `python -m uvicorn app:app --host 0.0.0.0 --port 8000`

---

## v1.5.4 (Update 2) — Modular Dashboard, Stepper Tracing & Multi-Page Deep Linking

**Release Date:** November 2026  
**Status:** Production-Ready  
**Base:** v1.5.4

---

### Key Additions & Architectural Enhancements

#### 1. Modular Multi-Page Dashboard Architecture
- Decomposed monolithic `dashboard.html` into dedicated, maintainable templates and controllers under `templates/dashboard/`:
  - **Layout & Partials**: `layout.html`, `sidebar.html`, `navbar.html`, `metrics.html`, `tabs_bar.html`, `modals.html`.
  - **Modular Page Views**: `pages/queries.html`, `pages/universal.html`, `pages/roles.html`, `pages/users.html`, `pages/cache.html`, `pages/logs.html`, `pages/audits.html`.
  - **Modular JS Controllers**: `js/core.js`, `js/queries.js`, `js/universal.js`, `js/roles.js`, `js/users.js`, `js/cache.js`, `js/logs.js`, `js/audits.js`, `js/init.js`.
- **Subpath & Query Parameter Routing**:
  - Direct subpaths: `/dashboard/queries`, `/dashboard/roles`, `/dashboard/users`, `/dashboard/cache`, `/dashboard/logs`, `/dashboard/audits`, `/dashboard/universal`.
  - Deep-linking parameters: `/dashboard?page=xxx&action=yyy` (e.g., `?page=roles&action=create_role`, `?page=cache&action=import_cache`, `?page=queries&action=user&user=test_user`).
  - Standalone partial endpoint: `GET /dashboard/partial/{page_name}` for embedded AJAX rendering.
  - Browser History Integration: Smooth `history.pushState` with Back/Forward navigation support.

#### 2. All User Queries & Dynamic Multi-Node Stepper UI
- Interactive workspace tracking all queries received across all users in real-time.
- **Dynamic $N$-Node Stepper Flow**: Traces the exact graph path traversed by the backend engine (from pre-graph ingestion and RBAC validation, through Valkey/Milvus cache check, intent classification, SQL synthesis, and response dispatch).
- **Internal Decision Narratives**: Each step provides an explicit decision narrative detailing why branches were taken, candidate cache distances, and guardrail validations.
- **Collapsible Inputs/Outputs JSON Drawers**: Admin inspectors can view raw payload inputs and outputs for every single execution node.
- **Historical Query Graceful Handling**: Clearly flags past queries that predate step recording with a dedicated informational notice.

#### 3. Expanding Side Navigation
- Compact 68px width (icon-only with high-contrast SVGs) in normal state.
- Smooth expansion to 260px on hover with titles and subtitles.
- Unified state synchronization between top navigation tabs and side navigation buttons.

#### 4. Live System Runtime Logs Console
- Terminal-styled live execution logs stream with color-coded level badges (`[INFO]`, `[WARNING]`, `[ERROR]`).
- Features level filtering, real-time search, pause/resume streaming, clear console, auto-scroll toggle, and text file export.

#### 5. Frontend WebSocket Resilience
- Fixed premature HTTP fallback issue where client dropped to HTTP despite active WebSocket connections.
- Clean production build verified (`vite build` in 6.01s).

#### 6. PostgreSQL Parameter Type Inference & SQLite Compatibility
- Added explicit `::text` casting across parameterized queries in `rbac_manager.py` and `chat_history_pg.py` to prevent PostgreSQL `$3` indeterminate datatype errors in `CASE WHEN ... IS NOT NULL` and `WHERE username = $3` clauses.
- Added regex-based `_convert_sql` to `SQLiteCursorWrapper` that strips PostgreSQL `::\w+` annotations at execution time, maintaining seamless offline SQLite local development.

---

## Future Roadmap

| Priority | Item | Status |
|---|---|---|
| High | JWT-based authentication and role-based access control | ✅ **Done in v1.5.6 (PostgreSQL 16 RBAC & SSO/JWT)** |
| High | Multi-instance session store (PostgreSQL / Valkey) | ✅ **Done in v1.5.5 & v1.5.6** |
| High | Multi-department operational schema ingestion & chunking | ✅ **Done in v1.5.6 (MDF 30-col Slicing & Guardrails)** |
| High | Milvus Standalone deployment for high-throughput environments | ✅ **Done in v1.5.6 (Server 30 Standalone)** |
| High | Query result caching for repeated identical queries | ✅ **Done in v1.5.4 (2-Tier Valkey + Milvus Cache)** |
| High | HTTPS / TLS configuration | In Progress |
| Medium | LangGraph Studio integration for agent debugging and visualization | Planned |
| Medium | Streaming SQL results (row-by-row) over Server-Sent Events | Planned |
| Medium | Automated schema drift alerting (email / webhook) | Planned |
| Medium | Cache analytics dashboard (hit/miss rates, top cached queries) | Planned |
| Low | OpenAI / Gemini model support in addition to Ollama | Planned |
| Low | Multi-language support for regional language query input | Planned |
| Low | Immutable audit logging with tamper-evident query history | Planned |

---

## Build Information

| Field | Value |
|---|---|
| **Version** | 1.5.6 |
| **Release Type** | Production General Availability (GA) · Unified Full-Stack Platform Release |
| **Release Date** | November 2026 |
| **Base Version** | 1.5.5 (incorporating v1.5.4 Valkey queue/cache and v1.5.2 core engine) |
| **Platform** | AP Citizen 360 Enterprise NL2SQL Intelligence Platform — Government of Andhra Pradesh |
| **Backend Runtime** | Python 3.10+ / 3.11+ (FastAPI 0.115.6, Uvicorn 0.32.1, LangGraph 1.2.9, MCP) |
| **Frontend Tooling** | Vite 5.4 · React 18 · Tailwind CSS 3.4 · Lucide Icons (`<ChatbotProvider>`) |
| **Primary LLM Runtime** | vLLM (Production Server 30 GPU cluster) · Ollama (Local development fallback) |
| **Core Models Deployment** | **Qwen 3.8 27B FP8** (Unified model serving across Generation, Pre-Execution Guardrails & Summarization) |
| **Distributed Cache & Queue** | Valkey 8.x (FIFO worker queue & exact-match cache) + Milvus Standalone (semantic cache) |
| **Vector Database** | Milvus Standalone 2.3+ (Server 30, `mdf_schema_chunks` with `sub_department` routing) |
| **Metadata & History Store** | PostgreSQL 16 (connection pooling, RBAC policy engine, 20-row history preview capping) |
| **Data Warehouse Backends** | Apache Impala / HiveServer2 (Kerberos CDP cluster) · SQLite (offline development) |
| **Agent Framework** | LangGraph 1.2.9 + MCP (Model Context Protocol stdio tools) |
| **API Protocol** | REST (FastAPI) + WebSocket (multiplexed bidi chat, progress streaming & speech) + MCP stdio |

---

*This document covers the AP Citizen 360 NL2SQL Intelligence Platform v1.5.6.*  
*Production General Availability release — Government of Andhra Pradesh.*
