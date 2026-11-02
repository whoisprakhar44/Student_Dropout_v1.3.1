import os
import json
import hashlib
import logging
from pathlib import Path
from typing import Optional, Dict, Any, List
from dotenv import load_dotenv

try:
    from valkey import Valkey
except ImportError:
    try:
        from redis import Redis as Valkey
    except ImportError:
        Valkey = None

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

logger = logging.getLogger(__name__)

class ValkeyCacheManager:
    _instance = None
    
    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(ValkeyCacheManager, cls).__new__(cls)
            cls._instance._init()
        return cls._instance
        
    def _init(self):
        # 1. Init Valkey with fallback
        self.valkey = None
        self._cache_hit_enabled_memory = True
        valkey_urls = [
            os.environ.get("VALKEY_URL", "redis://localhost:6379/0"),
            "redis://localhost:6379/0",
            "redis://127.0.0.1:6379/0",
        ]
        self.valkey_url = valkey_urls[0]
        if Valkey is not None:
            for v_url in valkey_urls:
                try:
                    v = Valkey.from_url(v_url, decode_responses=True, socket_connect_timeout=1.0, socket_timeout=1.0)
                    v.ping()
                    self.valkey = v
                    self.valkey_url = v_url
                    logger.info(f"Connected to Valkey at {v_url}")
                    break
                except Exception:
                    continue
            if self.valkey is None:
                try:
                    self.valkey = Valkey.from_url(self.valkey_url, decode_responses=True)
                except Exception as e:
                    logger.warning(f"Could not connect to Valkey: {e}")
        else:
            logger.warning("Valkey/Redis package not available. Valkey cache running in fallback mode.")
        
        self.threshold = int(os.environ.get("CACHE_HIT_THRESHOLD", "1"))
        self.max_queries = int(os.environ.get("CACHE_MAX_QUERIES", "300"))
        self.semantic_threshold = float(os.environ.get("CACHE_SEMANTIC_THRESHOLD", "0.96"))
        
        self.embedder = None
        self.vector_db = None
        
        # 2. Init Milvus Standalone for Semantic Search (Tier 2)
        try:
            import yaml
            project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            config_path = os.path.join(project_root, "config.yaml")
            
            with open(config_path, "r") as f:
                cfg = yaml.safe_load(f)
                
            self.embed_provider = os.getenv("EMBEDDING_PROVIDER") or cfg.get("embedding", {}).get("provider", "ollama")
            if self.embed_provider in ("vllm", "openai"):
                self.embed_model = os.getenv("VLLM_EMBEDDING_MODEL") or cfg.get("embedding", {}).get("model", "nomic-embed-text-v1.5")
            else:
                self.embed_model = os.getenv("OLLAMA_EMBEDDING_MODEL") or cfg.get("embedding", {}).get("model", "nomic-embed-text")
            self.ollama_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/") + "/api/embeddings"
            
            if self.embed_provider == "ollama":
                import requests
                self.requests = requests
                
            from pymilvus import MilvusClient
            milvus_uri = os.getenv("MILVUS_URI") or cfg.get("vector_db", {}).get("milvus", {}).get("uri", "http://10.96.172.30:8000/milvus")
            if not milvus_uri.startswith(("http://", "https://")):
                raise ValueError(f"Invalid MILVUS_URI '{milvus_uri}'. Milvus Standalone requires an http:// or https:// URI. Milvus Lite is disallowed.")
            milvus_token = os.getenv("MILVUS_TOKEN", "")
            self.milvus_client = MilvusClient(uri=milvus_uri, token=milvus_token) if milvus_token else MilvusClient(uri=milvus_uri)
            self.milvus_collection = os.getenv("MILVUS_CACHE_COLLECTION", "cached_queries")
            
            # Ensure collection exists on Milvus Standalone
            if not self.milvus_client.has_collection(self.milvus_collection):
                dim = cfg.get("vector_db", {}).get("milvus", {}).get("dim", 768)
                self.milvus_client.create_collection(
                    collection_name=self.milvus_collection,
                    dimension=dim,
                    metric_type="COSINE"
                )
                logger.info(f"Created Milvus Standalone cache collection '{self.milvus_collection}' on {milvus_uri}")

            # Always load the collection into memory so search() works immediately
            self.milvus_client.load_collection(self.milvus_collection)
            logger.info(f"Milvus Standalone cache collection '{self.milvus_collection}' loaded")
        except Exception as e:
            logger.error(f"Failed to init Semantic Cache DB on Milvus Standalone: {e}")
            self.milvus_client = None
            
    def _get_embedding(self, text: str) -> list:
        if self.embed_provider == "ollama":
            try:
                res = self.requests.post(
                    self.ollama_url,
                    json={"model": self.embed_model, "prompt": text},
                    timeout=5.0
                )
                return res.json().get("embedding", [])
            except Exception as e:
                logger.error(f"Ollama embedding error: {e}")
                return []
        elif self.embed_provider in ("vllm", "openai"):
            try:
                from openai import OpenAI
                base_url = os.getenv("VLLM_EMBEDDING_BASE_URL", "http://localhost:8005/v1").rstrip("/")
                if not base_url.endswith("/v1"):
                    base_url = f"{base_url}/v1"
                api_key = os.getenv("VLLM_EMBEDDING_API_KEY", "EMPTY")
                client = OpenAI(base_url=base_url, api_key=api_key)
                res = client.embeddings.create(model=self.embed_model, input=[text])
                return res.data[0].embedding
            except Exception as e:
                logger.error(f"vLLM embedding error: {e}")
                return []
        return []
            
    def _hash_query(self, query: str) -> str:
        # Normalize and hash
        normalized = " ".join(query.strip().lower().split())
        return hashlib.md5(normalized.encode()).hexdigest()

    def is_cache_hit_enabled(self) -> bool:
        """Returns whether query cache hits are enabled."""
        if self.valkey:
            try:
                val = self.valkey.get("config:cache_hit_enabled")
                if val is not None:
                    return str(val).strip().lower() in ("1", "true", "yes", "on")
            except Exception as e:
                logger.warning(f"Error checking cache_hit_enabled in Valkey: {e}")
        return getattr(self, "_cache_hit_enabled_memory", True)

    def set_cache_hit_enabled(self, enabled: bool) -> bool:
        """Enables or disables query cache hit enforcement."""
        self._cache_hit_enabled_memory = bool(enabled)
        val_str = "1" if enabled else "0"
        if self.valkey:
            try:
                self.valkey.set("config:cache_hit_enabled", val_str)
                logger.info(f"[CACHE CONFIG] cache_hit_enabled set to {enabled} in Valkey")
                return True
            except Exception as e:
                logger.error(f"Failed to set config:cache_hit_enabled in Valkey: {e}")
                return False
        return True

    def get_cache_status(self) -> Dict[str, Any]:
        """Returns statistics and health status of Valkey and Milvus cache."""
        is_enabled = self.is_cache_hit_enabled()
        total_queries = 0
        valkey_ok = False
        if self.valkey:
            try:
                self.valkey.ping()
                valkey_ok = True
                total_queries = int(self.valkey.zcard("query_hits") or 0)
            except Exception:
                valkey_ok = False

        milvus_ok = False
        milvus_count = 0
        if self.milvus_client:
            try:
                if self.milvus_client.has_collection(self.milvus_collection):
                    milvus_ok = True
                    stats = self.milvus_client.get_collection_stats(self.milvus_collection)
                    milvus_count = int(stats.get("row_count", 0))
            except Exception:
                milvus_ok = False

        return {
            "cache_hit_enabled": is_enabled,
            "total_cached_queries": max(total_queries, milvus_count),
            "valkey_queries_count": total_queries,
            "milvus_queries_count": milvus_count,
            "max_queries": self.max_queries,
            "semantic_threshold": self.semantic_threshold,
            "valkey_connected": valkey_ok,
            "milvus_connected": milvus_ok,
        }

    def check_cache(self, query: str) -> Optional[Dict[str, Any]]:
        """
        Tier 1 (Exact) and Tier 2 (Semantic) Check.
        If cache hit is disabled via dashboard switch:
          - Prints all candidate distances and similarity scores
          - Prints notice: '[!] force miss cache turned off - proceeding to generate sql next node'
          - Returns None so agent proceeds to generate fresh SQL in next node.
        """
        query_hash = self._hash_query(query)
        exact_key = f"query_cache:{query_hash}"
        cache_hit_on = self.is_cache_hit_enabled()

        # Handle Cache Hit Turned OFF
        if not cache_hit_on:
            exact_hit = None
            if self.valkey:
                try:
                    payload_str = self.valkey.get(exact_key)
                    if payload_str:
                        exact_hit = json.loads(payload_str)
                except Exception as e:
                    logger.warning(f"Valkey exact match inspection error: {e}")

            semantic_candidates = []
            if self.milvus_client:
                try:
                    emb = self._get_embedding(query)
                    import math
                    norm = math.sqrt(sum(x*x for x in emb))
                    if norm > 0:
                        emb = [x/norm for x in emb]

                    res = self.milvus_client.search(
                        collection_name=self.milvus_collection,
                        data=[emb],
                        limit=5,
                        output_fields=["raw_ddl", "embedding_text"]
                    )
                    if res and res[0]:
                        for hit in res[0]:
                            dist = float(hit.get("distance", 0.0))
                            score = (dist + 1.0) / 2.0
                            entity = hit.get("entity", {})
                            q_text = entity.get("embedding_text", "")
                            semantic_candidates.append({
                                "distance": dist,
                                "score": score,
                                "query": q_text,
                                "is_match": score >= self.semantic_threshold
                            })
                except Exception as e:
                    logger.warning(f"Milvus semantic candidate inspection error: {e}")

            # Print distances and forced miss notice to console (ASCII-safe)
            print("\n" + "=" * 75, flush=True)
            print(f"[CACHE HIT DISABLED] Evaluating query: \"{query}\"", flush=True)
            if exact_hit:
                print(f"  * Tier 1 Valkey Exact Match: FOUND (Hash: {query_hash})", flush=True)
                print(f"    Target SQL: {exact_hit.get('sql', '').strip()[:100]}...", flush=True)
            else:
                print(f"  * Tier 1 Valkey Exact Match: NONE (Hash: {query_hash})", flush=True)

            if semantic_candidates:
                print(f"  * Tier 2 Milvus Semantic Candidates & Distances (threshold={self.semantic_threshold}):", flush=True)
                for idx, cand in enumerate(semantic_candidates, start=1):
                    status = "[EXCEEDS THRESHOLD - WOULD HIT]" if cand["is_match"] else "[BELOW THRESHOLD]"
                    print(f"    [{idx}] Distance: {cand['distance']:.4f} | Similarity: {cand['score']:.4f} | {status} | Candidate Query: \"{cand['query']}\"", flush=True)
            else:
                print(f"  * Tier 2 Milvus Semantic Candidates: No candidates retrieved or Milvus offline", flush=True)

            print("  [!] force miss cache turned off - proceeding to generate sql next node", flush=True)
            print("=" * 75 + "\n", flush=True)

            logger.info(
                f"[FORCE MISS] Cache hit disabled by administrator for query: \"{query}\". "
                f"force miss cache turned off - proceeding to generate sql next node."
            )
            return None

        # Tier 1: Exact Match in Valkey (When Cache Hit is Enabled)
        if self.valkey:
            try:
                payload_str = self.valkey.get(exact_key)
                if payload_str:
                    logger.info(f"Valkey exact match HIT for query: {query}")
                    return json.loads(payload_str)
            except Exception as e:
                logger.warning(f"Valkey exact fetch failed: {e}")

        # Tier 2: Semantic Match in Milvus (When Cache Hit is Enabled)
        if self.milvus_client:
            try:
                emb = self._get_embedding(query)
                if not emb:
                    return None
                import math
                norm = math.sqrt(sum(x*x for x in emb))
                if norm > 0:
                    emb = [x/norm for x in emb]
                else:
                    return None
                res = self.milvus_client.search(
                    collection_name=self.milvus_collection,
                    data=[emb],
                    limit=1,
                    output_fields=["raw_ddl", "embedding_text"]
                )

                if res and res[0]:
                    hit = res[0][0]
                    dist = float(hit["distance"])
                    score = (dist + 1.0) / 2.0

                    if score >= self.semantic_threshold:
                        logger.info(f"Milvus semantic match HIT (score {score:.3f} >= {self.semantic_threshold}) for query: {query}")
                        payload_str = hit["entity"].get("raw_ddl", "")
                        if payload_str:
                            return json.loads(payload_str)
            except Exception as e:
                logger.error(f"Semantic search failed: {e}")

        return None

    def backup_cache(self) -> Dict[str, Any]:
        """Exports all cached queries from Valkey and Milvus into a JSON structure."""
        from datetime import datetime, timezone
        backup_data = {
            "format": "citizen360_query_cache",
            "version": "1.0",
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "cache_hit_enabled": self.is_cache_hit_enabled(),
            "total_queries": 0,
            "items": []
        }
        if not self.valkey:
            return backup_data

        try:
            top_hashes = self.valkey.zrevrange("query_hits", 0, -1, withscores=True)
            hits_map = {h: int(score) for h, score in top_hashes}

            keys = list(self.valkey.scan_iter("query_cache:*"))
            for k in keys:
                q_hash = k.split("query_cache:", 1)[-1]
                hits = hits_map.get(q_hash, 1)
                payload_str = self.valkey.get(k)
                if payload_str:
                    try:
                        payload = json.loads(payload_str)
                        backup_data["items"].append({
                            "hash": q_hash,
                            "hits": hits,
                            "payload": payload
                        })
                    except Exception:
                        continue

            backup_data["total_queries"] = len(backup_data["items"])
        except Exception as e:
            logger.error(f"Cache backup failed: {e}")

        return backup_data

    def clear_cache(self) -> Dict[str, Any]:
        """Purges all cached queries from Valkey and Milvus."""
        deleted_valkey = 0
        milvus_cleared = False

        # 1. Clear Valkey
        if self.valkey:
            try:
                keys_to_delete = list(self.valkey.scan_iter("query_cache:*"))
                if keys_to_delete:
                    deleted_valkey = self.valkey.delete(*keys_to_delete)
                self.valkey.delete("query_hits")
                logger.info(f"Cleared {deleted_valkey} keys from Valkey cache and reset query_hits.")
            except Exception as e:
                logger.error(f"Failed to clear Valkey cache: {e}")

        # 2. Clear Milvus collection
        if self.milvus_client:
            try:
                dim = 768
                try:
                    import yaml
                    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
                    with open(os.path.join(project_root, "config.yaml"), "r") as f:
                        cfg = yaml.safe_load(f)
                    dim = cfg.get("vector_db", {}).get("milvus", {}).get("dim", 768)
                except Exception:
                    pass

                if self.milvus_client.has_collection(self.milvus_collection):
                    self.milvus_client.drop_collection(self.milvus_collection)
                self.milvus_client.create_collection(
                    collection_name=self.milvus_collection,
                    dimension=dim,
                    metric_type="COSINE"
                )
                self.milvus_client.load_collection(self.milvus_collection)
                milvus_cleared = True
                logger.info(f"Re-created and reloaded Milvus Standalone cache collection '{self.milvus_collection}'.")
            except Exception as e:
                logger.error(f"Failed to clear Milvus cache: {e}")

        return {
            "status": "success",
            "deleted_valkey_keys": deleted_valkey,
            "milvus_cleared": milvus_cleared
        }

    def import_cache(self, backup_data: Dict[str, Any]) -> Dict[str, Any]:
        """Restores cached queries from backup data into Valkey and Milvus."""
        items = backup_data.get("items", [])
        if not items and isinstance(backup_data, list):
            items = backup_data

        imported_count = 0
        errors = 0

        for item in items:
            try:
                payload = item.get("payload") or item
                orig_query = payload.get("original_query")
                sql = payload.get("sql")
                if not orig_query or not sql:
                    continue

                q_hash = item.get("hash") or self._hash_query(orig_query)
                hits = int(item.get("hits", 1))

                # Store in Valkey
                if self.valkey:
                    exact_key = f"query_cache:{q_hash}"
                    self.valkey.set(exact_key, json.dumps(payload))
                    self.valkey.zadd("query_hits", {q_hash: hits})

                # Store in Milvus
                if self.milvus_client:
                    try:
                        emb = self._get_embedding(orig_query)
                        import math
                        norm = math.sqrt(sum(x*x for x in emb))
                        if norm > 0:
                            emb = [x/norm for x in emb]

                        milvus_id = int(hashlib.md5(q_hash.encode()).hexdigest()[:15], 16)
                        self.milvus_client.insert(
                            collection_name=self.milvus_collection,
                            data=[{
                                "id": milvus_id,
                                "vector": emb,
                                "raw_ddl": json.dumps(payload),
                                "embedding_text": orig_query
                            }]
                        )
                    except Exception as me:
                        logger.warning(f"Milvus insert failed for imported query '{orig_query[:30]}': {me}")

                imported_count += 1
            except Exception as e:
                errors += 1
                logger.error(f"Error importing cache item: {e}")

        logger.info(f"Imported {imported_count} queries into cache (errors: {errors})")
        return {
            "status": "success",
            "imported_count": imported_count,
            "errors": errors
        }
        
    def record_and_cache(self, query: str, sql: str, department_scope: str, intent: str):
        """Cache every new query immediately. Track hits in ZSET for eviction priority."""
        query_hash = self._hash_query(query)
        hits_key = "query_hits"

        try:
            # Increment hit count in ZSET (used for eviction ordering, not gating)
            current_hits = self.valkey.zincrby(hits_key, 1, query_hash)
            logger.info(f"Query hits for '{query_hash}': {current_hits}")

            # Always cache immediately — no threshold gate
            if True:
                # Store Exact in Valkey
                exact_key = f"query_cache:{query_hash}"
                payload = {
                    "sql": sql,
                    "department_scope": department_scope,
                    "intent": intent,
                    "original_query": query
                }
                self.valkey.set(exact_key, json.dumps(payload))
                logger.info(f"Cached exact query payload to Valkey: {exact_key}")
                
                # Store Semantic in Milvus
                if self.milvus_client:
                    try:
                        emb = self._get_embedding(query)
                        if not emb:
                            logger.warning("Empty embedding generated; skipping Milvus semantic cache insert")
                        else:
                            import math
                            norm = math.sqrt(sum(x*x for x in emb))
                            if norm > 0:
                                emb = [x/norm for x in emb]
                                self.milvus_client.insert(
                                    collection_name=self.milvus_collection,
                                    data=[{
                                        "id": int(hashlib.md5(query_hash.encode()).hexdigest()[:15], 16),
                                        "vector": emb,
                                        "raw_ddl": json.dumps(payload),
                                        "embedding_text": query
                                    }]
                                )
                                logger.info(f"Cached semantic query payload to Milvus")
                    except Exception as e:
                        logger.error(f"Failed to cache to Milvus: {e}")
                        
            # Enforce Max Queries
            total_cached = self.valkey.zcard(hits_key)
            if total_cached > self.max_queries:
                popped = self.valkey.zpopmin(hits_key, total_cached - self.max_queries)
                for item in popped:
                    evicted_hash = item[0]
                    self.valkey.delete(f"query_cache:{evicted_hash}")
                    logger.info(f"Evicted {evicted_hash} from Valkey cache (max queries reached)")
                    
                    if self.milvus_client:
                        try:
                            evicted_id = int(hashlib.md5(evicted_hash.encode()).hexdigest()[:15], 16)
                            self.milvus_client.delete(
                                collection_name=self.milvus_collection,
                                filter=f"id == {evicted_id}"
                            )
                        except Exception as e:
                            logger.error(f"Failed to evict from Milvus: {e}")
                            
        except Exception as e:
            logger.error(f"Failed to record/cache query: {e}")

    def get_all_cached_queries(self, department: Optional[str] = None) -> list[Dict[str, Any]]:
        """Fetch all dynamically cached queries from Valkey to show in suggestions."""
        queries = []
        try:
            # Fetch up to 300 hashes, ordered by highest hits first
            top_hashes = self.valkey.zrevrange("query_hits", 0, -1)
            
            for idx, q_hash in enumerate(top_hashes):
                payload_str = self.valkey.get(f"query_cache:{q_hash}")
                if payload_str:
                    payload = json.loads(payload_str)
                    original_query = payload.get("original_query")
                    q_dept = payload.get("department_scope") or "ap_citizen360"
                    if department and department not in ("all", "combined", "*"):
                        dept_norm = "ap_community360" if department in ("community", "community360", "ap_community360") else (
                            "ap_citizen360" if department in ("citizen", "citizen360", "ap_citizen360") else department
                        )
                        if q_dept != dept_norm:
                            continue
                    if original_query:
                        queries.append({
                            "id": f"valkey_{idx}_{q_hash[:8]}",
                            "question": original_query,
                            "department": q_dept,
                            "intent": payload.get("intent", "Cached Query"),
                            "topic": "Trending",
                            "is_history": True,
                        })
        except Exception as e:
            logger.error(f"Failed to fetch cached queries from Valkey: {e}")
            
        return queries

    # ── Few-shot suggestions in Valkey ──────────────────────────────────────────
    def cache_fewshot_suggestions(self, suggestions: list[Dict[str, Any]], updated_at: Optional[str] = None) -> bool:
        """Stores precomputed fewshot suggestions and metadata directly in Valkey."""
        if not self.valkey:
            return False
        try:
            from datetime import datetime, timezone
            updated_at = updated_at or datetime.now(timezone.utc).isoformat()
            
            # 1. Main suggestions key
            self.valkey.set("suggestions:fewshots", json.dumps(suggestions, ensure_ascii=False))
            
            # 2. Metadata key
            meta = {
                "status": "success",
                "count": len(suggestions),
                "updated_at": updated_at,
                "source": "valkey",
            }
            self.valkey.set("suggestions:meta", json.dumps(meta, ensure_ascii=False))
            
            # 3. Partitioned department keys
            comm_items = [s for s in suggestions if s.get("department") == "ap_community360"]
            pen_items = [s for s in suggestions if s.get("department") == "pension"]
            cit_items = [s for s in suggestions if s.get("department") not in ("ap_community360", "pension")]
            
            self.valkey.set("suggestions:fewshots:ap_community360", json.dumps(comm_items, ensure_ascii=False))
            self.valkey.set("suggestions:fewshots:ap_citizen360", json.dumps(cit_items, ensure_ascii=False))
            self.valkey.set("suggestions:fewshots:pension", json.dumps(pen_items, ensure_ascii=False))
            
            logger.info("Successfully cached %d fewshots (%d community, %d citizen, %d pension) in Valkey", len(suggestions), len(comm_items), len(cit_items), len(pen_items))
            return True
        except Exception as e:
            logger.error(f"Failed to cache fewshot suggestions in Valkey: {e}")
            return False

    def get_fewshot_suggestions_from_valkey(self, department: Optional[str] = None, limit: Optional[int] = None) -> list[Dict[str, Any]]:
        """
        Retrieves fewshot suggestions directly from Valkey.
        If department is specified ('ap_community360', 'ap_citizen360', 'pension'), reads scoped key.
        If cache is not in Valkey, auto-populates from fewshot_suggestions_cache.json.
        """
        if not self.valkey:
            return []
        try:
            # Check if Valkey has the data, if not auto-seed
            if not self.valkey.exists("suggestions:fewshots"):
                self.ensure_suggestions_cached()
                
            key = "suggestions:fewshots"
            if department:
                d = department.lower().strip()
                if d in ("ap_community360", "community360", "community"):
                    key = "suggestions:fewshots:ap_community360"
                elif d in ("ap_citizen360", "citizen360", "citizen"):
                    key = "suggestions:fewshots:ap_citizen360"
                elif d in ("pension", "pensionap_mdf_schema"):
                    key = "suggestions:fewshots:pension"
                elif d in ("all", "combined", "*"):
                    key = "suggestions:fewshots"
                else:
                    key = f"suggestions:fewshots:{department}"

            data_str = self.valkey.get(key)
            if not data_str and key != "suggestions:fewshots":
                # Fallback to main key and filter
                data_str = self.valkey.get("suggestions:fewshots")
                if data_str:
                    items = json.loads(data_str)
                    items = [s for s in items if s.get("department") == department]
                    return items[:limit] if (limit and limit > 0) else items

            if data_str:
                items = json.loads(data_str)
                return items[:limit] if (limit and limit > 0) else items
        except Exception as e:
            logger.error(f"Failed to fetch suggestions from Valkey: {e}")
            
        return []

    def get_suggestions_meta_from_valkey(self) -> Dict[str, Any]:
        """Returns suggestions metadata from Valkey."""
        if not self.valkey:
            from datetime import datetime, timezone
            return {"status": "error", "count": 0, "updated_at": datetime.now(timezone.utc).isoformat(), "source": "unavailable"}
        try:
            if not self.valkey.exists("suggestions:meta"):
                self.ensure_suggestions_cached()
            meta_str = self.valkey.get("suggestions:meta")
            if meta_str:
                return json.loads(meta_str)
        except Exception as e:
            logger.error(f"Failed to fetch suggestions meta from Valkey: {e}")
            
        from datetime import datetime, timezone
        return {"status": "success", "count": 0, "updated_at": datetime.now(timezone.utc).isoformat(), "source": "valkey"}

    def ensure_suggestions_cached(self, force: bool = False):
        """Ensures Valkey contains suggestions cache; if missing or forced, loads and stores it."""
        if not self.valkey:
            return
        try:
            if not force and self.valkey.exists("suggestions:fewshots") and self.valkey.exists("suggestions:meta"):
                return
            
            # Load from suggestions cache or build
            from database.suggestions import load_or_build_suggestions, get_cache_file_mtime, CACHE_FILE
            suggestions = load_or_build_suggestions(force_refresh=force)
            mtime = get_cache_file_mtime(CACHE_FILE)
            self.cache_fewshot_suggestions(suggestions, updated_at=mtime)
        except Exception as e:
            logger.error(f"Failed to ensure suggestions cached in Valkey: {e}")
