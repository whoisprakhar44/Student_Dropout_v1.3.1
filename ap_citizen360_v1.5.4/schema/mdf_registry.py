"""
MDF Department & Schema Registry (ap_citizen360)

Provides dynamic discovery, resolution, and caching of all MDF source
departments, their underlying Impala databases, table lists, and search aliases.
Eliminates hardcoded department lists across RAG retrieval, agent system prompts,
and ingestion pipelines.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

import yaml

logger = logging.getLogger("mdf_registry")

SCHEMA_ROOT = Path(__file__).resolve().parent
MDF_TABLES_DIR = SCHEMA_ROOT / "mdf_datamodels" / "tables"
REGISTRY_JSON_FILE = SCHEMA_ROOT / "mdf_registry.json"

# Common known alias overrides for existing departments
KNOWN_ALIAS_EXTENSIONS = {
    "school_education": ["school", "education", "schools", "sims_schattd_mdf_schema"],
    "public_health": ["health", "medical", "crs", "birth_death", "apsrdh_mdf_schema"],
    "civil_supplies_pdsrcms": ["civil_supplies", "ration", "rice_card", "pds", "cs_public_mdf_schema"],
    "gsws": ["gram_sachivalayam", "ward_sachivalayam", "volunteer", "gswsonline_mdf_schema"],
    "women_development_and_child_welfare": ["wdcw", "women_and_child", "anganwadi", "wdcw_mdf_schema"],
}


def build_department_aliases(dept_slug: str, db_name: str) -> List[str]:
    """Generates standard aliases for a department and its database schema."""
    aliases = {
        dept_slug.lower(),
        dept_slug.lower().replace("_", "-"),
        dept_slug.lower().replace("_", " "),
        dept_slug.lower().replace("_", ""),
        db_name.lower(),
        db_name.lower().replace("_", "-"),
    }
    # Add prefix-stripped database name (e.g. sims_schattd from sims_schattd_mdf_schema)
    if "_mdf_schema" in db_name.lower():
        aliases.add(db_name.lower().replace("_mdf_schema", ""))
    # Add any explicit overrides
    for key, extra in KNOWN_ALIAS_EXTENSIONS.items():
        if key == dept_slug or key in dept_slug:
            aliases.update(extra)
    return sorted(aliases)


def scan_mdf_tables_directory() -> Dict[str, Dict[str, Any]]:
    """
    Scans schema/mdf_datamodels/tables/<dept>/ to dynamically discover
    all MDF departments, their database schema names, and table inventories.
    """
    if not MDF_TABLES_DIR.is_dir():
        return {}

    registry = {}
    for dept_dir in sorted(MDF_TABLES_DIR.iterdir()):
        if not dept_dir.is_dir():
            continue

        dept_slug = dept_dir.name
        yaml_files = sorted(dept_dir.glob("*.yaml"))
        if not yaml_files:
            continue

        # Inspect the first few YAMLs to extract the authoritative database name
        db_name = None
        tables = []
        for yf in yaml_files:
            tables.append(yf.stem)
            if not db_name:
                try:
                    with open(yf, "r", encoding="utf-8") as f:
                        data = yaml.safe_load(f) or {}
                        db_name = data.get("database")
                except Exception:
                    pass

        if not db_name:
            db_name = f"{dept_slug}_mdf_schema"

        registry[dept_slug] = {
            "slug": dept_slug,
            "name": dept_slug.replace("_", " ").title(),
            "database": db_name,
            "tables_dir": str(dept_dir.relative_to(SCHEMA_ROOT.parent)),
            "table_count": len(tables),
            "tables": tables,
            "aliases": build_department_aliases(dept_slug, db_name),
        }

    return registry


def save_mdf_registry(registry: Optional[Dict[str, Dict[str, Any]]] = None) -> Dict[str, Dict[str, Any]]:
    """Saves the scanned registry into schema/mdf_registry.json for high-speed lookup."""
    if registry is None:
        registry = scan_mdf_tables_directory()

    try:
        with open(REGISTRY_JSON_FILE, "w", encoding="utf-8") as f:
            json.dump(registry, f, indent=2)
        logger.info(f"Saved MDF department registry to {REGISTRY_JSON_FILE} ({len(registry)} departments)")
    except Exception as e:
        logger.warning(f"Could not write {REGISTRY_JSON_FILE}: {e}")

    return registry


def get_mdf_registry(force_reload: bool = False) -> Dict[str, Dict[str, Any]]:
    """
    Returns the MDF registry dictionary.
    First checks mdf_registry.json; if missing or force_reload=True, scans directory and caches.
    """
    if not force_reload and REGISTRY_JSON_FILE.is_file():
        try:
            with open(REGISTRY_JSON_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass

    return save_mdf_registry()


def resolve_mdf_department(dept_or_alias: str) -> Optional[Dict[str, Any]]:
    """
    Resolves any department alias, slug, or database name to its canonical department record.
    Returns None if not an MDF department.
    """
    if not dept_or_alias:
        return None

    clean = dept_or_alias.lower().strip()
    reg = get_mdf_registry()

    # 1. Direct slug match
    if clean in reg:
        return reg[clean]

    # 2. Database name match
    for dept_info in reg.values():
        if clean == dept_info.get("database", "").lower():
            return dept_info

    # 3. Alias match
    for dept_info in reg.values():
        if clean in [a.lower() for a in dept_info.get("aliases", [])]:
            return dept_info

    # 4. Normalized substring match
    norm_clean = clean.replace("-", "").replace("_", "").replace(" ", "")
    for dept_slug, dept_info in reg.items():
        norm_slug = dept_slug.replace("_", "")
        norm_db = dept_info.get("database", "").replace("_", "")
        if norm_clean in norm_slug or norm_slug in norm_clean or norm_clean in norm_db:
            return dept_info

    return None


def get_all_mdf_aliases() -> Set[str]:
    """Returns a flattened set of all known aliases and database names across all MDF departments."""
    aliases = set()
    for dept_info in get_mdf_registry().values():
        aliases.add(dept_info["slug"].lower())
        aliases.add(dept_info["database"].lower())
        for a in dept_info.get("aliases", []):
            aliases.add(a.lower())
    return aliases

