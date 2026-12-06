"""
AIIPO automatic crawl, with an owner On/Off switch (default OFF).

Free hosts sleep when nobody visits, so a clock-based scheduler can't be
relied on. Instead, when the switch is ON and the data is older than the
chosen interval, the next request to the site starts one crawl in a
background thread. Nobody waits for it; open dashboards pick up the new data
through their normal live refresh.

Settings live in Neon (app_settings) so the switch survives restarts.
"""
import datetime
import threading
import time

from . import market_store

KEY_ENABLED = "auto_crawl_enabled"
KEY_INTERVAL = "auto_crawl_interval_hours"
KEY_LAST = "last_crawl_at"          # ISO UTC time of the last successful crawl (any kind)
KEY_LAST_AUTO = "last_auto_crawl_at"
KEY_LAST_RESULT = "last_auto_crawl_result"
ALLOWED_INTERVALS = (6, 12, 24, 48, 72)
DEFAULT_INTERVAL = 24
CHECK_EVERY_SECONDS = 600           # look at the settings at most every 10 minutes

crawl_lock = threading.Lock()       # one crawl at a time (owner or automatic)
_last_check = 0.0


def _now():
    return datetime.datetime.now(datetime.timezone.utc)


def _parse(ts):
    try:
        return datetime.datetime.fromisoformat(ts) if ts else None
    except ValueError:
        return None


def mark_crawled():
    """Call after any successful crawl."""
    market_store.set_settings({KEY_LAST: _now().isoformat(timespec="seconds")})


def status():
    s = market_store.get_settings([KEY_ENABLED, KEY_INTERVAL, KEY_LAST, KEY_LAST_AUTO, KEY_LAST_RESULT])
    enabled = s[KEY_ENABLED] == "on"
    try:
        interval = int(s[KEY_INTERVAL] or DEFAULT_INTERVAL)
    except ValueError:
        interval = DEFAULT_INTERVAL
    last = _parse(s[KEY_LAST])
    due_at = (last + datetime.timedelta(hours=interval)) if last else None
    fmt = lambda d: d.strftime("%Y-%m-%d %H:%M UTC") if d else None
    return {
        "enabled": enabled,
        "interval_hours": interval,
        "allowed_intervals": list(ALLOWED_INTERVALS),
        "last_crawl_at": fmt(last),
        "next_due_at": fmt(due_at) if enabled else None,
        "due_now": bool(enabled and (last is None or _now() >= due_at)),
        "running": crawl_lock.locked(),
        "last_auto_crawl_at": fmt(_parse(s[KEY_LAST_AUTO])),
        "last_auto_result": s[KEY_LAST_RESULT],
        "persisted_in": "Neon" if market_store.ENABLED else "local file",
    }


def configure(enabled=None, interval_hours=None):
    values = {}
    if enabled is not None:
        values[KEY_ENABLED] = "on" if enabled else "off"
    if interval_hours is not None:
        if int(interval_hours) not in ALLOWED_INTERVALS:
            raise ValueError(f"Interval must be one of {ALLOWED_INTERVALS} hours.")
        values[KEY_INTERVAL] = int(interval_hours)
    if values:
        market_store.set_settings(values)
    return status()


def _run(ingest, on_done):
    try:
        count = ingest()
        if count:
            mark_crawled()
            market_store.save_snapshot("auto crawl")
            result = f"ok: {count} offerings"
        else:
            result = "sources unreachable: kept previous data"
        on_done(count)
    except Exception as e:
        result = f"error: {type(e).__name__}"
        print(f"[AUTO CRAWL] {result}: {e}")
    finally:
        market_store.set_settings({KEY_LAST_AUTO: _now().isoformat(timespec="seconds"), KEY_LAST_RESULT: result})
        crawl_lock.release()
        print(f"[AUTO CRAWL] finished ({result}).")


def maybe_trigger(ingest, on_done=lambda count: None, force_check=False):
    """Cheap to call on every request: checks settings at most every 10 minutes."""
    global _last_check
    now = time.time()
    if not force_check and now - _last_check < CHECK_EVERY_SECONDS:
        return False
    _last_check = now
    try:
        st = status()
    except Exception:
        return False
    if not st["due_now"] or not crawl_lock.acquire(blocking=False):
        return False
    print("[AUTO CRAWL] Data is due for a refresh: starting a background crawl.")
    threading.Thread(target=_run, args=(ingest, on_done), daemon=True).start()
    return True
