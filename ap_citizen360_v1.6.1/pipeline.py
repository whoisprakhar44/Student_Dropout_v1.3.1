"""
Schema Injection Pipeline
=========================
Modular, config-driven pipeline to:
  1. Read YAML schema files OR a JSONL few-shot file → extract embedding text
  2. Generate embeddings (OpenAI, SentenceTransformers, or Ollama)
  3. Insert into vector DB (ChromaDB local OR Milvus server)

Milvus uses two named partitions inside a single collection:
  • schema_store   – one record per table YAML  (schema pipeline)
  • few_shot_store – NL→SQL exemplars from JSONL (few-shot pipeline)

Field mapping per partition
  Partition        embedding_text   raw_ddl      database_name  table_name
  ─────────────    ──────────────   ───────      ─────────────  ──────────
  schema_store     schema prose     DDL string   DB name        table name
  few_shot_store   NL question      SQL answer   use_case       intent

Usage:
    # inject schemas
    python pipeline.py --config config.yaml
    python pipeline.py --config config.yaml --yaml_dir ./my_yamls

    # inject few-shots
    python pipeline.py --config config.yaml --fewshots school_dropout_fewshots_200.jsonl
"""

import os
import time
import uuid
import logging
import argparse
from pathlib import Path
from dotenv import load_dotenv

# Load environment configuration
load_dotenv(Path(__file__).resolve().parent / ".env")

# Milvus Standalone must use an HTTP/HTTPS endpoint
_raw_milvus_uri = os.environ.get("MILVUS_URI", "").strip()
if _raw_milvus_uri and not _raw_milvus_uri.startswith(("http://", "https://")):
    raise ValueError(
        f"Invalid MILVUS_URI: '{_raw_milvus_uri}'. Milvus Standalone requires an http:// or https:// URI (e.g., http://10.96.172.30:8000/milvus). Milvus Lite local paths are disallowed."
    )

from pymilvus import MilvusClient, DataType
import requests
import yaml


# ─────────────────────────────────────────────────────────────────────────────
#  Constants — Milvus partition names
#  Both partitions live inside the SAME collection so a single ANN index
#  covers everything. You can scope queries to one partition at retrieval time.
# ─────────────────────────────────────────────────────────────────────────────

PARTITION_SCHEMA    = "schema_store"     # populated by this pipeline
PARTITION_FEW_SHOT  = "few_shot_store"  # populated later (few-shot injector)
COLLECTION_MDF      = "mdf_schema_chunks" # schema-layer MDF metadata collection
PARTITION_MDF       = "mdf_store"        # partition for MDF table records


# ─────────────────────────────────────────────────────────────────────────────
#  Config Loader
# ─────────────────────────────────────────────────────────────────────────────

def load_config(config_path: str) -> dict:
    with open(config_path, "r") as f:
        return yaml.safe_load(f)


# ─────────────────────────────────────────────────────────────────────────────
#  Logger
# ─────────────────────────────────────────────────────────────────────────────

def get_logger(level: str = "INFO") -> logging.Logger:
    logging.basicConfig(
        format="%(asctime)s | %(levelname)s | %(message)s",
        level=getattr(logging, level.upper(), logging.INFO),
    )
    return logging.getLogger("schema_injection")


# ─────────────────────────────────────────────────────────────────────────────
#  STEP 1 — YAML Reader & Text Extractor
# ─────────────────────────────────────────────────────────────────────────────

def extract_embedding_text(schema: dict) -> str:
    """
    Builds the flat embedding text from a parsed YAML schema dict.
    Order: table → description → columns → business_terms → common_operations
           → sample_values → relationships
    """
    parts = []

    table       = schema.get("table", "")
    database    = schema.get("database", "")
    description = schema.get("description", "")

    parts.append(f"Table {table} in database {database}.")
    if description:
        parts.append(description)

    # Columns
    columns = schema.get("columns", [])
    if columns:
        pk_cols = {str(p).lower() for p in (schema.get("primary_key") or [])}
        col_parts = []
        for col in columns:
            name          = col.get("name", "")
            dtype         = str(col.get("type", "") or "").upper()
            col_desc      = col.get("description", "")
            key           = col.get("key", "")
            distinct      = col.get("distinct", []) or []
            sample        = col.get("sample_values", []) or []

            flags = [dtype] if dtype else []
            if key:
                flags.append(f"{key} key")
            elif name.lower() in pk_cols:
                flags.append("PK")
            if col.get("nullable") is False:
                flags.append("NOT NULL")

            col_str = f"{name} ({', '.join(flags)}"
            if col_desc:
                col_str += f": {col_desc}"
            if distinct:
                col_str += f", verified values: {', '.join(str(d) for d in distinct[:5])}"
            elif sample:
                col_str += f", example format only: {', '.join(str(s) for s in sample[:3])}"
            col_str += ")"
            col_parts.append(col_str)
        parts.append("Columns: " + "; ".join(col_parts) + ".")

    # Business terms
    biz_terms = schema.get("business_terms", [])
    if biz_terms:
        parts.append("Business concepts: " + ", ".join(str(b) for b in biz_terms) + ".")

    # Common operations
    ops = schema.get("common_operations", [])
    if ops:
        parts.append("Common operations: " + ", ".join(str(o) for o in ops) + ".")



    # Relationships
    relationships = schema.get("relationships", [])
    if relationships:
        parts.append("Relationships: " + ", ".join(str(r) for r in relationships) + ".")

    full_text = " ".join(parts)
    if len(full_text) > 10000:
        full_text = full_text[:9997] + "..."
    return full_text


def load_yaml_schemas(yaml_dir: str) -> list[dict]:
    """
    Reads all .yaml / .yml files from yaml_dir (recursive).
    Skips Jupyter checkpoint directories.
    Returns list of dicts:
        { schema, embedding_text, source_file }
    """
    yaml_path = Path(yaml_dir)
    files = [
        fp
        for fp in (
            list(yaml_path.rglob("*.yaml")) +
            list(yaml_path.rglob("*.yml"))
        )
        if ".ipynb_checkpoints" not in fp.parts
    ]

    print(f"[load_yaml_schemas] Found {len(files)} file(s)")
    if not files:
        raise FileNotFoundError(f"No YAML files found in {yaml_dir}")

    records = []
    for fp in files:
        with open(fp, "r") as f:
            schema = yaml.safe_load(f)

        if not isinstance(schema, dict) or ("table" not in schema and "columns" not in schema):
            continue

        embedding_text = extract_embedding_text(schema)
        records.append({
            "schema":         schema,
            "embedding_text": embedding_text,
            "source_file":    str(fp),
        })

    return records


# ─────────────────────────────────────────────────────────────────────────────
#  STEP 2 — Embedding Generator
# ─────────────────────────────────────────────────────────────────────────────

