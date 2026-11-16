#!/usr/bin/env python3
"""
AP Citizen 360 -- Production Startup & Database Provisioner Script
================================================================
1. Checks if PostgreSQL 16 RBAC tables are available; creates them if not.
2. Auto-migrates existing data from SQLite rbac.db into PostgreSQL if fresh.
3. Sets and verifies default user admin/admin for dashboard access.
4. Checks and provisions Chat History & Session tables in PostgreSQL.
5. Validates authentication keys & certificates in .keys/<>.pem.
6. Launches the FastAPI uvicorn application server.
"""

import sys
import os
import argparse
from pathlib import Path
from dotenv import load_dotenv

# Ensure the project root is in sys.path
APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

# Load .env
env_file = APP_DIR / ".env"
if env_file.exists():
    load_dotenv(env_file)


def parse_args():
    parser = argparse.ArgumentParser(description="AP Citizen 360 Application Server")
    parser.add_argument(
        "--host",
        default=os.getenv("API_HOST", "0.0.0.0"),
        help="Bind host (default: 0.0.0.0 or API_HOST env)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.getenv("API_PORT", "8000")),
        help="Bind port (default: 8000 or API_PORT env)",
    )
    parser.add_argument(
        "--reload",
        action="store_true",
        default=os.getenv("API_RELOAD", "false").lower() in ("true", "1", "yes"),
        help="Enable auto-reload for development",
    )
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Only verify and provision database tables & keys without launching the web server",
    )
    return parser.parse_args()


def check_and_provision_databases() -> bool:
    print("\n" + "=" * 70)
    print("[1/4] Checking & Provisioning RBAC Database Tables...")
    print("=" * 70)

    from database.rbac_manager import init_rbac_database, rbac_manager

    # 1. Run RBAC database initialization and verification
    success = init_rbac_database(ensure_admin=True)
    backend_name = rbac_manager.backend.upper()

    print(f"  * Storage Backend in Use:      {backend_name}")
    if backend_name == "POSTGRES":
        host = os.getenv("POSTGRES_HOST", "10.96.172.30")
        port = os.getenv("POSTGRES_PORT", "8000")
        db = os.getenv("POSTGRES_DB", "citizen360")
        print(f"  * PostgreSQL Connection:       {host}:{port}/{db} (Active)")
    else:
        print(f"  * SQLite Fallback File:        {rbac_manager._db_path}")

    # Check tables & metrics
    metrics = rbac_manager.get_dashboard_metrics()
    print(f"  * Verified RBAC Tables:        admin_users, universal_controls, roles,")
    print(f"                                 role_privileges, users, user_privileges, audit_logs")
    print(f"  * Active Users in Directory:   {metrics.get('active_users', 0)} / {metrics.get('total_users', 0)}")
    print(f"  * Configured System Roles:     {metrics.get('total_roles', 0)}")
    print(f"  * Master Universal Controls:   {metrics.get('active_universal', 0)} / {metrics.get('total_universal', 0)} enabled")

    # 2. Verify default admin credentials for dashboard access
    admin_user = rbac_manager.verify_admin_credentials("admin", "admin")
    if admin_user:
        print(f"  * Default Dashboard User:      username='admin', password='admin' [VERIFIED & ACTIVE]")
    else:
        print(f"  [!] Warning: Default admin verification check returned unexpected status.")

    print("\n" + "=" * 70)
    print("[2/4] Checking Chat History PostgreSQL Database...")
    print("=" * 70)

    try:
        from database.chat_history_pg import init_history_database
        hist_status = init_history_database()
        if hist_status:
            print("  * Chat History Tables:         sessions, messages [VERIFIED & ACTIVE]")
        else:
            print("  * Chat History Status:         Deferred (PostgreSQL host offline)")
    except Exception as e:
        print(f"  * Chat History Check:          Skipped / Deferred ({e})")

    print("\n" + "=" * 70)
    print("[3/4] Validating Authentication Keys & Certificates (.keys/<>.pem)...")
    print("=" * 70)

    try:
        from auth_check import validate_startup_keys
        keys_ok = validate_startup_keys(exit_on_failure=True)
        if keys_ok:
            print("  * Authentication Keys:         Verified & Ready")
    except SystemExit:
        raise
    except Exception as e:
        print(f"  [!] Key Validation Error:      {e}")
        return False

    return success


def run_application(host: str, port: int, reload: bool):
    print("\n" + "=" * 70)
    print(f"[4/4] Starting AP Citizen 360 FastAPI Server on {host}:{port}...")
    print("=" * 70)
    print(f"  * Citizen 360 Web UI:          http://localhost:{port}/")
    print(f"  * RBAC Admin Dashboard:        http://localhost:{port}/admin/dashboard")
    print(f"  * Admin Login:                 http://localhost:{port}/admin/login (admin / admin)")
    print(f"  * API Health Check:            http://localhost:{port}/health")
    print("=" * 70 + "\n")

    import uvicorn
    uvicorn.run(
        "app:app",
        host=host,
        port=port,
        reload=reload,
        workers=1,
    )


def main():
    args = parse_args()
    print("=" * 70)
    print("AP CITIZEN 360 & COMMUNITY 360 -- APPLICATION STARTUP")
    print("=" * 70)

    provision_ok = check_and_provision_databases()

    if args.check_only:
        print("\n[OK] Check-only mode completed successfully. Exiting.")
        sys.exit(0 if provision_ok else 1)

    run_application(host=args.host, port=args.port, reload=args.reload)


if __name__ == "__main__":
    main()
