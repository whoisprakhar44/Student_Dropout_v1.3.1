# Release Notes — Backend: Chat Query Engine (CQE) v1.5.6

**Platform:** AP Citizen 360 Enterprise NL2SQL Data Platform  
**Subsystem:** Core Engine & Backend Infrastructure (`ap_citizen360_v1.5.4`)  
**Version:** CQE 1.5.6  
**Target Environment:** Production · High-Performance GPU & State Data Center Infrastructure  
**Release Classification:** Major Architecture & Capability Milestone  

---

## 1. Executive Summary

Chat Query Engine (CQE) v1.5.6 establishes a high-performance, enterprise-grade NL2SQL execution runtime. Built to power real-time natural language querying across large-scale state administrative datalakes, v1.5.6 bridges curated analytical data models with raw relational Multi-Department Framework (MDF) schemas across government departments.

This release introduces column-aware schema chunking with embedding context guardrails, native Milvus Standalone vector storage with sub-department entity routing, strict RAG scalar isolation, Valkey-backed distributed job queuing with worker deduplication, comprehensive PostgreSQL 16 RBAC governance, and administrative execution tracing.

---

## 2. Key Architecture & Feature Highlights

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                          FastAPI Gateway (Port 8000)                        │
│                 HTTP POST /ask  ·  WebSocket Streaming                      │
└───────┬──────────────────────────────┬───────────────────────────────┬──────┘
        │                              │                               │
        ▼                              ▼                               ▼
┌──────────────────┐         ┌───────────────────┐         ┌──────────────────┐
│   Valkey Queue   │         │ PostgreSQL 16 DB  │         │ Milvus Standalone│
│ FIFO Distributed │         │ RBAC & Privileges │         │ Multi-Dept Schema│
│ Concurrent Worker│         │ Capped History    │         │ Vector Indexing  │
└───────┬──────────┘         └───────────────────┘         └──────────┬───────┘
        │                                                             │
        ▼                                                             ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                 LangGraph Query Execution & MCP Tools Pipeline              │