class EmbeddingGenerator:
    """
    Supports:
      provider: vllm                → vLLM embeddings API (Server 30 port 8001 or port 8000 router)
      provider: openai              → OpenAI embeddings API
      provider: sentence_transformers → local HuggingFace model
      provider: ollama              → local Ollama server
    """

    def __init__(self, cfg: dict):
        self.provider   = os.getenv("EMBEDDING_PROVIDER") or cfg.get("provider", "vllm")
        self.model      = (
            os.getenv("VLLM_EMBEDDING_MODEL")
            if self.provider == "vllm"
            else (os.getenv("OLLAMA_EMBEDDING_MODEL") if self.provider == "ollama" else None)
        ) or cfg.get("model", "nomic-embed-text-v1.5")
        self.batch_size = int(cfg.get("batch_size", 64))
        self._client    = None

        if self.provider == "vllm":
            from openai import OpenAI
            base_url = (
                os.getenv("VLLM_EMBEDDING_BASE_URL")
                or cfg.get("base_url")
                or "http://10.96.172.30:8000/v1"
            ).rstrip("/")
            if not base_url.endswith("/v1"):
                base_url = f"{base_url}/v1"
            api_key = os.getenv("VLLM_EMBEDDING_API_KEY", cfg.get("api_key", "EMPTY"))
            self._client = OpenAI(base_url=base_url, api_key=api_key)

        elif self.provider == "openai":
            from openai import OpenAI
            self._client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY", "EMPTY"))

        elif self.provider == "sentence_transformers":
            from sentence_transformers import SentenceTransformer
            self._client = SentenceTransformer(self.model)

        elif self.provider == "ollama":
            base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
            self._ollama_url = cfg.get("ollama_url", f"{base_url}/api/embeddings")
            self.options = cfg.get("options", {"num_ctx": 8192})

        else:
            raise ValueError(f"Unsupported embedding provider: {self.provider}")

    def generate(self, texts: list[str]) -> list[list[float]]:
        """Generate embeddings in batches. Returns list of float vectors."""
        all_embeddings: list[list[float]] = []
        max_embed_chars = int(os.getenv("MAX_EMBEDDING_CHARS", "4000"))

        for i in range(0, len(texts), self.batch_size):
            raw_batch = texts[i: i + self.batch_size]
            # Safety clamp: prevent any single text from exceeding embedding model context window
            batch = [t[:max_embed_chars] if len(t) > max_embed_chars else t for t in raw_batch]
            batch_embeddings: list[list[float]] = []

            if self.provider in ("openai", "vllm"):
                response = self._client.embeddings.create(
                    model=self.model,
                    input=batch,
                )
                batch_embeddings = [item.embedding for item in response.data]

            elif self.provider == "ollama":
                # Try modern batch /api/embed first for high throughput with num_ctx=8192
                embed_url = self._ollama_url.replace("/api/embeddings", "/api/embed")
                batch_payload = {"model": self.model, "input": batch}
                if getattr(self, "options", None):
                    batch_payload["options"] = self.options

                try:
                    resp = requests.post(embed_url, json=batch_payload, timeout=120)
                    if resp.status_code == 200:
                        res_json = resp.json()
                        embs = res_json.get("embeddings")
                        if embs and len(embs) == len(batch):
                            batch_embeddings = embs
                except Exception:
                    pass

                # Fallback to legacy single-prompt /api/embeddings if /api/embed is unavailable
                if not batch_embeddings:
                    for text in batch:
                        payload = {"model": self.model, "prompt": text}
                        if getattr(self, "options", None):
                            payload["options"] = self.options
                        response = requests.post(
                            self._ollama_url,
                            json=payload,
                        )
                        res_json = response.json()
                        emb = res_json.get("embedding") or (res_json.get("embeddings", [[]])[0] if res_json.get("embeddings") else None)
                        if not emb:
                            raise RuntimeError(f"Ollama embedding request failed ({response.status_code}): {res_json}")
                        batch_embeddings.append(emb)

            elif self.provider == "sentence_transformers":
                batch_embeddings = self._client.encode(
                    batch, show_progress_bar=False
                ).tolist()

            all_embeddings.extend(batch_embeddings)

        return all_embeddings

    def embed(self, text: str) -> list[float]:
        """Embed a single string. Returns a float vector."""
        res = self.generate([text])
        return res[0] if res else []


# ─────────────────────────────────────────────────────────────────────────────
#  STEP 3 — Vector DB Client (ChromaDB / Milvus)
# ─────────────────────────────────────────────────────────────────────────────

