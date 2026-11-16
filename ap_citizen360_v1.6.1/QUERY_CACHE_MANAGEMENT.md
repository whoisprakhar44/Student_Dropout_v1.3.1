# AP Citizen 360 — Query Cache Governance & Operations Guide (v1.5.4)

## Overview
This document outlines the architecture, dashboard switch controls, forced miss distance evaluation, and backup/delete/import management capabilities implemented for query caching (Tier 1 Valkey exact match & Tier 2 Milvus semantic similarity) in **`ap_citizen360_v1.5.4`**.

---

## 1. Dashboard Cache Hit Switch & Control

An administrative master switch is available under the **"Query Cache"** tab in the Admin Dashboard (`/dashboard`).

### Behavior:
* **Cache Hit ON (Default / Active)**:
  * Incoming user queries are evaluated against Tier 1 (Valkey exact match via MD5 hash) and Tier 2 (Milvus Standalone semantic similarity with cosine similarity $\ge 0.96$).
  * If a match is found, SQL generation is bypassed, executing the cached SQL directly.
* **Cache Hit OFF (Force Miss Mode)**:
  * When turned **OFF**, cache hits are actively suppressed.
  * Even if a query matches an exact key or exceeds the semantic threshold, the system:
    1. Evaluates Tier 1 exact match in Valkey and reports whether it exists.
    2. Runs Milvus semantic search and retrieves top candidate matches.
    3. Prints all candidate distances and cosine similarity scores to the console and logger.
    4. Outputs the notification:
       ```text
       [!] force miss cache turned off - proceeding to generate sql next node
       ```
    5. Returns `None`, routing execution to `intent_node` $\rightarrow$ `initialize_node` $\rightarrow$ `tool_node` $\rightarrow$ `llm_node` to synthesize fresh SQL with LLM reasoning.
  * Administrators can toggle this setting **ON or OFF at any time** without restarting the application server.

---

## 2. Console & Terminal Log Format During Force Miss

When the Cache Hit switch is turned **OFF**, queries hitting the pipeline display clear ASCII-safe distance inspection outputs:

```text
===========================================================================
[CACHE HIT DISABLED] Evaluating query: "how many students in visakhapatnam?"
  * Tier 1 Valkey Exact Match: FOUND (Hash: 7a076969a803b1c3a0daf94928328496)
    Target SQL: SELECT COUNT(*) FROM ap_citizen360.student_master WHERE district = 'Visakhapatnam'...
  * Tier 2 Milvus Semantic Candidates & Distances (threshold=0.96):
    [1] Distance: 0.0412 | Similarity: 0.9794 | [EXCEEDS THRESHOLD - WOULD HIT] | Candidate Query: "count of students in visakhapatnam district"
    [2] Distance: 0.1250 | Similarity: 0.9375 | [BELOW THRESHOLD] | Candidate Query: "total students enrolled in vizag"
  [!] force miss cache turned off - proceeding to generate sql next node
===========================================================================
```

---

## 3. Cache Maintenance Operations (Backup, Delete, Import)

The Admin Dashboard provides dedicated buttons in the Query Cache tab:

### 1. Backup Cache
* **Endpoint**: `GET /api/admin/cache/backup`
* **Action**: Downloads a JSON file named `query_cache_backup_<YYYYMMDD_HHMMSS>.json`.
* **Payload Contents**:
  * Metadata: timestamp, version, total query count, cache hit toggle state.
  * Array of cached items: MD5 hash, hit scores from Valkey `query_hits` ZSET, and query payload (original query, SQL, department scope, intent).

### 2. Delete / Clear Cache
* **Endpoint**: `POST /api/admin/cache/delete`
* **Action**: Shows confirmation modal, then:
  * Scans and deletes all `query_cache:*` keys in Valkey.
  * Resets the `query_hits` eviction ZSET.
  * Drops and re-initializes the Milvus Standalone `cached_queries` collection.
  * Records the action in administrative audit trail logs.

### 3. Import Cache
* **Endpoint**: `POST /api/admin/cache/import`
* **Action**: Accepts either a `multipart/form-data` file upload (`.json` backup file) or raw JSON body.
  * Restores `query_cache:<hash>` keys in Valkey.
  * Restores query hit counts into `query_hits` ZSET.
  * Generates normalized embeddings and inserts query records into the Milvus `cached_queries` collection.
  * Displays a live toast confirmation showing the count of imported queries.

---

## 4. REST API Reference

| Method | Endpoint | Description | Auth Required |
|---|---|---|---|
| `GET` | `/api/admin/cache/status` | Returns cache hit toggle state, total queries, threshold, and Valkey/Milvus link status | Admin Session |
| `POST` | `/api/admin/cache/toggle` | Toggles query cache hit enforcement (`{"is_enabled": true/false}`) | Admin Session |
| `GET` | `/api/admin/cache/backup` | Exports all cached queries as an attachment JSON download | Admin Session |
| `POST` | `/api/admin/cache/delete` | Clears all cached queries from Valkey and Milvus | Admin Session |
| `POST` | `/api/admin/cache/import` | Restores cache from uploaded JSON backup file or JSON payload | Admin Session |

---

## 5. Modified Files Summary

* [valkey_cache.py](file:///d:/Office/Student_Dropout_v1.3.1-main/ap_citizen360_v1.5.4/database/valkey_cache.py):
  * Added `is_cache_hit_enabled()`, `set_cache_hit_enabled()`, `get_cache_status()`.
  * Updated `check_cache()` to inspect exact match and Milvus candidates, print distances, emit notice `force miss cache turned off`, and return `None` when switch is OFF.
  * Added `backup_cache()`, `clear_cache()`, `import_cache()`.
  * Added resilient fallback import for `valkey` / `redis`.
* [nodes.py](file:///d:/Office/Student_Dropout_v1.3.1-main/ap_citizen360_v1.5.4/my_agent/utils/nodes.py):
  * Updated `valkey_cache_check_node()` to log forced cache miss status when cache hit is disabled and cleanly return `{}` so graph routing continues to `intent_node`.
* [app.py](file:///d:/Office/Student_Dropout_v1.3.1-main/ap_citizen360_v1.5.4/app.py):
  * Added REST API endpoints for `/api/admin/cache/status`, `/api/admin/cache/toggle`, `/api/admin/cache/backup`, `/api/admin/cache/delete`, `/api/admin/cache/import`.
* [dashboard.html](file:///d:/Office/Student_Dropout_v1.3.1-main/ap_citizen360_v1.5.4/templates/dashboard.html):
  * Added **Query Cache** navigation tab.
  * Added Master Cache Hit switch with live state indicator (`Active` / `Force Miss`).
  * Added live metrics: total cached queries, cache hit mode, semantic threshold, backend link status.
  * Added interactive Backup Cache (download JSON), Import Cache (file picker), and Clear Cache (confirmation dialog) operations.

