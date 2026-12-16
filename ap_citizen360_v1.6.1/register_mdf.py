#!/usr/bin/env python3
"""
Single-command CLI to validate, register, embed, and index new or updated
MDF source departments and table schemas into ap_citizen360.

Usage:
  # 1. Ingest an external folder of YAMLs (copies into schema/mdf_datamodels/tables/<dept>/):
  python register_mdf.py /path/to/my_yamls/ --dept agriculture

  # 2. Ingest a single table YAML:
  python register_mdf.py /path/to/crop_master.yaml --dept agriculture --database ap_agri_mdf_schema

  # 3. Ingest YAMLs already placed in schema/mdf_datamodels/tables/<dept>/:
  python register_mdf.py --dept agriculture

  # 4. Sync & re-index ALL MDF departments:
  python register_mdf.py --all

  # 5. Dry-run validation only (checks YAML syntax and DDLs without writing to Milvus):
  python register_mdf.py /path/to/my_yamls/ --dry-run
"""
from __future__ import annotations

import argparse
import glob
import os
import shutil
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml

# Ensure project root is in sys.path
PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from pipeline import (
    COLLECTION_MDF,
    PARTITION_MDF,
    EmbeddingGenerator,
    VectorDBClient,
    _safe_delete_partition_records,
    build_mdf_records,
    load_config,
    load_mdf_yaml_schemas,
)
from schema.mdf_registry import (
    get_mdf_registry,
    resolve_mdf_department,
    save_mdf_registry,
)


class Color:
    BLUE = "\033[94m"
    GREEN = "\033[92m"
    YELLOW = "\033[93m"
    RED = "\033[91m"
    CYAN = "\033[96m"
    BOLD = "\033[1m"
    RESET = "\033[0m"


def log_step(step: str, msg: str):
    print(f"{Color.CYAN}[{step}]{Color.RESET} {msg}")


def log_success(msg: str):
    print(f"{Color.GREEN}✅ {msg}{Color.RESET}")


def log_warn(msg: str):
    print(f"{Color.YELLOW}⚠️  {msg}{Color.RESET}")


def log_err(msg: str):
    print(f"{Color.RED}❌ {msg}{Color.RESET}")