class VectorDBClient:
    """
    Unified interface for ChromaDB (local) and Milvus (server or Lite).

    Milvus layout
    ─────────────
    Single collection  →  two named partitions
        schema_store      one doc per table YAML   ← this pipeline writes here
        few_shot_store    NL→SQL exemplars          ← injected separately later

    Why partitions instead of separate collections?
      • A single HNSW/FLAT index covers all vectors — no duplicated index cost.
      • At query time you can search ALL data or scope to one partition.
      • The schema is identical for both partitions which keeps things DRY.
    """

    def __init__(self, cfg: dict):
        self.provider        = cfg["provider"]
        self.logger          = get_logger(cfg.get("logging", {}).get("level", "INFO"))
        self._collection     = None   # ChromaDB collection handle
        self._client         = None   # MilvusClient handle
        self._collection_name: str | None = None

        if self.provider == "chromadb":
            self._init_chromadb(cfg["chromadb"])

        elif self.provider == "milvus":
            self._init_milvus(cfg["milvus"])

        else:
            raise ValueError(f"Unsupported vector DB provider: {self.provider}")

    # ── ChromaDB ──────────────────────────────────────────────────────────────

    def _init_chromadb(self, cfg: dict):
        import chromadb

        mode            = cfg.get("mode", "persistent")
        collection_name = cfg.get("collection", "schema_chunks")

        if mode == "persistent":
            client = chromadb.PersistentClient(path=cfg["path"])
        else:
            client = chromadb.EphemeralClient()

        self._collection = client.get_or_create_collection(
            name=collection_name,
            metadata={"hnsw:space": "cosine"},
        )

    # ── Milvus ────────────────────────────────────────────────────────────────

    def _init_milvus(self, cfg: dict):
        uri                   = os.getenv("MILVUS_URI") or cfg.get("uri", "")
        if not uri or not uri.startswith(("http://", "https://")):
            raise ValueError(
                f"Invalid Milvus URI: '{uri}'. Milvus Standalone requires an http:// or https:// URI (e.g. http://10.96.172.30:8000/milvus). Milvus Lite is strictly disallowed."
            )
        self._collection_name = cfg.get("collection", "schema_chunks")
        dim                   = cfg.get("dim", 768)
        metric_type           = cfg.get("metric_type", "COSINE")
        token                 = os.getenv("MILVUS_TOKEN", "")

        # ── Connect ──────────────────────────────────────────────────────────
        # Connect to Milvus Standalone via URI (e.g. http://host:port)
        self._client = MilvusClient(uri=uri, token=token)

        # ── Collection already exists → ensure both partitions exist ─────────
        if self._client.has_collection(self._collection_name):
            self._ensure_partitions()
            return

        # ── Schema ───────────────────────────────────────────────────────────
        # Unchanged from your original file — 7 fields exactly.
        # Partition isolation is handled by Milvus named partitions,
        # NOT by an extra field in the schema.

        schema = MilvusClient.create_schema(
            auto_id=False,              # we provide IDs ourselves
            enable_dynamic_field=False, # strict schema, no extra fields
        )

        schema.add_field(
            field_name="id",
            datatype=DataType.VARCHAR,
            is_primary=True,
            max_length=64,              # UUID string length
        )
        schema.add_field(
            field_name="database_name",
            datatype=DataType.VARCHAR,
            max_length=256,
        )
        schema.add_field(
            field_name="table_name",
            datatype=DataType.VARCHAR,
            max_length=256,
        )
        schema.add_field(
            field_name="embedding_text",
            datatype=DataType.VARCHAR,
            max_length=10000,           # full embedding text string
        )
        schema.add_field(
            field_name="raw_ddl",
            datatype=DataType.VARCHAR,
            max_length=65535,           # raw DDL can be very long (largest seen: ~11k chars)
        )
        schema.add_field(
            field_name="source_file",
            datatype=DataType.VARCHAR,
            max_length=512,
        )
        schema.add_field(
            field_name="embedding",
            datatype=DataType.FLOAT_VECTOR,
            dim=dim,                    # must match your embedding model (e.g. 768 for nomic)
        )

        # ── Index ─────────────────────────────────────────────────────────────
        # Defined BEFORE create_collection so schema + index are set together.
        index_params = MilvusClient.prepare_index_params()
        index_params.add_index(
            field_name="embedding",
            index_type="FLAT",
            metric_type=metric_type,
        )

        # ── Create collection with partitions enabled ─────────────────────────
        self._client.create_collection(
            collection_name=self._collection_name,
            schema=schema,
            index_params=index_params,
        )

        # ── Create named partitions ───────────────────────────────────────────
        self._ensure_partitions()

    def _ensure_partitions(self):
        """Idempotently create the named partitions if they don't exist."""
        for partition_name in (PARTITION_SCHEMA, PARTITION_FEW_SHOT, "document_store"):
            if not self._client.has_partition(
                collection_name=self._collection_name,
                partition_name=partition_name,
            ):
                self._client.create_partition(
                    collection_name=self._collection_name,
                    partition_name=partition_name,
                )

    def ensure_mdf_collection(self, dim: int = 768, metric_type: str = "COSINE", force_recreate: bool = False):
        """Creates mdf_schema_chunks collection + mdf_store partition if not exists with full CSV metadata fields."""
        if not self._client:
            return

        if self._client.has_collection(COLLECTION_MDF):
            need_recreate = force_recreate
            if not need_recreate:
                try:
                    desc = self._client.describe_collection(COLLECTION_MDF)
                    existing_fields = {f["name"] for f in desc.get("fields", [])}
                    if "connection_id" not in existing_fields or "sub_department" not in existing_fields:
                        need_recreate = True
                except Exception:
                    pass
            if need_recreate:
                print(f"Recreating '{COLLECTION_MDF}' to apply updated MDF schema fields...")
                self._client.drop_collection(COLLECTION_MDF)
            else:
                if not self._client.has_partition(collection_name=COLLECTION_MDF, partition_name=PARTITION_MDF):
                    self._client.create_partition(collection_name=COLLECTION_MDF, partition_name=PARTITION_MDF)
                return

        schema = MilvusClient.create_schema(
            auto_id=False,
            enable_dynamic_field=False,
        )
        schema.add_field(field_name="id", datatype=DataType.VARCHAR, is_primary=True, max_length=64)
        schema.add_field(field_name="connection_id", datatype=DataType.VARCHAR, max_length=64)
        schema.add_field(field_name="db_type", datatype=DataType.VARCHAR, max_length=64)
        schema.add_field(field_name="source_db_name", datatype=DataType.VARCHAR, max_length=256)
        schema.add_field(field_name="source_schema_name", datatype=DataType.VARCHAR, max_length=256)
        schema.add_field(field_name="target_db_name", datatype=DataType.VARCHAR, max_length=256)
        schema.add_field(field_name="target_schema_db", datatype=DataType.VARCHAR, max_length=256)
        schema.add_field(field_name="dept_name", datatype=DataType.VARCHAR, max_length=512)
        schema.add_field(field_name="sub_department", datatype=DataType.VARCHAR, max_length=256)
        schema.add_field(field_name="entity_name", datatype=DataType.VARCHAR, max_length=256)
        schema.add_field(field_name="table_name", datatype=DataType.VARCHAR, max_length=256)
        schema.add_field(field_name="column_count", datatype=DataType.INT64)
        schema.add_field(field_name="columns_summary", datatype=DataType.VARCHAR, max_length=10000)
        schema.add_field(field_name="embedding_text", datatype=DataType.VARCHAR, max_length=65535)
        schema.add_field(field_name="raw_ddl", datatype=DataType.VARCHAR, max_length=65535)
        schema.add_field(field_name="source_file", datatype=DataType.VARCHAR, max_length=512)
        schema.add_field(field_name="schema_layer", datatype=DataType.VARCHAR, max_length=64)
        schema.add_field(field_name="embedding", datatype=DataType.FLOAT_VECTOR, dim=dim)

        index_params = MilvusClient.prepare_index_params()
        index_params.add_index(
            field_name="embedding",
            index_type="FLAT",
            metric_type=metric_type,
        )

        self._client.create_collection(
            collection_name=COLLECTION_MDF,
            schema=schema,
            index_params=index_params,
        )

        if not self._client.has_partition(collection_name=COLLECTION_MDF, partition_name=PARTITION_MDF):
            self._client.create_partition(collection_name=COLLECTION_MDF, partition_name=PARTITION_MDF)

    def close(self):
        """Cleanly close connection to avoid lingering locks on MilvusLite SQLite files."""
        if self._client:
            try:
                self._client.close()
            except Exception:
                pass

    # ── Unified Insert ────────────────────────────────────────────────────────

    def insert(self, records: list[dict], partition: str = PARTITION_SCHEMA, collection_name: str | None = None):
        """
        Insert records into the vector DB.

        Args:
            records:         List of record dicts.
            partition:       Milvus partition name (default: PARTITION_SCHEMA).
            collection_name: Optional collection name override (e.g. COLLECTION_MDF).
        """
        if self.provider == "chromadb":
            self._insert_chromadb(records)
        elif self.provider == "milvus":
            self._insert_milvus(records, partition, collection_name=collection_name)

    def _insert_chromadb(self, records: list[dict]):
        self._collection.upsert(
            ids=[r["id"] for r in records],
            embeddings=[r["embedding"] for r in records],
            documents=[r["embedding_text"] for r in records],
            metadatas=[
                {
                    "database_name": r["database_name"],
                    "table_name":    r["table_name"],
                    "raw_ddl":       r["raw_ddl"],
                    "source_file":   r["source_file"],
                }
                for r in records
            ],
        )

    def _insert_milvus(self, records: list[dict], partition: str, collection_name: str | None = None):
        target_col = collection_name or self._collection_name
        data = [dict(r) for r in records]

        batch_size = 200
        total_chunks = (len(data) + batch_size - 1) // batch_size
        for idx, i in enumerate(range(0, len(data), batch_size), 1):
            chunk = data[i:i + batch_size]
            res = self._client.insert(
                collection_name=target_col,
                partition_name=partition,
                data=chunk,
            )
            print(f"Milvus insert into '{target_col}' ({partition}) chunk {idx}/{total_chunks}: {len(chunk)} records")
        try:
            self._client.flush(collection_name=target_col)
        except Exception:
            pass

    # ── Query ─────────────────────────────────────────────────────────────────

    def query(
        self,
        embedding: list[float],
        top_k: int = 5,
        partition: str | None = None,
    ) -> list[dict]:
        """
        Semantic search.

        Args:
            embedding:  Query vector.
            top_k:      Number of results.
            partition:  Milvus partition to scope the search to.
                        Pass None to search across ALL partitions.
        """
        if self.provider == "chromadb":
            return self._query_chromadb(embedding, top_k)
        elif self.provider == "milvus":
            return self._query_milvus(embedding, top_k, partition)

    def _query_chromadb(self, embedding: list[float], top_k: int) -> list[dict]:
        results = self._collection.query(
            query_embeddings=[embedding],
            n_results=top_k,
            include=["documents", "metadatas", "distances"],
        )
        return [
            {
                "table_name":    results["metadatas"][0][i]["table_name"],
                "database_name": results["metadatas"][0][i]["database_name"],
                "raw_ddl":       results["metadatas"][0][i]["raw_ddl"],
                "score":         results["distances"][0][i],
            }
            for i in range(len(results["ids"][0]))
        ]

    def _query_milvus(
        self,
        embedding: list[float],
        top_k: int,
        partition: str | None,
    ) -> list[dict]:
        search_kwargs: dict[str, Any] = {
            "collection_name": self._collection_name,
            "data":            [embedding],
            "limit":           top_k,
            "output_fields":   [
                "table_name",
                "database_name",
                "raw_ddl",
                "embedding_text",
            ],
            "search_params": {
                "metric_type": "COSINE",
            },
        }
        if partition:
            search_kwargs["partition_names"] = [partition]

        results = self._client.search(**search_kwargs)

        return [
            {
                "table_name":     hit["entity"]["table_name"],
                "database_name":  hit["entity"]["database_name"],
                "raw_ddl":        hit["entity"]["raw_ddl"],
                "embedding_text": hit["entity"]["embedding_text"],
                "score":          hit["distance"],
            }
            for hit in results[0]
        ]

    def search_mdf(
        self,
        embedding: list[float],
        top_k: int = 5,
        department: str | None = None,
        query: str | None = None,
    ) -> list[dict]:
        """Performs vector search in the MDF collection (mdf_schema_chunks)."""
        if self.provider == "milvus" and self._client:
            filter_expr = f'dept_name == "{department}"' if department else ""
            search_kwargs = {
                "collection_name": COLLECTION_MDF,
                "data": [embedding],
                "limit": top_k,
                "output_fields": [
                    "table_name",
                    "target_schema_db",
                    "dept_name",
                    "sub_department",
                    "raw_ddl",
                    "embedding_text",
                ],
                "search_params": {"metric_type": "COSINE"},
            }
            if filter_expr:
                search_kwargs["filter"] = filter_expr
            results = self._client.search(**search_kwargs)
            hits = []
            if results and len(results) > 0:
                for hit in results[0]:
                    hits.append({
                        "table_name": hit["entity"].get("table_name", ""),
                        "database_name": hit["entity"].get("target_schema_db", "") or hit["entity"].get("dept_name", ""),
                        "sub_department": hit["entity"].get("sub_department", ""),
                        "raw_ddl": hit["entity"].get("raw_ddl", ""),
                        "embedding_text": hit["entity"].get("embedding_text", ""),
                        "score": hit.get("distance", 0.0),
                    })
            return hits
        return []


