"""
Few-Shot Suggestions Service & Cache Manager (ap_citizen360_v1.5.4)
==================================================================
Reads strictly from fewshots files and pre-computed 768-dim vector embeddings,
caches them in-memory and on disk (without raw SQL statements), and provides cache
timestamp metadata so the frontend can cache the full list in the browser and
handle 100% of the ranking client-side.
"""

import os
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger("suggestions_service")

CURRENT_DIR = Path(__file__).resolve().parent
APP_ROOT = CURRENT_DIR.parent
CACHE_FILE = CURRENT_DIR / "fewshot_suggestions_cache.json"

# Global in-memory cache
_SUGGESTIONS_CACHE: list[dict[str, Any]] | None = None
_CACHE_UPDATED_AT: str | None = None


def get_parquet_dirs() -> list[Path]:
    """Finds any local parquet cache directories if provided, with local fallback."""
    env_dir = os.getenv("FEWSHOT_PARQUET_DIR")
    if env_dir and Path(env_dir).is_dir():
        return [Path(env_dir)]
    candidates = [
        APP_ROOT / "milvus_schemas.db" / "collections" / "schema_chunks" / "partitions" / "few_shot_store" / "data",
        APP_ROOT.parent / "milvus_schemas.db" / "collections" / "schema_chunks" / "partitions" / "few_shot_store" / "data",
    ]
    return [p for p in candidates if p.is_dir()]


def get_fewshots_jsonl_path(custom_path: str | Path | None = None) -> Path | None:
    """
    Finds fewshots JSONL file within v1.5.4.
    Prioritizes custom_path, then FEWSHOTS_FILE env, then fewshots/new_fewshots.jsonl,
    followed by fewshots_combined.jsonl.
    """
    if custom_path:
        p = Path(custom_path)
        if p.is_file():
            return p.resolve()
        if (APP_ROOT / custom_path).is_file():
            return (APP_ROOT / custom_path).resolve()
        if (CURRENT_DIR / custom_path).is_file():
            return (CURRENT_DIR / custom_path).resolve()

    env_path = os.getenv("FEWSHOTS_FILE")
    if env_path:
        p = Path(env_path)
        if p.is_file():
            return p.resolve()
        if (APP_ROOT / env_path).is_file():
            return (APP_ROOT / env_path).resolve()

    candidates = [
        APP_ROOT / "fewshots" / "new_fewshots.jsonl",
        APP_ROOT / "fewshots" / "new_fewshots.json",
        APP_ROOT / "new_fewshots.jsonl",
        APP_ROOT / "new_fewshots.json",
        APP_ROOT / "fewshots_combined.jsonl",
        APP_ROOT.parent / "fewshots" / "new_fewshots.jsonl",
        APP_ROOT.parent / "new_fewshots.jsonl",
        APP_ROOT.parent / "new_fewshots.json",
        APP_ROOT.parent / "fewshots_combined.jsonl",
    ]
    for p in candidates:
        if p.is_file():
            return p.resolve()
    return None


def normalize_key(text: str) -> str:
    """Normalizes string for robust dictionary matching."""
    return " ".join(str(text).strip().lower().split())


def load_fewshot_embeddings_from_milvus() -> dict[str, list[float]]:
    """Loads embedding vectors mapped by question text directly from Milvus Standalone few_shot_store partition."""
    embeddings_map: dict[str, list[float]] = {}
    try:
        from pymilvus import MilvusClient
        milvus_uri = os.getenv("MILVUS_URI", "http://10.96.172.30:8000/milvus")
        milvus_token = os.getenv("MILVUS_TOKEN", "")
        client = MilvusClient(uri=milvus_uri, token=milvus_token) if milvus_token else MilvusClient(uri=milvus_uri)
        collection = "schema_chunks"
        if client.has_collection(collection):
            client.load_collection(collection)
            res = client.query(
                collection_name=collection,
                partition_names=["few_shot_store"],
                filter='id != ""',
                output_fields=["embedding_text", "embedding"],
                limit=2000,
            )
            for row in res:
                q_text = row.get("embedding_text")
                emb = row.get("embedding")
                if q_text and emb and len(emb) == 768:
                    embeddings_map[normalize_key(q_text)] = emb
            if embeddings_map:
                logger.info(f"Loaded {len(embeddings_map)} precomputed fewshot embeddings from Milvus few_shot_store")
    except Exception as e:
        logger.debug(f"Milvus Standalone query for fewshot embeddings skipped: {e}")
    return embeddings_map


