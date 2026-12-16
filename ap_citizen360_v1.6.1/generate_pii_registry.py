#!/usr/bin/env python3
"""
generate_pii_registry.py
─────────────────────────
Offline script that walks the YAML schema files and builds a deterministic
PII column registry (pii_columns.json).

Run once after any schema change:
    python3 generate_pii_registry.py            # write pii_columns.json
    python3 generate_pii_registry.py --report   # also print audit table
    python3 generate_pii_registry.py --dry-run  # print only, do not write

Output schema  (pii_columns.json):
    {
      "version": "1.0",
      "generated_at": "<ISO-8601>",
      "pii_columns": {
        "aadhaar_no":    "identity",
        "citizen_name":  "name",
        ...
      }
    }

Design
──────
- Pure substring matching on lowercased column names. No regex, no LLM.
- Each MARKER_RULE is a tuple:
    (marker_substring, pii_category, exclude_if_contains_any)
  where `exclude_if_contains_any` is a list of strings: if the column name
  contains ANY of them the column is NOT flagged despite matching the marker.
- Rules are tried in order; first match wins.
- person_id is whitelisted in CURATED_ALLOWLIST (see user requirement).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import NamedTuple

try:
    import yaml
except ImportError:
    print("ERROR: PyYAML not installed. Run: pip install pyyaml", file=sys.stderr)
    sys.exit(1)

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
REPO_ROOT = Path(__file__).parent
SCHEMA_DIRS = [
    REPO_ROOT / "schema" / "mdf_datamodels",
    REPO_ROOT / "schema" / "curated_datamodels",
]
OUTPUT_PATH = REPO_ROOT / "pii_columns.json"

# ---------------------------------------------------------------------------
# Allowlist: columns that must NEVER be masked regardless of marker match.
# User decision: `person_id` in curated schema is the only allowed ID passthrough.
# Note: related FK columns (father_person_id, mother_person_id, head_person_id,
# husband_person_id) ARE masked — they reveal a specific person's identity.
# ---------------------------------------------------------------------------
GLOBAL_ALLOWLIST: frozenset[str] = frozenset({
    "person_id",
})

# ---------------------------------------------------------------------------
# Marker rules
# ---------------------------------------------------------------------------
class MarkerRule(NamedTuple):
    marker: str           # substring to look for in lowercased column name
    category: str         # PII category label
    excludes: list[str]   # skip if col name also contains any of these


# Rules are evaluated top-to-bottom; FIRST match wins.
# `excludes` prevents false-positives for each marker.
MARKER_RULES: list[MarkerRule] = [

    # ── Identity documents ──────────────────────────────────────────────────
    # aadhaar (double-a, official spelling) — catches aadhaar_no, voter_aadhaar, etc.
    MarkerRule("aadhaar",         "identity", ["flag", "status", "verified", "type", "file"]),
    # aadhar (single-a, common variant) — catches aadhar_no, aadharno, baadharnumber, etc.
    MarkerRule("aadhar",          "identity", ["flag", "status", "verified", "type", "file"]),
    # uid — catches uid_no, aww_uid_no, child_uid, citizen_uid, deceased_uid, etc.
    # Excludes:
    #   uuid*  — technical UUIDs, not Aadhaar UIDs
    #   guideline — guideline_value contains "uid" but is not an identity
    #   menu/submenu — menuid, submenuid are UI navigation keys
    #   length — lengthuid is a measurement column
    #   scoutsandguide — scoutsandguides* programme tracking, not identity
    #   is_parent_willing_enrol_uid_awc — survey flag, not an identity number
    #   is_parentname_as_uid_in_dobcert — survey flag
    #   _flag, _type, _status, _token — derived/status columns
    MarkerRule("uid",             "identity", [
        "uuid", "fluid", "squid", "druid", "invalid", "build", "studio",
        "audio", "pseudo", "guideline", "menuid", "submenuid", "lengthuid",
        "scoutsandguide", "is_parent_willing", "is_parentname",
        "mobile_from_uids",  # a list of mobile numbers, not a single UID
        "device_uid",        # hardware/ePOS device identifier, not Aadhaar UID
        "_flag", "_type", "_status", "_token",
    ]),
    MarkerRule("voter_id",        "identity", []),
    MarkerRule("driving_license", "identity", []),
    MarkerRule("driving_licence", "identity", []),
    MarkerRule("ration_card",     "identity", ["type", "status", "flag"]),
    MarkerRule("pan_number",      "identity", []),
    MarkerRule("pan_no",          "identity", []),
    MarkerRule("passport",        "identity", ["type", "status", "flag"]),
    # Government employee IDs (user: mask cfms_id, hrms_id)
    MarkerRule("cfms_id",         "identity", ["vendor", "enabled", "flag"]),
    MarkerRule("cfmsid",          "identity", []),
    MarkerRule("hrms_id",         "identity", []),
    MarkerRule("identifier_value","identity", []),
    MarkerRule("caste_base_certificate_no", "identity", []),
    MarkerRule("fir_no",          "identity", []),
    MarkerRule("complain",        "identity", []),

    # ── Citizen / beneficiary names ─────────────────────────────────────────
    MarkerRule("citizen_name",    "name",     []),
    MarkerRule("citizenname",     "name",     []),
    MarkerRule("gsws_citizen_name","name",    []),
    MarkerRule("person_name",     "name",     []),
    MarkerRule("father_name",     "name",     []),
    MarkerRule("mother_name",     "name",     []),
    MarkerRule("husband_name",    "name",     []),
    MarkerRule("wife_name",       "name",     []),
    MarkerRule("guardian_name",   "name",     []),
    MarkerRule("applicant_name",  "name",     []),
    MarkerRule("applicant_surname","name",    []),
    MarkerRule("beneficiary_name","name",     []),
    MarkerRule("nominee_name",    "name",     []),
    MarkerRule("student_name",    "name",     []),
    MarkerRule("spouse_name",     "name",     []),
    MarkerRule("child_name",      "name",     []),
    MarkerRule("childname",       "name",     []),
    MarkerRule("ben_name",        "name",     []),
    MarkerRule("candidate_name",  "name",     []),
    MarkerRule("volunteer_name",  "name",     []),
    MarkerRule("consumer_name",   "name",     ["address"]),   # consumer_name_address is address not name
    MarkerRule("account_holder",  "name",     []),
    MarkerRule("surname",         "name",     []),
    MarkerRule("relation_name",   "name",     []),
    MarkerRule("aadhar_name",     "name",     []),
    MarkerRule("aadharname",      "name",     []),
    MarkerRule("owner_name",      "name",     []),
    MarkerRule("ownername",       "name",     []),
    MarkerRule("new_owner",       "name",     []),

    # ── Contact ─────────────────────────────────────────────────────────────
    MarkerRule("phone",           "contact",  ["headphone", "microphone", "type", "flag"]),
    MarkerRule("mobile",          "contact",  ["type", "flag"]),
    MarkerRule("email",           "contact",  ["type", "flag", "domain"]),

    # ── Precise location / address ───────────────────────────────────────────
    # User decision: bare "address" marker removed (too broad).
    # Only mask explicitly personal address fields:
    MarkerRule("door_no",         "location", []),
    MarkerRule("applicant_address","location", []),
    MarkerRule("beneficiary_address","location", []),
    MarkerRule("comm_address",    "location", []),
    MarkerRule("communication_address","location", []),
    MarkerRule("corr_address",    "location", []),
    MarkerRule("correspondence_address","location", []),
    MarkerRule("permanent_address","location", []),
    MarkerRule("perminant_address","location", []),
    MarkerRule("residential_address","location", []),
    MarkerRule("present_address", "location", []),
    MarkerRule("alt_address",     "location", []),
    MarkerRule("cust_address",    "location", []),
    MarkerRule("ben_address",     "location", []),
    MarkerRule("actual_address",  "location", []),
    MarkerRule("con_address",     "location", []),
    MarkerRule("contact_address", "location", []),
    MarkerRule("finac_address",   "location", []),
    MarkerRule("latitude",        "location", []),
    MarkerRule("longitude",       "location", []),
    MarkerRule("pincode",         "location", ["type", "flag"]),
    MarkerRule("pin_code",        "location", ["type", "flag"]),
    MarkerRule("abha_address",    "location", []),

    # ── Date of birth ────────────────────────────────────────────────────────
    # Excludes flag/status/age-derived columns that happen to contain "dob"
    MarkerRule("date_of_birth",   "dob",      []),
    MarkerRule("dob",             "dob",      ["flag", "age", "status", "file", "type"]),

    # ── Banking / financial account ───────────────────────────────────────────
    # User: salary / income NOT masked. Only account identifiers.
    MarkerRule("bank_account",    "financial", ["type", "flag", "status"]),
    MarkerRule("account_no",      "financial", ["type", "flag"]),
    MarkerRule("account_number",  "financial", ["type", "flag"]),
    MarkerRule("ifsc",            "financial", ["type", "flag"]),
    MarkerRule("micr",            "financial", ["microbasin"]),

    # ── Vehicle / registration ───────────────────────────────────────────────
    MarkerRule("chassis_no",      "vehicle",  []),
    MarkerRule("chasi_no",        "vehicle",  []),
    MarkerRule("engine_no",       "vehicle",  []),
    MarkerRule("reg_no",          "vehicle",  ["type", "flag"]),
    MarkerRule("regn_no",         "vehicle",  ["type", "flag"]),
    MarkerRule("regisration_no",  "vehicle",  ["type", "flag"]),
    MarkerRule("policy_no",       "vehicle",  []),

    # ── Health identifiers ───────────────────────────────────────────────────
    MarkerRule("abdm_id",         "health",   []),
    MarkerRule("aarogyasri_card_no","health", []),
    MarkerRule("pmjay_beneficiary_id","health",[]),
    MarkerRule("pmjay_family_id", "health",   []),
    MarkerRule("abha",            "health",   ["type", "flag", "status", "update"]),
]

# ---------------------------------------------------------------------------
# Exact-name overrides: columns matched only when their name is EXACTLY this.
# Used for very short identifiers (like "nin") where substring matching causes
# too many false positives, but the exact column name IS PII.
# ---------------------------------------------------------------------------
EXACT_NAME_PII: dict[str, str] = {
    "nin": "health",   # National Identification Number (health system)
    "uid": "identity", # bare "uid" column
}

# Pre-compute lowercased markers for fast lookup
_LOWER_RULES: list[tuple[str, str, list[str]]] = [
    (r.marker.lower(), r.category, [e.lower() for e in r.excludes])
    for r in MARKER_RULES
]


# ---------------------------------------------------------------------------
# Core logic
# ---------------------------------------------------------------------------

def classify_column(col_name: str) -> str | None:
    """
    Return the PII category for col_name, or None if not PII.

    Priority order:
      1. GLOBAL_ALLOWLIST — always returns None (never masked)
      2. EXACT_NAME_PII   — exact column name match (for short identifiers)
      3. MARKER_RULES     — substring match with exclusion list
    """
    lower = col_name.lower().strip()

    if lower in GLOBAL_ALLOWLIST:
        return None  # explicitly allowed — never masked

    # Exact-name check (highest priority after allowlist)
    if lower in EXACT_NAME_PII:
        return EXACT_NAME_PII[lower]

    for marker, category, excludes in _LOWER_RULES:
        if marker in lower:
            # Check exclusions: if the column name also contains any exclusion
            # substring, skip this rule and continue to next rule.
            if any(ex in lower for ex in excludes):
                continue
            return category

    return None


def scan_yaml_file(path: Path) -> dict[str, str]:
    """Return {col_name: category} for every PII column found in this YAML."""
    try:
        with open(path, encoding="utf-8") as fh:
            doc = yaml.safe_load(fh)
    except Exception as exc:
        print(f"  WARN: cannot parse {path}: {exc}", file=sys.stderr)
        return {}

    if not isinstance(doc, dict):
        return {}

    results: dict[str, str] = {}
    for col in doc.get("columns") or []:
        name = (col.get("name") or "").strip()
        if not name:
            continue
        category = classify_column(name)
        if category is not None:
            results[name.lower()] = category
    return results


def build_registry() -> dict[str, str]:
    """Walk all schema dirs and return the merged {col_name: category} dict."""
    registry: dict[str, str] = {}
    total_files = 0

    for schema_dir in SCHEMA_DIRS:
        if not schema_dir.exists():
            print(f"  WARN: schema dir not found: {schema_dir}", file=sys.stderr)
            continue
        for root, _, files in os.walk(schema_dir):
            for fname in sorted(files):
                if fname.endswith((".yaml", ".yml")):
                    total_files += 1
                    path = Path(root) / fname
                    registry.update(scan_yaml_file(path))

    print(f"Scanned {total_files} YAML files → {len(registry)} unique PII columns found.")
    return registry


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def print_report(registry: dict[str, str]) -> None:
    from collections import Counter
    cat_counts = Counter(registry.values())
    print()
    print("── PII Registry Report ──────────────────────────────────────")
    print(f"{'Category':<20} {'Count':>6}")
    print("-" * 28)
    for cat, cnt in sorted(cat_counts.items(), key=lambda x: -x[1]):
        print(f"{cat:<20} {cnt:>6}")
    print("-" * 28)
    print(f"{'TOTAL':<20} {len(registry):>6}")
    print()
    print("── Sample PII Columns (first 10 per category) ───────────────")
    from collections import defaultdict
    by_cat: dict[str, list[str]] = defaultdict(list)
    for col, cat in sorted(registry.items()):
        by_cat[cat].append(col)
    for cat in sorted(by_cat):
        samples = by_cat[cat][:10]
        print(f"\n  [{cat}]")
        for s in samples:
            print(f"    {s}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate pii_columns.json from schema YAML files."
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Print report but do not write pii_columns.json."
    )
    parser.add_argument(
        "--report", action="store_true",
        help="Print detailed audit report after writing."
    )
    args = parser.parse_args()

    print(f"Building PII registry from {len(SCHEMA_DIRS)} schema directories …")
    registry = build_registry()

    if args.report or args.dry_run:
        print_report(registry)

    if not args.dry_run:
        payload = {
            "version": "1.0",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "pii_columns": registry,
        }
        with open(OUTPUT_PATH, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2, sort_keys=True)
        print(f"\nWritten → {OUTPUT_PATH}  ({len(registry)} columns)")
    else:
        print("\n[dry-run] pii_columns.json NOT written.")


if __name__ == "__main__":
    main()