│       Guardrails ──► RAG Schema Retrieval ──► LLM Synthesis ──► Execution   │
└─────────────────────────────────────────────────────────────────────────────┘
```

### 2.1 Multi-Department Framework (MDF) Schema Layer & Dynamic Registry
* **Dual-Layer Architecture**: Segregates querying into **Curated Layer** (consolidated high-performance analytical models) and **Schema Layer** (relational multi-department operational databases).
* **Dynamic Department Registry (`schema/mdf_registry.py`)**:
  * Unified configuration registry auto-mapping department identifiers to underlying database connection credentials, Hive/Impala catalogs, table prefixes, and metadata paths.
  * Native onboarded departments: **School Education**, **Transport**, **Energy (DISCOMs)**, **Pension**, **Higher Education**, **Civil Supplies**, **GSWS**, **Public Health**, and **WDCW**.
* **Single-Command Department Onboarding CLI (`register_mdf.py`)**:
  * Automated CLI utility capable of scanning raw YAML table definitions, generating vector embeddings, and creating Milvus partitions in a single automated step.
  * Supports `--department`, `--recreate`, `--batch-size`, and dry-run validation flags.

### 2.2 Column-Aware Schema Chunking & Embedding Context Window Guardrails
* **Context Overflow Elimination**: Resolves embedding truncation on wide enterprise tables (80–120+ columns, such as Energy billing registers and welfare beneficiary tables).
* **Intelligent Column Slicing**: Tables with column counts exceeding `MDF_CHUNK_COL_LIMIT` (35 columns) are split into deterministic slices of `MDF_CHUNK_SIZE` (30 columns), preserving contextual table headers and metadata across every slice.
* **Deterministic Chunk Identifiers**: Generates stable chunk UUIDs (`uuid5`) based on schema, table name, and part index, ensuring idempotent re-ingestion without duplicate vector accumulation.
* **Hard Embedding Character Guardrail (`MAX_EMBEDDING_CHARS`)**: Enforces a strict 4,000-character ceiling prior to dispatching strings to embedding models, preventing token overflow exceptions across all LLM embedding backends.

### 2.3 Milvus Standalone Vector Store & Sub-Department Routing
* **Infrastructure Modernization**: Migrated vector storage to dedicated **Milvus Standalone** running on high-throughput infrastructure.
* **Sub-Department Entity Segregation (`sub_department`)**:
  * Added scalar field `sub_department` (`VARCHAR(256)`) in the `mdf_schema_chunks` collection.
  * Enables entity-level scoping for complex departments such as **Energy**, partitioning queries across operating entities: `APCPDCL`, `APEPDCL`, `APSPDCL`, `APTRANSCO`, and `APGENCO`.
* **Automated Collection Schema Introspection**: `pipeline.py` dynamically introspects existing Milvus collections on boot and auto-migrates scalar schemas if new fields are detected.

### 2.4 Strict Multi-Department RAG Retrieval Isolation
* **Zero Cross-Department Leakage**: Completely overhauled RAG retrieval in `MCP/mcp_rag.py`. Enforces strict scalar filtering in Milvus:
  $$\text{Filter} = \text{dept\_name IN } [\text{active\_departments}] \lor \text{target\_schema\_db IN } [\text{active\_schemas}]$$
* **Schema-Qualified JOIN Synthesis**: Multi-department queries generate schema-qualified table references (`schema_name.table_name`), empowering the LLM to synthesize multi-database queries while strictly disallowing unselected schemas.

### 2.5 Distributed Valkey Queue & Query Concurrency Engine
* **Parallel Asynchronous Worker Pool**: Queries are enqueued non-blockingly into strict FIFO queues managed by `ValkeyQueueManager`, with fallback to in-memory queues when Valkey is unreachable.
* **Worker Deduplication & Lock Coordination**:
  * Implemented query fingerprinting and concurrency locking (`is_query_running`).
  * Prevents concurrent workers from picking up and re-executing identical queries while the primary worker is actively executing, saving critical GPU compute.
* **Job Progress Streaming**: Real-time event pub/sub publishing planner lifecycle steps: `queued`, `worker_assigned`, `guardrail_check`, `generating_sql`, `executing_sql`, `formatting`.

### 2.6 Enterprise RBAC Subsystem & Server-Driven UI (SDUI)
* **PostgreSQL 16 Enterprise RBAC Backend**: Fully migrated role-based access control from SQLite to PostgreSQL 16 with sub-3ms latency connection pooling and thread-safe execution.
* **Robust SQL Casting**: Added explicit `::text` casting across all parameterized queries to ensure strict PostgreSQL type compliance.
* **Fine-Grained Privilege Matrix**:
  * `allow_chatbot_access`: Master gate for conversational engine access.
  * `schema_layer`: Governs querying access to operational MDF schemas.
  * `about_section`: Governs visibility into underlying canonical database documentation.
  * `allow_download` / `allow_copy`: Controls data export and clipboard extraction.
  * `content_copy_protection`: Enforces CSS and event-level text selection barriers.
  * `devtools_protection`: Automated security lockout upon client inspection.
  * `pii_access`: Controls dynamic data masking for sensitive citizen identifiers.

### 2.7 High-Performance Query Cache & Frequency Analytics
* **Hybrid Exact & Semantic Cache**: Combines Valkey for deterministic exact-match query retrieval with Milvus vector search for high-confidence semantic similarity.
* **Cache Governance & Analytics**: Real-time hit-rate tracking, frequency counters, and selective cache purging through administrative APIs.

### 2.8 Chat History Row Capping & PostgreSQL 16 Consolidation
* **Storage Optimization**: Live queries continue to stream 100% of rows from MCP to the user. For history retention, `save_chat_turn()` strictly caps stored tabular records to `MAX_STORED_HISTORY_ROWS` (default: 20 rows).
* **Automated Legacy Trimming**: `trim_stored_messages_history()` automatically scans and trims oversized legacy result arrays in PostgreSQL during startup, reclaiming up to 95% of database storage.

### 2.9 GPU Router & Service Multiplexer
* **Transparent Network Routing (`gpu_router.py`)**: Dedicated HTTP/HTTPS reverse proxy facilitating communication between restricted DMZ jump servers and GPU computation nodes, with automated base path rewriting and path validation.

---

## 3. API & Protocol Specifications

| Endpoint / Action | Protocol | Description | Authorization |
| :--- | :--- | :--- | :--- |
| `POST /ask` (`action: "ask"`) | HTTP / SSE | Core NL2SQL query pipeline with streaming progress. | JWT / SSO Auth |
| `POST /ask` (`action: "history"`) | HTTP | Lists user chat sessions. | User Scoped |
| `POST /ask` (`action: "history_session"`) | HTTP | Fetches messages context for a session. | User Scoped |
| `POST /ask` (`action: "sdui_config"`) | HTTP | Returns active role, privileges, and feature flags. | JWT / SSO Auth |
| `POST /ask` (`action: "cancel"`) | HTTP | Sends cancellation signal to in-flight worker job. | Request Owner |
| `WS /ws/chat` | WebSocket | Bidirectional multiplexed socket for querying, live progress streaming, and administrative sync. | Token Handshake |

---

## 4. Verification & Deployment Guidelines

### 4.1 System Prerequisites
* **Python**: 3.10+
* **Database**: PostgreSQL 16
* **Vector Store**: Milvus Standalone 2.3+
* **Cache & Queue**: Valkey / Redis 7.2+
* **LLM / Embedding Services**: vLLM / Ollama (`nomic-embed-text-v1.5`, context window: 8192)

### 4.2 Key Configuration Parameters
| Parameter Key | Description | Default / Recommended |
| :--- | :--- | :--- |
| `POSTGRES_HOST` / `POSTGRES_PORT` | PostgreSQL 16 server host and port | Required |
| `POSTGRES_DB` | Application metadata and RBAC database | Required |
| `USE_POSTGRES_FOR_RBAC` | Directs RBAC lookups to PostgreSQL 16 | `true` |
| `VALKEY_HOST` / `VALKEY_PORT` | Valkey distributed cache and queue instance | Required |
| `MILVUS_HOST` / `MILVUS_PORT` | Milvus Standalone vector database instance | Required |
| `MILVUS_COLLECTION` | Target vector collection for MDF schemas | `mdf_schema_chunks` |
| `MDF_CHUNK_COL_LIMIT` | Column count threshold before table slicing | `35` |
| `MDF_CHUNK_SIZE` | Column slice partition size for wide tables | `30` |
| `MAX_EMBEDDING_CHARS` | Hard ceiling character limit for text embeddings | `4000` |
| `CHAT_HISTORY_MAX_STORED_ROWS` | Result row preview storage cap for chat history | `20` |

---

*CQE v1.5.6 Backend Release — Engineered for high-throughput, secure, enterprise data discovery.*
