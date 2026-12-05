"""
WSGI entry point for Render and Gunicorn cloud hosting.
Routes directly to the latest MARK6 backend application.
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

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5006))
    app.run(host="0.0.0.0", port=port)
