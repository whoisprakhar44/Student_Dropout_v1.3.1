import re

import sys
import logging
import json

# =========================
# LOGGING — must be FIRST before any other imports
# =========================
logging.basicConfig(
    level=logging.INFO,
    stream=sys.stderr,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    force=True  # overrides any handlers already set by faiss/other libs
)

logging.getLogger("faiss").setLevel(logging.ERROR)
logging.getLogger("faiss.loader").setLevel(logging.ERROR)

logger = logging.getLogger("schema-retrieval")

# =========================
# OTHER IMPORTS — after logging is set up
# =========================
import os
import yaml
from pathlib import Path
from typing import List, Dict, Any
from mcp.server.fastmcp import FastMCP
from dotenv import load_dotenv

load_dotenv()
_root_env = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env")
if os.path.exists(_root_env):
    load_dotenv(_root_env)

# Ensure the project root is importable. When this file is launched as a
# standalone stdio subprocess (python MCP/mcp_rag.py), sys.path[0] is MCP/,
# NOT the project root — so `from schema.mdf_registry import ...` would fail
# with ModuleNotFoundError: No module named 'schema'. Same bootstrap as
# build_milvus_index.py / ingest_documents.py.
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)


# =========================
# CONFIG
# =========================
def load_config() -> dict:
    path = os.environ.get("RETRIEVAL_CONFIG", "mcp_rag.yaml")
    if not os.path.isabs(path):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), path)
    with open(path, "r") as f:
        return yaml.safe_load(f)


# =========================
# EMBEDDINGS
# =========================
PARTITION_DOCS = "document_store"

class Embedder:
    def __init__(self, cfg):
        self.provider = os.getenv("EMBEDDING_PROVIDER") or cfg["embedding"].get("provider", "vllm")
        if self.provider == "vllm":
            self.model = os.getenv("VLLM_EMBEDDING_MODEL") or cfg["embedding"].get("model", "nomic-embed-text-v1.5")
        elif self.provider == "ollama":
            self.model = os.getenv("OLLAMA_EMBEDDING_MODEL") or cfg["embedding"]["model"]
        else:
            self.model = cfg["embedding"]["model"]

        if self.provider == "vllm":
            from openai import OpenAI
            base_url = (
                os.getenv("VLLM_EMBEDDING_BASE_URL")
                or cfg["embedding"].get("base_url")
                or "http://10.96.172.30:8000/v1"
            ).rstrip("/")
            if not base_url.endswith("/v1"):
                base_url = f"{base_url}/v1"
            api_key = os.getenv("VLLM_EMBEDDING_API_KEY", "EMPTY")
            self.client = OpenAI(base_url=base_url, api_key=api_key)

        elif self.provider == "openai":
            from openai import OpenAI
            self.client = OpenAI()

        elif self.provider == "sentence_transformers":
            from sentence_transformers import SentenceTransformer
            self.client = SentenceTransformer(self.model)

        elif self.provider == "ollama":
            import requests
            self.requests = requests
            base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
            self.url = cfg["embedding"].get("ollama_url", f"{base_url}/api/embeddings")

    def embed(self, text: str):
        if self.provider in ("vllm", "openai"):
            res = self.client.embeddings.create(model=self.model, input=[text])
            return res.data[0].embedding

        if self.provider == "sentence_transformers":
            return self.client.encode([text])[0].tolist()

        if self.provider == "ollama":
            res = self.requests.post(
                self.url,
                json={"model": self.model, "prompt": text, "options": {"num_ctx": 8192}}
            )
            emb = res.json()["embedding"]
            import math
            norm = math.sqrt(sum(x * x for x in emb))
            return [x / norm for x in emb] if norm > 0 else emb

        raise ValueError(f"Unsupported embedding provider: {self.provider}")