# ─────────────────────────────────────────────────────────────────────────────
#  STEP 4 — Record Builder
# ─────────────────────────────────────────────────────────────────────────────

def build_schema_records(
    yaml_records: list[dict],
    embeddings: list[list[float]],
) -> list[dict]:
    """
    Combines YAML data + embeddings into insertable records for schema_store.
    Schema matches the original exactly — 7 fields + embedding.
    Embeddings are L2-normalized so COSINE search behaves accurately in MilvusLite.
    """
    import math
    records = []
    for yr, emb in zip(yaml_records, embeddings):
        norm = math.sqrt(sum(x * x for x in emb))
        if norm > 0:
            emb = [x / norm for x in emb]
        schema = yr["schema"]
        db_name = schema.get("department") or schema.get("database", "")
        tbl_name = schema.get("table", "")
        det_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{db_name}.{tbl_name}")) if (db_name or tbl_name) else str(uuid.uuid4())
        record = {
            "id":             det_id,
            "database_name":  db_name,
            "table_name":     tbl_name,
            "embedding_text": yr["embedding_text"],
            "raw_ddl":        schema.get("raw_ddl", ""),
            "source_file":    yr["source_file"],
            "embedding":      emb,
        }
        records.append(record)
    return records


# ─────────────────────────────────────────────────────────────────────────────
#  MAIN PIPELINE
# ─────────────────────────────────────────────────────────────────────────────

def _safe_delete_partition_records(client, collection_name: str, partition_name: str, department: str | None, logger: logging.Logger):
    """
    Safely delete records from a specific partition.
    In MilvusLite, a generic scalar filter in delete() can delete records across
    the entire collection regardless of partition_name.
    Querying the partition specifically for IDs first and deleting by exact IDs
    ensures sibling partitions sharing the same database_name are NOT touched.
    """
    try:
        if not client.has_partition(collection_name=collection_name, partition_name=partition_name):
            client.create_partition(collection_name=collection_name, partition_name=partition_name)
            return

        try:
            client.load_collection(collection_name)
        except Exception:
            pass

        dept_field = "dept_name" if collection_name == COLLECTION_MDF else "database_name"
        if department:
            tokens = [t.strip() for t in str(department).split(",") if t.strip()]
            if len(tokens) == 1:
                filt = f'{dept_field} == "{tokens[0]}"'
            elif tokens:
                import json as _json
                filt = f'{dept_field} in {_json.dumps(tokens)}'
            else:
                filt = 'id != ""'
        else:
            filt = 'id != ""'

        total_deleted = 0
        while True:
            existing = client.query(
                collection_name=collection_name,
                partition_names=[partition_name],
                filter=filt,
                output_fields=["id"],
                limit=2000,
            )
            if not existing:
                break
            ids = [f'"{r["id"]}"' for r in existing if "id" in r]
            if not ids:
                break
            for i in range(0, len(ids), 100):
                chunk = ids[i:i + 100]
                client.delete(
                    collection_name=collection_name,
                    filter=f"id in [{','.join(chunk)}]",
                )
            total_deleted += len(ids)
            if len(existing) < 2000:
                break
        if total_deleted:
            logger.info(f"Safely cleared {total_deleted} record(s) matching '{filt}' from partition '{partition_name}'")
    except Exception as e:
        logger.warning(f"Could not safely clear partition '{partition_name}' records: {e}")


