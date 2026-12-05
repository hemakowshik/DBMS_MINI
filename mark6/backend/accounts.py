"""
AIIPO viewer accounts.

Anyone can create an account with a username and password (no phone or email
verification).

Where accounts are stored
-------------------------
* If DATABASE_URL is set (Neon Postgres, from `neon deploy` locally or the Render
  environment), accounts live in Postgres. They survive server restarts and
  redeploys, so people can sign in from any device at any time.
* Otherwise they fall back to a local SQLite file, database/accounts.db
  (git-ignored), which is handy for offline development.

Passwords are stored only as salted scrypt hashes (werkzeug). No endpoint ever
returns a password or a hash, and every account endpoint acts only on the
signed-in user's own row, so no user can read or change another user's data.
"""
import os
import re
import sqlite3
import time
import datetime
from contextlib import contextmanager
from functools import wraps

from flask import Blueprint, jsonify, request, session
from werkzeug.security import generate_password_hash, check_password_hash

from . import config

ACCOUNTS_DB_PATH = os.environ.get("ACCOUNTS_DB_PATH", os.path.join(config.BASE_DIR, "database", "accounts.db"))
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()            # pooled: app traffic
DATABASE_URL_DIRECT = os.environ.get("DATABASE_URL_UNPOOLED", "").strip() or DATABASE_URL  # direct: schema setup
USE_POSTGRES = DATABASE_URL.startswith(("postgres://", "postgresql://"))

if USE_POSTGRES:
    import psycopg
    from psycopg.rows import dict_row
    _UNIQUE_ERRORS = (psycopg.errors.UniqueViolation, sqlite3.IntegrityError)
else:
    _UNIQUE_ERRORS = (sqlite3.IntegrityError,)

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,30}$")
MIN_PASSWORD = 8

accounts_bp = Blueprint("accounts", __name__)
_ATTEMPTS = {}

# --------------------------------------------------------------------------
# Storage layer: one tiny interface over Postgres and SQLite.
# SQL below is written with "?" placeholders and NOW; the Postgres adapter
# rewrites them to "%s" and now().
# --------------------------------------------------------------------------
class _Db:
    def __init__(self, conn, pg):
        self.conn, self.pg = conn, pg

    def _sql(self, sql):
        return sql.replace("?", "%s").replace("NOW", "now()") if self.pg else sql.replace("NOW", "datetime('now')")

    def all(self, sql, params=()):
        rows = self.conn.execute(self._sql(sql), params).fetchall()
        return [dict(r) for r in rows]

    def one(self, sql, params=()):
        r = self.conn.execute(self._sql(sql), params).fetchone()
        return dict(r) if r else None

    def run(self, sql, params=()):
        self.conn.execute(self._sql(sql), params)

    def insert_account(self, username, display, pw_hash):
        if self.pg:
            row = self.conn.execute(
                "INSERT INTO accounts (username, display_name, password_hash, last_login_at, login_count) "
                "VALUES (%s, %s, %s, now(), 1) RETURNING account_id", (username, display, pw_hash)).fetchone()
            return row["account_id"]
        cur = self.conn.execute(
            "INSERT INTO accounts (username, display_name, password_hash, last_login_at, login_count) "
            "VALUES (?, ?, ?, datetime('now'), 1)", (username, display, pw_hash))
        return cur.lastrowid


@contextmanager
def _conn(direct=False):
    """Open, commit on success, roll back on error, always close."""
    if USE_POSTGRES:
        conn = psycopg.connect(DATABASE_URL_DIRECT if direct else DATABASE_URL, row_factory=dict_row, connect_timeout=15)
    else:
        os.makedirs(os.path.dirname(ACCOUNTS_DB_PATH), exist_ok=True)
        conn = sqlite3.connect(ACCOUNTS_DB_PATH)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield _Db(conn, USE_POSTGRES)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


_PG_SCHEMA = [
    """CREATE TABLE IF NOT EXISTS accounts (
        account_id    BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        username      TEXT NOT NULL,
        display_name  TEXT,
        password_hash TEXT NOT NULL,
        created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
        last_login_at TIMESTAMPTZ,
        login_count   INTEGER NOT NULL DEFAULT 0
    )""",
    "CREATE UNIQUE INDEX IF NOT EXISTS accounts_username_ci ON accounts (lower(username))",
    """CREATE TABLE IF NOT EXISTS account_watchlist (
        account_id BIGINT NOT NULL REFERENCES accounts(account_id) ON DELETE CASCADE,
        symbol     TEXT NOT NULL,
        added_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
        PRIMARY KEY (account_id, symbol)
    )""",
    """CREATE TABLE IF NOT EXISTS account_preferences (
        account_id   BIGINT PRIMARY KEY REFERENCES accounts(account_id) ON DELETE CASCADE,
        theme        TEXT CHECK (theme IN ('light', 'dark')),
        default_view TEXT
    )""",
]

