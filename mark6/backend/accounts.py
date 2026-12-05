"""
MARK6 viewer accounts.

Anyone can create an account with a username and password (no phone or email
verification). Accounts live in their own SQLite file, database/accounts.db,
on the machine that runs the server. That file is git-ignored, so it is never
pushed to GitHub and is never rebuilt by the crawler.

Passwords are stored only as salted scrypt hashes (werkzeug). No endpoint ever
returns a password or a hash, and every account endpoint acts only on the
signed-in user's own row, so no user can read or change another user's data.
"""
import os
import re
import sqlite3
import time
from contextlib import contextmanager
from functools import wraps

from flask import Blueprint, jsonify, request, session
from werkzeug.security import generate_password_hash, check_password_hash

from . import config

ACCOUNTS_DB_PATH = os.environ.get("ACCOUNTS_DB_PATH", os.path.join(config.BASE_DIR, "database", "accounts.db"))
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,30}$")
MIN_PASSWORD = 8

accounts_bp = Blueprint("accounts", __name__)
_ATTEMPTS = {}


@contextmanager
def _conn():
    """Open, commit on success, roll back on error, always close."""
    os.makedirs(os.path.dirname(ACCOUNTS_DB_PATH), exist_ok=True)
    conn = sqlite3.connect(ACCOUNTS_DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_accounts_db():
    with _conn() as c:
        c.executescript("""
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
        """)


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


def _public(row, c):
    """The only shape an account ever leaves the server in - never the hash."""
    wl = [r["symbol"] for r in c.execute("SELECT symbol FROM account_watchlist WHERE account_id=? ORDER BY added_at DESC", (row["account_id"],))]
    pref = c.execute("SELECT theme, default_view FROM account_preferences WHERE account_id=?", (row["account_id"],)).fetchone()
    return {
        "username": row["username"],
        "display_name": row["display_name"] or row["username"],
        "created_at": row["created_at"],
        "last_login_at": row["last_login_at"],
        "login_count": row["login_count"],
        "watchlist": wl,
        "preferences": {"theme": pref["theme"] if pref else None, "default_view": pref["default_view"] if pref else None},
    }


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("account_id"):
            return _err("Please sign in first.", 401)
        return view(*args, **kwargs)
    return wrapped


def _me(c):
    row = c.execute("SELECT * FROM accounts WHERE account_id=?", (session.get("account_id"),)).fetchone()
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
    with _conn() as c:
        try:
            cur = c.execute("INSERT INTO accounts (username, display_name, password_hash, last_login_at, login_count) VALUES (?,?,?,datetime('now'),1)",
                            (username, display, generate_password_hash(password)))
        except sqlite3.IntegrityError:
            return _err("That username is taken. Pick another.", 409)
        _fail(f"reg:{_ip()}")
        session["account_id"] = cur.lastrowid
        session.permanent = True
        row = c.execute("SELECT * FROM accounts WHERE account_id=?", (cur.lastrowid,)).fetchone()
        return jsonify({"status": "success", "message": f"Welcome, {row['display_name'] or row['username']}.", "account": _public(row, c)})


@accounts_bp.route("/api/account/login", methods=["POST"])
def login():
    key = f"login:{_ip()}"
    if _throttled(key):
        return _err("Too many attempts. Wait five minutes and try again.", 429)
    d = request.get_json(silent=True) or {}
    username = (d.get("username") or "").strip()
    password = d.get("password") or ""
    with _conn() as c:
        row = c.execute("SELECT * FROM accounts WHERE username=?", (username,)).fetchone()
        if not row or not check_password_hash(row["password_hash"], password):
            _fail(key)
            return _err("Wrong username or password.", 401)
        c.execute("UPDATE accounts SET last_login_at=datetime('now'), login_count=login_count+1 WHERE account_id=?", (row["account_id"],))
        row = c.execute("SELECT * FROM accounts WHERE account_id=?", (row["account_id"],)).fetchone()
        _ATTEMPTS.pop(key, None)
        session["account_id"] = row["account_id"]
        session.permanent = True
        return jsonify({"status": "success", "message": f"Signed in as {row['username']}.", "account": _public(row, c)})


@accounts_bp.route("/api/account/logout", methods=["POST"])
def logout():
    session.pop("account_id", None)
    return jsonify({"status": "success", "message": "Signed out."})


@accounts_bp.route("/api/account/me")
def me():
    if not session.get("account_id"):
        return jsonify({"signed_in": False})
    with _conn() as c:
        row = _me(c)
        if not row:
            return jsonify({"signed_in": False})
        return jsonify({"signed_in": True, "account": _public(row, c)})


# --------------------------------------------------------------------------
# Account settings (always the signed-in user's own row)
# --------------------------------------------------------------------------
@accounts_bp.route("/api/account/profile", methods=["POST"])
@login_required
def update_profile():
    d = request.get_json(silent=True) or {}
    with _conn() as c:
        row = _me(c)
        if not row:
            return _err("Please sign in first.", 401)
        new_username = (d.get("username") or row["username"]).strip()
        display = (d.get("display_name") or "").strip()[:60] or None
        if not USERNAME_RE.match(new_username):
            return _err("Username must be 3-30 characters: letters, numbers, dot, dash or underscore.")
        if new_username.lower() != row["username"].lower():
            if not check_password_hash(row["password_hash"], d.get("current_password") or ""):
                return _err("Enter your current password to change your username.", 403)
        try:
            c.execute("UPDATE accounts SET username=?, display_name=? WHERE account_id=?", (new_username, display, row["account_id"]))
        except sqlite3.IntegrityError:
            return _err("That username is taken. Pick another.", 409)
        row = _me(c)
        return jsonify({"status": "success", "message": "Profile saved.", "account": _public(row, c)})


@accounts_bp.route("/api/account/password", methods=["POST"])
@login_required
def change_password():
    d = request.get_json(silent=True) or {}
    key = f"pw:{session.get('account_id')}"
    if _throttled(key):
        return _err("Too many attempts. Wait five minutes and try again.", 429)
    with _conn() as c:
        row = _me(c)
        if not row:
            return _err("Please sign in first.", 401)
        if not check_password_hash(row["password_hash"], d.get("current_password") or ""):
            _fail(key)
            return _err("Current password is wrong.", 403)
        new = d.get("new_password") or ""
        rule = _check_password_rules(new)
        if rule:
            return _err(rule)
        c.execute("UPDATE accounts SET password_hash=? WHERE account_id=?", (generate_password_hash(new), row["account_id"]))
        return jsonify({"status": "success", "message": "Password changed."})


@accounts_bp.route("/api/account/preferences", methods=["POST"])
@login_required
def save_preferences():
    d = request.get_json(silent=True) or {}
    theme = d.get("theme") if d.get("theme") in ("light", "dark") else None
    view = d.get("default_view") if isinstance(d.get("default_view"), str) and re.match(r"^[a-z]{2,20}$", d.get("default_view")) else None
    with _conn() as c:
        c.execute("""INSERT INTO account_preferences (account_id, theme, default_view) VALUES (?,?,?)
                     ON CONFLICT(account_id) DO UPDATE SET theme=excluded.theme, default_view=excluded.default_view""",
                  (session["account_id"], theme, view))
        return jsonify({"status": "success", "message": "Preferences saved."})


@accounts_bp.route("/api/account/watchlist", methods=["POST"])
@login_required
def toggle_watchlist():
    d = request.get_json(silent=True) or {}
    symbol = (d.get("symbol") or "").strip().upper()
    if not re.match(r"^[A-Z0-9&_.-]{1,20}$", symbol):
        return _err("Unknown symbol.")
    with _conn() as c:
        exists = c.execute("SELECT 1 FROM account_watchlist WHERE account_id=? AND symbol=?", (session["account_id"], symbol)).fetchone()
        if exists:
            c.execute("DELETE FROM account_watchlist WHERE account_id=? AND symbol=?", (session["account_id"], symbol))
        else:
            if c.execute("SELECT COUNT(*) FROM account_watchlist WHERE account_id=?", (session["account_id"],)).fetchone()[0] >= 200:
                return _err("Watchlist is full (200 companies).")
            c.execute("INSERT INTO account_watchlist (account_id, symbol) VALUES (?,?)", (session["account_id"], symbol))
        wl = [r["symbol"] for r in c.execute("SELECT symbol FROM account_watchlist WHERE account_id=? ORDER BY added_at DESC", (session["account_id"],))]
        return jsonify({"status": "success", "watching": not exists, "watchlist": wl})


@accounts_bp.route("/api/account/delete", methods=["POST"])
@login_required
def delete_account():
    d = request.get_json(silent=True) or {}
    with _conn() as c:
        row = _me(c)
        if not row:
            return _err("Please sign in first.", 401)
        if not check_password_hash(row["password_hash"], d.get("current_password") or ""):
            return _err("Current password is wrong.", 403)
        c.execute("DELETE FROM accounts WHERE account_id=?", (row["account_id"],))
    session.pop("account_id", None)
    return jsonify({"status": "success", "message": "Your account and watchlist were deleted."})


@accounts_bp.route("/api/admin/accounts")
def admin_account_list():
    """Owner-only overview: usernames and activity. Never includes hashes."""
    if session.get("role") != "Admin":
        return _err("Owner access required.", 403)
    with _conn() as c:
        rows = c.execute("""SELECT a.username, a.display_name, a.created_at, a.last_login_at, a.login_count,
                                   (SELECT COUNT(*) FROM account_watchlist w WHERE w.account_id = a.account_id) AS watchlist_size
                            FROM accounts a ORDER BY a.created_at DESC""").fetchall()
        return jsonify({"status": "success", "count": len(rows), "accounts": [dict(r) for r in rows],
                        "storage": "database/accounts.db on the server machine (git-ignored)"})


try:
    init_accounts_db()
except Exception as e:  # pragma: no cover - startup notice only
    print(f"[ACCOUNTS] init notice: {e}")
