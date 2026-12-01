# AP Citizen 360 — Conversational NL2SQL Intelligence Platform

> **Version 1.5.5** · FastAPI · LangGraph · Milvus · Valkey · PostgreSQL 16 · MCP · Impala/Hive

A production-grade natural-language-to-SQL backend for the **Andhra Pradesh Citizen 360** unified data platform. Converts plain-English questions into verified SQL queries against the AP Citizen 360 curated data model — spanning citizen identity, health, education, land, agriculture, property, vehicle, welfare, and financial dimensions — with full support for both local SQLite (development) and enterprise Impala/HiveServer2 (production) backends.

---

## Overview

The AP Citizen 360 NL2SQL platform is a multi-layered AI system that makes the `ap_citizen360` curated data warehouse queryable in plain language. It combines:

- **Semantic schema retrieval** — vector-similarity search over curated YAML-defined table schemas and few-shot NL→SQL exemplars stored in Milvus
- **Unstructured document RAG** — policy documents, circulars, and scheme guidelines indexed and retrievable alongside SQL schemas
- **LangGraph agentic orchestration** — intent classification, tool routing, self-correcting SQL generation, and answer synthesis in a stateful graph
- **Dual execution backends** — SQLite for local development; Kerberos-authenticated Impala/HiveServer2 for production CDP clusters
- **Live speech input** — real-time WebSocket-based audio transcription powered by Faster-Whisper for voice-driven queries

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                      Frontend / API Client                       │
│             POST /ask (action: ask, queue_status, etc.)         │
└─────────────────────────┬───────────────────────────────────────┘
                          │ (Non-blocking Enqueue)
┌─────────────────────────▼───────────────────────────────────────┐
│           Valkey FIFO Query Queue (valkey:query_queue)          │
│            Auto-fallback to in-memory async FIFO queue          │
└─────────────────────────┬───────────────────────────────────────┘
                          │ (Pulls 1-by-1 in arrival order)
┌─────────────────────────▼───────────────────────────────────────┐
│    Concurrent Consumer Worker Pool (Concurrency = N Workers)    │
│           Runs N LLM / LangGraph Queries in Parallel            │
└─────────────────────────┬───────────────────────────────────────┘
                          │
┌─────────────────────────▼───────────────────────────────────────┐
│              LangGraph Agent  (my_agent/)                        │
│                                                                  │
│   START → valkey_cache_check_node ──(HIT)──► tool_node ──► summarization_node ──► END
│                │                                                 │
│              (MISS)                                              │
│                │                                                 │
│           intent_node ──(greeting)──► greeting_node ──► END      │
│                │                                                 │
│       (data / hybrid)                                            │
│                │                                                 │
│   deterministic_search_node ──► tool_node (search_exact_fewshot) │
│                                      │                           │
│                             eval_fast_path_node                  │
│                           ┌──────────┴──────────┐                │
│             (score >= 0.99)                   (score < 0.99)     │
│                   │                                 │            │
│               tool_node (execute_sql)        initialize_node     │
│                   │                                 │            │
│                   │                           tool_node (RAG)    │
│                   │                                 │            │
│                   │                              llm_node        │
│                   │                                 │            │
│                   │                            tool_node (SQL)   │
│                   │                                 │            │
│                   │                    ┌────────────┴──────────┐ │
│                   │                (success)                (error)
│                   │                    │                       │ │
│                   ▼                    ▼                       ▼ │
│           summarization_node ◄── (verified) ◄────── verify_node  │
│                   │                                    │         │
│                   │                                 (retry)      │
│                   │                                    ▼         │
│                  END                                llm_node     │
└──────────┬──────────────────────┬───────────────────────────────┘
           │                      │
┌──────────▼──────────┐  ┌────────▼────────────────────────────┐
│   MCP RAG Server    │  │         MCP SQL Execution Server     │
│  (mcp_rag.py)       │  │  mcp_sql_execution.py  (SQLite)      │
│                     │  │  mcp_hive_execution.py (Impala)      │
│  retrive_schema_rag │  │  execute_sql (read-only SELECT)      │
│  retrive_mdf_schema │  └──────────────┬──────────────────────┘
│  search_documents   │                 │
│  search_exact_fewshot                 │
│  get_column_values  │  ┌──────────────▼─────────────┐
│  get_current_date   │  │   SQLite  /  Impala CDP    │
└──────────┬──────────┘  │   ap_citizen360 schema     │
           │             └────────────────────────────┘