_SQLITE_SCHEMA = """
    CREATE TABLE IF NOT EXISTS accounts (
        account_id    INTEGER PRIMARY KEY AUTOINCREMENT,
        username      TEXT NOT NULL UNIQUE COLLATE NOCASE,
        display_name  TEXT,
        password_hash TEXT NOT NULL,
        created_at    TEXT NOT NULL DEFAULT (datetime('now')),
        last_login_at TEXT,
        login_count   INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS account_watchlist (
        account_id INTEGER NOT NULL REFERENCES accounts(account_id) ON DELETE CASCADE,
        symbol     TEXT NOT NULL,
        added_at   TEXT NOT NULL DEFAULT (datetime('now')),
        PRIMARY KEY (account_id, symbol)
    );
    CREATE TABLE IF NOT EXISTS account_preferences (
        account_id    INTEGER PRIMARY KEY REFERENCES accounts(account_id) ON DELETE CASCADE,
        theme         TEXT CHECK (theme IN ('light', 'dark')),
        default_view  TEXT
    );
"""


def _copy_local_accounts_to_postgres(db):
    """One-time move: if a local accounts.db has users that Postgres lacks, copy them (hashes included)."""
    if not os.path.exists(ACCOUNTS_DB_PATH):
        return 0
    src = sqlite3.connect(ACCOUNTS_DB_PATH)
    src.row_factory = sqlite3.Row
    moved = 0
    try:
        for a in src.execute("SELECT * FROM accounts").fetchall():
            if db.one("SELECT 1 AS x FROM accounts WHERE lower(username) = lower(?)", (a["username"],)):
                continue
            row = db.conn.execute(
                "INSERT INTO accounts (username, display_name, password_hash, created_at, last_login_at, login_count) "
                "VALUES (%s, %s, %s, %s, %s, %s) RETURNING account_id",
                (a["username"], a["display_name"], a["password_hash"], a["created_at"], a["last_login_at"], a["login_count"])).fetchone()
            new_id = row["account_id"]
            for w in src.execute("SELECT symbol, added_at FROM account_watchlist WHERE account_id = ?", (a["account_id"],)):
                db.run("INSERT INTO account_watchlist (account_id, symbol, added_at) VALUES (?, ?, ?) ON CONFLICT DO NOTHING", (new_id, w["symbol"], w["added_at"]))
            p = src.execute("SELECT theme, default_view FROM account_preferences WHERE account_id = ?", (a["account_id"],)).fetchone()
            if p:
                db.run("INSERT INTO account_preferences (account_id, theme, default_view) VALUES (?, ?, ?) ON CONFLICT DO NOTHING", (new_id, p["theme"], p["default_view"]))
            moved += 1
    except sqlite3.Error:
        pass
    finally:
        src.close()
    return moved


def init_accounts_db():
    if USE_POSTGRES:
        with _conn(direct=True) as db:
            for stmt in _PG_SCHEMA:
                db.run(stmt)
            moved = _copy_local_accounts_to_postgres(db)
        print(f"[ACCOUNTS] Using Neon Postgres for accounts{f' (copied {moved} local account(s))' if moved else ''}.")
    else:
        with _conn() as db:
            db.conn.executescript(_SQLITE_SCHEMA)
        print(f"[ACCOUNTS] DATABASE_URL not set: using local file {ACCOUNTS_DB_PATH}.")


def storage_label():
    return "Neon Postgres (survives restarts)" if USE_POSTGRES else "local file database/accounts.db"


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def _ip():
    return request.headers.get("X-Forwarded-For", request.remote_addr or "?").split(",")[0].strip()


def _throttled(key, limit=10, window=300):
    now = time.time()
    recent = [t for t in _ATTEMPTS.get(key, []) if now - t < window]
    _ATTEMPTS[key] = recent
    return len(recent) >= limit


def _fail(key):
    _ATTEMPTS.setdefault(key, []).append(time.time())


def _err(msg, code=400):
    return jsonify({"status": "error", "message": msg}), code


def _ts(v):
    if v is None:
        return None
    if isinstance(v, datetime.datetime):
        if v.tzinfo:
            v = v.astimezone(datetime.timezone.utc).replace(tzinfo=None)
        return v.strftime("%Y-%m-%d %H:%M:%S") + " UTC"
    return f"{v} UTC"


def _watchlist(db, account_id):
    return [r["symbol"] for r in db.all("SELECT symbol FROM account_watchlist WHERE account_id = ? ORDER BY added_at DESC", (account_id,))]


