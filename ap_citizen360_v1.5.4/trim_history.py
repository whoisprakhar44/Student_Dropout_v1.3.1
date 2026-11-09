#!/usr/bin/env python3
"""
AP Citizen 360 -- Chat History Trimming & Maintenance Utility
============================================================
Trims oversized 'result' JSON arrays stored in PostgreSQL 16
and local SQLite chat history databases down to a fixed preview limit (default: 20 rows).

This dramatically speeds up chat session loading and prevents client/database memory bloat,
while ensuring live queries still return 100% of rows from MCP/Hive/Impala.

Usage:
    python3 trim_history.py
    python3 trim_history.py --max-rows 20
    python3 trim_history.py --max-rows 20 --dry-run
"""

import sys
import os
import argparse
from pathlib import Path
from dotenv import load_dotenv

# Ensure the project root is in sys.path
BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

# Load .env
env_file = BASE_DIR / ".env"
if env_file.exists():
    load_dotenv(env_file)

from database.chat_history_pg import (
    trim_stored_messages_history,
    MAX_STORED_HISTORY_ROWS,
    POSTGRES_HOST,
    POSTGRES_PORT,
    POSTGRES_DB,
    SQLITE_DB_PATH,
    PSYCOPG_AVAILABLE,
)


def parse_args():
    parser = argparse.ArgumentParser(
        description="Trim oversized result rows from AP Citizen 360 chat history."
    )
    parser.add_argument(
        "--max-rows",
        type=int,
        default=int(os.getenv("CHAT_HISTORY_MAX_STORED_ROWS", str(MAX_STORED_HISTORY_ROWS))),
        help=f"Maximum rows to retain per stored query result (default: {MAX_STORED_HISTORY_ROWS})",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Scan and report how many records would be trimmed without modifying the database",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    mode_str = "DRY RUN (Preview Only)" if args.dry_run else "LIVE MIGRATION"

    print("=" * 70)
    print("AP CITIZEN 360 -- CHAT HISTORY DATABASE TRIMMING TOOL")
    print("=" * 70)
    print(f"  * Mode:                {mode_str}")
    print(f"  * Max Stored Rows:     {args.max_rows}")
    print(f"  * PostgreSQL Target:   {POSTGRES_HOST}:{POSTGRES_PORT}/{POSTGRES_DB} (psycopg: {'Available' if PSYCOPG_AVAILABLE else 'Not installed'})")
    print(f"  * SQLite Target:       {SQLITE_DB_PATH}")
    print("=" * 70 + "\n")

    print("[1/2] Scanning & Trimming Chat History Records...")
    stats = trim_stored_messages_history(max_rows=args.max_rows, dry_run=args.dry_run)

    print("\n" + "=" * 70)
    print("TRIMMING SUMMARY & RESULTS")
    print("=" * 70)

    pg_stats = stats.get("pg", {})
    print("\n[PostgreSQL 16]")
    print(f"  * Status:              {pg_stats.get('status')}")
    print(f"  * Messages Scanned:    {pg_stats.get('scanned', 0)}")
    print(f"  * Records Trimmed:     {pg_stats.get('trimmed', 0)}")
    pg_saved_kb = pg_stats.get("bytes_saved", 0) / 1024
    print(f"  * Storage Freed:       ~{pg_saved_kb:.2f} KB ({pg_saved_kb / 1024:.2f} MB)")

    sqlite_stats = stats.get("sqlite", {})
    print("\n[SQLite Fallback]")
    print(f"  * Status:              {sqlite_stats.get('status')}")
    print(f"  * Messages Scanned:    {sqlite_stats.get('scanned', 0)}")
    print(f"  * Records Trimmed:     {sqlite_stats.get('trimmed', 0)}")
    sq_saved_kb = sqlite_stats.get("bytes_saved", 0) / 1024
    print(f"  * Storage Freed:       ~{sq_saved_kb:.2f} KB ({sq_saved_kb / 1024:.2f} MB)")

    total_trimmed = pg_stats.get("trimmed", 0) + sqlite_stats.get("trimmed", 0)
    total_saved_kb = (pg_stats.get("bytes_saved", 0) + sqlite_stats.get("bytes_saved", 0)) / 1024

    print("-" * 70)
    if args.dry_run:
        print(f"[SUCCESS] Dry run complete: {total_trimmed} records qualify for trimming (~{total_saved_kb:.2f} KB reclaimable).")
        print("Run without --dry-run to commit changes.")
    else:
        print(f"[SUCCESS] Trimming complete: {total_trimmed} records successfully trimmed down to {args.max_rows} rows.")
        print(f"Reclaimed ~{total_saved_kb:.2f} KB of database storage.")
    print("=" * 70 + "\n")


if __name__ == "__main__":
    main()

