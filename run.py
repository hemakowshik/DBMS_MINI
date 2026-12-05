#!/usr/bin/env python3
"""
IPOWatch Live Intelligence Terminal (MARK6)
Main Entry Point
"""
import os
import sys

CURRENT_DIR = os.path.abspath(os.path.dirname(__file__))
if CURRENT_DIR not in sys.path:
    sys.path.insert(0, CURRENT_DIR)

MARK6_DIR = os.path.join(CURRENT_DIR, "mark6")
if MARK6_DIR not in sys.path:
    sys.path.insert(0, MARK6_DIR)

from mark6.backend.app import app
from mark6.backend import config

if __name__ == "__main__":
    port = int(os.environ.get("PORT", config.PORT))
    print("=" * 70)
    print("  IPOWatch Intelligence | MARK6 Terminal Active")
    print(f"  Port: {port} | Database: {config.SQLITE_DB_PATH}")
    print("=" * 70)
    app.run(host="0.0.0.0", port=port, debug=False)
