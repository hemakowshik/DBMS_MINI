"""
AIIPO market-data persistence on Neon.

The app keeps using its SQLite market database (pages, reports and the crawler
are unchanged). Free hosts like Render wipe local files on every restart or
redeploy, so after each change (crawl, spreadsheet sync, new offering) we save
a gzip snapshot of that SQLite file into Neon Postgres, and on startup we
restore the newest snapshot before serving any page.

Only active when DATABASE_URL points at Postgres; otherwise every function is
a no-op and the local file is the only copy, exactly as before.

A small marker file (database/.market_snapshot, git-ignored) remembers which
snapshot the local file came from, so we can tell "local file is the stale
copy from GitHub" apart from "local file has changes Neon doesn't have yet".
"""
import gzip
import hashlib
import os
import shutil
import sqlite3
import tempfile
import threading

from . import config

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
ENABLED = DATABASE_URL.startswith(("postgres://", "postgresql://"))
KEEP_SNAPSHOTS = 5
MARKER_PATH = os.path.join(os.path.dirname(config.SQLITE_DB_PATH), ".market_snapshot")
_lock = threading.Lock()

_SCHEMA = """CREATE TABLE IF NOT EXISTS market_db_snapshots (
    snapshot_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    reason      TEXT,
    sha256      TEXT NOT NULL,
    size_bytes  INTEGER NOT NULL,
    data        BYTEA NOT NULL
)"""


def _connect():
    import psycopg
    return psycopg.connect(DATABASE_URL, connect_timeout=15)


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _read_marker():
    try:
        with open(MARKER_PATH, encoding="utf-8") as fh:
            return fh.read().strip() or None
    except OSError:
        return None


def _write_marker(sha):
    try:
        with open(MARKER_PATH, "w", encoding="utf-8") as fh:
            fh.write(sha)
    except OSError:
        pass


def _consistent_copy(src):
    """Copy the live SQLite file through the backup API so a half-written file is never uploaded."""
    fd, tmp = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    s = sqlite3.connect(src)
    d = sqlite3.connect(tmp)
    try:
        s.backup(d)
    finally:
        d.close()
        s.close()
    return tmp


def save_snapshot(reason="update"):
    """Upload the current market database to Neon. Safe to call often; skips identical copies."""
    if not ENABLED or not os.path.exists(config.SQLITE_DB_PATH):
        return False
    with _lock:
        tmp = None
        try:
            tmp = _consistent_copy(config.SQLITE_DB_PATH)
            with open(tmp, "rb") as fh:
                raw = fh.read()
            sha = hashlib.sha256(raw).hexdigest()
            with _connect() as conn:
                conn.execute(_SCHEMA)
                latest = conn.execute("SELECT sha256 FROM market_db_snapshots ORDER BY snapshot_id DESC LIMIT 1").fetchone()
                if latest and latest[0] == sha:
                    _write_marker(_sha(config.SQLITE_DB_PATH))
                    return False
                conn.execute("INSERT INTO market_db_snapshots (reason, sha256, size_bytes, data) VALUES (%s, %s, %s, %s)",
                             (reason, sha, len(raw), gzip.compress(raw, 6)))
                conn.execute("""DELETE FROM market_db_snapshots WHERE snapshot_id NOT IN
                                (SELECT snapshot_id FROM market_db_snapshots ORDER BY snapshot_id DESC LIMIT %s)""", (KEEP_SNAPSHOTS,))
            _write_marker(_sha(config.SQLITE_DB_PATH))
            print(f"[MARKET STORE] Saved market data to Neon ({reason}, {len(raw) // 1024} KB).")
            return True
        except Exception as e:
            print(f"[MARKET STORE] Could not save snapshot to Neon: {type(e).__name__}: {e}")
            return False
        finally:
            if tmp and os.path.exists(tmp):
                os.remove(tmp)


def save_snapshot_async(reason="update"):
    """Upload in the background so a crawl or sync response is not delayed."""
    if ENABLED:
        threading.Thread(target=save_snapshot, args=(reason,), daemon=True).start()