def load_parquet_fewshots() -> dict[str, list[float]]:
    """Loads embedding vectors mapped by question text from Milvus Standalone or local parquet cache."""
    # 1. Try Milvus Standalone few_shot_store first
    milvus_embs = load_fewshot_embeddings_from_milvus()
    if milvus_embs:
        return milvus_embs

    # 2. Fall back to local parquet files if present
    embeddings_map: dict[str, list[float]] = {}
    p_dirs = get_parquet_dirs()
    if not p_dirs:
        return embeddings_map

    try:
        import pandas as pd
        for p_dir in p_dirs:
            for p_file in p_dir.glob("*.parquet"):
                try:
                    df = pd.read_parquet(p_file)
                    for _, row in df.iterrows():
                        q_text = row.get("embedding_text") or row.get("question")
                        if not q_text:
                            continue
                        emb = row.get("embedding")
                        if emb is not None and hasattr(emb, "tolist"):
                            emb = emb.tolist()
                        elif emb is not None and isinstance(emb, list):
                            emb = list(emb)
                        else:
                            emb = []
                        if emb:
                            embeddings_map[normalize_key(q_text)] = emb
                except Exception as e:
                    logger.warning(f"Could not read parquet {p_file}: {e}")
    except Exception as e:
        logger.warning(f"Could not load parquet embeddings: {e}")

    return embeddings_map


def get_cache_file_mtime(cache_path: Path | None = None) -> str:
    """Returns the ISO 8601 modification timestamp of the cache file."""
    target = cache_path or CACHE_FILE
    if target.is_file():
        mtime = os.path.getmtime(target)
        return datetime.fromtimestamp(mtime, tz=timezone.utc).isoformat()
    return datetime.now(timezone.utc).isoformat()


