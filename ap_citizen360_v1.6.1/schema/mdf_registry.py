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
    "transport": ["vahan", "vahan_ap", "vahan4", "permit", "vehicle", "vehicles", "vahan_ap_mdf_schema"],
    "energy": [
        "electricity", "power", "energy_mdf_schema",
        "apcpdcl", "apspdcl", "aptransco", "ap_transco", "apgenco", "ap_genco",
        "nredcap", "solar", "distribution", "billing", "cpdcl", "spdcl",
        "ltbill", "ltcoll", "billpdb", "apspcldatabase",
    ],
    "higher_education": [
        "higher_edu", "higher education", "colleges", "college", "university",
        "apsche", "sbtet", "diploma", "pharmacy", "allotment", "admissions",
        "higher_education_mdf_schema", "appecet", "polytechnic", "ecet", "icet",
    ],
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

        # Energy department spans multiple sub-org databases (CPDCL, SPDCL, TRANSCO, GENCO, etc.)
        # Use a single canonical identifier for registry/routing purposes.
        if dept_slug == "energy":
            db_name = "energy_mdf_schema"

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

    import re
    clean = dept_or_alias.lower().strip()
    # Reject generic words that should never match a single department
    if clean in ("schema", "schema_layer", "mdf", "curated", "combined", "all", "*", "cross", "none", "null"):
        return None

    reg = get_mdf_registry()

    # Helper function to check candidates against registry
    def _match(query_str: str) -> Optional[Dict[str, Any]]:
        if not query_str or query_str in ("schema", "schema_layer", "mdf", "curated", "all"):
            return None

        # 1. Direct slug match
        if query_str in reg:
            return reg[query_str]

        # 2. Database name match
        for dept_info in reg.values():
            if query_str == dept_info.get("database", "").lower():
                return dept_info

        # 3. Alias match
        for dept_info in reg.values():
            if query_str in [a.lower() for a in dept_info.get("aliases", [])]:
                return dept_info

        # 4. Normalized substring match (excluding generic suffixes)
        norm_q = query_str.replace("-", "").replace("_", "").replace(" ", "")
        if len(norm_q) >= 3:
            for dept_slug, dept_info in reg.items():
                norm_slug = dept_slug.replace("_", "")
                norm_db = dept_info.get("database", "").lower().replace("_mdf_schema", "").replace("_", "")
                if norm_q in norm_slug or norm_slug in norm_q or norm_q in norm_db:
                    return dept_info
        return None

    # First attempt: exact/normalized query
    match = _match(clean)
    if match:
        return match

    # Second attempt: strip schema_ / schema- prefix if present (e.g. 'schema_school', 'schema_transport')
    stripped = re.sub(r"^schema[_\-\s]+", "", clean)
    stripped = re.sub(r"[_\-\s]+(?:department|dept)$", "", stripped).strip()
    if stripped and stripped != clean:
        match = _match(stripped)
        if match:
            return match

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


def resolve_layer_and_department(layer: Optional[str] = None, department: Optional[str] = None) -> tuple[str, str]:
    """
    Unified resolution of frontend, WebSocket, and API layer/department parameters.
    Returns (effective_layer, effective_dept).
    Supports single departments or comma-separated multi-department selections
    (e.g. 'school_education,transport').

    If the requested department or layer corresponds to an MDF department (e.g. transport,
    school_education, energy, public_health, civil_supplies_pdsrcms, gsws, wdcw),
    effective_layer is ALWAYS set to 'schema', and effective_dept is set to the canonical slug(s).

    If the layer explicitly starts with 'schema' or equals 'schema', effective_layer is 'schema'.
    Otherwise, defaults to 'curated'.
    """
    req_l = (layer or "").lower().strip()
    req_d = (department or "").lower().strip()

    def _normalize_single_dept(d: str) -> str:
        d = d.strip()
        m = resolve_mdf_department(d)
        if m:
            return m["slug"]
        if d in ("school", "school_education", "education"):
            return "school_education"
        if d in ("pension", "pensionap_mdf_schema"):
            return "pension"
        if d in ("ap_citizen360", "citizen360", "citizen"):
            return "ap_citizen360"
        if d in ("ap_community360", "community360", "community"):
            return "ap_community360"
        return d

    # 0. Explicit Curated mode: always use both ap_citizen360 and ap_community360 without restricting
    _curated_aliases = {"", "curated", "combined", "ap_citizen360", "citizen360", "citizen", "ap_community360", "community360", "community"}
    if req_l == "curated" and req_d in _curated_aliases:
        return "curated", "curated"

    # 1. Multi-department comma-separated list
    if "," in req_d:
        tokens = [t.strip() for t in req_d.split(",") if t.strip()]
        resolved = [_normalize_single_dept(t) for t in tokens if t]
        seen = set()
        deduped = [x for x in resolved if not (x in seen or seen.add(x))]
        if deduped:
            return "schema", ",".join(deduped)

    # 2. Check if single department is a registered MDF department
    if req_d:
        norm = _normalize_single_dept(req_d)
        if norm in ("pension", "ap_citizen360", "ap_community360") or resolve_mdf_department(norm):
            return "schema", norm

    # 3. Check if layer specifies an MDF department (e.g. layer='transport', layer='schema_school')
    if req_l:
        mdf_info = resolve_mdf_department(req_l)
        if mdf_info:
            return "schema", mdf_info["slug"]
        if "school" in req_l:
            return "schema", "school_education"
        if "pension" in req_l:
            return "schema", "pension"

    # 4. Generic schema mode (e.g. layer='schema')
    if req_l in ("schema", "schema_layer") or req_l.startswith("schema"):
        if req_d:
            return "schema", _normalize_single_dept(req_d)
        return "schema", "school_education"

    # 5. Curated analytical layer
    return "curated", req_d or "curated"