def restore_latest():
    """
    Called once at startup, before anything reads the database.
    - Local file unchanged since the snapshot it came from (or a fresh checkout): take Neon's newest copy.
    - Local file has changes Neon lacks (e.g. crawled while offline): upload it instead of overwriting it.
    Returns a short status string for the log.
    """
    if not ENABLED:
        return "disabled (no DATABASE_URL)"
    db = config.SQLITE_DB_PATH
    try:
        with _connect() as conn:
            conn.execute(_SCHEMA)
            row = conn.execute("SELECT snapshot_id, sha256, data, created_at FROM market_db_snapshots ORDER BY snapshot_id DESC LIMIT 1").fetchone()
    except Exception as e:
        return f"Neon unreachable, using local file ({type(e).__name__})"

    local_exists = os.path.exists(db) and os.path.getsize(db) > 0
    local_sha = _sha(db) if local_exists else None
    marker = _read_marker()

    if not row:
        if local_exists:
            save_snapshot("first upload")
            return "no snapshot in Neon yet: uploaded the local database"
        return "no snapshot in Neon and no local database"

    snap_id, snap_sha, blob, created = row
    raw = gzip.decompress(bytes(blob))
    if hashlib.sha256(raw).hexdigest() != snap_sha:
        return "latest Neon snapshot failed its checksum: kept the local file"

    if local_exists and marker and local_sha != marker:
        # The local file changed after its last sync (crawled without Neon). Keep it and publish it.
        save_snapshot("local changes at startup")
        return "local database had newer changes: uploaded it to Neon"

    if local_exists and local_sha == snap_sha:
        _write_marker(local_sha)
        return f"local database already matches snapshot #{snap_id}"

    os.makedirs(os.path.dirname(db), exist_ok=True)
    tmp = db + ".restore"
    with open(tmp, "wb") as fh:
        fh.write(raw)
    shutil.move(tmp, db)
    _write_marker(_sha(db))
    return f"restored snapshot #{snap_id} from {created:%Y-%m-%d %H:%M} UTC"


def status():
    """Small summary for the owner tools page."""
    if not ENABLED:
        return {"enabled": False}
    try:
        with _connect() as conn:
            conn.execute(_SCHEMA)
            rows = conn.execute("""SELECT snapshot_id, created_at, reason, size_bytes
                                   FROM market_db_snapshots ORDER BY snapshot_id DESC LIMIT %s""", (KEEP_SNAPSHOTS,)).fetchall()
        return {"enabled": True, "snapshots": [
            {"id": r[0], "saved_at": r[1].strftime("%Y-%m-%d %H:%M:%S UTC"), "reason": r[2], "size_kb": round(r[3] / 1024)} for r in rows]}
    except Exception as e:
        return {"enabled": True, "error": type(e).__name__}


# --------------------------------------------------------------------------
# Small key/value settings (auto-crawl switch etc.) that must survive restarts.
# Neon table app_settings when connected, else a local JSON file.
# --------------------------------------------------------------------------
_SETTINGS_SCHEMA = """CREATE TABLE IF NOT EXISTS app_settings (
    key        TEXT PRIMARY KEY,
    value      TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
)"""
_SETTINGS_FILE = os.path.join(os.path.dirname(config.SQLITE_DB_PATH), "app_settings.json")


def _local_settings():
    import json
    try:
        with open(_SETTINGS_FILE, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def get_settings(keys):
    """Return {key: value or None} for the given keys."""
    out = {k: None for k in keys}
    if ENABLED:
        try:
            with _connect() as conn:
                conn.execute(_SETTINGS_SCHEMA)
                for k, v in conn.execute("SELECT key, value FROM app_settings WHERE key = ANY(%s)", (list(keys),)).fetchall():
                    out[k] = v
            return out
        except Exception as e:
            print(f"[SETTINGS] Neon read notice: {type(e).__name__}")
    local = _local_settings()
    for k in keys:
        out[k] = local.get(k)
    return out


def set_settings(values):
    """Upsert {key: value} pairs."""
    if ENABLED:
        try:
            with _connect() as conn:
                conn.execute(_SETTINGS_SCHEMA)
                for k, v in values.items():
                    conn.execute("""INSERT INTO app_settings (key, value, updated_at) VALUES (%s, %s, now())
                                    ON CONFLICT (key) DO UPDATE SET value = excluded.value, updated_at = now()""", (k, None if v is None else str(v)))
            return True
        except Exception as e:
            print(f"[SETTINGS] Neon write notice: {type(e).__name__}")
    import json
    local = _local_settings()
    local.update({k: (None if v is None else str(v)) for k, v in values.items()})
    try:
        with open(_SETTINGS_FILE, "w", encoding="utf-8") as fh:
            json.dump(local, fh, indent=2)
        return True
    except OSError:
        return False