def _public(row, db):
    """The only shape an account ever leaves the server in - never the hash."""
    pref = db.one("SELECT theme, default_view FROM account_preferences WHERE account_id = ?", (row["account_id"],))
    return {
        "username": row["username"],
        "display_name": row["display_name"] or row["username"],
        "created_at": _ts(row["created_at"]),
        "last_login_at": _ts(row["last_login_at"]),
        "login_count": row["login_count"],
        "watchlist": _watchlist(db, row["account_id"]),
        "preferences": {"theme": pref["theme"] if pref else None, "default_view": pref["default_view"] if pref else None},
    }


def _get(db, account_id):
    return db.one("SELECT * FROM accounts WHERE account_id = ?", (account_id,))


def _by_username(db, username):
    return db.one("SELECT * FROM accounts WHERE lower(username) = lower(?)", (username,))


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("account_id"):
            return _err("Please sign in first.", 401)
        return view(*args, **kwargs)
    return wrapped


def _me(db):
    row = _get(db, session.get("account_id"))
    if not row:
        session.pop("account_id", None)
    return row


def _check_password_rules(pw):
    if len(pw) < MIN_PASSWORD:
        return f"Password must be at least {MIN_PASSWORD} characters."
    if len(pw) > 128:
        return "Password is too long."
    return None


# --------------------------------------------------------------------------
# Sign up / sign in / sign out
# --------------------------------------------------------------------------
@accounts_bp.route("/api/account/register", methods=["POST"])
def register():
    if _throttled(f"reg:{_ip()}", limit=15, window=3600):
        return _err("Too many sign-ups from this network. Try again later.", 429)
    d = request.get_json(silent=True) or {}
    username = (d.get("username") or "").strip()
    password = d.get("password") or ""
    display = (d.get("display_name") or "").strip()[:60] or None
    if not USERNAME_RE.match(username):
        return _err("Username must be 3-30 characters: letters, numbers, dot, dash or underscore.")
    rule = _check_password_rules(password)
    if rule:
        return _err(rule)
    try:
        with _conn() as db:
            if _by_username(db, username):
                return _err("That username is taken. Pick another.", 409)
            new_id = db.insert_account(username, display, generate_password_hash(password))
            row = _get(db, new_id)
            account = _public(row, db)
    except _UNIQUE_ERRORS:
        return _err("That username is taken. Pick another.", 409)
    _fail(f"reg:{_ip()}")
    session["account_id"] = new_id
    session.permanent = True
    return jsonify({"status": "success", "message": f"Welcome, {account['display_name']}.", "account": account})


@accounts_bp.route("/api/account/login", methods=["POST"])
def login():
    key = f"login:{_ip()}"
    if _throttled(key):
        return _err("Too many attempts. Wait five minutes and try again.", 429)
    d = request.get_json(silent=True) or {}
    username = (d.get("username") or "").strip()
    password = d.get("password") or ""
    with _conn() as db:
        row = _by_username(db, username)
        if not row or not check_password_hash(row["password_hash"], password):
            _fail(key)
            return _err("Wrong username or password.", 401)
        db.run("UPDATE accounts SET last_login_at = NOW, login_count = login_count + 1 WHERE account_id = ?", (row["account_id"],))
        row = _get(db, row["account_id"])
        account = _public(row, db)
    _ATTEMPTS.pop(key, None)
    session["account_id"] = row["account_id"]
    session.permanent = True
    return jsonify({"status": "success", "message": f"Signed in as {row['username']}.", "account": account})


@accounts_bp.route("/api/account/logout", methods=["POST"])
def logout():
    session.pop("account_id", None)
    return jsonify({"status": "success", "message": "Signed out."})


@accounts_bp.route("/api/account/me")
def me():
    if not session.get("account_id"):
        return jsonify({"signed_in": False})
    with _conn() as db:
        row = _me(db)
        if not row:
            return jsonify({"signed_in": False})
        return jsonify({"signed_in": True, "account": _public(row, db)})


# --------------------------------------------------------------------------
# Account settings (always the signed-in user's own row)
# --------------------------------------------------------------------------
@accounts_bp.route("/api/account/profile", methods=["POST"])
@login_required
def update_profile():
    d = request.get_json(silent=True) or {}
    try:
        with _conn() as db:
            row = _me(db)
            if not row:
                return _err("Please sign in first.", 401)
            new_username = (d.get("username") or row["username"]).strip()
            display = (d.get("display_name") or "").strip()[:60] or None
            if not USERNAME_RE.match(new_username):
                return _err("Username must be 3-30 characters: letters, numbers, dot, dash or underscore.")
            if new_username.lower() != row["username"].lower():
                if not check_password_hash(row["password_hash"], d.get("current_password") or ""):
                    return _err("Enter your current password to change your username.", 403)
                if _by_username(db, new_username):
                    return _err("That username is taken. Pick another.", 409)
            db.run("UPDATE accounts SET username = ?, display_name = ? WHERE account_id = ?", (new_username, display, row["account_id"]))
            account = _public(_get(db, row["account_id"]), db)
    except _UNIQUE_ERRORS:
        return _err("That username is taken. Pick another.", 409)
    return jsonify({"status": "success", "message": "Profile saved.", "account": account})