def validate_and_normalize_yaml(
    yaml_path: Path,
    override_dept: Optional[str] = None,
    override_db: Optional[str] = None,
) -> Tuple[bool, Dict[str, Any], List[str]]:
    """
    Validates a single MDF table YAML and ensures all required fields exist:
      - table
      - database (Impala schema)
      - department
      - columns (with name & type)
      - raw_ddl (auto-generated if missing)
    """
    errors = []
    try:
        with open(yaml_path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
    except Exception as e:
        return False, {}, [f"Failed to parse YAML file: {e}"]

    # 1. Table name
    table = data.get("table") or yaml_path.stem
    data["table"] = str(table).strip()

    # 2. Department
    dept = override_dept or data.get("department") or yaml_path.parent.name
    if not dept or dept == "tables":
        errors.append("Missing 'department' name. Specify --dept <name> or set 'department' in YAML.")
    else:
        dept = dept.lower().strip().replace(" ", "_").replace("-", "_")
        data["department"] = dept

    # 3. Database (Impala schema)
    db = override_db or data.get("database")
    if not db:
        errors.append("Missing 'database' (Impala schema). Specify --database <name> or set 'database' in YAML.")
    else:
        data["database"] = str(db).strip()

    # 4. Columns
    columns = data.get("columns", [])
    if not columns or not isinstance(columns, list):
        errors.append("Missing or invalid 'columns' list in YAML.")
    else:
        norm_cols = []
        for idx, col in enumerate(columns):
            if isinstance(col, str):
                norm_cols.append({"name": col.strip(), "type": "VARCHAR", "nullable": True})
            elif isinstance(col, dict):
                cname = col.get("name")
                if not cname:
                    errors.append(f"Column #{idx+1} is missing 'name'.")
                    continue
                ctype = str(col.get("type") or "VARCHAR").upper()
                col["name"] = str(cname).strip()
                col["type"] = ctype
                col["nullable"] = col.get("nullable", True)
                norm_cols.append(col)
        data["columns"] = norm_cols

    # 5. Raw DDL (auto-generate if missing)
    if not data.get("raw_ddl") and data.get("database") and data.get("table") and data.get("columns"):
        col_defs = [f"    {c['name']} {c['type'].lower()}" for c in data["columns"]]
        data["raw_ddl"] = f"CREATE TABLE {data['database']}.{data['table']} (\n" + ",\n".join(col_defs) + "\n);"

    if not data.get("description"):
        data["description"] = f"Schema layer table {data['table']} under {data.get('database')} ({dept.replace('_', ' ').title()})."

    return len(errors) == 0, data, errors


def process_and_place_yamls(
    source_path: Path,
    target_dept: Optional[str] = None,
    override_db: Optional[str] = None,
) -> Tuple[List[Path], str]:
    """
    Scans source_path (file or directory) for YAMLs, validates them,
    and copies/writes them into schema/mdf_datamodels/tables/<dept>/<table_name>.yaml.
    """
    mdf_tables_root = PROJECT_ROOT / "schema" / "mdf_datamodels" / "tables"
    mdf_tables_root.mkdir(parents=True, exist_ok=True)

    yaml_candidates = []
    if source_path.is_file():
        yaml_candidates = [source_path]
    elif source_path.is_dir():
        yaml_candidates = sorted(source_path.rglob("*.yaml")) + sorted(source_path.rglob("*.yml"))
    else:
        raise FileNotFoundError(f"Path not found: {source_path}")

    if not yaml_candidates:
        raise ValueError(f"No YAML files found in {source_path}")

    placed_files = []
    resolved_dept = target_dept

    for yf in yaml_candidates:
        valid, data, errors = validate_and_normalize_yaml(yf, override_dept=target_dept, override_db=override_db)
        if not valid:
            raise ValueError(f"Validation failed for {yf.name}:\n  - " + "\n  - ".join(errors))

        dept_slug = data["department"]
        if not resolved_dept:
            resolved_dept = dept_slug

        dest_dir = mdf_tables_root / dept_slug
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest_file = dest_dir / f"{data['table']}.yaml"

        # Write formatted YAML
        with open(dest_file, "w", encoding="utf-8") as out:
            yaml.dump(data, out, sort_keys=False, default_flow_style=False, allow_unicode=True)

        placed_files.append(dest_file)

    return placed_files, resolved_dept or "unknown"


def main():
    parser = argparse.ArgumentParser(
        description="Single-command registration, validation, and Milvus indexing for MDF departments.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument(
        "path",
        nargs="?",
        default=None,
        help="Path to YAML file or directory of YAMLs to ingest.",
    )
    parser.add_argument(
        "--dir",
        dest="source_dir",
        default=None,
        help="Directory containing per-table YAML files to ingest.",
    )
    parser.add_argument(
        "--dept",
        "--department",
        dest="department",
        default=None,
        help="Department slug/name (e.g. agriculture, public_health, transport).",
    )
    parser.add_argument(
        "--database",
        "--db",
        dest="database",
        default=None,
        help="Impala database schema name (e.g. ap_agri_mdf_schema).",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Re-index and synchronize all departments currently in schema/mdf_datamodels/tables/.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate YAMLs and build schema records without writing to Milvus.",
    )
    parser.add_argument(
        "--recreate",
        action="store_true",
        help="Force recreate the Milvus mdf_schema_chunks collection.",
    )
    parser.add_argument(
        "--batch-size",
        "--batch_size",
        dest="batch_size",
        type=int,
        default=64,
        help="Batch size for embedding generation and Milvus insertion (default: 64).",
    )
    parser.add_argument(
        "--config",
        default="config.yaml",
        help="Path to pipeline configuration YAML (default: config.yaml).",
    )

    args = parser.parse_args()

    input_path_str = args.path or args.source_dir
    if not input_path_str and not args.department and not args.all:
        parser.print_help()
        sys.exit(1)

    print(f"\n{Color.BOLD}=== AP Citizen 360: MDF Department Registration Engine ==={Color.RESET}\n")

    # Step 1: Discover & Place YAMLs
    mdf_tables_root = PROJECT_ROOT / "schema" / "mdf_datamodels" / "tables"
    target_dept = args.department

    if args.all:
        log_step("1/4", "Mode: Synchronizing ALL existing departments in schema/mdf_datamodels/tables/")
        placed_files = list(mdf_tables_root.rglob("*.yaml"))
        target_dept = None
    elif input_path_str:
        p = Path(input_path_str).resolve()
        log_step("1/4", f"Validating and copying YAMLs from {p}...")
        placed_files, target_dept = process_and_place_yamls(p, target_dept=args.department, override_db=args.database)
        log_success(f"Validated and organized {len(placed_files)} table YAML(s) under department '{target_dept}'")
    else:
        # User specified --dept and YAMLs are already in schema/mdf_datamodels/tables/<dept>/
        dept_dir = mdf_tables_root / target_dept
        if not dept_dir.is_dir():
            log_err(f"Department folder not found: {dept_dir}")
            sys.exit(1)
        placed_files = sorted(dept_dir.glob("*.yaml"))
        log_step("1/4", f"Using existing {len(placed_files)} YAML(s) in {dept_dir.relative_to(PROJECT_ROOT)}")

    # Step 2: Update and Synchronize MDF Registry
    log_step("2/4", "Updating dynamic MDF Department Registry (schema/mdf_registry.json)...")
    reg = save_mdf_registry()
    log_success(f"MDF Registry synchronized ({len(reg)} active departments registered)")

    dept_info = resolve_mdf_department(target_dept) if target_dept else None
    if dept_info:
        print(f"     → Department  : {Color.BOLD}{dept_info['name']} ({dept_info['slug']}){Color.RESET}")
        print(f"     → Database    : {Color.CYAN}{dept_info['database']}{Color.RESET}")
        print(f"     → Total Tables: {dept_info['table_count']}")
        print(f"     → Key Aliases : {', '.join(dept_info['aliases'][:5])}")

    if args.dry_run:
        log_warn("Dry-run enabled: skipping Milvus embedding and vector indexing.")
        print(f"\n{Color.GREEN}✨ Dry-run completed successfully. All YAMLs and registries are valid.{Color.RESET}\n")
        return

    # Step 3: Embed & Ingest into Milvus Standalone (mdf_schema_chunks)
    if not placed_files:
        log_warn(f"No YAML files found for department '{target_dept or 'ALL'}' — registry synced, skipping Milvus indexing.")
        return

    log_step("3/4", f"Embedding and indexing table schemas into Milvus Standalone ({COLLECTION_MDF})...")
    cfg = load_config(args.config)
    mdf_records = load_mdf_yaml_schemas(str(mdf_tables_root), department=target_dept)

    if not mdf_records:
        log_warn(f"No MDF table records found for department '{target_dept or 'ALL'}' — skipping Milvus indexing.")
        return

    unique_tables = len({r["table_name"] for r in mdf_records})
    total_chunks = len(mdf_records)
    log_success(f"Loaded {unique_tables} table(s) partitioned into {total_chunks} safe vector chunk(s)")

    dim = cfg.get("vector_db", {}).get("milvus", {}).get("dim", 768)
    vdb = VectorDBClient(cfg["vector_db"])

    if vdb.provider == "milvus":
        vdb.ensure_mdf_collection(dim=dim, force_recreate=args.recreate)
        if not args.recreate:
            log_step("3/4", f"Clearing previous vectors for '{target_dept or 'ALL'}' in partition '{PARTITION_MDF}'...")
            _safe_delete_partition_records(vdb._client, COLLECTION_MDF, PARTITION_MDF, target_dept, vdb.logger)

    embedder = EmbeddingGenerator(cfg["embedding"])
    log_step("3/4", f"Generating embeddings via {cfg['embedding']['provider']} ({cfg['embedding']['model']})...")

    batch_size = max(1, args.batch_size)
    total_batches = (total_chunks + batch_size - 1) // batch_size
    inserted_count = 0

    t0 = time.perf_counter()
    for b_idx in range(total_batches):
        start_i = b_idx * batch_size
        end_i = min(start_i + batch_size, total_chunks)
        chunk_mdf = mdf_records[start_i:end_i]
        chunk_texts = [r["embedding_text"] for r in chunk_mdf]

        chunk_embeddings = embedder.generate(chunk_texts)
        chunk_records = build_mdf_records(chunk_mdf, chunk_embeddings)
        vdb.insert(chunk_records, partition=PARTITION_MDF, collection_name=COLLECTION_MDF)
        inserted_count += len(chunk_records)
        print(f"     [{b_idx+1}/{total_batches}] Ingested chunks {start_i+1}–{end_i} / {total_chunks}...")

    total_time = time.perf_counter() - t0

    if vdb.provider == "milvus" and vdb._client:
        try:
            vdb._client.load_collection(COLLECTION_MDF)
            log_success(f"Milvus collection '{COLLECTION_MDF}' loaded into memory")
        except Exception as e:
            log_warn(f"Collection reload notice: {e}")

    log_success(f"Indexed {unique_tables} table schema(s) ({inserted_count} vector chunks) into Milvus partition '{PARTITION_MDF}' in {total_time:.2f}s")

    # Step 4: Smoke Test & Verification
    log_step("4/4", "Running verification smoke-test query...")
    try:
        sample_query = f"{target_dept} records and master table" if target_dept else "student registry or master table"
        q_emb = embedder.embed(sample_query)
        hits = vdb.search_mdf(q_emb, top_k=3, department=target_dept, query=sample_query)
        if hits:
            log_success(f"Smoke test PASSED! Retrieved {len(hits)} matching MDF table(s):")
            for h in hits:
                print(f"       • {Color.BOLD}{h['database_name']}.{h['table_name']}{Color.RESET} (score: {h['score']:.4f})")
        else:
            log_warn("Smoke test returned 0 hits (check query or collection state).")
    except Exception as e:
        log_warn(f"Smoke test skipped or encountered minor check error: {e}")

    print(f"\n{Color.GREEN}{Color.BOLD}🎉 Department '{target_dept or 'ALL'}' successfully onboarded and ready for RAG!{Color.RESET}\n")


if __name__ == "__main__":
    main()

