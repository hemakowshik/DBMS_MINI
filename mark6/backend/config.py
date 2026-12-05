import os

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_local_env(path):
    """Load KEY=VALUE lines from mark6/.env (git-ignored) without overriding real env vars."""
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, val = line.split("=", 1)
                os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))
    except OSError:
        pass


_load_local_env(os.path.join(BASE_DIR, ".env"))

# Relational Database Configuration (Environment variable driven)
SQLITE_DB_PATH = os.environ.get("SQLITE_DB_PATH", os.path.join(BASE_DIR, "database", "ipo_intelligence_mark6.db"))
SCHEMA_PATH = os.path.join(BASE_DIR, "database", "schema_live.sql")
MYSQL_HOST = os.environ.get("MYSQL_HOST", "localhost")
MYSQL_PORT = int(os.environ.get("MYSQL_PORT", 3306))
MYSQL_USER = os.environ.get("MYSQL_USER", "root")
MYSQL_PASSWORD = os.environ.get("MYSQL_PASSWORD", "")
MYSQL_DB = os.environ.get("MYSQL_DB", "ipo_intelligence_db")

# NoSQL MongoDB Settings
MONGO_URI = os.environ.get("MONGO_URI", "mongodb://localhost:27017/")
MONGO_DB_NAME = os.environ.get("MONGO_DB_NAME", "ipo_nosql_mark6_db")

# Security & Secrets
SECRET_KEY = os.environ.get("SECRET_KEY", "pes-aiml-dbms-level3-secret-key-2026")

# Owner (admin) dashboard. The public viewer at "/" is read-only; crawling,
# spreadsheet sync and CSV / workbook downloads need an admin session.
# Set ADMIN_PASSWORD in the environment (Render dashboard) or in mark6/.env.
ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")
SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "False").lower() in ("true", "1")

# Server Port (MARK6 runs on 5006 so it can sit beside MARK4 on 5003 and MARK5 on 5004)
PORT = int(os.environ.get("PORT", 5006))
DEBUG = os.environ.get("DEBUG", "False").lower() in ("true", "1")

# Directory shows completed IPOs that listed within this many days.
# Every crawled completed IPO still feeds the GMP accuracy benchmark.
DIRECTORY_COMPLETED_WINDOW_DAYS = int(os.environ.get("DIRECTORY_COMPLETED_WINDOW_DAYS", 45))

# Crawler tuning
CRAWLER_MAX_WORKERS = int(os.environ.get("CRAWLER_MAX_WORKERS", 6))
CRAWLER_TIMEOUT = int(os.environ.get("CRAWLER_TIMEOUT", 15))

# A GMP-implied gain within this many percentage points of the real listing gain counts as "Exact"
GMP_EXACT_TOLERANCE_PP = 1.0