┌──────────▼──────────────────────────┐  ┌─────────────────────────────┐
│          Milvus Standalone          │  │   Valkey Cache & Queue       │
│  • schema_chunks (Curated)          │  │  Tier-1: Exact match (hash)  │
│    - schema_store                   │  │  Tier-2: Semantic (Milvus    │
│    - few_shot_store                 │  │          cached_queries)     │
│    - document_store                 │  │  Max 300 queries, LRU evict  │
│  • mdf_schema_chunks (MDF Layer)    │  │  FIFO Query Queue + N Worker │
│    - mdf_store (2,123 tables)       │  └─────────────────────────────┘
│  • cached_queries ◄─────────────────┼──┘
└─────────────────────────────────────┘
```

---

## Data Model & Schema Architecture

The platform strictly segregates schema metadata into two isolated layers: **Curated Datamodels** (consumption/gold layer) and **MDF Datamodels** (source-system raw relational layer).

### 1. Curated Datamodels (`schema/curated_datamodels/tables/`)

High-integrity, analytically curated domain tables with join relationships:

| Domain | Directory | Tables | Description |
|---|---|---|---|
| **Citizen 360** | `ap_citizen360/` | 38 tables | Core citizen identity (`dim_person`, `dim_student`, `dim_household`), welfare entitlements, land, agriculture, assets, and event registries |
| **Community 360** | `community360/` | 43 tables | Public infrastructure and facility access (schools, anganwadis, hospitals, PHCs, police stations, fire stations, dams, reservoirs, overhead water tanks, storm-water drains, community hostels, FPS, blood banks, RBKs, parks, worship, electricity) |
| **SSP Pension** | `pension/` | 5 tables | Monthly additions, deletions, payorder disbursements, and realtime DBT transaction logs |

Curated table schemas are indexed into the Milvus Standalone `schema_chunks` collection (partition `schema_store`).

### 2. MDF Source Datamodels (`schema/mdf_datamodels/tables/`)

Ingested from **`Filtered_Metadata_DOU`** (2,123 tables total), capturing source relational schemas and fine-grained column attributes:

| Department / Entity | Directory | Tables | Key Source Tables / Schemas |
|---|---|---|---|
| **School Education** | `school_education/` | 45 tables | `student_registry_ap`, `ap_school_mst`, `ap_uid_present_otherstates`, `app_txn_student_attendance_details`, `cse_staff_details` (`sims_schattd_mdf_schema`) |
| **Transport** | `transport/` | 2,168 tables | Vehicle registrations, driving licenses, permits, tax ledgers, enforcement logs (`vahan_ap_mdf_schema`) |
| **Energy** | `energy/` | 1,065 tables | Sub-departments: `APCPDCL`, `APEPDCL`, `APSPDCL`, `APTRANSCO`, `APGENCO` — billing determinants, meters, HT/LT consumers (`energy_mdf_schema`) |
| **Civil Supplies** | `civil_supplies_pdsrcms/` | 35 tables | `ration_card_member_detail_master`, `gender_type`, `relationship`, `allocation`, `commodity_code` (`cs_public_mdf_schema`) |
| **GSWS** | `gsws/` | 36 tables | `gsws_hh_volunteer_mapping`, `gsws_sec_secretariat_master`, `gsws_demographic_details`, `gsws_hh_sixstep_cal` (`gswsonline_mdf_schema`) |
| **Public Health** | `public_health/` | 13 tables | `birth_data_final_upd`, `death_data_final_upd`, `birth_registrations_data_upd`, `death_registrations_data_upd` (`apsrdh_mdf_schema`) |
| **WDCW** | `women_development_and_child_welfare/` | 1,994 tables | Anganwadi centers, nutrition programs, maternal tracking, beneficiary master logs (`wdcw_mdf_schema`) |
| **Pension** | `pension/` | Dedicated schema | YSR Pension Kanuka beneficiary registries, disbursement status, grievance ledgers (`pensionap_mdf_schema`) |

* **Collection**: Indexed into dedicated Milvus collection `mdf_schema_chunks` (partition `mdf_store`) with 18 metadata fields including `sub_department`, `target_schema_db`, data types, column summaries, and column counts.
* **Strict Department Isolation**: When one or more departments are selected in the Frontend or requested in the query, RAG applies strict Milvus scalar filtering (`dept_name in [...] or target_schema_db in [...]`). Retrieval is strictly isolated to the chosen departments, preventing cross-domain schema confusion.
* **Single-Command Onboarding**: New or updated departments can be added with a single command (`register_mdf.py`), which validates YAMLs, auto-generates missing DDLs, syncs `schema/mdf_registry.json`, indexes column chunks into Milvus, and activates zero-code dynamic RAG routing.

---

## Components

| Component | Technology | Role |
|---|---|---|
| **API Server** | FastAPI 0.115.6 + Uvicorn 0.32.1 | REST endpoints, session management, streaming keepalives |
| **Valkey FIFO Queue** | `database/valkey_queue.py` | Strict FIFO query enqueueing, job state tracking, cancellation |
| **Parallel Worker Pool** | `database/valkey_queue.py` | Configurable $N$ parallel consumer workers executing LLM queries concurrently |
| **Agent Framework** | LangGraph 1.2.9 + LangChain Core 1.5.1 | Stateful multi-node graph, intent routing, self-correction |
| **MCP Protocol** | MCP 1.29.0 + langchain-mcp-adapters 0.3.1 | Tool transport between agent and execution servers |
| **Embedding Model** | Ollama `nomic-embed-text` (768-d) | Schema and document vectorization |
| **Chat Model** | Ollama (configurable — `qwen3.5` / `llama3.2` / others) | SQL generation and answer synthesis |
| **Vector Store** | Milvus Standalone (Strictly Standalone) | Multi-collection vector index (no embedded Milvus Lite) |
| **Curated Schema RAG** | `mcp_rag.py` → `retrive_schema_rag` tool | COSINE similarity search over `schema_chunks` (`schema_store` + `few_shot_store`) |
| **MDF Schema RAG** | `mcp_rag.py` → `retrive_mdf_schema_rag` tool | Semantic search & cross-department querying over `mdf_schema_chunks` |
| **Fast-Path Lookup** | `mcp_rag.py` → `search_exact_fewshot` tool | Dedicated golden question search in `few_shot_store` (>= 0.99 match) |
| **Distinct Values** | `mcp_rag.py` → `get_column_values` tool | Distinct categorical column lookup for precise SQL filtering |
| **Date Resolution** | `mcp_rag.py` → `get_current_date` tool | Academic and financial year date calculation |
| **Document RAG** | `mcp_rag.py` → `search_documents` tool | COSINE similarity search over `document_store` |
| **SQL Execution (Dev)** | `mcp_sql_execution.py` → SQLite | Read-only, validated SELECT execution |
| **SQL Execution (Prod)** | `mcp_hive_execution.py` → Impala via Impyla | Kerberos-authenticated Impala/HiveServer2 queries |
| **Query Cache** | `database/valkey_cache.py` — Valkey + Milvus Standalone | 2-tier cache: Tier-1 exact hash match (Valkey), Tier-2 semantic similarity (Milvus Standalone `cached_queries` collection) |
| **Unified Pipeline** | `pipeline.py` | Ingests Curated Schemas, Few-shots, and MDF Schemas (`Filtered_Metadata_DOU`) |
| **MDF Department Onboarder** | `register_mdf.py` | Single-command validation, file placement, and Milvus indexing for new MDF departments |
| **MDF Dynamic Registry** | `schema/mdf_registry.py` | Dynamic discovery and alias resolution for MDF department schemas without code edits |
| **Document Ingester** | `MCP/ingest_documents.py` | Parses PDF/DOCX/TXT into `document_store` (with OCR) |
| **Speech-to-Text** | `speech_to_text/` — Faster-Whisper | Live WebSocket PCM transcription |
| **Chart Generation** | `chart_generator.py` — Vega-Lite + vl-convert | LLM-assisted SVG chart rendering |
| **Schema Drift Tracker** | `schema_drift_tracker.py` | Detects schema drift between SQLite and Impala |
| **State Management** | SQLite (conversation history) | Per-user multi-session chat history |

---

## Vector Store Layout

The platform uses **Milvus Standalone** running over HTTP (`http://<host>:8000/milvus`). Local embedded Milvus Lite is strictly disallowed.