# =========================
# VECTOR DB
# =========================
class VectorDB:
    def __init__(self, cfg):
        self.provider = cfg["vector_db"]["provider"]

        if self.provider == "chromadb":
            import chromadb
            self.client = chromadb.PersistentClient(
                path=cfg["vector_db"]["chromadb"]["path"]
            )
            self.col = self.client.get_collection(
                cfg["vector_db"]["chromadb"]["collection"]
            )

        elif self.provider == "milvus":
            _uri = os.getenv("MILVUS_URI") or cfg["vector_db"]["milvus"]["uri"]
            if not _uri or not _uri.startswith(("http://", "https://")):
                raise ValueError(f"Invalid Milvus Standalone URI: '{_uri}'. Milvus Standalone requires an http:// or https:// URI.")
            _token = os.getenv("MILVUS_TOKEN", "")
            from pymilvus import MilvusClient
            self.collection = cfg["vector_db"]["milvus"]["collection"]
            self.mdf_collection = cfg.get("mdf_vector_db", {}).get("collection_name", "mdf_schema_chunks")
            self.client = None
            try:
                self.client = MilvusClient(uri=_uri, token=_token) if _token else MilvusClient(uri=_uri)
                self.client.load_collection(self.collection)
                try:
                    if self.client.has_collection(self.mdf_collection):
                        self.client.load_collection(self.mdf_collection)
                except Exception:
                    pass
            except Exception as e:
                logger.error(f"Could not connect to Milvus Standalone at {_uri}: {e}")
                self.client = None
        else:
            raise ValueError(f"Unsupported vector_db provider: {self.provider}")

    def _load_mdf_from_disk(self, department: str | list[str] | None = None, query: str = "") -> list[dict]:
        """Loads MDF table YAML definitions directly from schema/mdf_datamodels/tables as fallback."""
        import yaml
        from pathlib import Path

        base_mdf = Path(__file__).parent.parent / "schema" / "mdf_datamodels" / "tables"
        if not base_mdf.is_dir():
            return []

        explicit_dept = bool(department and (not isinstance(department, list) or any(str(d).strip() for d in department)))
        dept_tokens = []
        if department:
            if isinstance(department, list):
                dept_tokens = [str(d).strip().lower() for d in department if str(d).strip()]
            else:
                dept_tokens = [d.strip().lower() for d in str(department).split(",") if d.strip()]
        if not dept_tokens and not explicit_dept:
            dept_tokens = ["pension"]

        from schema.mdf_registry import resolve_mdf_department
        candidates = []
        for dt in dept_tokens:
            mdf_info = resolve_mdf_department(dt)
            slug = mdf_info["slug"] if mdf_info else dt
            if slug in ("civil_supplies", "cs_public_mdf_schema"):
                slug = "civil_supplies_pdsrcms"
            elif slug in ("pensionap_mdf_schema",):
                slug = "pension"

            target_dir = base_mdf / slug
            if target_dir.is_dir():
                candidates.append(target_dir)
            else:
                for d in base_mdf.iterdir():
                    if d.is_dir() and slug in d.name.lower():
                        candidates.append(d)
                        break

        if not candidates and not explicit_dept:
            def_dir = base_mdf / "pension"
            if def_dir.is_dir():
                candidates = [def_dir]
        if not candidates:
            return []

        hits = []
        q_tokens = [w for w in query.lower().split() if len(w) > 2]
        for cdir in candidates:
            for yf in sorted(cdir.glob("*.yaml")):
                try:
                    with open(yf, "r", encoding="utf-8") as f:
                        data = yaml.safe_load(f) or {}
                    tname = data.get("table", yf.stem)
                    db_name = data.get("database", cdir.name)
                    raw_ddl = data.get("raw_ddl", "")
                    desc = data.get("description", "")
                    text = f"Table {tname} in database {db_name}.\n{desc}\nDDL:\n{raw_ddl}"
                    score = 0.88
                    if q_tokens:
                        matched = sum(1 for tok in q_tokens if tok in text.lower())
                        score = 0.5 + (0.5 * matched / len(q_tokens))
                    sub_dept = data.get("sub_department") or data.get("entity") or cdir.name
                    hits.append({
                        "database_name": db_name,
                        "table_name": tname,
                        "raw_ddl": raw_ddl,
                        "embedding_text": text,
                        "dept_name": cdir.name,
                        "sub_department": sub_dept,
                        "entity_name": sub_dept,
                        "score": round(score, 3),
                        "chunk_type": "mdf_schema_ddl",
                    })
                except Exception as e:
                    logger.warning(f"Error loading MDF YAML from {yf}: {e}")
        hits.sort(key=lambda x: x["score"], reverse=True)
        return hits

    def search_mdf(self, embedding, top_k: int = 10, department: str | list[str] | None = None, query: str = ""):
        """
        Search schema-layer MDF metadata collection (School Education, GSWS, Public Health,
        Civil Supplies, WDCW, Transport, Energy).
        Strictly isolates retrieval to the requested department(s) only.
        """
        mdf_hits = []
        dept_tokens = []
        if department:
            if isinstance(department, list):
                dept_tokens = [str(d).strip().lower() for d in department if str(d).strip()]
            else:
                dept_tokens = [d.strip().lower() for d in str(department).split(",") if d.strip()]
        if not dept_tokens:
            dept_tokens = ["pension"]

        from schema.mdf_registry import resolve_mdf_department
        slugs = set()
        db_names = set()
        for dt in dept_tokens:
            info = resolve_mdf_department(dt)
            if info:
                slugs.add(info["slug"])
                db_names.add(info["database"])
            elif dt in ("pension", "pensionap_mdf_schema"):
                slugs.add("pension")
                db_names.add("pensionap_mdf_schema")
            elif dt not in ("all", "*", "cross"):
                slugs.add(dt)
                db_names.add(dt)

        if self.provider == "milvus" and self.client:
            try:
                if self.client.has_collection(self.mdf_collection):
                    self.client.load_collection(self.mdf_collection)

                    slug_list = sorted(list(slugs))
                    db_list = sorted(list(db_names))
                    output_fields = [
                        "target_schema_db", "target_db_name", "table_name", "raw_ddl",
                        "embedding_text", "dept_name", "sub_department", "entity_name", "db_type",
                        "column_count", "columns_summary", "schema_layer"
                    ]
                    partition_names = None
                    try:
                        if self.client.has_partition(collection_name=self.mdf_collection, partition_name="mdf_store"):
                            partition_names = ["mdf_store"]
                    except Exception:
                        pass

                    def _run_mdf_search(f_expr: str | None, lim: int) -> list[dict]:
                        kwargs = {
                            "collection_name": self.mdf_collection,
                            "data": [embedding],
                            "limit": lim,
                            "output_fields": output_fields,
                            "search_params": {"metric_type": "COSINE"},
                        }
                        if partition_names:
                            kwargs["partition_names"] = partition_names
                        if f_expr:
                            kwargs["filter"] = f_expr
                        res = self.client.search(**kwargs)
                        return [
                            {
                                "database_name": hit["entity"].get("target_schema_db") or hit["entity"].get("database_name", ""),
                                "table_name":    hit["entity"]["table_name"],
                                "raw_ddl":       hit["entity"]["raw_ddl"],
                                "embedding_text":hit["entity"]["embedding_text"],
                                "dept_name":     hit["entity"].get("dept_name", ""),
                                "sub_department": hit["entity"].get("sub_department", "") or hit["entity"].get("entity_name", ""),
                                "entity_name":   hit["entity"].get("entity_name", ""),
                                "db_type":       hit["entity"].get("db_type", ""),
                                "column_count":  hit["entity"].get("column_count", 0),
                                "columns_summary": hit["entity"].get("columns_summary", ""),
                                "score":         hit["distance"],
                                "chunk_type":    "mdf_schema_ddl",
                            }
                            for hit in (res[0] if res else [])
                        ]

                    if len(slug_list) > 1:
                        # Query per selected department and interleave so multi-dept selections
                        # include hits from every selected department and zero unselected ones.
                        import math
                        per_dept_k = max(3, math.ceil(top_k / len(slug_list)))
                        per_dept_buckets = []
                        for s in slug_list:
                            info = resolve_mdf_department(s)
                            db_cand = info["database"] if info else None
                            if db_cand:
                                f_expr = f'(dept_name == "{s}" or target_db_name == "{db_cand}" or target_schema_db == "{db_cand}")'
                            else:
                                f_expr = f'dept_name == "{s}"'
                            per_dept_buckets.append(_run_mdf_search(f_expr, per_dept_k))

                        seen_keys = set()
                        max_len = max((len(b) for b in per_dept_buckets), default=0)
                        for idx in range(max_len):
                            for bucket in per_dept_buckets:
                                if idx < len(bucket):
                                    item = bucket[idx]
                                    k = (item.get("database_name"), item.get("table_name"), item.get("embedding_text"))
                                    if k not in seen_keys:
                                        seen_keys.add(k)
                                        mdf_hits.append(item)
                                        if len(mdf_hits) >= top_k:
                                            break
                            if len(mdf_hits) >= top_k:
                                break
                    else:
                        filter_clauses = []
                        if slug_list:
                            filter_clauses.append(f'dept_name == "{slug_list[0]}"')
                        if db_list:
                            filter_clauses.append(f'(target_db_name == "{db_list[0]}" or target_schema_db == "{db_list[0]}")')
                        filter_expr = " or ".join(filter_clauses) if filter_clauses else None
                        mdf_hits = _run_mdf_search(filter_expr, top_k)
            except Exception as e:
                logger.error(f"Error searching mdf_schema_chunks in Milvus: {e}")

        # Fallback to MDF table YAML definitions on disk ONLY for the requested department(s)
        if not mdf_hits:
            mdf_hits = self._load_mdf_from_disk(list(slugs), query)[:top_k]

        return mdf_hits

    def search(self, embedding, top_k: int, department: str | list[str] | None = None, query: str = ""):
        if self.provider == "chromadb":
            res = self.col.query(
                query_embeddings=[embedding],
                n_results=top_k,
                include=["documents", "metadatas", "distances"]
            )
            return [
                {
                    "database_name": m["database_name"],
                    "table_name": m["table_name"],
                    "raw_ddl": m["raw_ddl"],
                    "embedding_text": d,
                    "score": 1 - dist
                }
                for d, m, dist in zip(
                    res["documents"][0],
                    res["metadatas"][0],
                    res["distances"][0]
                )
            ]
        elif self.provider=="milvus":
            n_fewshot = max(2, top_k // 2)
            n_schema  = max(1, top_k - n_fewshot)

            # 1. Parse department tokens
            dept_tokens = []
            if department:
                if isinstance(department, list):
                    dept_tokens = [str(d).strip().lower() for d in department if str(d).strip()]
                else:
                    dept_tokens = [d.strip().lower() for d in str(department).split(",") if d.strip()]

            # Strictly use keyword heuristics ONLY if caller did NOT specify any department
            if not dept_tokens:
                q_lower = query.lower() if query else ""
                if any(k in q_lower for k in ("pension", "pensioner", "ssp", "monthly_additions", "monthly_deletions", "ysr pension", "ntr bharosa")):
                    dept_tokens = ["pension"]
                elif any(k in q_lower for k in ("transport", "apsrtc", "bus", "depot", "route", "timetable", "service_operations_tracking", "apsrtc_service_networking_tab", "vahan", "vahan_all_details_tab", "vehicle", "permit", "pucc", "noc", "fitness")):
                    dept_tokens = ["transport"]
                elif any(k in q_lower for k in ("sachivalayam", "gsws", "volunteer", "secretariat")):
                    dept_tokens = ["gsws"]
                elif any(k in q_lower for k in ("ration", "pds", "fps", "rice_card", "civil_supplies")):
                    dept_tokens = ["civil_supplies_pdsrcms"]
                elif any(k in q_lower for k in ("infrastructure", "water", "drainage", "drain", "facility", "community360", "police", "fire station", "dam", "reservoir", "overhead tank", "oht", "hostel", "blood bank", "park", "worship", "temple", "rbk", "phc")):
                    dept_tokens = ["ap_community360"]
                else:
                    dept_tokens = ["pension"]

            # 2. Segregate into MDF departments vs schema_store departments (citizen360 / community360)
            from schema.mdf_registry import resolve_mdf_department, get_all_mdf_aliases
            all_mdf_aliases = get_all_mdf_aliases()

            mdf_selected = []
            schema_selected = []

            for dt in dept_tokens:
                if dt in ("ap_citizen360", "citizen360", "citizen"):
                    schema_selected.append("ap_citizen360")
                elif dt in ("ap_community360", "community360", "community"):
                    schema_selected.append("ap_community360")
                elif dt in ("curated", "combined"):
                    schema_selected.extend(["ap_citizen360", "ap_community360"])
                elif dt in ("pension", "pensionap_mdf_schema"):
                    mdf_selected.append("pension")
                elif dt in all_mdf_aliases or resolve_mdf_department(dt):
                    mdf_selected.append(dt)
                else:
                    mdf_selected.append(dt)

            combined_hits = []

            # Search MDF collection if any MDF department is selected
            if mdf_selected:
                mdf_top_k = top_k if not schema_selected else max(3, top_k // 2)
                mdf_hits = self.search_mdf(embedding, top_k=mdf_top_k, department=mdf_selected, query=query)
                combined_hits.extend(mdf_hits)
                # Search few_shot_store strictly scoped to the selected MDF department(s)
                mdf_fs_dbs = set()
                for dt in mdf_selected:
                    info = resolve_mdf_department(dt)
                    if info:
                        mdf_fs_dbs.add(info["slug"])
                        if info.get("database"):
                            mdf_fs_dbs.add(info["database"])
                    else:
                        mdf_fs_dbs.add(dt)
                if mdf_fs_dbs:
                    mdf_fs_limit = min(3, max(1, top_k // max(2, len(mdf_selected)))) if len(mdf_selected) > 1 else n_fewshot
                    try:
                        mdf_fs_res = self.client.search(
                            collection_name=self.collection,
                            data=[embedding],
                            limit=mdf_fs_limit,
                            output_fields=["database_name", "table_name", "raw_ddl", "embedding_text"],
                            search_params={"metric_type": "COSINE"},
                            partition_names=["few_shot_store"],
                            filter=f'database_name in {json.dumps(sorted(mdf_fs_dbs))}',
                        )
                        mdf_fs_hits = [
                            {
                                "database_name": hit["entity"]["database_name"],
                                "table_name":    hit["entity"]["table_name"],
                                "raw_ddl":       hit["entity"]["raw_ddl"],
                                "embedding_text":hit["entity"]["embedding_text"],
                                "score":         hit["distance"],
                                "chunk_type":    "few_shot_example",
                            }
                            for hit in (mdf_fs_res[0] if mdf_fs_res else [])
                        ]
                        combined_hits = mdf_fs_hits + combined_hits
                    except Exception as e:
                        logger.error(f"Error searching MDF few_shot_store ({sorted(mdf_fs_dbs)}): {e}")

            # Search schema_store if curated departments are selected
            if schema_selected:
                schema_top_k = top_k if not mdf_selected else max(3, top_k - len(combined_hits))
                db_filter_parts = []
                for s in schema_selected:
                    if s == "ap_citizen360":
                        db_filter_parts.append("ap_citizen360")
                    elif s == "ap_community360":
                        db_filter_parts.extend(["ap_community360", "community360"])
                deduped_dbs = sorted(list(set(db_filter_parts)))
                if len(deduped_dbs) == 1:
                    filter_expr = f'database_name == "{deduped_dbs[0]}"'
                else:
                    filter_expr = f'database_name in {json.dumps(deduped_dbs)}'

                schema_filter_expr = (
                    f'({filter_expr} or table_name == "__join_relations__")'
                    if "ap_community360" in schema_selected and "ap_citizen360" not in schema_selected
                    else filter_expr
                )

                try:
                    schema_kwargs = {
                        "collection_name": self.collection,
                        "data": [embedding],
                        "limit": schema_top_k,
                        "output_fields": ["database_name", "table_name", "raw_ddl", "embedding_text"],
                        "search_params": {"metric_type": "COSINE"},
                        "partition_names": ["schema_store"],
                        "filter": schema_filter_expr,
                    }
                    schema_res = self.client.search(**schema_kwargs)
                    schema_hits = [
                        {
                            "database_name": hit["entity"]["database_name"],
                            "table_name":    hit["entity"]["table_name"],
                            "raw_ddl":       hit["entity"]["raw_ddl"],
                            "embedding_text":hit["entity"]["embedding_text"],
                            "score":         hit["distance"],
                            "chunk_type":    "schema_ddl",
                        }
                        for hit in (schema_res[0] if schema_res else [])
                    ]
                    combined_hits.extend(schema_hits)
                except Exception as e:
                    logger.error(f"Error searching schema_store (dept={department}): {e}")

                try:
                    fewshot_kwargs = {
                        "collection_name": self.collection,
                        "data": [embedding],
                        "limit": n_fewshot,
                        "output_fields": ["database_name", "table_name", "raw_ddl", "embedding_text"],
                        "search_params": {"metric_type": "COSINE"},
                        "partition_names": ["few_shot_store"],
                        "filter": filter_expr,
                    }
                    fewshot_res = self.client.search(**fewshot_kwargs)
                    fewshot_hits = [
                        {
                            "database_name": hit["entity"]["database_name"],
                            "table_name":    hit["entity"]["table_name"],
                            "raw_ddl":       hit["entity"]["raw_ddl"],
                            "embedding_text":hit["entity"]["embedding_text"],
                            "score":         hit["distance"],
                            "chunk_type":    "few_shot_example",
                        }
                        for hit in (fewshot_res[0] if fewshot_res else [])
                    ]
                    combined_hits = fewshot_hits + combined_hits
                except Exception as e:
                    logger.error(f"Error searching few_shot_store: {e}")

            if combined_hits:
                return combined_hits[:top_k]

            return []

        else:
            raise ValueError(f"Unsupported vector_db provider: {self.provider}")

# =========================
# POST PROCESSING
# =========================

# Fix 4: Configurable schema threshold (lowered from 0.35 to 0.20).
# The old 0.35 threshold silently dropped schema chunks when the embedding
# model produced low scores, leaving the LLM with zero DDL context.
_SCHEMA_MIN_SCORE = float(os.getenv("SCHEMA_MIN_SCORE", "0.20"))

# Fact tables excluded from RAG results.
# These are Data Transfer API infrastructure tables and P4/population aggregates
# that have no analytical value for the Student Dropout NL2SQL use-case.
# The Milvus index and metadata structure are unchanged — exclusion happens
# purely at query-time, after vector search returns results.
# Fact tables excluded from RAG results (empty by default for AP Citizen 360)
EXCLUDED_FACT_TABLES: set[str] = set(
    x.strip() for x in os.getenv("EXCLUDED_FACT_TABLES", "").split(",") if x.strip()
)



def dedupe(rows: List[Dict]):
    seen = set()
    out = []
    for r in rows:
        if r.get("chunk_type") == "few_shot_example":
            key = ("few_shot", r.get("embedding_text", ""))
        elif r.get("chunk_type") == "mdf_schema_ddl":
            key = ("mdf", r["database_name"], r["table_name"], r.get("embedding_text", ""))
        else:
            key = (r["database_name"], r["table_name"])
        if key not in seen:
            seen.add(key)
            out.append(r)
    return out


def threshold(rows: List[Dict], min_score: float = _SCHEMA_MIN_SCORE):
    return [r for r in rows if r["score"] >= min_score or r.get("chunk_type") == "few_shot_example"]


def exclude_facts(rows: List[Dict]) -> List[Dict]:
    """Drop schema_ddl chunks whose table_name is in EXCLUDED_FACT_TABLES.
    Few-shot examples are never filtered — they don't expose harmful DDL
    and removing them would degrade query-pattern matching."""
    out = []
    for r in rows:
        if r.get("chunk_type") == "few_shot_example":
            out.append(r)
        elif r.get("table_name") in EXCLUDED_FACT_TABLES:
            logger.debug("exclude_facts: dropped %s", r.get("table_name"))
        else:
            out.append(r)
    return out


def _ensure_fewshot_tables_in_schema(
    vdb: 'VectorDB',
    fewshot_hits: List[Dict],
    schema_hits: List[Dict],
) -> List[Dict]:
    """Fix 5: Keyword fallback — if fewshot SQL mentions tables that are not
    in the schema results, pull them from Milvus by scalar filter so the LLM
    has both the SQL pattern AND the DDL for those tables."""
    if not fewshot_hits or vdb.provider != "milvus":
        return schema_hits

    # Extract table names from fewshot SQL (raw_ddl contains the gold SQL)
    mentioned_tables: set[str] = set()
    for fs in fewshot_hits:
        sql = fs.get("raw_ddl", "")
        for match in re.findall(
            r'(?:ap_citizen360|ap_community360|community360|pensionap_mdf_schema|pension)\.(\w+)', sql, re.IGNORECASE
        ):
            mentioned_tables.add(match.lower())

    # Check which ones are already in schema results
    existing_tables = {h["table_name"] for h in schema_hits}
    missing_tables = mentioned_tables - existing_tables

    if not missing_tables:
        return schema_hits

    # Query Milvus for the missing tables by scalar filter
    try:
        filter_expr = "table_name in [{}]".format(
            ", ".join(f'"{t}"' for t in missing_tables)
        )
        extra = vdb.client.query(
            collection_name=vdb.collection,
            filter=filter_expr,
            output_fields=["database_name", "table_name", "raw_ddl", "embedding_text"],
            partition_names=["schema_store"],
            limit=len(missing_tables),
        )
        for row in extra:
            schema_hits.append({
                "database_name": row["database_name"],
                "table_name":    row["table_name"],
                "raw_ddl":       row["raw_ddl"],
                "embedding_text":row["embedding_text"],
                "score":         0.50,  # synthetic score for keyword-matched chunks
                "chunk_type":    "schema_ddl",
            })
        if extra:
            logger.info(
                "_ensure_fewshot_tables_in_schema: backfilled %d table(s): %s",
                len(extra),
                [r["table_name"] for r in extra],
            )
    except Exception as e:
        logger.warning("_ensure_fewshot_tables_in_schema: fallback failed: %s", e)

    return schema_hits


# =========================
# INIT
# =========================
try:
    cfg = load_config()
    embedder = Embedder(cfg)
    vector_db = VectorDB(cfg)
    logger.info("Startup successful")
except Exception:
    logger.exception("Startup failed")  # â† logs to stderr, never stdout
    sys.exit(1)                          # â† clean exit, no stdout pollution

mcp = FastMCP("schema-retrieval")


# =========================
# MCP TOOL
# =========================
@mcp.tool()
def retrive_schema_rag(query: str, top_k: int = 15, department: str | None = None):
    logger.info(f"Query: {query} (department={department})")
    try:
        emb = embedder.embed(query)
        results = vector_db.search(emb, top_k, department=department, query=query)
    except Exception as e:
        logger.warning(f"Vector search failed ({e}), falling back to disk schema loader.")
        results = vector_db._load_mdf_from_disk(department or "pension", query)
    results = dedupe(results)
    results = threshold(results)
    results = exclude_facts(results)
    
    logger.info(f"RAG retrieved {len(results)} chunks for query '{query}':")
    for idx, hit in enumerate(results):
        logger.info(f"  [{idx+1}] Table: {hit['database_name']}.{hit['table_name']} | Similarity Score: {hit['score']:.4f}")
    
    logger.info(f"Returned {len(results)} chunks")

    # Format output as a structured string so the LLM clearly distinguishes
    # few-shot SQL examples from schema DDL definitions.
    # - few-shots  -> raw_ddl   (contains the actual SQL example to follow)
    # - schema DDL -> embedding_text (compact curated summary; raw_ddl is ~3x
    #   larger due to STORED AS / LOCATION / TBLPROPERTIES Hive boilerplate
    #   that wastes context tokens without helping the LLM write SQL)
    sections = []
    fewshot_items = [r for r in results if r.get("chunk_type") == "few_shot_example"]
    schema_items  = [r for r in results if r.get("chunk_type") != "few_shot_example"]

    if fewshot_items:
        sections.append("=== REFERENCE SQL EXAMPLES (use these as a pattern, but verify column names against the DDLs below) ===")
        for r in fewshot_items:
            payload = r.get("raw_ddl", "") or r.get("embedding_text", "")
            sections.append(f"[Example | score={r['score']:.3f}]\n{payload}")

    if schema_items:
        sections.append("=== SCHEMA DDLs (authoritative table and column names — use ONLY these names in your SQL) ===")
        for r in schema_items:
            # embedding_text is a compact summary (~100-150 tokens vs ~400 for raw_ddl)
            content = r.get("embedding_text") or r.get("raw_ddl", "")
            distinct_summary = _get_yaml_distinct_summary(r.get("table_name", ""), r.get("database_name", ""))
            sections.append(f"[DDL: {r['database_name']}.{r['table_name']} | score={r['score']:.3f}]\n{content}{distinct_summary}")

    return "\n\n".join(sections) if sections else str(results)


@mcp.tool()
def retrive_mdf_schema_rag(query: str, top_k: int = 10, department: str | None = None) -> str:
    """
    Retrieve schema-layer raw relational DDL and metadata for MDF tables
    (e.g., School Education, GSWS, Public Health, Civil Supplies, WDCW).
    Use this when querying raw department source tables, student registry, or entity schemas.
    """
    logger.info(f"retrive_mdf_schema_rag: Query='{query}', dept={department}")
    try:
        emb = embedder.embed(query)
        results = vector_db.search_mdf(emb, top_k=top_k, department=department, query=query)
    except Exception as e:
        logger.warning(f"Vector search failed ({e}), falling back to disk schema loader.")
        results = vector_db._load_mdf_from_disk(department or "pension", query)
    if not results:
        return f"No MDF schema metadata found for '{query}' (department={department})."

    sections = ["=== SCHEMA LAYER (MDF) DDLs ==="]
    for r in results:
        content = r.get("embedding_text") or r.get("raw_ddl", "")
        dept_info = f" | Dept: {r.get('dept_name', '')}" if r.get('dept_name') else ""
        sub_info = f" | Sub-Dept: {r.get('sub_department', '')}" if r.get('sub_department') else ""
        distinct_summary = _get_yaml_distinct_summary(r.get("table_name", ""), r.get("database_name", ""))
        sections.append(f"[DDL: {r['database_name']}.{r['table_name']}{dept_info}{sub_info} | score={r['score']:.3f}]\n{content}{distinct_summary}")

    return "\n\n".join(sections)


# =========================
# LIVE DISTINCT VALUES & COLUMN STRUCTURE
# =========================
_MAX_DISTINCT_CAP = 200


def _locate_table_yaml(table_name: str, database_name: str = "") -> Path | None:
    """Locate a table YAML file, preferring exact database match when given."""
    yaml_dir = Path(__file__).parent.parent / "schema"
    tbl = table_name.split(".")[-1].lower()
    db_part = database_name.lower().strip() or (table_name.split(".")[0].lower().strip() if "." in table_name else "")
    candidates = [f for f in yaml_dir.rglob("*.yaml") if f.stem.lower() == tbl]
    if not candidates:
        return None
    if db_part and len(candidates) > 1:
        for cand in candidates:
            try:
                with open(cand, "r", encoding="utf-8") as f:
                    doc = yaml.safe_load(f) or {}
                if str(doc.get("database", "")).lower().strip() == db_part:
                    return cand
            except Exception:
                continue
    return candidates[0]


def _analyze_value_structure(values: list[str], col_type: str = "") -> str:
    """Infer casing, formatting, and length structure hints from observed values."""
    if not values:
        return ""
    sample_strs = [str(v) for v in values[:50] if v is not None]
    if not sample_strs:
        return ""

    alpha_vals = [s for s in sample_strs if any(c.isalpha() for c in s)]
    hints: list[str] = []
    if alpha_vals:
        if all(s == s.upper() for s in alpha_vals):
            hints.append("casing=UPPERCASE")
        elif all(s == s.lower() for s in alpha_vals):
            hints.append("casing=lowercase")
        elif all(s.replace("_", " ").replace("-", " ").istitle() for s in alpha_vals):
            hints.append("casing=Title Case")
        else:
            hints.append("casing=Mixed Case")
    elif col_type.upper() in ("INT", "BIGINT", "DECIMAL", "DOUBLE", "FLOAT", "NUMBER"):
        hints.append("format=numeric")

    if any("_" in s for s in sample_strs):
        hints.append("uses_underscores")
    elif any(" - " in s or re.match(r"^\d+\s*[-:]\s*\w", s) for s in sample_strs):
        hints.append("coded_label (e.g. '1 - ...')")
    if any(re.match(r"^\d{4}-\d{2}-\d{2}", s) for s in sample_strs):
        hints.append("date_format=YYYY-MM-DD")
    elif any(re.match(r"^\d{2}/\d{2}/\d{4}", s) for s in sample_strs):
        hints.append("date_format=DD/MM/YYYY")

    lens = [len(s) for s in sample_strs]
    min_l, max_l = min(lens), max(lens)
    hints.append(f"len={min_l}" if min_l == max_l else f"len={min_l}..{max_l}")
    return ", ".join(hints)


def _get_yaml_distinct_summary(table_name: str, database_name: str = "") -> str:
    """Extract column structure, verified distinct values, and unverified sample_values separately."""
    yaml_path = _locate_table_yaml(table_name, database_name)
    if not yaml_path:
        return ""
    try:
        with open(yaml_path, "r", encoding="utf-8") as f:
            doc = yaml.safe_load(f)
        if not doc or "columns" not in doc:
            return ""

        pk_cols = {str(p).lower() for p in (doc.get("primary_key") or [])}
        structure_lines = []
        verified_lines = []
        sample_lines = []

        for c in doc.get("columns", []):
            if not isinstance(c, dict):
                continue
            cname = c.get("name", "")
            ctype = str(c.get("type", "STRING")).upper()
            nullable = c.get("nullable", True)
            desc = str(c.get("description", "") or "").strip()

            tags = [ctype]
            if cname.lower() in pk_cols or "PK" in desc[:10].upper():
                tags.append("PK")
            elif cname.lower().endswith("_id") and cname.lower() not in pk_cols:
                tags.append("FK")
            if nullable is False:
                tags.append("NOT NULL")
            if cname.lower() in pk_cols or "date" in ctype.lower() or "timestamp" in ctype.lower():
                structure_lines.append(f"{cname} ({'/'.join(tags)})")

            verified_dist = c.get("distinct") or []
            sample_vals = c.get("sample_values") or []
            is_categorical_str = (
                ctype in ("STRING", "VARCHAR", "TEXT")
                and cname.lower() not in pk_cols
                and not cname.lower().endswith("_id")
                and cname.lower() not in {"source_system", "batch_id", "udise_plus_code", "record_status"}
            )
            if verified_dist:
                vals = [str(x) for x in verified_dist[:8]]
                more = f" (+{len(verified_dist) - 8} more; use SQL LIKE via get_column_values)" if len(verified_dist) > 8 else ""
                verified_lines.append(f"  - {cname} ({ctype}): [{', '.join(vals)}]{more}")
            elif sample_vals and is_categorical_str and len(sample_lines) < 10:
                vals = [str(x) for x in sample_vals[:4]]
                sample_lines.append(f"  - {cname} ({ctype}): example [{', '.join(vals)}]")

        blocks = []
        if structure_lines:
            blocks.append("\nKey/Date Column Structure: " + ", ".join(structure_lines[:10]))
        rels = [str(r).strip() for r in (doc.get("relationships") or []) if r][:5]
        if rels:
            blocks.append("Join Hints: " + " | ".join(rels))
        if verified_lines:
            blocks.append("Verified YAML Distinct Values (call get_column_values for live DB counts / LIKE search):\n" + "\n".join(verified_lines))
        if sample_lines:
            blocks.append(
                f"Unverified Data-Dictionary Examples for `{doc.get('database', '')}.{doc.get('table', table_name)}` "
                "(DO NOT use literally — call get_column_values(table, column, pattern) FIRST):\n"
                + "\n".join(sample_lines)
            )
        return ("\n" + "\n".join(blocks)) if blocks else ""
    except Exception:
        pass
    return ""


_hive_executor_instance = None


def _get_hive_executor():
    """Lazily initialize and return the HiveExecutor instance for live Impala queries."""
    global _hive_executor_instance
    if _hive_executor_instance is None:
        try:
            try:
                from hive_executor import HiveExecutor
            except ImportError:
                from MCP.hive_executor import HiveExecutor
            config_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hive_config.yaml")
            _hive_executor_instance = HiveExecutor(config_path)
            logger.info("HiveExecutor (Impala) connected for distinct value lookup.")
        except Exception as exc:
            logger.warning("Failed to initialize HiveExecutor for distinct value lookup: %s", exc)
    return _hive_executor_instance


def _build_like_predicate(column: str, pattern: str) -> str:
    """Build an Impala case-insensitive SQL LIKE predicate for single or comma-separated keywords."""
    terms = [t.strip() for t in re.split(r"[,|]+", pattern) if t.strip()]
    if not terms:
        return ""
    clauses = []
    for term in terms:
        clean = term.replace("'", "''")
        like_expr = clean if "%" in clean else f"%{clean}%"
        clauses.append(f"LOWER(CAST(`{column}` AS STRING)) LIKE LOWER('{like_expr}')")
    return " OR ".join(clauses)


def _query_impala_distinct_profile(
    table: str,
    column: str,
    pattern: str = "",
    limit: int = 50,
) -> dict[str, Any]:
    """Execute a capped (<=200) count-ordered distinct + SQL LIKE lookup against live Impala."""
    capped_limit = max(1, min(int(limit or 50), _MAX_DISTINCT_CAP))
    executor = _get_hive_executor()
    if not executor:
        return {"ok": False, "values": [], "error": "HiveExecutor unavailable"}

    like_sql = _build_like_predicate(column, pattern) if pattern else ""
    where_clause = f"`{column}` IS NOT NULL" + (f" AND ({like_sql})" if like_sql else "")
    sql = (
        f"SELECT `{column}` AS val, COUNT(*) AS cnt FROM {table} "
        f"WHERE {where_clause} "
        f"GROUP BY `{column}` ORDER BY cnt DESC LIMIT {capped_limit}"
    )
    try:
        res_json = executor.execute(sql)
        data = json.loads(res_json)
        if data.get("status") == "success":
            rows = data.get("rows", []) or []
            entries: list[dict[str, Any]] = []
            for r in rows[:_MAX_DISTINCT_CAP]:
                if isinstance(r, dict):
                    v = r.get("val", r.get(column))
                    cnt = r.get("cnt")
                elif isinstance(r, (list, tuple)):
                    v = r[0]
                    cnt = r[1] if len(r) > 1 else None
                else:
                    v = r
                    cnt = None
                if v is not None:
                    entries.append({"value": str(v), "count": int(cnt) if isinstance(cnt, (int, float)) else None})
            return {"ok": True, "values": entries, "sql": sql, "limit": capped_limit}
        return {"ok": False, "values": [], "error": data.get("error_msg", "Query failed"), "sql": sql}
    except Exception as exc:
        logger.warning("Impala distinct query failed for %s.%s: %s", table, column, exc)
        return {"ok": False, "values": [], "error": str(exc), "sql": sql}


def _query_impala_distinct(table: str, column: str, pattern: str = "", limit: int = 50) -> list[str]:
    """Execute a capped distinct query against Impala via HiveExecutor and return value strings."""
    profile = _query_impala_distinct_profile(table, column, pattern=pattern, limit=limit)
    return [item["value"] for item in profile.get("values", [])]


def _validate_identifier(table: str, column: str) -> bool:
    if not re.match(r"^[a-zA-Z0-9_\.]+$", table):
        logger.warning("Invalid table identifier: %s", table)
        return False
    if not re.match(r"^[a-zA-Z0-9_]+$", column):
        logger.warning("Invalid column identifier: %s", column)
        return False
    return True


def _execute_live_distinct(table: str, column: str, pattern: str = "", limit: int = 50) -> list[str]:
    """Execute a live distinct query against Impala with identifier sanitization."""
    if not _validate_identifier(table, column):
        return []
    return _query_impala_distinct(table, column, pattern, min(max(1, limit), _MAX_DISTINCT_CAP))


def _execute_live_distinct_profile(table: str, column: str, pattern: str = "", limit: int = 50) -> dict[str, Any]:
    """Execute a live distinct profile query against Impala with identifier sanitization."""
    if not _validate_identifier(table, column):
        return {"ok": False, "values": [], "error": "Invalid identifier"}
    return _query_impala_distinct_profile(table, column, pattern, min(max(1, limit), _MAX_DISTINCT_CAP))


@mcp.tool()
def get_column_values(table: str, column: str, pattern: str = "", limit: int = 50) -> str:
    """
    Look up authoritative distinct values, SQL LIKE pattern matches, and column structure
    (data type, description, casing/format) for a specific table column.

    Priority order:
      1. Queries LIVE Impala database FIRST using GROUP BY / COUNT(*) and optional SQL LIKE filter
         (strictly capped at 200 distinct values). Supports comma-separated keywords in `pattern`
         (e.g. pattern='primary, secondary' or pattern='gov') as well as SQL `%` / `_` wildcards.
      2. Falls back to verified YAML `distinct` metadata only if live DB is unreachable or empty.
      3. Falls back last to unverified YAML `sample_values` examples (clearly labeled unverified).

    Args:
        table: Fully-qualified table name (e.g. 'ap_community360.dim_facility_school').
        column: Column name to inspect (e.g. 'school_management', 'school_category').
        pattern: Optional SQL LIKE keyword(s) to check if matching data exists (e.g. 'primary, secondary').
        limit: Max distinct values to return (default 50, hard-capped at 200).
    """
    capped_limit = max(1, min(int(limit or 50), _MAX_DISTINCT_CAP))

    # 1. Read YAML column structure metadata (for type/description/fallback only — NEVER blocks live DB lookup)
    yaml_path = _locate_table_yaml(table)
    col_type = ""
    col_nullable = None
    col_desc = ""
    val_desc = ""
    distinct_vals: list[str] = []
    samples: list[str] = []
    is_pk = False

    if yaml_path:
        try:
            with open(yaml_path, "r", encoding="utf-8") as f:
                doc = yaml.safe_load(f)
            if doc and "columns" in doc:
                pk_cols = {str(p).lower() for p in (doc.get("primary_key") or [])}
                is_pk = column.lower() in pk_cols
                for col in doc["columns"]:
                    if isinstance(col, dict) and col.get("name", "").lower() == column.lower():
                        col_type = str(col.get("type", "") or "").upper()
                        col_nullable = col.get("nullable")
                        col_desc = str(col.get("description", "") or "").strip()
                        val_desc = str(col.get("value_description", "") or "").strip()
                        distinct_vals = [str(v) for v in (col.get("distinct", []) or [])[:_MAX_DISTINCT_CAP]]
                        samples = [str(v) for v in (col.get("sample_values", []) or [])[:_MAX_DISTINCT_CAP]]
                        break
        except Exception as e:
            logger.warning(f"Error reading schema YAML for {table}: {e}")

    struct_parts = []
    if col_type:
        key_note = ", PRIMARY KEY" if is_pk else (", FOREIGN KEY / ID" if column.lower().endswith("_id") else "")
        null_note = "" if col_nullable is None else (", NOT NULL" if col_nullable is False else ", NULLABLE")
        struct_parts.append(f"type={col_type}{key_note}{null_note}")
    if col_desc:
        struct_parts.append(f"meaning={col_desc}")
    if val_desc:
        struct_parts.append(f"notes={val_desc}")

    # 2. PRIORITY 1: Always query live Impala FIRST (with SQL LIKE when pattern is given)
    logger.info("get_column_values: Querying LIVE Impala first for %s.%s (pattern='%s', limit=%d)...", table, column, pattern, capped_limit)
    live_profile = _execute_live_distinct_profile(table, column, pattern=pattern, limit=capped_limit)
    live_entries = live_profile.get("values", [])

    if live_entries:
        raw_vals = [e["value"] for e in live_entries]
        val_struct = _analyze_value_structure(raw_vals, col_type)
        if val_struct:
            struct_parts.append(val_struct)

        formatted_vals = [
            f"'{e['value']}' ({e['count']:,} rows)" if e.get("count") is not None else f"'{e['value']}'"
            for e in live_entries
        ]
        pat_note = f" matching SQL LIKE '{pattern}'" if pattern else ""
        cap_note = (
            f"\nNote: Capped at {capped_limit} values (max cap {_MAX_DISTINCT_CAP}). Call get_column_values with pattern='<keyword>' to run SQL LIKE for specific values."
            if len(live_entries) >= capped_limit
            else ""
        )
        return (
            f"Live DB Profile for {table}.{column}{pat_note}:\n"
            f"- Column Structure: {'; '.join(struct_parts) or 'unknown'}\n"
            f"- Authoritative Live Distinct Values (top {len(live_entries)} by count): {', '.join(formatted_vals)}\n"
            f"- Exact SQL filter format example: `{column} = '{raw_vals[0]}'`"
            f"{cap_note}"
        )

    # If a SQL LIKE pattern had 0 live matches, inspect unfiltered top values so LLM learns actual DB values & structure
    if pattern and live_profile.get("ok"):
        logger.info("get_column_values: SQL LIKE '%s' matched 0 live rows on %s.%s; fetching unfiltered sample...", pattern, table, column)
        unfiltered = _execute_live_distinct_profile(table, column, pattern="", limit=min(25, capped_limit))
        unfiltered_entries = unfiltered.get("values", [])
        if unfiltered_entries:
            raw_vals = [e["value"] for e in unfiltered_entries]
            val_struct = _analyze_value_structure(raw_vals, col_type)
            if val_struct:
                struct_parts.append(val_struct)
            formatted_vals = [
                f"'{e['value']}' ({e['count']:,} rows)" if e.get("count") is not None else f"'{e['value']}'"
                for e in unfiltered_entries
            ]
            return (
                f"Live DB Profile for {table}.{column}:\n"
                f"- SQL LIKE Search Result: 0 live rows matched pattern '{pattern}'.\n"
                f"- Column Structure: {'; '.join(struct_parts) or 'unknown'}\n"
                f"- Actual Top Values in Live DB (unfiltered): {', '.join(formatted_vals)}\n"
                f"Use the exact values or try another SQL LIKE pattern."
            )
        return (
            f"Live DB Profile for {table}.{column}:\n"
            f"- Column Structure: {'; '.join(struct_parts) or 'unknown'}\n"
            f"- SQL LIKE Search Result: Column has no non-null values matching '{pattern}' (or table has 0 non-null rows)."
        )

    # 3. PRIORITY 2: Fallback to verified YAML `distinct` if live DB unreachable/failed
    if distinct_vals:
        filtered_dist = distinct_vals
        if pattern:
            terms = [t.strip().lower() for t in re.split(r"[,|]+", pattern) if t.strip()]
            matched = [v for v in distinct_vals if any(t in v.lower() for t in terms)]
            if matched:
                filtered_dist = matched
        val_struct = _analyze_value_structure(filtered_dist, col_type)
        if val_struct:
            struct_parts.append(val_struct)
        return (
            f"Metadata Fallback for {table}.{column} (live DB unavailable/empty; showing verified YAML distincts):\n"
            f"- Column Structure: {'; '.join(struct_parts) or 'unknown'}\n"
            f"- Distinct values: {', '.join(repr(v) for v in filtered_dist[:capped_limit])}"
        )

    # 4. PRIORITY 3: Last-resort UNVERIFIED YAML `sample_values`
    if samples:
        val_struct = _analyze_value_structure(samples, col_type)
        if val_struct:
            struct_parts.append(val_struct)
        return (
            f"UNVERIFIED Example Values for {table}.{column} (live DB unavailable/empty — actual DB strings may differ):\n"
            f"- Column Structure: {'; '.join(struct_parts) or 'unknown'}\n"
            f"- Example values only: {', '.join(repr(v) for v in samples[:capped_limit])}"
        )

    return (
        f"No distinct values found in live DB or schema metadata for {table}.{column}.\n"
        f"- Column Structure: {'; '.join(struct_parts) or 'unknown'}"
    )


@mcp.tool()
def search_documents(query: str, top_k: int = 5) -> str:
    """
    Search unstructured documents (PDFs, DOCX, TXT files) for passages that
    are relevant to the query.

    Use this tool when the user asks about:
    - Policies, rules, regulations, guidelines, circulars
    - Eligibility criteria, procedures, definitions
    - Anything that would be found in a document rather than a database table

    Returns ranked text passages with source document name and location
    (page number or section) for citations.
    """
    logger.info("search_documents query: %s (top_k=%d)", query, top_k)
    
    try:
        embedding = embedder.embed(query)
        results = vector_db.client.search(
            collection_name=vector_db.collection,
            data=[embedding],
            limit=top_k,
            output_fields=["database_name", "table_name", "raw_ddl", "embedding_text"],
            search_params={"metric_type": "COSINE"},
            partition_names=[PARTITION_DOCS],
        )
    except Exception as e:
        logger.warning("search_documents failed (partition may be empty): %s", e)
        return "No relevant document passages found for this query."

    if not results or not results[0]:
        return "No relevant document passages found for this query."

    hits = []
    for hit in results[0]:
        score = float(hit["distance"]) # COSINE metric returns similarity in Milvus
        if score < 0.35: # MIN_SCORE
            continue
        hits.append({
            "score":         score,
            "source_file":   hit["entity"].get("database_name", "Unknown"),
            "location":      hit["entity"].get("table_name", ""),
            "passage":       hit["entity"].get("raw_ddl", ""),
        })

    if not hits:
        return "No relevant document passages found for this query."

    sections = ["=== DOCUMENT PASSAGES (use these as the ONLY source of truth for your answer) ==="]
    for hit in hits:
        header = f"[Source: {hit['source_file']} | {hit['location']} | Score: {hit['score']:.3f}]"
        sections.append(f"{header}\n{hit['passage']}")

    return "\n\n".join(sections)


@mcp.tool()
def search_exact_fewshot(query: str, threshold: float = 0.95, department: str | None = None) -> str:
    """
    ALWAYS call this tool FIRST before retrive_schema_rag or any other retrieval.

    Searches the curated few-shot store for an exact semantic match to the user's question.
    Returns a JSON object with:
      - "matched": true  -> an exact match was found at or above the similarity threshold
      - "sql": "<query>" -> the pre-verified SQL to execute directly

    CRITICAL RULES — you MUST follow these without exception:
    1. If "matched" is true:
       - USE the returned "sql" value DIRECTLY as your final SQL.
       - Do NOT call retrive_schema_rag, get_column_values, or any other tool.
       - Do NOT modify, rephrase, or regenerate the SQL.
       - Immediately execute the SQL and return the results to the user.
    2. If "matched" is false:
       - Proceed to call retrive_schema_rag to retrieve schema context, then generate SQL.
    """
    logger.info(f"search_exact_fewshot query: '{query}' (threshold={threshold}, department={department})")
    
    if vector_db.provider != "milvus":
        return json.dumps({"matched": False, "error": "Only Milvus supports partitioned few-shot fast path."})

    try:
        emb = embedder.embed(query)
        # L2-normalize to match the unit-norm vectors stored during ingestion
        import math as _math
        _norm = _math.sqrt(sum(x * x for x in emb))
        if _norm > 0:
            emb = [x / _norm for x in emb]
            
        search_kwargs: dict[str, Any] = {
            "collection_name": vector_db.collection,
            "data": [emb],
            "limit": 1,
            "output_fields": ["database_name", "table_name", "raw_ddl", "embedding_text"],
            "partition_names": ["few_shot_store"],
        }
        dept_norm = None
        q_lower = query.lower() if query else ""
        dept_lower = department.lower().strip() if department else ""
        if dept_lower in ("curated", "combined"):
            dept_norm = "curated"
        else:
            is_pension = (
                dept_lower in ("pension", "pensionap_mdf_schema")
                or (not dept_lower and any(k in q_lower for k in ("pension", "pensioner", "pensioners", "ssp", "ssp_", "monthly_additions", "monthly_deletions", "ysr pension", "ntr bharosa")))
            )
            if is_pension:
                dept_norm = "pension"
            elif department:
                d = dept_lower
                if d in ("ap_community360", "community360", "community"):
                    dept_norm = "ap_community360"
                elif d in ("ap_citizen360", "citizen360", "citizen"):
                    dept_norm = "ap_citizen360"
                elif d in ("pension", "pensionap_mdf_schema"):
                    dept_norm = "pension"
                elif d not in ("all", "*"):
                    dept_norm = department
            else:
                if any(k in q_lower for k in ("infrastructure", "water", "drainage", "facility", "community360")):
                    dept_norm = "ap_community360"

        if dept_norm == "pension":
            search_kwargs["filter"] = 'database_name in ["pension", "pensionap_mdf_schema"]'
        elif dept_norm == "ap_community360":
            search_kwargs["filter"] = 'database_name in ["ap_community360", "community360"]'
        elif dept_norm == "ap_citizen360":
            search_kwargs["filter"] = 'database_name == "ap_citizen360"'
        elif dept_norm in ("curated", "combined"):
            search_kwargs["filter"] = 'database_name in ["ap_citizen360", "ap_community360", "community360"]'
        elif dept_norm and "," in dept_norm:
            from schema.mdf_registry import resolve_mdf_department
            expanded = set()
            for t in dept_norm.split(","):
                tok = t.strip()
                if not tok:
                    continue
                if tok in ("ap_community360", "community360", "community"):
                    expanded.update(["ap_community360", "community360"])
                elif tok in ("ap_citizen360", "citizen360", "citizen"):
                    expanded.add("ap_citizen360")
                else:
                    info = resolve_mdf_department(tok)
                    if info:
                        expanded.add(info["slug"])
                        if info.get("database"):
                            expanded.add(info["database"])
                    else:
                        expanded.add(tok)
            search_kwargs["filter"] = f'database_name in {json.dumps(sorted(expanded))}'
        elif dept_norm and dept_norm != "all":
            from schema.mdf_registry import resolve_mdf_department
            info = resolve_mdf_department(dept_norm)
            if info:
                cands = sorted({info["slug"], info["database"]} - {""})
                search_kwargs["filter"] = f'database_name in {json.dumps(cands)}'
            else:
                search_kwargs["filter"] = f'database_name == "{dept_norm}"'
        else:
            search_kwargs["filter"] = 'database_name in ["ap_citizen360", "ap_community360", "community360"]'

        res = vector_db.client.search(**search_kwargs)
        logger.info(f"DEBUG: search_exact_fewshot result: {res}")
        
        if res and res[0]:
            hit = res[0][0]
            dist = float(hit["distance"])
            # Handle both Milvus cosine representations:
            # - Cosine distance: 1 - cos(theta) where exact match is near 0.0 (<= 0.15)
            # - Cosine similarity: cos(theta) where exact match is near 1.0 (>= 0.85)
            if dist <= 0.15:
                score = 1.0 - dist
            else:
                score = dist
            score = max(0.0, min(1.0, score))
            logger.info(f"search_exact_fewshot top match score: {score:.4f} (distance: {dist:.6f})")
            
            if score >= threshold:

                raw_ddl = hit["entity"].get("raw_ddl", "")

                # raw_ddl is the full LLM payload: "Question: ...\nSQL:\n<query>\nTables: ..."
                # Extract ONLY the SQL block — everything between "SQL:\n" and the next
                # section header (or end of string). Pass that clean SQL to execute_sql.
                sql = ""
                sql_match = re.search(
                    r"SQL:\n(.*?)(?=\nTables:|\nOutput Columns:|\nRisk Signal:|\nGrain:|\nQuality Notes:|$)",
                    raw_ddl,
                    re.DOTALL,
                )
                if sql_match:
                    sql = sql_match.group(1).strip()
                else:
                    # Fallback: use raw_ddl as-is (shouldn't happen for well-formed records)
                    sql = raw_ddl

                # Strip schema prefixes when not in Hive/Iceberg mode
                hive_enabled = os.getenv("HIVE_MCP_ENABLED", "false").strip().lower() in ("true", "1", "yes")
                if not hive_enabled and sql:
                    sql = re.sub(r"\b(ap_community360|ap_citizen360|community360|pensionap_mdf_schema|dbo)\.", "", sql, flags=re.IGNORECASE)

                logger.info(f"Exact match found! Score: {score:.4f} >= {threshold}")
                logger.info(f"Extracted SQL: {sql[:120]}...")
                return json.dumps({
                    "matched": True,
                    "score": score,
                    "sql": sql
                })
                
    except Exception as e:
        import traceback
        logger.error(f"search_exact_fewshot failed: {e}")
        logger.error(traceback.format_exc())

    return json.dumps({"matched": False})


# =============================================================================
# TEMPORAL CONTEXT TOOL
# =============================================================================

@mcp.tool()
def get_current_date() -> str:
    """
    Returns today's date, the current calendar year, the current financial year
    (Aprilâ€“March), and the current academic year (Juneâ€“May, Andhra Pradesh school
    calendar).

    Call this tool whenever the user's question contains any relative time
    reference such as:
      - "this year", "current year", "current academic year"
      - "last year", "previous year", "last academic year"
      - "this financial year", "current FY"
      - any question about students without specifying an explicit year

    The `current_academic_year` value (e.g. "2026-27") is the exact string stored
    in the `academic_year` column of the `dim_student` table. Always use this
    value literally in SQL filters — do NOT compute it yourself.

    Example SQL usage:
        WHERE academic_year = '2026-27'
        WHERE academic_year = '2025-26'   -- for "last academic year"
    """
    from datetime import date

    today = date.today()
    year  = today.year
    month = today.month

    # ── Academic year: Juneâ€“May (AP school calendar) ─────────────────────────
    # If current month >= June -> AY is YYYY/(YY+1)  e.g. Aug 2026 -> "2026-27"
    # If current month < June  -> AY is (YYYY-1)/YY  e.g. Feb 2026 -> "2025-26"
    if month >= 6:
        ay_start = year
        ay_end   = year + 1
    else:
        ay_start = year - 1
        ay_end   = year
    current_academic_year = f"{ay_start}-{str(ay_end)[2:]}"       # e.g. "2026-27"
    prev_academic_year    = f"{ay_start - 1}-{str(ay_start)[2:]}" # e.g. "2025-26"

    # ── Financial year: Aprilâ€“March ───────────────────────────────────────────
    if month >= 4:
        fy_start = year
        fy_end   = year + 1
    else:
        fy_start = year - 1
        fy_end   = year
    current_financial_year = f"FY {fy_start}-{str(fy_end)[2:]}"   # e.g. "FY 2026-27"

    result = {
        "today":                   today.isoformat(),            # "2026-08-14"
        "calendar_year":           year,                          # 2026
        "current_academic_year":   current_academic_year,         # "2026-27"  â† use in dim_student SQL
        "previous_academic_year":  prev_academic_year,            # "2025-26"
        "current_financial_year":  current_financial_year,        # "FY 2026-27"
        "note": (
            "For student queries, use `current_academic_year` as the exact value "
            "for the `academic_year` column in dim_student. "
            "The AP academic year runs Juneâ€“May."
        ),
    }
    logger.info(f"get_current_date called -> {result}")
    return json.dumps(result)


if __name__ == "__main__":
    mcp.run(
        transport="stdio",
    )