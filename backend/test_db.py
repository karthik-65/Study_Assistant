#!/usr/bin/env python3
"""
MongoDB Database Connection & Diagnostics Tool for AI Study Assistant.

Usage:
  python test_db.py            # Test connection to currently active environment (local or cloud)
  python test_db.py --init     # Test connection AND initialize MongoDB indexes
  python test_db.py --cloud    # Force test against cloud MongoDB Atlas configuration
  python test_db.py --local    # Force test against local MongoDB configuration
"""

import sys
import os

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# Add current directory to path if running directly
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Optional command-line flags
force_mode = None
if "--cloud" in sys.argv:
    force_mode = "cloud"
elif "--local" in sys.argv:
    force_mode = "local"

from app.db import test_connection, init_db, resolve_db_config


def main():
    print("=" * 68)
    print(" AI Study Assistant - MongoDB Database Diagnostics Tool")
    print("=" * 68)

    cfg = resolve_db_config(force_mode)
    if force_mode:
        reason = f"Forced via --{force_mode}"
    elif cfg["mode"] == "cloud":
        reason = "Auto-switched (Local MongoDB 27017 offline -> using Cloud)"
    else:
        reason = "Auto-detected (Local MongoDB is running on 27017)"
    print(f" Environment Mode  : {cfg['mode'].upper()} ({reason})")
    print(f" Connection URI    : {cfg['uri_masked']}")
    print(f" Host              : {cfg['host']}")
    print(f" Port              : {cfg['port']}")
    print(f" Database Name     : {cfg['database']}")
    print(f" TLS Encryption    : {'ENABLED (TLS/SRV)' if cfg['tls_enabled'] else 'STANDARD'}")
    print("-" * 68)

    print(f" [1/2] Testing connection & ping to {cfg['host']}...")
    res = test_connection(force_mode)

    if res["status"] == "connected":
        print(f"       [SUCCESS] Connected in {res['latency_ms']} ms")
        print(f"       MongoDB Server Version : {res['version']}")
        collections = res.get("collections", [])
        print(f"       Existing Collections ({len(collections)}) : {', '.join(collections) if collections else '(none found)'}")

        if "--init" in sys.argv or not collections:
            print("-" * 68)
            print(" [2/2] Running index initialization (init_db)...")
            try:
                init_db()
                print("       [SUCCESS] Collections & indexes initialized and verified.")
            except Exception as e:
                print(f"       [ERROR] Index initialization error: {e}")
        else:
            print("-" * 68)
            print(" [2/2] Database is healthy and ready for queries!")
            print("       (Tip: Run with '--init' flag if you want to verify or re-create indexes)")

    else:
        print(f"       [FAILED] Connection failed ({res['latency_ms']} ms)")
        print(f"       Error Details: {res['error']}")
        print("-" * 68)
        print(" Troubleshooting Suggestions:")
        if cfg["mode"] == "local":
            print("    1. Is local MongoDB service running on port 27017?")
            print("       - Start MongoDB Community Server or run: docker compose up -d mongo")
            print("    2. Verify MONGO_URI and MONGO_DB_NAME in backend/.env.local")
        else:
            print("    1. Verify your MongoDB Atlas MONGO_URI in backend/.env.cloud")
            print("    2. Check Network Access in MongoDB Atlas (ensure 0.0.0.0/0 is allowed)")
            print("    3. If local MongoDB is running on port 27017, it will automatically switch to local!")

    print("=" * 68)


if __name__ == "__main__":
    main()