def run_pipeline(config_path: str, yaml_dir_override: str | None = None, department: str | None = None):
    cfg    = load_config(config_path)
    logger = get_logger(cfg.get("logging", {}).get("level", "INFO"))

    if department and not yaml_dir_override:
        candidates = [
            f"./schema/{department}/tables",
            f"./schema/{department}",
            f"./schema/curated_datamodels/tables/{department}",
        ]
        yaml_dir = next((c for c in candidates if os.path.isdir(c)), f"./schema/{department}")
    else:
        yaml_dir = yaml_dir_override or cfg.get("yaml_dir", "./schema_yamls")

    # Step 1 — Load YAMLs
    logger.info(f"Loading YAML schemas from: {yaml_dir}")
    try:
        yaml_records = load_yaml_schemas(yaml_dir)
    except FileNotFoundError as e:
        logger.warning(f"No YAML schemas found in {yaml_dir}: {e}")
        return []

    logger.info(f"Loaded {len(yaml_records)} schema YAML(s)")
    if not yaml_records:
        return []

    # Step 2 — Generate embeddings
    logger.info(
        f"Generating embeddings using "
        f"{cfg['embedding']['provider']} / {cfg['embedding']['model']}"
    )
    embedder   = EmbeddingGenerator(cfg["embedding"])
    texts      = [r["embedding_text"] for r in yaml_records]
    embeddings = embedder.generate(texts)
    logger.info(f"Generated {len(embeddings)} embedding(s)")

    # Step 3 — Init vector DB (creates collection + partitions on first run)
    logger.info(f"Connecting to vector DB: {cfg['vector_db']['provider']}")
    vdb = VectorDBClient(cfg["vector_db"])

    # Clear prior records in schema_store (department-scoped or full curated refresh)
    if vdb.provider == "milvus":
        _safe_delete_partition_records(vdb._client, vdb._collection_name, PARTITION_SCHEMA, department, logger)

    # Step 4 — Build and insert into schema_store partition
    records = build_schema_records(yaml_records, embeddings)
    vdb.insert(records, partition=PARTITION_SCHEMA)
    if vdb.provider == "milvus":
        vdb._client.load_collection(vdb._collection_name)
    logger.info(
        f"Inserted {len(records)} record(s) into "
        f"partition '{PARTITION_SCHEMA}'"
    )
    vdb.close()
    return records



# ─────────────────────────────────────────────────────────────────────────────
#  FEW-SHOT PIPELINE  (schema_store sibling — writes to few_shot_store)
# ─────────────────────────────────────────────────────────────────────────────

import json


def load_fewshot_records(jsonl_path: str, department: str | None = None) -> list[dict]:
    """
    Reads the JSONL few-shot file.
    Each line must contain at minimum: id, question, sql.

    Field mapping  →  Milvus field
    ─────────────────────────────────────────────────────
    question       →  embedding_text   (ONLY the question is embedded into vector space)
    full metadata  →  raw_ddl          (payload passed as-is to the LLM prompt)
    use_case       →  database_name    (reused for domain tagging)
    intent         →  table_name       (reused for intent tagging)
    id (original)  →  source_file      (provenance — keeps the JSONL row id)
    """
    records = []
    with open(jsonl_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)

            # 1. ONLY the question gets embedded into vector space for clean 1-to-1 question matching
            embedding_text = row["question"]

            # 2. All other fields are formatted as-is into the payload given to the LLM
            payload_lines = [f"Question: {row['question']}"]
            if row.get("sql"):
                payload_lines.append(f"SQL:\n{row['sql']}")
            if row.get("tables"):
                tables = row["tables"]
                # Normalize: new_fewshots.json stores tables as a comma-separated
                # string; old JSONL files store them as a list. Handle both.
                if isinstance(tables, str):
                    tables = [t.strip() for t in tables.split(",")]
                payload_lines.append(f"Tables: {', '.join(tables)}")
            if row.get("output_columns"):
                oc = row["output_columns"]
                if isinstance(oc, str):
                    oc = [c.strip() for c in oc.split(",")]
                payload_lines.append(f"Output Columns: {', '.join(oc)}")
            if row.get("risk_signal"):
                payload_lines.append(f"Risk Signal: {row['risk_signal']}")
            if row.get("grain"):
                payload_lines.append(f"Grain: {row['grain']}")
            if row.get("quality_notes"):
                payload_lines.append(f"Quality Notes: {row['quality_notes']}")

            raw_ddl = "\n".join(payload_lines)

            dept = row.get("department") or department or row.get("use_case", "") or "ap_citizen360"
            records.append({
                "source_id":      row.get("id", ""),
                "embedding_text": embedding_text,
                "raw_ddl":        raw_ddl,
                "database_name":  dept,
                "table_name":     row.get("intent", ""),
                "source_file":    jsonl_path,
            })
    return records


def build_fewshot_records(
    raw_records: list[dict],
    embeddings: list[list[float]],
) -> list[dict]:
    """
    Pairs loaded JSONL rows with their embeddings.
    Produces dicts that match the exact 7-field Milvus schema:
        id, database_name, table_name, embedding_text, raw_ddl, source_file, embedding

    NOTE: Embeddings are L2-normalized before storage. MilvusLite has a known
    bug where COSINE search on partitions returns incorrect scores for unnormalized
    vectors (manual cosine = 1.0 but Milvus returns 0.0). Normalizing to unit
    length makes COSINE = dot product, which MilvusLite computes correctly.
    """
    import math
    records = []
    for row, emb in zip(raw_records, embeddings):
        # L2-normalize the embedding vector
        norm = math.sqrt(sum(x * x for x in emb))
        if norm > 0:
            emb = [x / norm for x in emb]

        # Use deterministic UUID derived from source_id to prevent duplicates on re-runs
        doc_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, row["source_id"])) if row.get("source_id") else str(uuid.uuid4())
        record = {
            "id":             doc_id,
            "database_name":  row["database_name"],
            "table_name":     row["table_name"],
            "embedding_text": row["embedding_text"],
            "raw_ddl":        row["raw_ddl"],
            "source_file":    row["source_file"],
            "embedding":      emb,
        }
        records.append(record)

    return records


def run_fewshot_pipeline(config_path: str, jsonl_path: str, department: str | None = None):
    """
    Injects few-shot NL→SQL pairs from a JSONL file into the
    few_shot_store partition of the same Milvus collection.

    Args:
        config_path: Path to config.yaml (same file used for schema pipeline).
        jsonl_path:  Path to the .jsonl few-shot file.
        department:  Optional department name to tag/scope few-shot records (e.g. 'pension').
    """
    cfg    = load_config(config_path)
    logger = get_logger(cfg.get("logging", {}).get("level", "INFO"))

    # Infer department if not explicitly given
    target_dept = department
    if not target_dept:
        base_name = Path(jsonl_path).stem.lower()
        if base_name in ("new_fewshots", "fewshots", "fewshots_combined"):
            # Multi-department file containing citizen, community, and pension
            target_dept = None
        elif "pension" in base_name:
            target_dept = "pension"
        elif "community" in base_name:
            target_dept = "ap_community360"
        elif "citizen" in base_name:
            target_dept = "ap_citizen360"

    # Step 1 — Load JSONL
    p = Path(jsonl_path)
    if not p.is_file():
        if (Path("fewshots") / jsonl_path).is_file():
            jsonl_path = str(Path("fewshots") / jsonl_path)
        elif (Path(__file__).parent / "fewshots" / jsonl_path).is_file():
            jsonl_path = str(Path(__file__).parent / "fewshots" / jsonl_path)

    logger.info(f"Loading few-shots from: {jsonl_path} (department={target_dept or 'all'})")
    raw_records = load_fewshot_records(jsonl_path, department=target_dept)
    logger.info(f"Loaded {len(raw_records)} few-shot record(s)")

    # Step 2 — Embed the NL questions
    logger.info(
        f"Generating embeddings using "
        f"{cfg['embedding']['provider']} / {cfg['embedding']['model']}"
    )
    embedder   = EmbeddingGenerator(cfg["embedding"])
    texts      = [r["embedding_text"] for r in raw_records]
    embeddings = embedder.generate(texts)
    logger.info(f"Generated {len(embeddings)} embedding(s)")

    # Step 3 — Init vector DB (creates collection + partitions if needed)
    logger.info(f"Connecting to vector DB: {cfg['vector_db']['provider']}")
    vdb = VectorDBClient(cfg["vector_db"])

    # Clear old few-shot records — if department given, clear only that department's records
    if vdb.provider == "milvus":
        _safe_delete_partition_records(vdb._client, vdb._collection_name, PARTITION_FEW_SHOT, target_dept, logger)

    # Step 4 — Build and insert into few_shot_store partition
    records = build_fewshot_records(raw_records, embeddings)
    vdb.insert(records, partition=PARTITION_FEW_SHOT)
    if vdb.provider == "milvus":
        vdb._client.load_collection(vdb._collection_name)
    logger.info(
        f"Inserted {len(records)} record(s) into "
        f"partition '{PARTITION_FEW_SHOT}'"
    )
    vdb.close()
    return records


