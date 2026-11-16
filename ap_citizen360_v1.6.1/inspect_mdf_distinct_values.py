#!/usr/bin/env python3
"""
inspect_mdf_distinct_values.py
──────────────────────────────
Queries Impala for distinct categorical values across tables in the schema layer
(from Filtered_MDF_Metadata, e.g. sims_schattd_mdf_schema, apsrdh_mdf_schema, etc.).

Usage:
  # Inspect School Education tables (default: student_registry_ap, ap_uid_present_otherstates)
  python3 inspect_mdf_distinct_values.py --department school_education

  # Inspect a specific table
  python3 inspect_mdf_distinct_values.py --table student_registry_ap

  # Inspect all MDF tables across all departments
  python3 inspect_mdf_distinct_values.py --department all

  # Print SQL queries without connecting to Impala
  python3 inspect_mdf_distinct_values.py --department school_education --dry-run

  # Automatically update the distinct: field in schema/mdf_datamodels/tables/*.yaml
  python3 inspect_mdf_distinct_values.py --department school_education --update-yamls
"""

import argparse
import csv
import glob
import os
import re
import sys
import yaml
from pathlib import Path
from collections import defaultdict

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.append(str(PROJECT_ROOT))

class CuratedYamlDumper(yaml.SafeDumper):
    pass

def str_presenter(dumper, data):
    if "\n" in data:
        return dumper.represent_scalar("tag:yaml.org,2002:str", data, style="|")
    return dumper.represent_scalar("tag:yaml.org,2002:str", data)

CuratedYamlDumper.add_representer(str, str_presenter)

# Columns that are high-cardinality PII, free-text names, passwords/hashes, or timestamps
SENSITIVE_OR_HIGH_CARDINALITY_COLS = {
    "child_aadhar", "father_aadhar", "mother_aadhar", "guardian_aadhar",
    "uid_no", "ben_aadhaar_no", "mother_uid_no", "childuid", "deceasedspouseuid",
    "mobile_no_1", "mobile_no_2", "email_id", "mobile_number", "phone",
    "address", "student_name", "father_name", "mother_name", "guardian_name",
    "eid_uid_name", "citizen_name", "ben_mother_name",
    "created_on", "modified_on", "merged_dt", "updated_on", "data_inserted_date",
    "student_dob", "admn_start_date", "offline_data_bk",
    "enrolment_id", "admn_number", "roll_no", "student_pen", "rice_card_no",
}