def build_suggestions_from_file(
    jsonl_path: Path,
    parquet_embeddings: dict[str, list[float]] | None = None,
) -> list[dict[str, Any]]:
    """
    Parses a fewshots JSONL file and pairs questions with vector embeddings.
    Strictly excludes raw SQL from the output suggestion records.
    """
    if parquet_embeddings is None:
        parquet_embeddings = load_parquet_fewshots()

    suggestions: list[dict[str, Any]] = []
    if not jsonl_path.is_file():
        logger.warning(f"Fewshots file not found: {jsonl_path}")
        return suggestions

    with open(jsonl_path, "r", encoding="utf-8") as f:
        for idx, line in enumerate(f, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
                q = row.get("question", "").strip()
                if not q:
                    continue

                emb = parquet_embeddings.get(normalize_key(q), [])

                dept = row.get("department") or row.get("database_name")
                tables = str(row.get("tables", ""))
                row_id = str(row.get("id", ""))
                if not dept:
                    if "ap_community360" in tables or "community360" in tables or (row_id.isdigit() and int(row_id) > 200):
                        dept = "ap_community360"
                    elif "pension" in tables or "pensionap_mdf_schema" in tables or "pen_" in row_id:
                        dept = "pension"
                    else:
                        dept = "ap_citizen360"
                elif dept in ("community", "community360"):
                    dept = "ap_community360"
                elif dept in ("citizen", "citizen360"):
                    dept = "ap_citizen360"
                elif dept in ("pension", "pensionap_mdf_schema"):
                    dept = "pension"

                item: dict[str, Any] = {
                    "id": str(row.get("id", f"fewshot_{idx:03d}")),
                    "question": q,
                    "department": dept,
                    "intent": row.get("intent", ""),
                    "topic": row.get("topic", ""),
                    "difficulty": row.get("difficulty", ""),
                    "use_case": row.get("use_case", ""),
                    "embedding": emb,
                }

                # Optional metadata from extended schemas (e.g. fewshots_combined / new_fewshots)
                if "degree" in row:
                    item["degree"] = str(row["degree"])
                if "tables" in row:
                    item["tables"] = row["tables"]
                if "risk_signal" in row:
                    item["risk_signal"] = row["risk_signal"]
                if "grain" in row:
                    item["grain"] = row["grain"]

                suggestions.append(item)
            except Exception as e:
                logger.warning(f"Error parsing line {idx} in {jsonl_path}: {e}")

    return suggestions


def load_or_build_suggestions(
    force_refresh: bool = False,
    file_path: str | Path | None = None,
    cache_path: Path | None = None,
) -> list[dict[str, Any]]:
    """
    Returns the list of fewshot items with pre-computed vector embeddings.
    
    1. If file_path is not specified and memory cache is valid (and not force_refresh),
       returns in-memory cache.
    2. If cache JSON file exists on disk (and is not older than source JSONL), loads and returns it.
    3. Otherwise, parses questions from the JSONL file (defaulting to fewshots_combined.jsonl),
       attaches Milvus embeddings, persists to cache JSON file, and updates memory cache.
    """
    global _SUGGESTIONS_CACHE, _CACHE_UPDATED_AT

    target_cache = cache_path or CACHE_FILE

    if _SUGGESTIONS_CACHE is not None and not force_refresh and file_path is None:
        return _SUGGESTIONS_CACHE

    jsonl_path = get_fewshots_jsonl_path(file_path)

    # Invalidate cache if the source JSONL file is newer than the cached file
    cache_is_stale = False
    if target_cache.is_file() and jsonl_path and jsonl_path.is_file():
        try:
            if os.path.getmtime(jsonl_path) > os.path.getmtime(target_cache):
                cache_is_stale = True
                logger.info(
                    f"Fewshots source file {jsonl_path.name} is newer than cache {target_cache.name}. Rebuilding..."
                )
        except OSError:
            pass

    # 1. Try reading from disk cache if no custom file is specified, no refresh forced, and cache is fresh
    if not force_refresh and not cache_is_stale and file_path is None and target_cache.is_file():
        try:
            with open(target_cache, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, list) and len(data) > 0:
                    _SUGGESTIONS_CACHE = data
                    _CACHE_UPDATED_AT = get_cache_file_mtime(target_cache)
                    logger.info(f"Loaded {len(data)} fewshots from disk cache {target_cache}.")
                    return _SUGGESTIONS_CACHE
        except Exception as e:
            logger.warning(f"Could not load suggestions from disk cache: {e}")

    # 2. Read embeddings directly from Milvus parquet
    parquet_embeddings = load_parquet_fewshots()

    # 3. Resolve JSONL file path
    jsonl_path = get_fewshots_jsonl_path(file_path)
    if not jsonl_path or not jsonl_path.is_file():
        logger.error(f"Fewshot source file could not be found: {file_path or 'candidates'}")
        if _SUGGESTIONS_CACHE is not None:
            return _SUGGESTIONS_CACHE
        return []

    # 4. Build suggestions from JSONL and attach embeddings
    suggestions = build_suggestions_from_file(jsonl_path, parquet_embeddings)

    # 5. Save to disk cache
    try:
        target_cache.parent.mkdir(parents=True, exist_ok=True)
        with open(target_cache, "w", encoding="utf-8") as f:
            json.dump(suggestions, f, ensure_ascii=False)
        _CACHE_UPDATED_AT = get_cache_file_mtime(target_cache)
        logger.info(f"Persisted {len(suggestions)} fewshot suggestions from {jsonl_path.name} to {target_cache}")
    except Exception as e:
        logger.warning(f"Failed to persist suggestions cache to disk: {e}")
        _CACHE_UPDATED_AT = datetime.now(timezone.utc).isoformat()

    # 6. Sync to Valkey cache
    try:
        from database.valkey_cache import ValkeyCacheManager
        ValkeyCacheManager().cache_fewshot_suggestions(suggestions, updated_at=_CACHE_UPDATED_AT)
    except Exception as e:
        logger.debug(f"Could not sync suggestions to Valkey: {e}")

    _SUGGESTIONS_CACHE = suggestions
    return _SUGGESTIONS_CACHE


def get_cache_metadata(cache_path: Path | None = None) -> dict[str, Any]:
    """Returns metadata about the cache (timestamp, total count, status). Reads from Valkey first."""
    try:
        from database.valkey_cache import ValkeyCacheManager
        vm = ValkeyCacheManager()
        meta = vm.get_suggestions_meta_from_valkey()
        if meta and meta.get("count", 0) > 0:
            return meta
    except Exception as e:
        logger.warning(f"Valkey suggestions metadata fetch failed: {e}")

    target_cache = cache_path or CACHE_FILE
    items = load_or_build_suggestions(cache_path=target_cache)
    global _CACHE_UPDATED_AT
    if not _CACHE_UPDATED_AT:
        _CACHE_UPDATED_AT = get_cache_file_mtime(target_cache)
    return {
        "status": "success",
        "count": len(items),
        "updated_at": _CACHE_UPDATED_AT,
        "cache_file": str(target_cache.name),
        "source": "disk",
    }


def get_fewshot_suggestions(limit: int | None = None, department: str | None = None) -> list[dict[str, Any]]:
    """
    Returns fewshot suggestions.
    PRIMARY SOURCE: Valkey cache (redis key suggestions:fewshots).
    FALLBACK SOURCE: in-memory / disk cache.
    """
    # 1. Primary: Valkey cache
    try:
        from database.valkey_cache import ValkeyCacheManager
        vm = ValkeyCacheManager()
        valkey_items = vm.get_fewshot_suggestions_from_valkey(department=department, limit=limit)
        if valkey_items:
            logger.info("Serving %d fewshot suggestions directly from Valkey cache", len(valkey_items))
            return valkey_items
    except Exception as e:
        logger.warning(f"Valkey suggestions fetch failed, falling back to local: {e}")

    # 2. Fallback: local memory / disk cache
    suggestions = load_or_build_suggestions()
    if department and department not in ("all", "combined", "*"):
        dept_norm = "ap_community360" if department in ("community", "community360", "ap_community360") else (
            "ap_citizen360" if department in ("citizen", "citizen360", "ap_citizen360") else department
        )
        suggestions = [s for s in suggestions if s.get("department") == dept_norm]
    if limit is not None and limit > 0:
        return suggestions[:limit]
    return suggestions


# Backwards compatibility alias
get_suggestions_meta = get_cache_metadata