# ─────────────────────────────────────────────────────────────────────────────
#  MDF METADATA PIPELINE (Schema Layer — writes to mdf_schema_chunks collection)
# ─────────────────────────────────────────────────────────────────────────────

import csv
import glob
from collections import defaultdict


def load_mdf_csv_schemas(csv_dir: str, department: str | None = None, write_yamls: bool = True) -> list[dict]:
    """
    Parses filtered MDF schema CSV files, reconstructing table DDLs and
    generating semantic embedding text for schema-layer RAG indexing.
    Also optionally writes normalized YAML datamodels into schema/mdf_datamodels/tables/.
    """
    files = sorted(glob.glob(os.path.join(csv_dir, "*.csv")))
    if not files:
        raise FileNotFoundError(f"No CSV files found in {csv_dir}")

    tables_cols = defaultdict(list)
    tables_meta = {}

    for fpath in files:
        fname = os.path.basename(fpath)
        with open(fpath, newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            for r in reader:
                connection_id = r.get("x.connection_id", "").strip()
                db_type = r.get("x.db_type", "").strip()
                dept_name = r.get("x.dept_name", "").strip()
                entity_name = r.get("x.entity_name", "").strip()
                source_db_name = r.get("x.database_1", "").strip()
                source_schema_name = r.get("x.schema_1", "").strip()
                target_db_name = r.get("x.target_db_name", "").strip()
                target_schema_db = r.get("x.target_schema_db", "").strip()
                table_name = r.get("x.table_name", "").strip()
                col_name = r.get("x.column_name", "").strip()
                data_type = r.get("x.data_type", "").strip()

                if not table_name:
                    continue

                key = (target_schema_db, table_name)
                if key not in tables_meta:
                    tables_meta[key] = {
                        "connection_id": connection_id,
                        "db_type": db_type,
                        "dept_name": dept_name,
                        "entity_name": entity_name,
                        "source_db_name": source_db_name,
                        "source_schema_name": source_schema_name,
                        "target_db_name": target_db_name,
                        "target_schema_db": target_schema_db,
                        "table_name": table_name,
                        "source_file": fname,
                    }
                tables_cols[key].append((col_name, data_type))

    results = []
    for key, cols in sorted(tables_cols.items()):
        meta = tables_meta[key]
        dept_name = meta["dept_name"]
        entity_name = meta["entity_name"]
        target_db = meta["target_db_name"]
        target_schema = meta["target_schema_db"]
        tbl = meta["table_name"]

        if department:
            d_clean = department.lower().replace("_", "").replace("-", "").replace(" ", "").strip()
            dept_clean = dept_name.lower().replace("_", "").replace("-", "").replace(" ", "")
            entity_clean = entity_name.lower().replace("_", "").replace("-", "").replace(" ", "")
            target_schema_clean = target_schema.lower().replace("_", "").replace("-", "").replace(" ", "")
            target_db_clean = target_db.lower().replace("_", "").replace("-", "").replace(" ", "")
            match = (
                d_clean in dept_clean
                or d_clean in entity_clean
                or d_clean in target_schema_clean
                or d_clean in target_db_clean
            )
            if not match:
                continue

        ddl_col_lines = [f"    {c} {t}" for c, t in cols]
        raw_ddl = f"CREATE TABLE {target_schema}.{tbl} (\n" + ",\n".join(ddl_col_lines) + "\n);"

        # Column-aware chunking for wide tables (> 35 columns by default)
        CHUNK_COL_LIMIT = int(os.getenv("MDF_CHUNK_COL_LIMIT", "35"))
        CHUNK_SIZE = int(os.getenv("MDF_CHUNK_SIZE", "30"))
        if len(cols) <= CHUNK_COL_LIMIT:
            col_chunks = [cols]
        else:
            col_chunks = [cols[i : i + CHUNK_SIZE] for i in range(0, len(cols), CHUNK_SIZE)]

        total_chunks = len(col_chunks)

        for c_idx, col_slice in enumerate(col_chunks):
            chunk_cols_summary = ", ".join(f"{c} ({t})" for c, t in col_slice)
            if total_chunks > 1:
                col_start = c_idx * CHUNK_SIZE + 1
                col_end = c_idx * CHUNK_SIZE + len(col_slice)
                header = (
                    f"Table {tbl} (Part {c_idx + 1}/{total_chunks}, columns {col_start}–{col_end} of {len(cols)}) "
                    f"in MDF schema {target_schema} (database: {target_db})."
                )
            else:
                header = f"Table {tbl} in MDF schema {target_schema} (database: {target_db})."

            embedding_text = (
                f"{header}\n"
                f"Department: {dept_name}. Entity / Sub-Department: {entity_name}.\n"
                f"Source System: {meta.get('db_type', '')} ({meta.get('source_db_name', '')}.{meta.get('source_schema_name', '')}).\n"
                f"Schema Layer: MDF (Raw Relational Schema).\n"
                f"Columns: {chunk_cols_summary}"
            )
            chunk_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{target_schema}_{tbl}_chunk_{c_idx}"))

            record = {
                "id": chunk_id,
                "connection_id": meta.get("connection_id", ""),
                "db_type": meta.get("db_type", ""),
                "dept_name": dept_name,
                "sub_department": entity_name,
                "entity_name": entity_name,
                "source_db_name": meta.get("source_db_name", ""),
                "source_schema_name": meta.get("source_schema_name", ""),
                "target_db_name": target_db,
                "target_schema_db": target_schema,
                "table_name": tbl,
                "source_file": meta["source_file"],
                "raw_ddl": raw_ddl,
                "embedding_text": embedding_text,
                "column_count": len(cols),
                "columns_summary": chunk_cols_summary,
                "columns": [{"name": c, "type": t} for c, t in cols],
                "schema_layer": "mdf",
            }
            results.append(record)

        if write_yamls:
            dept_slug = entity_name.lower().replace(" ", "_").replace("(", "").replace(")", "").replace("-", "_").strip("_")
            yaml_out_dir = Path("schema/mdf_datamodels/tables") / dept_slug
            yaml_out_dir.mkdir(parents=True, exist_ok=True)
            yaml_file = yaml_out_dir / f"{tbl}.yaml"

            # Check if file exists to preserve any existing distinct values
            existing_distinct_map = {}
            existing_desc_map = {}
            if yaml_file.exists():
                try:
                    with open(yaml_file, "r", encoding="utf-8") as existing_f:
                        ex_data = yaml.safe_load(existing_f) or {}
                        for ex_col in ex_data.get("columns", []):
                            if "distinct" in ex_col:
                                existing_distinct_map[ex_col.get("name", "").lower()] = ex_col["distinct"]
                            if "description" in ex_col and "[Value Examples:" in ex_col["description"]:
                                existing_desc_map[ex_col.get("name", "").lower()] = ex_col["description"]
                except Exception:
                    pass

            col_docs = []
            for c, t in cols:
                desc = existing_desc_map.get(c.lower()) or f"{c.replace('_', ' ').strip().capitalize()} attribute."
                cdoc = {
                    "name": c,
                    "type": t.upper(),
                    "nullable": True,
                    "description": desc
                }
                if c.lower() in existing_distinct_map:
                    cdoc["distinct"] = existing_distinct_map[c.lower()]
                col_docs.append(cdoc)

            yaml_content = {
                "database": target_schema,
                "table": tbl,
                "department": dept_slug,
                "description": f"Schema layer table {tbl} under {target_schema} ({dept_name}).",
                "source_file": meta["source_file"],
                "raw_ddl": raw_ddl,
                "columns": col_docs,
            }
            with open(yaml_file, "w", encoding="utf-8") as yf:
                yaml.dump(yaml_content, yf, default_flow_style=False, sort_keys=False, allow_unicode=True)

    return results


def build_mdf_records(
    mdf_records: list[dict],
    embeddings: list[list[float]],
) -> list[dict]:
    """Combines parsed MDF table metadata + embeddings into Milvus insertable records."""
    import math, uuid
    records = []
    for mr, emb in zip(mdf_records, embeddings):
        norm = math.sqrt(sum(x * x for x in emb))
        if norm > 0:
            emb = [x / norm for x in emb]
        rec = {
            "id":                 str(mr.get("id")) if mr.get("id") else str(uuid.uuid4()),
            "connection_id":      str(mr.get("connection_id", "")),
            "db_type":            str(mr.get("db_type", "")),
            "source_db_name":     str(mr.get("source_db_name", "")),
            "source_schema_name": str(mr.get("source_schema_name", "")),
            "target_db_name":     str(mr.get("target_db_name", "")),
            "target_schema_db":   str(mr.get("target_schema_db", "")),
            "dept_name":          str(mr.get("dept_name", "")),
            "sub_department":     str(mr.get("sub_department", ""))[:256],
            "entity_name":        str(mr.get("entity_name", "")),
            "table_name":         str(mr.get("table_name", "")),
            "column_count":       int(mr.get("column_count", len(mr.get("columns", [])))),
            "columns_summary":    str(mr.get("columns_summary", ""))[:10000],
            "embedding_text":     str(mr.get("embedding_text", ""))[:65535],
            "raw_ddl":            str(mr.get("raw_ddl", ""))[:65535],
            "source_file":        str(mr.get("source_file", "")),
            "schema_layer":       "mdf",
            "embedding":          emb,
        }
        records.append(rec)
    return records


def load_mdf_yaml_schemas(
    yaml_dir: str = "schema/mdf_datamodels/tables",
    department: str | None = None,
) -> list[dict]:
    """
    Loads all MDF table schemas directly from YAML files on disk.
    Each YAML represents one MDF table with its raw_ddl, metadata, and column definitions.
    """
    base_dir = Path(yaml_dir)
    if not base_dir.is_dir():
        raise FileNotFoundError(f"MDF YAML directory not found: {yaml_dir}")

    yaml_files = sorted(base_dir.glob("**/*.yaml"))
    if not yaml_files:
        return []

    results = []
    dept_tokens = (
        [t.lower().replace("_", "").replace("-", "").replace(" ", "").strip()
         for t in str(department).split(",") if t.strip()]
        if department else []
    )

    for ypath in yaml_files:
        with open(ypath, "r", encoding="utf-8") as yf:
            d = yaml.safe_load(yf) or {}

        tbl = d.get("table", "") or ypath.stem
        target_schema = d.get("database", "")
        dept_slug = d.get("department", "") or ypath.parent.name
        raw_ddl = d.get("raw_ddl", "")
        cols = d.get("columns", [])
        desc = d.get("description", "")
        source_file = d.get("source_file", "")

        if dept_tokens:
            slug_norm = dept_slug.lower().replace("_", "").replace("-", "").replace(" ", "")
            db_norm = target_schema.lower().replace("_", "").replace("-", "").replace(" ", "")
            tbl_norm = tbl.lower().replace("_", "").replace("-", "").replace(" ", "")
            match = any(
                tok == slug_norm or tok == db_norm or tok in slug_norm or tok in db_norm or tok == tbl_norm
                for tok in dept_tokens
            )
            if not match:
                continue

        sub_dept = d.get("sub_department", "")
        optional_list_fields = [
            ("Business Terms", d.get("business_terms")),
            ("Common Operations", d.get("common_operations")),
            ("Synonyms", d.get("synonyms")),
            ("Analytic Intents", d.get("analytic_intents")),
            ("Usage Examples", d.get("usage_examples")),
            ("Data Quality Notes", d.get("data_quality_notes")),
        ]
        grain_obj = d.get("grain")
        fk_hints = d.get("foreign_key_hints")

        # Column-aware chunking for wide tables (> 35 columns by default)
        CHUNK_COL_LIMIT = int(os.getenv("MDF_CHUNK_COL_LIMIT", "35"))
        CHUNK_SIZE = int(os.getenv("MDF_CHUNK_SIZE", "30"))
        if len(cols) <= CHUNK_COL_LIMIT:
            col_chunks = [cols]
        else:
            col_chunks = [cols[i : i + CHUNK_SIZE] for i in range(0, len(cols), CHUNK_SIZE)]

        total_chunks = len(col_chunks)

        for c_idx, col_slice in enumerate(col_chunks):
            chunk_cols_summary = ", ".join(
                f"{c.get('name', '')} ({str(c.get('type', '')).upper()}{', NOT NULL' if c.get('nullable') is False else ''})"
                for c in col_slice
            )

            if total_chunks > 1:
                col_start = c_idx * CHUNK_SIZE + 1
                col_end = c_idx * CHUNK_SIZE + len(col_slice)
                header = (
                    f"Table {tbl} (Part {c_idx + 1}/{total_chunks}, columns {col_start}–{col_end} of {len(cols)}) "
                    f"in MDF schema {target_schema}."
                )
            else:
                header = f"Table {tbl} in MDF schema {target_schema}."

            parts = [
                header,
                f"Department: {dept_slug}.",
                f"Schema Layer: MDF (Raw Relational Schema).",
            ]
            if sub_dept:
                parts.append(f"Sub-Department: {sub_dept}.")
            if desc:
                parts.append(f"Description: {desc}")
            for label, val in optional_list_fields:
                if val:
                    formatted = ", ".join(str(x) for x in val) if isinstance(val, list) else str(val)
                    parts.append(f"{label}: {formatted}")
            if isinstance(grain_obj, dict) and (grain_obj.get("columns") or grain_obj.get("note")):
                g_cols = ", ".join(str(x) for x in (grain_obj.get("columns") or []))
                g_note = str(grain_obj.get("note") or "").strip()
                g_text = f"({g_cols})" if g_cols else ""
                if g_note:
                    g_text = f"{g_text} — {g_note}".strip(" —")
                if g_text:
                    parts.append(f"Grain: {g_text}")
            if isinstance(fk_hints, list) and fk_hints:
                fk_strs = [
                    f"{fk.get('column')} -> {fk.get('references')}"
                    for fk in fk_hints
                    if isinstance(fk, dict) and fk.get("column") and fk.get("references")
                ]
                if fk_strs:
                    parts.append(f"Foreign Keys: {', '.join(fk_strs)}")

            parts.append(f"Columns: {chunk_cols_summary}")

            embedding_text = "\n".join(parts)
            chunk_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{target_schema}_{tbl}_chunk_{c_idx}"))

            record = {
                "id": chunk_id,
                "connection_id": "",
                "db_type": "",
                "source_db_name": "",
                "source_schema_name": "",
                "target_db_name": target_schema,
                "target_schema_db": target_schema,
                "dept_name": dept_slug,
                "sub_department": sub_dept,
                "entity_name": sub_dept or dept_slug,
                "table_name": tbl,
                "column_count": len(cols),
                "columns_summary": chunk_cols_summary[:10000],
                "raw_ddl": raw_ddl[:65535],
                "embedding_text": embedding_text[:65535],
                "source_file": source_file,
                "schema_layer": "mdf",
            }
            results.append(record)

    return results


def run_mdf_pipeline(
    config_path: str,
    mdf_yaml_dir: str = "schema/mdf_datamodels/tables",
    department: str | None = None,
    recreate: bool = False,
    batch_size: int = 100,
):
    cfg    = load_config(config_path)
    logger = get_logger(cfg.get("logging", {}).get("level", "INFO"))

    logger.info(f"Loading MDF table schemas from YAMLs: {mdf_yaml_dir} (department={department or 'all'})")
    mdf_records = load_mdf_yaml_schemas(mdf_yaml_dir, department=department)
    logger.info(f"Loaded {len(mdf_records)} MDF table schema(s) from YAML files")
    if not mdf_records:
        return []

    dim = cfg["vector_db"].get("milvus", {}).get("dim", 768)

    logger.info(f"Connecting to vector DB: {cfg['vector_db']['provider']}")
    vdb = VectorDBClient(cfg["vector_db"])
    if vdb.provider == "milvus":
        vdb.ensure_mdf_collection(dim=dim, force_recreate=recreate)
        if department:
            _safe_delete_partition_records(vdb._client, COLLECTION_MDF, PARTITION_MDF, department, logger)
        elif not recreate:
            _safe_delete_partition_records(vdb._client, COLLECTION_MDF, PARTITION_MDF, None, logger)

    logger.info(
        f"Initializing embedder: {cfg['embedding']['provider']} / {cfg['embedding']['model']}"
    )
    embedder = EmbeddingGenerator(cfg["embedding"])

    unique_tables = len({r["table_name"] for r in mdf_records})
    total_chunks = len(mdf_records)
    actual_batch_size = max(1, batch_size)
    total_batches = (total_chunks + actual_batch_size - 1) // actual_batch_size
    total_inserted = 0
    t_start_all = time.perf_counter()

    logger.info(
        f"Starting progressive batch ingestion: {unique_tables} table(s) partitioned into {total_chunks} safe vector chunk(s) "
        f"across {total_batches} batch(es) (batch_size={actual_batch_size})"
    )

    all_records = []
    for b_idx in range(total_batches):
        start_i = b_idx * actual_batch_size
        end_i = min(start_i + actual_batch_size, total_chunks)
        chunk_mdf = mdf_records[start_i:end_i]
        chunk_texts = [r["embedding_text"] for r in chunk_mdf]

        t_b0 = time.perf_counter()
        chunk_embeddings = embedder.generate(chunk_texts)
        t_embed = time.perf_counter() - t_b0

        t_i0 = time.perf_counter()
        chunk_records = build_mdf_records(chunk_mdf, chunk_embeddings)
        vdb.insert(chunk_records, partition=PARTITION_MDF, collection_name=COLLECTION_MDF)
        t_insert = time.perf_counter() - t_i0

        total_inserted += len(chunk_records)
        all_records.extend(chunk_records)
        pct = (end_i / total_chunks) * 100.0
        logger.info(
            f"📦 [Batch {b_idx + 1:02d}/{total_batches:02d}] "
            f"Ingested chunks {start_i + 1}–{end_i} / {total_chunks} ({pct:5.1f}%) "
            f"| Embed: {t_embed:.2f}s | Insert: {t_insert:.2f}s"
        )

    if vdb.provider == "milvus":
        try:
            vdb._client.load_collection(COLLECTION_MDF)
        except Exception:
            pass

    total_time = time.perf_counter() - t_start_all
    logger.info(
        f"✅ Successfully ingested all {total_inserted} MDF schema record(s) into "
        f"'{COLLECTION_MDF}' partition '{PARTITION_MDF}' in {total_time:.2f}s"
    )
    vdb.close()
    return all_records


# ─────────────────────────────────────────────────────────────────────────────
#  CLI Entry Point
# ─────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Schema / Few-shot / MDF Injection Pipeline")
    parser.add_argument("--config",   default="config.yaml", help="Path to config.yaml")
    parser.add_argument("--yaml_dir", default=None,
                        help="Override yaml_dir from config (curated schema pipeline)")
    parser.add_argument("--fewshots", default=None,
                        help="Path to .jsonl few-shot file — runs the few-shot pipeline instead")
    parser.add_argument("--mdf", action="store_true",
                        help="Ingest MDF schemas from schema/mdf_datamodels/tables into Milvus Standalone")
    parser.add_argument("--mdf_yaml_dir", default="schema/mdf_datamodels/tables",
                        help="Directory containing MDF per-table YAML files (default: schema/mdf_datamodels/tables)")
    parser.add_argument("--department", default=None,
                        help="Department name (e.g. 'ap_citizen360', 'pension', 'school_education') to scope schema or fewshots")
    parser.add_argument("--batch_size", type=int, default=100,
                        help="Batch size for progressive MDF embedding & insertion (default: 100)")
    parser.add_argument("--recreate", action="store_true",
                        help="Force recreate collection before inserting")
    parser.add_argument("--generate_mdf_yamls", default=None,
                        help="One-time local utility: path to Filtered_Metadata_DOU directory to generate YAMLs")
    args = parser.parse_args()

    if args.generate_mdf_yamls:
        load_mdf_csv_schemas(args.generate_mdf_yamls, department=args.department)
    elif args.mdf or (args.mdf_yaml_dir and args.mdf_yaml_dir != "schema/mdf_datamodels/tables"):
        run_mdf_pipeline(
            args.config,
            mdf_yaml_dir=args.mdf_yaml_dir,
            department=args.department,
            recreate=args.recreate,
            batch_size=args.batch_size,
        )
    elif args.fewshots:
        run_fewshot_pipeline(args.config, args.fewshots, department=args.department)
    else:
        run_pipeline(args.config, args.yaml_dir, department=args.department)