| Collection | Partition | Contents | Schema & Key Fields |
|---|---|---|---|
| `schema_chunks` | `schema_store` | Curated domain table YAMLs | `id`, `database_name`, `table_name`, `raw_ddl`, `embedding_text`, `entity_name`, `embedding` |
| `schema_chunks` | `few_shot_store` | NL→SQL exemplars (`new_fewshots.jsonl`) | Question embeddings mapped to verified golden SQL queries |
| `schema_chunks` | `document_store` | Chunked policy/guideline documents | Passages from PDF, DOCX, TXT guidelines |
| `mdf_schema_chunks` | `mdf_store` | 2,123 MDF tables (`Filtered_Metadata_DOU`) | 17 fields: `connection_id`, `db_type`, `source_db_name`, `source_schema_name`, `target_db_name`, `target_schema_db`, `dept_name`, `entity_name`, `table_name`, `column_count`, `columns_summary`, `raw_ddl`, `embedding_text`, `source_file`, `schema_layer`, `embedding` |
| `cached_queries` | `_default` | Verified query cache | Original query embedding mapped to exact verified SQL payload |

---

## Setup

### Prerequisites

- Python 3.11+
- [Ollama](https://ollama.com) running locally with required models pulled
- `uv` package manager (recommended) or `pip`

```bash
# Pull required Ollama models
ollama pull nomic-embed-text
ollama pull qwen3.5           # or your preferred chat model
```

### Installation

```bash
# 1. Create and activate virtual environment
uv venv
source .venv/bin/activate

# 2. Install dependencies
uv pip install -r requirements.txt
```

### Local Development Setup

```bash
# 3. Build empty SQLite schema database (required for SQL syntax verification)
python create_schema.py

# 4. Ingest Curated table schemas into Milvus Standalone schema_store (Citizen, Community, Pension)
#    Recursively scans ./schema/curated_datamodels/tables
python pipeline.py --config config.yaml

# 5. Ingest MDF Source Datamodels (all 2,123 tables) into Milvus Standalone mdf_store
#    Recursively scans ./schema/mdf_datamodels/tables
python pipeline.py --config config.yaml --mdf

# 6. Ingest all few-shot exemplars into Milvus Standalone few_shot_store (Citizen, Community, Pension)
#    Ingests all 390 exemplars in one pass
python pipeline.py --config config.yaml --fewshots new_fewshots.jsonl

# 7. Ingest few-shot suggestions & warm up Valkey cache
python ingest_suggestions.py --force --embed-missing

# 8. (Optional) Ingest unstructured documents (PDF, DOCX, TXT)
python MCP/ingest_documents.py
python MCP/ingest_documents.py --dry_run     # Preview without writing
python MCP/ingest_documents.py --disable_ocr # Skip OCR for embedded images
python MCP/ingest_documents.py --doc_dir /path/to/docs

# 9. Start the server
python -m uvicorn app:app --host 0.0.0.0 --port 8000
```

### Environment Configuration (`.env`)

| Variable | Description | Default |
|---|---|---|
| `HIVE_MCP_ENABLED` | `true` for Impala/Hive, `false` for SQLite | `false` |
| `OLLAMA_BASE_URL` | Ollama server URL | `http://localhost:11434` |
| `LLM_MODEL` | Chat model name | `qwen3.5` |
| `MILVUS_URI` | Milvus Standalone connection URI | `http://10.96.172.30:8000/milvus` |
| `VALKEY_URL` | Valkey/Redis connection URL | `redis://localhost:6379/0` |
| `CACHE_MAX_QUERIES` | Maximum number of queries stored in cache | `300` |
| `CACHE_SEMANTIC_THRESHOLD` | Cosine similarity threshold for Tier-2 semantic cache hits | `0.97` |

---

## Production Deployment (Hive/Impala Mode)

### Kerberos & Hadoop Prerequisites

> [!IMPORTANT]
> Kerberos tickets expire. Run steps 1–3 **every session** before starting the application.

```bash
# 1. Set Hadoop environment variables
export JAVA_HOME=/usr/lib/jvm/java-1.8.0-openjdk-1.8.0.492.b09-2.el9.x86_64/jre
export HADOOP_HOME=/usr/local/hadoop-3.3.6
export HADOOP_CONF_DIR=$HOME/hadoop-configuration
export PATH=$HADOOP_HOME/bin:$PATH
export CLASSPATH=$(hadoop classpath --glob)

# 2. Obtain Kerberos ticket
kinit <your-principal>

# 3. Validate all 7 environment checks (Java, Hadoop, Kerberos, HDFS, HiveServer2)
python MCP/hive_startup_check.py
```

### Enable Hive Mode

In `.env`:
```env
HIVE_MCP_ENABLED=true
```

### Deploying Code Updates (Server Push & Run Guide)

When pushing new code updates to the production/UAT server (Server 103), run the following steps to update and launch:

```bash
# 1. Pull latest code updates
git pull origin main

# 2. Trim legacy oversized history in PostgreSQL (optional but recommended)
python3 trim_history.py --max-rows 20

# 3. If Frontend code was updated, rebuild the production bundle:
cd ../Frontend
npm install
npm run build
cd ../ap_citizen360_v1.5.4

# 4. Start the server (runs database checks, auto-trims history, starts workers)
python3 run.py
# Or use the Linux daemon script:
# ./run.sh
```

---

### Chat History Row Capping & Memory Maintenance

In **v1.5.5**, SQL execution continues to deliver 100% of rows from MCP/Hive/Impala live to the user for full tables, search, filters, chart rendering, and CSV/Excel exports.

However, to prevent heavy database payloads and browser freeze when switching sessions:
- **Persistent Storage Capping**: Query results stored in PostgreSQL 16 and SQLite (`save_chat_turn`) are capped to `MAX_STORED_HISTORY_ROWS` (default: 20 rows, set via `CHAT_HISTORY_MAX_STORED_ROWS=20` in `.env`).
- **High-Speed Session Loading**: When retrieving chat history (`get_session_detail`), the backend guarantees messages return at most 20 rows and strips internal execution traces, dropping session payload sizes from megabytes down to kilobytes.
- **On-Demand Memory Trimming**: Run `python3 trim_history.py` to trim any legacy stored records:
  ```bash
  python3 trim_history.py --dry-run        # Preview records eligible for trimming
  python3 trim_history.py --max-rows 20     # Execute trimming & reclaim storage
  ```

---

### First-Time Server Deployment

```bash
# 1. Ingest all curated schemas (Citizen, Community, Pension) from schema/curated_datamodels/tables
python pipeline.py --config config.yaml

# 2. Ingest all MDF source schemas (all 2,123 tables in progressive batches of 100)
python pipeline.py --config config.yaml --mdf --batch_size 100

# 3. Ingest all few-shots (Citizen, Community, Pension) in one pass
python pipeline.py --config config.yaml --fewshots new_fewshots.jsonl

# 4. Ingest few-shot suggestions & warm up Valkey cache
python ingest_suggestions.py --force --embed-missing

# 5. Start the server
python -m uvicorn app:app --host 0.0.0.0 --port 8000
```

### SQLite vs Hive/Impala — What Changes

| | SQLite (`false`) | Hive/Impala (`true`) |
|---|---|---|
| **SQL execution** | `mcp_sql_execution.py` → SQLite | `mcp_hive_execution.py` → Impala |
| **SQL dialect** | No `db.table` prefix | Requires `curated_datamodels.table` prefix |
| **DDL preprocessing** | Strips Iceberg keywords; converts types | Returns raw catalog DDL |
| **LLM system prompt** | SQLite-tuned | Hive/Impala-tuned |
| **Timestamptz handling** | Native | Auto-rewritten to string casts (KeyError 22 fix) |

### Known Production Quirk — KeyError 22 (Handled Automatically)

Impala cannot process `timestamptz` columns (`created_date`, `updated_date`). The Hive execution layer automatically rewrites SQL and casts affected columns to strings — no action needed. To add more affected columns, edit `execution.timestamptz_columns` in [`MCP/hive_config.yaml`](MCP/hive_config.yaml).

### Hive SQL Dialect — HAVING Clause

Apache Hive and Impala do **not** support select-list aliases inside `HAVING`:

```sql
-- ❌ Fails on Hive/Impala
SELECT district_name, AVG(attendance_pct) AS avg_att
FROM ... GROUP BY district_name HAVING avg_att < 55

-- ✅ Correct — repeat the expression or use a CTE
SELECT district_name, AVG(attendance_pct) AS avg_att
FROM ... GROUP BY district_name HAVING AVG(attendance_pct) < 55
```

---

## Pipeline Configuration (`config.yaml`)

```yaml
yaml_dir: ./schema/curated_datamodels/tables   # recursive YAML scan for curated models

embedding:
  provider: ollama          # openai | sentence_transformers | ollama
  model: nomic-embed-text   # dim=768
  batch_size: 32

vector_db:
  provider: milvus
  milvus:
    uri: http://10.96.172.30:8000/milvus   # Milvus Standalone URI
    collection: schema_chunks
    dim: 768
    metric_type: COSINE

mdf_vector_db:
  collection_name: mdf_schema_chunks
  partition_name: mdf_store
```

Pipeline CLI options:
```bash
# Ingest curated tables (from schema/curated_datamodels/tables):
python pipeline.py --config config.yaml

# Ingest MDF source tables (from schema/mdf_datamodels/tables):
python pipeline.py --config config.yaml --mdf

# Ingest MDF source tables for a specific department (e.g. school_education):
python pipeline.py --config config.yaml --mdf --department school_education

# Ingest few-shots:
python pipeline.py --config config.yaml --fewshots new_fewshots.jsonl

# Override curated yaml_dir at runtime:
python pipeline.py --config config.yaml --yaml_dir ./path/to/other/yamls
```

### Single-Command MDF Department Onboarding (`register_mdf.py`)

When you receive new department table schemas (as `.yaml` files) for MDF, you can onboard them end-to-end with a single command without modifying any application code.

`register_mdf.py` automates:
1. **Validation & DDL Auto-Generation**: Validates table YAML structures (`table_name`, `columns`). If `raw_ddl` is missing, it auto-generates a valid Hive/Impala `CREATE TABLE <database>.<table_name> (...)` definition.
2. **Directory Management**: Organizes YAML files into `schema/mdf_datamodels/tables/<department>/`.
3. **Dynamic Registry Sync**: Updates `schema/mdf_registry.json` with table counts, canonical database mappings, and fuzzy query aliases.
4. **Milvus Indexing**: Runs chunking and embedding directly into `mdf_schema_chunks` (`mdf_store` partition) in Milvus.
5. **Zero-Code RAG & Agent Activation**: `MCP/mcp_rag.py` and `my_agent/utils/nodes.py` dynamically recognize the new department and prompt rules immediately.

#### Usage Examples:

```bash
# 1. Onboard a folder of YAMLs for a new department (e.g., energy / apspdcl)
python register_mdf.py /path/to/energy_yamls --dept energy --database apspdcl

# 2. Dry run first to validate schema files without writing to Milvus
python register_mdf.py /path/to/energy_yamls --dept energy --database apspdcl --dry-run

# 3. Ingest YAMLs already placed in schema/mdf_datamodels/tables/<dept>/
python register_mdf.py --dept energy

# 4. Re-index and sync all existing MDF departments in schema/mdf_datamodels/tables/
python register_mdf.py --all
```

#### CLI Flags:

| Flag | Description |
|---|---|
| `[path]` or `--dir <DIR>` | Path to a single YAML file or directory of YAMLs to ingest (omit when using `--all`) |
| `--dept, --department <NAME>` | Department slug/name (e.g. `energy`, `transport`, `school_education`, `revenue`) |
| `--database, --db <DB>` | Default target Impala/Hive database name if omitted in individual YAML files |
| `--all` | Scan and sync all departments already present in `schema/mdf_datamodels/tables/` |
| `--dry-run` | Validate YAML files and show what would be done without writing to Milvus |
| `--recreate` | Force recreate the Milvus `mdf_schema_chunks` collection (applies latest fields like `sub_department`) |
| `--batch-size, --batch_size <N>` | Progressive batch size for embedding and vector insertion (default: `64`) |
| `--config <FILE>` | Path to configuration file (default: `config.yaml`) |

---

### Column-Aware Schema Chunking & Embedding Context Window Guardrails

#### Why Chunking Was Introduced
In large enterprise databases, relational tables frequently possess dozens or hundreds of columns (e.g., Energy billing determinants with 120+ columns, or WDCW beneficiary registries with 80+ columns). 

When serializing an entire table's DDL and column descriptions into a single embedding string, the payload often reaches **15,000–30,000+ characters**. Even when executing with a pipeline batch size of 1 (`batch_size=1`), this single prompt exceeds the token context window of embedding models (e.g., 512 tokens for MiniLM/BGE, or 2,048 tokens for standard vLLM configurations), triggering:
```
BadRequestError: 400 - This model's maximum context length is 2048 tokens. However, you requested 4210 tokens.
```

#### How Column-Aware Chunking Operates
1. **Column Slicing**: When loading MDF schemas (from CSVs or YAML files), tables with column counts exceeding `MDF_CHUNK_COL_LIMIT` (default: **35**) are automatically sliced into distinct chunks of `MDF_CHUNK_SIZE` (default: **30** columns). Tables under 35 columns remain in a single chunk.
2. **Contextual Sub-Headers**: Each chunk receives an informative header detailing the table, schema, and column range:
   ```
   Table application_energy_meters (Part 1/4, columns 1–30 of 105) in MDF schema energy_mdf_schema (database: energy_mdf_schema).
   Department: energy. Entity / Sub-Department: APCPDCL.
   Columns: ACCT_ID (VARCHAR2(15)), USCNO (VARCHAR2(13)), MTR_NO (VARCHAR2(20)), ...
   ```
3. **Deterministic Chunk Identifiers**: Chunks receive deterministic UUIDs derived via `uuid5(NAMESPACE_DNS, f"{target_schema}_{tbl}_chunk_{c_idx}")`. Re-indexing is idempotent and never creates orphaned duplicate vectors.
4. **Hard Character Limit Guardrail**: The environment variable `MAX_EMBEDDING_CHARS` (default: **4,000** characters) strictly clamps any individual embedding string before sending it to the embedding provider, guaranteeing that context windows are never crossed.
5. **Configurable Environment Variables**:
   ```bash
   MAX_EMBEDDING_CHARS=4000    # Maximum characters per embedding text (default: 4000)
   MDF_CHUNK_COL_LIMIT=35      # Max columns before splitting into chunks (default: 35)
   MDF_CHUNK_SIZE=30           # Number of columns per chunk (default: 30)
   ```

---

### How to Update Milvus Schema to Add `sub_department` Field (e.g., Energy Department)

#### Why `sub_department` Is Needed
Certain departments—notably **Energy**—segregate their data across multiple autonomous operating entities and distribution companies (DISCOMs):
- `APCPDCL` (Central Power Distribution Company of AP)
- `APEPDCL` (Eastern Power Distribution Company of AP)
- `APSPDCL` (Southern Power Distribution Company of AP)
- `APTRANSCO` (Transmission Corporation of AP)
- `APGENCO` (Power Generation Corporation of AP)

Without a dedicated `sub_department` scalar field in Milvus, vector search cannot distinguish or filter queries targeting a specific DISCOM.

#### Schema Field Definition
The Milvus collection `mdf_schema_chunks` includes the following schema definition for sub-department routing:
```python
schema.add_field(field_name="sub_department", datatype=DataType.VARCHAR, max_length=256)
```

#### How to Update / Migrate the Milvus Schema

##### Option 1: Automatic Re-creation via CLI (Recommended)
`pipeline.py` and `register_mdf.py` include built-in schema introspection. When connecting to Milvus, `ensure_mdf_collection()` inspects the fields of `mdf_schema_chunks`. If `sub_department` is missing from the existing collection, it automatically drops the legacy collection and recreates the updated schema.

To explicitly recreate the collection and index your department:
```bash
# Recreate mdf_schema_chunks with sub_department and index Energy:
python register_mdf.py --recreate --dept energy --batch-size 64

# Or recreate and index ALL MDF departments at once:
python register_mdf.py --recreate --all --batch-size 64
```

##### Option 2: Direct Python Command (Milvus Administrator)
If you prefer to inspect and migrate the collection directly via Python on your server:
```python
from pymilvus import MilvusClient
import os

client = MilvusClient(uri=os.getenv("MILVUS_URI", "http://10.96.172.30:8000/milvus"))

# 1. Inspect existing fields
desc = client.describe_collection("mdf_schema_chunks")
existing_fields = {f["name"] for f in desc.get("fields", [])}
print("Current fields in mdf_schema_chunks:", existing_fields)

# 2. If 'sub_department' is missing, drop legacy collection
if "sub_department" not in existing_fields:
    print("Dropping legacy mdf_schema_chunks collection...")
    client.drop_collection("mdf_schema_chunks")
    print("Dropped. Now run 'python register_mdf.py --all' to rebuild with sub_department.")
else:
    print("Collection already contains 'sub_department' field.")
```

---

### End-to-End Server Ingestion Guide ("How to Do Everything")

Follow these steps when moving the codebase to your production or GPU server:

#### Step 1: Pull the Latest Code on Your Server
```bash
cd /path/to/ap_citizen360_v1.5.4
git pull origin main
```

#### Step 2: Configure Environment Variables
Ensure `/path/to/ap_citizen360_v1.5.4/.env` contains the correct endpoints for Milvus and your embedding model:
```bash
# Milvus Standalone Endpoint
MILVUS_URI=http://10.96.172.30:8000/milvus

# Embedding Provider (vLLM or Ollama)
EMBEDDING_PROVIDER=vllm
VLLM_EMBEDDING_BASE_URL=http://10.96.172.30:8000/v1
VLLM_EMBEDDING_MODEL=nomic-embed-text-v1.5

# Guardrails to prevent context window overflow
MAX_EMBEDDING_CHARS=4000
MDF_CHUNK_COL_LIMIT=35
MDF_CHUNK_SIZE=30
```

#### Step 3: Run the Ingestion Command
To re-index with chunking and ensure the `sub_department` field is applied in Milvus:

```bash
# Ingest and index the Energy department:
python register_mdf.py --recreate --dept energy --batch-size 64

# OR synchronize and re-index ALL MDF departments (School Education, Transport, Energy, Health, Civil Supplies, GSWS, WDCW, Pension):
python register_mdf.py --recreate --all --batch-size 64
```

> **Progressive Batching**: If your GPU server has limited embedding memory, you can lower `--batch-size` to `16` or `32`. The chunking ensures that no single record ever crosses the model's token limit.

#### Step 4: Verify with Built-in Smoke Test
`register_mdf.py` runs a 4th verification step automatically upon completion, executing a semantic search against Milvus and printing the top retrieved tables and cosine similarity scores:
```
[4/4] Running verification smoke-test query...
✅ Smoke test PASSED! Retrieved 3 matching MDF table(s):
       • energy_mdf_schema.application_energy_meters (score: 0.8842)
       • energy_mdf_schema.aadhaar_link (score: 0.8419)
       • energy_mdf_schema.bill_determts (score: 0.8115)
```

#### Step 5: Start or Restart the Backend
```bash
# Restart backend service
uvicorn app:app --host 0.0.0.0 --port 8000 --reload
```

---

### Multi-Department Selection & Strict Retrieval Isolation

#### Department Separation
- **Curated Layer**: Strictly maps to `ap_citizen360` / `ap_community360` analytical Iceberg datamodels. Accessed via the **Curated** slider mode in the chat interface.
- **Schema Layer**: Maps to the 8 raw relational MDF source schemas:
  - `school_education` (`sims_schattd_mdf_schema`)
  - `transport` (`vahan_ap_mdf_schema`)
  - `energy` (`energy_mdf_schema`)
  - `civil_supplies_pdsrcms` (`cs_public_mdf_schema`)
  - `gsws` (`gswsonline_mdf_schema`)
  - `public_health` (`apsrdh_mdf_schema`)
  - `women_development_and_child_welfare` (`wdcw_mdf_schema`)
  - `pension` (`pensionap_mdf_schema`)

#### Multi-Department Isolation Mechanism
In the Frontend, users can select one or more specific departments from the dropdown (e.g. *Transport* + *School Education*). 
- When sent to the backend, `MCP/mcp_rag.py` translates this into an exact scalar filter:
  ```python
  filter_expr = f'dept_name in ["transport", "school_education"] or target_schema_db in ["vahan_ap_mdf_schema", "sims_schattd_mdf_schema"]'
  ```
- **Zero Cross-Query Leakage**: Retrieval is strictly isolated to only the selected departments. Tables from unselected departments (such as Energy or Health) are never returned in RAG results.
- **Composite Prompts**: In `my_agent/utils/nodes.py`, the agent injects isolated DDL blocks prefixed with explicit schema qualifications (`schema_name.table_name`), instructing the LLM to write multi-department JOINs across only the authorized schemas.

Supported embedding providers and their dimensions:

| Provider | Model | Dimension |
|---|---|---|
| Ollama | `nomic-embed-text` | 768 |
| Ollama | `mxbai-embed-large` | 1024 |
| OpenAI | `text-embedding-3-small` | 1536 |
| Sentence Transformers | `all-MiniLM-L6-v2` | 384 |
| Sentence Transformers | `BAAI/bge-base-en-v1.5` | 768 |

---

## Agent Flow & Self-Correction

The LangGraph agent implements a stateful, multi-node graph with fast-path execution and error-only self-correction:

```
START
  │
  ▼
intent_node
  ├──(greeting)──────► greeting_node ──► END
  │
  ├──(document_query)► doc_search_node ──► tool_node ──► synthesize_node ──► END
  │
  └──(data_query)────► deterministic_search_node ──► tool_node (search_exact_fewshot)
                                                           │
                                                  eval_fast_path_node
                                                ┌──────────┴──────────┐
                                  (match >= 0.99)                   (match < 0.99)
                                        │                                 │
                                    tool_node (execute_sql)        initialize_node
                                        │                                 │
                                        │                           tool_node (retrive_schema_rag)
                                        │                                 │
                                        │                              llm_node
                                        │                                 │
                                        │                            tool_node (execute_sql)
                                        │                                 │
                                        │                    ┌────────────┴──────────┐
                                        │                (success)                (error)
                                        │                    │                       │
                                        ▼                    ▼                       ▼
                                summarization_node ◄── (verified) ◄────── verify_node
                                        │                                    │
                                        │                                 (retry)
                                        │                                    ▼
                                       END                                llm_node
```

### Node Responsibilities

| Node | Responsibility |
|---|---|
| `valkey_cache_check_node` | **NEW (v1.5.4)** — First node in the graph. Performs Tier-1 exact-match (Valkey hash) then Tier-2 semantic similarity (Milvus). On HIT, restores `intent` + `department_scope` from cache and routes straight to `tool_node (execute_sql)`. |
| `intent_node` | Classifies user intent (`data_query`, `document_query`, `greeting`) and extracts entities/scope |
| `greeting_node` | Returns friendly welcome response for conversational inputs without tool execution |
| `deterministic_search_node` | Triggers exact golden question vector search (`search_exact_fewshot`) against `few_shot_store` |
| `eval_fast_path_node` | Evaluates fewshot similarity; routes $\ge 0.99$ directly to `execute_sql` and $< 0.99$ to `initialize_node` |
| `initialize_node` | Forces schema retrieval tool call (`retrive_schema_rag`) when novel SQL generation is required |
| `llm_node` | Generates SQL query using the retrieved schema DDLs, foreign key relationships, and fewshot exemplars |
| `tool_node` | Executes MCP tools (`retrive_schema_rag`, `search_exact_fewshot`, `execute_sql`, `search_documents`, etc.) |
| `verify_node` | Error-recovery node; inspects failed SQL execution, saves successful SQL to Valkey cache, and initiates targeted RAG re-retrieval / retry |
| `summarization_node` | Translates raw database rows into a clear, user-facing natural language response |
| `doc_search_node` | Triggers document vector search (`search_documents`) for policy and guideline queries |
| `synthesize_node` | Summarizes retrieved document passages into an attributed natural language answer |

### Execution & Self-Correction Flow

1. **Exact-Match Fast Path:** If `eval_fast_path_node` finds a match $\ge 0.99$, it extracts the golden SQL, executes it via `execute_sql`, and skips directly to `summarization_node` (0 LLM generation calls).
2. **Success Bypass:** If `llm_node` generated a query and `execute_sql` succeeded (`status != "error"`), `after_tool_node` immediately routes to `summarization_node`, avoiding unnecessary verification loops.
3. **Self-Correction on Error:** If SQL execution fails (`status == "error"`), `verify_node` formats the error and failed SQL into a corrective prompt (or triggers forced re-retrieval), looping back to `llm_node` to heal the query.

---

## API Reference

Full contract: [`API_CONTRACT.md`](API_CONTRACT.md) · Interactive docs: `GET /docs`

### Base URL

```
http://localhost:8000         # local development
http://<server-host>:8000    # remote
```

### Endpoints

| Method | Path | Description |
|---|---|---|
| `GET` | `/health` | Liveness check with Ollama model availability |
| `POST` | `/ask` | Unified NL2SQL, history, chart, and session management endpoint |

### `/ask` — Unified Endpoint

All operations are multiplexed through `/ask` via the `action` field:

| Action | Description |
|---|---|
| `"ask"` *(default)* | Convert a natural-language question to SQL and return results |
| `"cancel"` | Cancel an in-flight request by `request_id` |
| `"history"` | List all session summaries for a username |
| `"history_session"` | Retrieve full message history for a session |
| `"delete_session"` | Delete a specific session |
| `"clear_history"` | Clear all sessions for a username |
| `"chart"` | Generate an SVG chart from query result data |

#### Quick Example

```bash
curl -X POST http://localhost:8000/ask \
  -H "Content-Type: application/json" \
  -d '{
    "username": "analyst",
    "action": "ask",
    "question": "How many class 6 students dropped out in 2025 in Anantapur?",
    "session_id": "session_abc"
  }'
```

```json
{
  "sql": "SELECT COUNT(*) FROM ap_citizen360.dim_student WHERE ...",
  "result": [{ "COUNT(*)": 47 }],
  "username": "analyst"
}
```

---

## Unstructured Document RAG

Place documents (PDF, DOCX, TXT) in the `documents/` directory and run:

```bash
python MCP/ingest_documents.py
```

The pipeline:
1. Parses PDFs using **PyMuPDF** (with font/heading detection)
2. Parses DOCX using **python-docx** (preserving headings and paragraphs)
3. Applies **RapidOCR** to extract text embedded in images (no system dependencies needed)
4. Chunks text into overlapping passages
5. Embeds and upserts into the `document_store` Milvus partition

At query time, `intent_node` routes policy/guideline questions to `doc_search_node`, which performs vector search and passes retrieved passages to `synthesize_node` for LLM-driven summarization.

---

## Live Speech-to-Text

The `speech_to_text/` module exposes a WebSocket endpoint for real-time audio transcription:

- **Model**: Faster-Whisper (configurable model size)
- **Input**: Raw PCM binary chunks over WebSocket
- **Output**: Streaming transcription events (segments with timestamps)
- **Sessions**: Managed concurrently with configurable limits

See [`speech_to_text/FRONTEND_LIVE_AUDIO.md`](speech_to_text/FRONTEND_LIVE_AUDIO.md) for frontend integration.

---

## Schema Drift Tracking

`schema_drift_tracker.py` compares the active schema against:
- A baseline SQLite snapshot
- The production Impala catalog

It detects added, removed, and type-changed columns, and generates drift reports to prevent silent schema mismatches from breaking queries.

---

## Project Structure

```
ap_citizen360_v1.5.4/
├── app.py                          # FastAPI application & session management
├── pipeline.py                     # Schema injection & few-shot indexing pipeline (Milvus Standalone)
├── register_mdf.py                 # Single-command MDF department onboarding & indexing CLI
├── config.yaml                     # Pipeline configuration (curated & MDF collections)
├── requirements.txt                # Python dependencies
├── langgraph.json                  # LangGraph Studio configuration
│
├── Filtered_Metadata_DOU/          # Raw metadata CSVs across 5 departments (2,123 tables)
│   ├── civil_supplies_pdsrcms/     # 35 tables (Ration cards, commodities, allocations)
│   ├── gsws/                       # 36 tables (Secretariats, volunteers, households)
│   ├── public_health/              # 13 tables (Births, deaths, registrations)
│   ├── school_education/           # 45 tables (Students, schools, attendance, teachers)
│   └── women_development_and_child_welfare/ # 1,994 tables (Anganwadi, nutrition, maternal)
│
├── schema/
│   ├── paths.py                    # Path resolution for curated and MDF directories
│   ├── mdf_registry.py             # Dynamic MDF department discovery and alias lookup
│   ├── mdf_registry.json           # Catalog of registered MDF departments, DBs & aliases
│   ├── curated_datamodels/         # Curated consumption layer (Gold analytical marts)
│   │   ├── database.yaml           # Database-level metadata
│   │   ├── joins/                  # Cross-table join definitions
│   │   └── tables/                 # 86 per-table YAML schemas
│   │       ├── ap_citizen360/      # 38 tables (Curated Citizen 360)
│   │       ├── community360/       # 43 tables (Curated Community 360)
│   │       └── pension/            # 5 tables (Curated SSP Pension)
│   └── mdf_datamodels/             # MDF source relational layer (2,123 tables)
│       └── tables/                 # Generated per-table YAML schemas with column metadata
│           ├── civil_supplies_pdsrcms/
│           ├── gsws/
│           ├── public_health/
│           ├── school_education/
│           └── women_development_and_child_welfare/
│
├── my_agent/                       # LangGraph agent
│   ├── agent.py                    # Graph definition & compilation
│   └── utils/
│       ├── nodes.py                # All graph node implementations
│       ├── tools.py                # MCP tool initialization
│       ├── state.py                # AgentState TypedDict
│       ├── chart_generator.py      # Vega-Lite SVG chart generation
│       └── ollama_check.py         # Ollama model availability check
│
├── MCP/                            # Model Context Protocol servers
│   ├── mcp_rag.py                  # Schema + document + MDF retrieval tools
│   ├── mcp_sql_execution.py        # SQLite execution server
│   ├── mcp_hive_execution.py       # Impala/HiveServer2 execution server
│   ├── hive_executor.py            # Kerberos-authenticated Impala client
│   ├── hive_startup_check.py       # 7-check Hadoop environment validator
│   ├── build_milvus_index.py       # Schema → Milvus Standalone indexer
│   ├── ingest_documents.py         # Document → Milvus Standalone ingestion
│   ├── hive_config.yaml            # Hive connection & execution config
│   └── mcp_rag.yaml                # RAG server config
│
├── database/
│   ├── valkey_cache.py             # 2-tier Valkey + Milvus Standalone query cache manager
│   ├── valkey_queue.py             # Valkey FIFO queue + parallel worker pool
│   ├── suggestions.py              # Suggestion engine using Milvus Standalone few-shots
│   ├── redis_cache.py              # Legacy rate-limiting cache
│   └── schema.db                   # SQLite empty schema database (syntax verification)
│
├── speech_to_text/                 # Live transcription service
│   ├── live.py                     # WebSocket session management
│   ├── transcriber.py              # Faster-Whisper integration
│   └── schemas.py                  # Pydantic response models
│
├── citizen360_canonical_schema.json # Canonical data model (JSON Schema)
├── new_fewshots.jsonl              # 390 exemplars across Citizen, Community, & Pension
├── inspect_distinct_values.py      # Inspect distinct categorical values in curated models
├── inspect_mdf_distinct_values.py  # Inspect & inject distinct values in MDF models
├── schema_drift_tracker.py         # Schema change detection
├── create_schema.py                # SQLite schema creation & sample data
└── documents/                      # Unstructured documents for RAG
```

---

## Development & Testing

```bash
# Test few-shot RAG retrieval
python test_fewshot_rag.py

# Test full agent generation
python test_generation.py

# Test Impala few-shot execution
python test_fewshots_impala.py

# Inspect Impala schema
python inspect_remote_schema.py

# Inspect distinct column values (Curated models)
python inspect_distinct_values.py

# Inspect distinct column values (MDF models)
python inspect_mdf_distinct_values.py

# Check YAML schema validity
python check_yamls.py

# Schema drift detection (SQLite ↔ Impala)
python schema_drift_tracker.py
```

---

## Key Design Decisions

- **MCP (Model Context Protocol)** is used as the tool transport layer between the LangGraph agent and execution backends. This keeps SQL execution servers isolated, composable, and swappable — the agent never directly imports database drivers.
- **Strict Milvus Standalone Network Architecture**: Embedded Milvus Lite (`.db` SQLite-backed storage) is completely eliminated across the entire codebase. All vector search, schema indexing, and semantic query caching strictly connect to network-accessible Milvus Standalone instances over HTTP/HTTPS (`MILVUS_URI`). In offline development, schema tools fall back cleanly to local YAML parsing without spawning local SQLite vector stores.
- **Strict Schema Layer Isolation & MDF Cross-Querying**: The platform strictly divides schemas into Curated Datamodels (`schema/curated_datamodels/tables/`) and MDF Source Datamodels (`schema/mdf_datamodels/tables/`). Cross-querying is strictly scoped to the MDF layer — the RAG tool `retrive_mdf_schema_rag` can cross-retrieve and reason across any of the 5 raw source departments (School Education, Health, Civil Supplies, GSWS, WDCW) while keeping curated analytical gold models (`schema_chunks`) pristine and unpolluted.
- **2-Tier Query Cache** (`valkey_cache_check_node`) sits at the very top of the graph — before `intent_node`. Tier-1 is an exact MD5 hash lookup in Valkey (sub-millisecond). Tier-2 is a cosine-similarity search in Milvus Standalone (`cached_queries` collection). On any cache hit, the entire LLM generation, RAG retrieval, and verification pipeline is bypassed. SQL, `intent`, and `department_scope` are restored from cache and routed directly to `execute_sql`.
- **Intent classification** runs before any tool call, preventing unnecessary schema lookups for greetings, simple follow-ups, or document queries.
- **Dual backend support** (`HIVE_MCP_ENABLED`) lets the same agent code serve local development (SQLite) and production (Impala) without code changes — only a `.env` flag flip.
- **Retry-on-error** in `verify_node` surfaces the actual SQL error back to the LLM context, enabling dialect-aware self-correction rather than generic retry.
- **Milvus partitioning** (schema / few-shot / document / mdf) keeps retrieval semantics clean — each RAG tool targets only its designated collection and partition per query type.
- **Deterministic fast-path** (`deterministic_search_node`) attempts keyword-based schema lookup before invoking the full LLM generation chain, reducing latency for common queries.

---

## License

Internal / Government of Andhra Pradesh — Not for public distribution.
