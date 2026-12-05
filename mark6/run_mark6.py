#!/usr/bin/env python3
"""
IPOWatch Ledger (MARK6)
Multi-Source Web Crawler + Dual-Mode Terminal + Google Sheets Sync
Port: 5006 (runs alongside MARK4 on 5003 and MARK5 on 5004)
Public viewer: /   Owner console: /admin (password from ADMIN_PASSWORD or mark6/.env)
"""
import os
import sys
import webbrowser
import threading
import time

CURRENT_DIR = os.path.abspath(os.path.dirname(__file__))
sys.path.insert(0, CURRENT_DIR)

from crawler.data_transformer import ingest_live_market_data, DB_PATH
from backend.app import app
from backend import config

def open_browser():
    time.sleep(1.2)
    url = f"http://127.0.0.1:{config.PORT}"
    print(f"\n[INFO] Opening MARK6 dashboard in browser: {url}")
    webbrowser.open(url)

if __name__ == "__main__":
    print("=" * 75)
    print("  IPOWatch Ledger | MARK6 (viewer at /, admin at /admin)")
    print(f"  Port: {config.PORT} | Database: {config.SQLITE_DB_PATH}")
    print("  Sources: Chittorgarh, InvestorGain, IPOWatch, IPOPremium")
    print(f"  Listening on: http://127.0.0.1:{config.PORT}")
    print("=" * 75)

    if not os.path.exists(DB_PATH) or os.path.getsize(DB_PATH) == 0:
        print("[INFO] Initializing mark6 database with real live scraped data...")
        ingest_live_market_data()

    threading.Thread(target=open_browser, daemon=True).start()

    print(f"\n[SERVER] MARK5 Terminal running at http://127.0.0.1:{config.PORT}")
    print("[SERVER] Press Ctrl+C to stop the server.\n")
    app.run(host="127.0.0.1", port=config.PORT, debug=False, threaded=True)