@accounts_bp.route("/api/account/password", methods=["POST"])
@login_required
def change_password():
    d = request.get_json(silent=True) or {}
    key = f"pw:{session.get('account_id')}"
    if _throttled(key):
        return _err("Too many attempts. Wait five minutes and try again.", 429)
    with _conn() as db:
        row = _me(db)
        if not row:
            return _err("Please sign in first.", 401)
        if not check_password_hash(row["password_hash"], d.get("current_password") or ""):
            _fail(key)
            return _err("Current password is wrong.", 403)
        new = d.get("new_password") or ""
        rule = _check_password_rules(new)
        if rule:
            return _err(rule)
        db.run("UPDATE accounts SET password_hash = ? WHERE account_id = ?", (generate_password_hash(new), row["account_id"]))
    return jsonify({"status": "success", "message": "Password changed."})


@accounts_bp.route("/api/account/preferences", methods=["POST"])
@login_required
def save_preferences():
    d = request.get_json(silent=True) or {}
    theme = d.get("theme") if d.get("theme") in ("light", "dark") else None
    view = d.get("default_view") if isinstance(d.get("default_view"), str) and re.match(r"^[a-z]{2,20}$", d.get("default_view")) else None
    with _conn() as db:
        db.run("""INSERT INTO account_preferences (account_id, theme, default_view) VALUES (?, ?, ?)
                  ON CONFLICT (account_id) DO UPDATE SET theme = excluded.theme, default_view = excluded.default_view""",
               (session["account_id"], theme, view))
    return jsonify({"status": "success", "message": "Preferences saved."})


@accounts_bp.route("/api/account/watchlist", methods=["POST"])
@login_required
def toggle_watchlist():
    d = request.get_json(silent=True) or {}
    symbol = (d.get("symbol") or "").strip().upper()
    if not re.match(r"^[A-Z0-9&_.-]{1,20}$", symbol):
        return _err("Unknown symbol.")
    aid = session["account_id"]
    with _conn() as db:
        exists = db.one("SELECT 1 AS x FROM account_watchlist WHERE account_id = ? AND symbol = ?", (aid, symbol))
        if exists:
            db.run("DELETE FROM account_watchlist WHERE account_id = ? AND symbol = ?", (aid, symbol))
        else:
            if db.one("SELECT COUNT(*) AS n FROM account_watchlist WHERE account_id = ?", (aid,))["n"] >= 200:
                return _err("Watchlist is full (200 companies).")
            db.run("INSERT INTO account_watchlist (account_id, symbol) VALUES (?, ?)", (aid, symbol))
        wl = _watchlist(db, aid)
    return jsonify({"status": "success", "watching": not exists, "watchlist": wl})


@accounts_bp.route("/api/account/delete", methods=["POST"])
@login_required
def delete_account():
    d = request.get_json(silent=True) or {}
    with _conn() as db:
        row = _me(db)
        if not row:
            return _err("Please sign in first.", 401)
        if not check_password_hash(row["password_hash"], d.get("current_password") or ""):
            return _err("Current password is wrong.", 403)
        db.run("DELETE FROM accounts WHERE account_id = ?", (row["account_id"],))
    session.pop("account_id", None)
    return jsonify({"status": "success", "message": "Your account and watchlist were deleted."})


@accounts_bp.route("/api/admin/accounts")
def admin_account_list():
    """Owner-only overview: usernames and activity. Never includes hashes."""
    if session.get("role") != "Admin":
        return _err("Owner access required.", 403)
    with _conn() as db:
        rows = db.all("""SELECT a.username, a.display_name, a.created_at, a.last_login_at, a.login_count,
                                (SELECT COUNT(*) FROM account_watchlist w WHERE w.account_id = a.account_id) AS watchlist_size
                         FROM accounts a ORDER BY a.created_at DESC""")
    for r in rows:
        r["created_at"], r["last_login_at"] = _ts(r["created_at"]), _ts(r["last_login_at"])
    return jsonify({"status": "success", "count": len(rows), "accounts": rows, "storage": storage_label()})


try:
    init_accounts_db()
except Exception as e:  # pragma: no cover - startup notice only
    print(f"[ACCOUNTS] init notice: {type(e).__name__}: {e}")