def load_mdf_columns_from_csv(csv_dir: Path, department_filter: str | None = None, table_filter: str | None = None) -> dict:
    """
    Parses Filtered_MDF_Metadata CSVs and returns a mapping:
      {
        "schema_name.table_name": {
            "dept_name": "...",
            "entity_name": "...",
            "target_schema_db": "...",
            "table_name": "...",
            "columns": [("col_name", "data_type"), ...]
        }
      }
    """
    csv_files = sorted(glob.glob(str(csv_dir / "*.csv")))
    if not csv_files:
        raise FileNotFoundError(f"No CSV metadata files found in {csv_dir}")

    tables = defaultdict(list)
    meta_info = {}

    for fpath in csv_files:
        fname = os.path.basename(fpath)
        with open(fpath, newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            for r in reader:
                dept_name = r.get("x.dept_name", "").strip()
                entity_name = r.get("x.entity_name", "").strip()
                target_db_name = r.get("x.target_db_name", "").strip()
                target_schema_db = r.get("x.target_schema_db", "").strip()
                table_name = r.get("x.table_name", "").strip()
                col_name = r.get("x.column_name", "").strip()
                data_type = r.get("x.data_type", "").strip()

                if not table_name:
                    continue

                full_table_name = f"{target_schema_db}.{table_name}"
                if full_table_name not in meta_info:
                    meta_info[full_table_name] = {
                        "dept_name": dept_name,
                        "entity_name": entity_name,
                        "target_db_name": target_db_name,
                        "target_schema_db": target_schema_db,
                        "table_name": table_name,
                        "source_file": fname,
                    }
                tables[full_table_name].append((col_name, data_type))

    # Apply filters
    filtered_tables = {}
    for full_tbl, cols in tables.items():
        m = meta_info[full_tbl]
        # Department filter check
        if department_filter and department_filter.lower() not in ("all", "*"):
            df = department_filter.lower().replace("-", "").replace("_", "").replace(" ", "").strip()
            dept_clean = m["dept_name"].lower().replace("-", "").replace("_", "").replace(" ", "")
            entity_clean = m["entity_name"].lower().replace("-", "").replace("_", "").replace(" ", "")
            target_clean = m["target_schema_db"].lower().replace("-", "").replace("_", "").replace(" ", "")
            match = (df in dept_clean or df in entity_clean or df in target_clean)
            if not match:
                continue

        # Table filter check
        if table_filter:
            tf = table_filter.lower().strip()
            if tf != m["table_name"].lower() and tf != full_tbl.lower():
                continue

        m["columns"] = cols
        filtered_tables[full_tbl] = m

    return filtered_tables


def filter_categorical_columns(columns: list[tuple[str, str]], all_columns: bool = False) -> list[str]:
    """Filters out raw IDs, personal identifiers, and high-cardinality timestamps unless all_columns is set."""
    selected = []
    for col_name, dtype in columns:
        c_lower = col_name.lower().strip()
        if not all_columns:
            if c_lower in SENSITIVE_OR_HIGH_CARDINALITY_COLS:
                continue
            if c_lower.endswith("_uid") or c_lower.endswith("_aadhar") or c_lower.endswith("_phone") or c_lower.endswith("_mobile"):
                continue
            if dtype.lower() in ("datetime", "timestamp", "timestamp(6)", "date"):
                continue
        selected.append(col_name)
    return selected


def update_yaml_distinct_values(dept_slug: str, table_name: str, distinct_dict: dict[str, list[str]]):
    """Updates distinct: lists in schema/mdf_datamodels tables."""
    yaml_path = PROJECT_ROOT / "schema" / "mdf_datamodels" / "tables" / dept_slug / f"{table_name}.yaml"
    if not yaml_path.exists():
        return False
    try:
        with open(yaml_path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)

        if not data or "columns" not in data:
            return False

        updated = False
        for col_item in data["columns"]:
            cname = col_item.get("name")
            if cname in distinct_dict:
                col_item["distinct"] = distinct_dict[cname]
                # Also update [Value Examples: ...] in description if present
                examples = [str(v) for v in distinct_dict[cname][:6] if v is not None and str(v).strip() != ""]
                if examples:
                    ex_str = ", ".join(f"'{e}'" for e in examples)
                    desc = col_item.get("description", "")
                    if " [Value Examples:" in desc:
                        base = desc.split(" [Value Examples:")[0]
                        col_item["description"] = f"{base} [Value Examples: {ex_str}]"
                    elif desc:
                        col_item["description"] = f"{desc} [Value Examples: {ex_str}]"
                updated = True

        if updated:
            with open(yaml_path, "w", encoding="utf-8") as f:
                yaml.dump(data, f, Dumper=CuratedYamlDumper, sort_keys=False, allow_unicode=True)
            return True
    except Exception as e:
        print(f"  [YAML Update Error] Could not update {yaml_path}: {e}")
    return False


def parse_report_file(path: Path) -> dict:
    """
    Parses an MDF distinct values report file (e.g. mdf_distinct_values.txt).
    Returns a mapping:
      {
         (dept_slug, table_name): {
             col_name: [val1, val2, ...]
         }
      }
    """
    with open(path, "r", encoding="utf-8") as f:
        lines = f.readlines()

    data = {}
    current_key = None
    current_col = None

    for line in lines:
        line_str = line.strip()
        tbl_match = re.search(r"Table:\s+([^\s]+)\s+\(Dept:[^/]+/\s*([^)]+)\)", line_str)
        if tbl_match:
            full_table = tbl_match.group(1)
            dept_name = tbl_match.group(2).strip()
            dept_slug = dept_name.lower().replace(" ", "_").replace("(", "").replace(")", "").replace("-", "_").strip("_")
            table_name = full_table.split(".", 1)[-1]
            current_key = (dept_slug, table_name)
            if current_key not in data:
                data[current_key] = {}
            current_col = None
            continue

        col_match = re.search(r"Column:\s+([^\s—]+)", line_str)
        if col_match:
            current_col = col_match.group(1).strip()
            if current_key:
                data[current_key][current_col] = []
            continue

        val_match = re.match(r"^-\s+(.*?):\s+(\d+)$", line_str)
        if val_match and current_key and current_col:
            val_str = val_match.group(1).strip()
            if val_str not in ("null", "None"):
                try:
                    if "." not in val_str:
                        parsed_val = int(val_str)
                    else:
                        parsed_val = float(val_str)
                except ValueError:
                    parsed_val = val_str
                data[current_key][current_col].append(parsed_val)

    return data


def main():
    parser = argparse.ArgumentParser(
        description="Extract distinct categorical values for schema-layer MDF tables via Impala."
    )
    parser.add_argument(
        "--department", type=str, default="school_education",
        help="Department filter: 'school_education', 'health', 'civil_supplies', 'gsws', 'wdcw', or 'all' (default: school_education)"
    )
    parser.add_argument(
        "--table", type=str, default=None,
        help="Specific table name to inspect (e.g. 'student_registry_ap')"
    )
    parser.add_argument(
        "--column", type=str, default=None,
        help="Specific column name to inspect"
    )
    parser.add_argument(
        "--limit", type=int, default=200,
        help="Maximum distinct values to return per column (default: 200)"
    )
    parser.add_argument(
        "--all-columns", action="store_true",
        help="Do not skip high-cardinality or PII columns"
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Print the generated SQL queries without executing on Impala"
    )
    parser.add_argument(
        "--update-yamls", action="store_true",
        help="Update the distinct: list in schema/mdf_datamodels/tables/*.yaml"
    )
    parser.add_argument(
        "--from-file", type=str, default=None,
        help="Parse an existing distinct values report file (e.g. mdf_distinct_values.txt) and optionally update YAMLs"
    )
    parser.add_argument(
        "--output", type=str, default="mdf_distinct_values.txt",
        help="Output report text file path (default: mdf_distinct_values.txt)"
    )
    args = parser.parse_args()

    if args.from_file:
        report_file = Path(args.from_file)
        if not report_file.exists():
            print(f"Error: Report file not found at {report_file}")
            sys.exit(1)

        print(f"Parsing distinct values report from: {report_file}")
        parsed_data = parse_report_file(report_file)
        print(f"Found {len(parsed_data)} table(s) in report.")

        if args.update_yamls:
            updated_count = 0
            for (dept_slug, table_name), dist_map in parsed_data.items():
                if args.department and args.department.lower() not in ("all", "*"):
                    df = args.department.lower().replace("-", "").replace("_", "")
                    if df not in dept_slug.lower().replace("-", "").replace("_", ""):
                        continue
                if args.table and args.table.lower() != table_name.lower():
                    continue

                if update_yaml_distinct_values(dept_slug, table_name, dist_map):
                    print(f"  ✅ Updated distinct values in YAML: schema/mdf_datamodels/tables/{dept_slug}/{table_name}.yaml ({len(dist_map)} columns)")
                    updated_count += 1

            print(f"\nFinished. Successfully updated {updated_count} YAML file(s).")
        else:
            print("To apply these distinct values to YAMLs, add the --update-yamls flag.")
        return

    csv_dir = PROJECT_ROOT / "Filtered_Metadata_DOU"
    if not csv_dir.exists():
        csv_dir = PROJECT_ROOT / "Filtered_MDF_Metadata"
    if not csv_dir.exists():
        print(f"Error: Metadata directory not found (checked Filtered_Metadata_DOU and Filtered_MDF_Metadata)")
        sys.exit(1)

    tables_map = load_mdf_columns_from_csv(csv_dir, department_filter=args.department, table_filter=args.table)

    if not tables_map:
        print(f"No tables found matching department='{args.department}' and table='{args.table}'")
        sys.exit(0)

    print("=" * 80)
    print("🔍 MDF DISTINCT VALUES EXTRACTOR (Impala)")
    print(f"Department Filter : {args.department}")
    print(f"Matching Tables   : {len(tables_map)}")
    print(f"Distinct Limit    : {args.limit}")
    print(f"Output Report     : {args.output}")
    print("=" * 80)

    executor = None
    cursor = None

    if not args.dry_run:
        try:
            from MCP.hive_executor import HiveExecutor
            executor = HiveExecutor()
            print("Successfully initialized Impala connection.\n")
            conn = executor._get_connection()
            cursor = conn.cursor()
            cursor.execute("SET MEM_LIMIT='4g'")
        except Exception as e:
            print(f"\n⚠️  Could not establish connection to Impala: {e}")
            print("Note: If running on a local development machine, Impala is hosted on Server 103.")
            print("To run queries directly on Server 103, run:")
            print(f"  ssh <user>@10.96.172.103 'cd /path/to/ap_citizen360_v1.5.4 && python3 inspect_mdf_distinct_values.py --department {args.department}'\n")
            print("Switching to DRY-RUN mode to display all generated queries:\n")
            args.dry_run = True

    total_cols = 0
    with open(args.output, "w", encoding="utf-8") as f:
        f.write("=" * 80 + "\n")
        f.write(f"MDF DISTINCT VALUES REPORT (Department: {args.department})\n")
        f.write(f"Generated via Impala (Top {args.limit} values per column by frequency)\n")
        f.write("=" * 80 + "\n\n")

        for full_tbl, meta in sorted(tables_map.items()):
            table_name = meta["table_name"]
            entity_name = meta["entity_name"]
            dept_slug = entity_name.lower().replace(" ", "_").replace("(", "").replace(")", "").replace("-", "_").strip("_")
            cols_list = meta["columns"]

            if args.column:
                target_cols = [c for c, _ in cols_list if c.lower() == args.column.lower()]
            else:
                target_cols = filter_categorical_columns(cols_list, all_columns=args.all_columns)

            total_cols += len(target_cols)
            print(f"\n📊 Table: {full_tbl} ({len(target_cols)} categorical columns)")
            f.write("-" * 80 + "\n")
            f.write(f"Table: {full_tbl} (Dept: {meta['dept_name']} / {entity_name})\n")
            f.write("-" * 80 + "\n")

            table_distincts = defaultdict(list)

            for col in target_cols:
                query = (
                    f"SELECT {col}, COUNT(*) as cnt "
                    f"FROM {full_tbl} "
                    f"WHERE {col} IS NOT NULL "
                    f"GROUP BY {col} "
                    f"ORDER BY cnt DESC "
                    f"LIMIT {args.limit};"
                )

                if args.dry_run:
                    print(f"  SQL: {query}")
                    f.write(f"\nColumn: {col}\n")
                    f.write(f"  Query: {query}\n")
                    continue

                print(f"  Querying {col} ...", end=" ", flush=True)
                try:
                    cursor.execute(query)
                    rows = cursor.fetchall()
                    if not rows:
                        f.write(f"\nColumn: {col} — 0 distinct values (table empty)\n")
                        print("Empty")
                    else:
                        f.write(f"\nColumn: {col} — {len(rows)} distinct value(s):\n")
                        col_vals = []
                        for val, cnt in rows:
                            val_str = str(val).strip()
                            col_vals.append(val_str)
                            f.write(f"  - {val_str}: {cnt}\n")

                        table_distincts[col] = col_vals[:args.limit]
                        if len(rows) == args.limit:
                            f.write(f"  ... (Truncated to top {args.limit} values)\n")
                        print(f"Done ({len(rows)} values)")

                except Exception as err:
                    print("Error")
                    f.write(f"\nColumn: {col} — Error querying: {err}\n")

            f.write("\n")

            if args.update_yamls and table_distincts:
                updated = update_yaml_distinct_values(dept_slug, table_name, table_distincts)
                if updated:
                    print(f"  ✅ Updated distinct values in YAML: schema/mdf_datamodels/tables/{dept_slug}/{table_name}.yaml")

    if cursor:
        try:
            cursor.close()
        except Exception:
            pass

    print("\n" + "=" * 80)
    print(f"Finished. Total columns processed: {total_cols}")
    print(f"Report written to: {args.output}")
    print("=" * 80)


if __name__ == "__main__":
    main()
