"""
Canonical paths for curated schema YAML (RAG indexing + maintenance).
"""
from __future__ import annotations

from pathlib import Path

SCHEMA_ROOT = Path(__file__).resolve().parent
DATABASE_SLUG = "curated_datamodels"
DATABASE_DIR = SCHEMA_ROOT / DATABASE_SLUG
TABLES_DIR = DATABASE_DIR / "tables"
JOINS_DIR = DATABASE_DIR / "joins"
JOIN_RELATIONS_YAML = JOINS_DIR / "join_relations.yaml"
FULL_SCHEMA_YAML = DATABASE_DIR / "full_schema.yaml"
DATABASE_META_YAML = DATABASE_DIR / "database.yaml"

MDF_DATABASE_SLUG = "mdf_datamodels"
MDF_DATABASE_DIR = SCHEMA_ROOT / MDF_DATABASE_SLUG
MDF_TABLES_DIR = MDF_DATABASE_DIR / "tables"


def list_mdf_table_yaml_files(department: str | None = None) -> list[Path]:
    """Lists YAML schema files specifically under schema/mdf_datamodels/tables."""
    if not MDF_TABLES_DIR.is_dir():
        return []
    if department:
        dept_norm = department.lower().strip().replace(" ", "_").replace("-", "_")
        target_dir = MDF_TABLES_DIR / dept_norm
        if target_dir.is_dir():
            return sorted(target_dir.glob("*.yaml"))
        # Match substring
        for d in sorted(MDF_TABLES_DIR.iterdir()):
            if d.is_dir() and dept_norm in d.name.lower():
                return sorted(d.glob("*.yaml"))
        return []
    return sorted(MDF_TABLES_DIR.rglob("*.yaml"))


def list_table_yaml_files(department: str | None = None) -> list[Path]:
    if department:
        dept_norm = department.replace("ap_", "")
        dept_paths = [
            SCHEMA_ROOT / department / "tables",
            SCHEMA_ROOT / department,
            TABLES_DIR / department,
            SCHEMA_ROOT / dept_norm / "tables",
            SCHEMA_ROOT / dept_norm,
            TABLES_DIR / dept_norm,
            TABLES_DIR / f"ap_{dept_norm}",
        ]
        for d in dept_paths:
            if d.is_dir():
                found = sorted(d.rglob("*.yaml"))
                if found:
                    return found
        return []
    if not TABLES_DIR.is_dir():
        return []
    return sorted(TABLES_DIR.rglob("*.yaml"))


def ensure_table_yaml_files(department: str | None = None) -> list[Path]:
    """Return per-table YAMLs, splitting full_schema.yaml if tables/ is empty."""
    existing = list_table_yaml_files(department=department)
    if existing:
        return existing
    if department and department != "ap_citizen360":
        # Specific department has no files yet
        return []
    if not FULL_SCHEMA_YAML.is_file():
        raise FileNotFoundError(
            f"No table YAMLs in {TABLES_DIR} and missing {FULL_SCHEMA_YAML}"
        )
    from schema.split_tables import split_from_full

    return split_from_full()

