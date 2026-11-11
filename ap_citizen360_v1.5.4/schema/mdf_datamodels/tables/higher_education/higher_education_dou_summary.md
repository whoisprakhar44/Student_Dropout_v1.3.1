# Human Resources (Higher Education) — DoU Important Tables (YAML Output)

Generated 2026-11-06 from the DoU Template - Aug_26 workbooks (v3).

**Scope rule:** only tables marked **Is Priority Table = Yes** in the DoU *Table Inventory* sheets (252 APSCHE + 76 SBTET-AP Online + 51 SBTET-Diploma = 379 table occurrences).

## Sources

| DoU file | Entity | Databases | Priority tables |
|----------|--------|-----------|-----------------|
| `DOU Template - Human Resources (APSCHE) (2) (1).xlsx` | APSCHE | AP_EAP_AGR_CET_25_26, AP_EAPCET_25_26, AP_PGCET_25_26, APPECET_202526, ECET_202526, EDCET_202526, ICET_202526, LAWCET_202526, PGECET_202526, PGECET_PHASE2_202526, RCET_202324 | 252 |
| `State Board of Technical Education and Training (AP Online).xlsx` | SBTET (PolyCet) | apceepphoto, appolyappl, appolycet, apdpharm | 76 |
| `State Board of Technical Education and Training (apsbtet,apsbtet_DIPLAMO).xlsx` | SBTET (Diploma) | APSBTET, APSBTET_DIPLOMA, DIPLOMA_APSBTET, DIPLOMA_C20, DIPLOAMA_C20 | 51 |

## Output

**174 YAML files** — one per **unique table name**, file name = `<table>.yaml` (original case preserved). 82 table names occur in multiple CET/ECET databases; those versions are merged into one file — the database with the richest Column Inventory is primary, the others are listed in `also_in_databases`. `database`/`table` values keep the exact case from the DoU (no lower-casing).

| Field | Source in DoU workbook |
|-------|------------------------|
| `database`, `table`, `description` | Table Inventory (Table Description) |
| `module`, `table_type`, `incremental_column` | Table Inventory (when filled) |
| `also_in_databases` | other databases of the same table name |
| `raw_ddl` | Information Schema (DBA) + TCS copy → full CREATE TABLE with types, lengths, NOT NULL, PK constraint |
| `columns[].name/type/primary_key/description/flag/business_rule` | Column Inventory — a column missing its own description inherits it from the same table inventoried anywhere else in the same workbook |
| `columns[].name/type/nullable/primary_key` (without description) | Information Schema fallback — for tables with no Column Inventory rows (`appolycet` DB) |

## Coverage (174 tables, 4,405 columns)

| Metric | Count |
|--------|-------|
| `raw_ddl` present | 172 / 174 (missing only in `BIODATAFINAL`, `Master_CollegeDetails` — not in the DoU Information Schema sheets) |
| Columns with description | 2,389 |
| Columns without description (inventoried) | 1,166 — the department's Column Inventory leaves these blank in **every** database of the workbook; no description exists to extract |
| Columns from Information Schema fallback (`appolycet`, no Column Inventory provided) | ~850 — no descriptions exist for them anywhere in the DoU file |

Note: e.g. `eapcet_allotmentdata_publish_spot` is inventoried in 3 databases but its 26 columns carry name+type only in all of them, so that YAML cannot contain descriptions the department never provided.

## Regeneration

`temp/_gen_yaml_he.py` — run `python temp/_gen_yaml_he.py` (clears the folder's `*.yaml` and rewrites all 174).
