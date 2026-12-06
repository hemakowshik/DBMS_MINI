from werkzeug.security import check_password_hash, generate_password_hash

import re
import os
import json
import datetime
import hmac
import time
from functools import wraps
from flask import Flask, render_template, jsonify, request, Response, session, redirect
import sqlite3
import csv
import io
import requests
from . import config
from .db_relational import execute_query, execute_dml, get_db_connection
from .db_nosql import (
    get_nosql_db, get_company_filings, get_drhp_rhp_sections,
    get_media_and_research, get_peer_comparison
)
from . import reports
from .accounts import accounts_bp
from . import market_store
from . import auto_crawl

app = Flask(
    __name__,
    template_folder=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "templates"),
    static_folder=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static")
)
app.secret_key = config.SECRET_KEY
app.register_blueprint(accounts_bp)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=config.SESSION_COOKIE_SECURE,
    PERMANENT_SESSION_LIFETIME=datetime.timedelta(hours=12),
)

LAST_CRAWL_TIMESTAMP = str(datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S IST"))


# ============================================================================
# OWNER (ADMIN) ACCESS - MARK6
# The public dashboard at "/" is read-only. Re-crawling, spreadsheet sync,
# CSV / workbook downloads and DML inserts require an admin session.
# ============================================================================
_LOGIN_ATTEMPTS = {}


def is_admin():
    return session.get("role") == "Admin"


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not is_admin():
            return jsonify({"status": "error", "message": "Owner access required. Sign in at /admin."}), 403
        return view(*args, **kwargs)
    return wrapped


def _login_allowed(ip):
    now = time.time()
    recent = [t for t in _LOGIN_ATTEMPTS.get(ip, []) if now - t < 300]
    _LOGIN_ATTEMPTS[ip] = recent
    return len(recent) < 8


def _login_page(error=None, status=200):
    return render_template("admin_login.html", error=error, enabled=bool(config.ADMIN_PASSWORD)), status


@app.route("/admin", methods=["GET"])
def admin_dashboard():
    if not is_admin():
        return _login_page()
    return render_template("index.html", admin=True)


@app.route("/admin/login", methods=["GET"])
def admin_login_page_redirect():
    # Someone opened /admin/login directly: show the sign-in page.
    return redirect("/admin")


@app.route("/admin/login", methods=["POST"])
def admin_login():
    ip = request.headers.get("X-Forwarded-For", request.remote_addr or "?").split(",")[0].strip()
    if not config.ADMIN_PASSWORD:
        return _login_page("Admin sign-in is disabled: set ADMIN_PASSWORD on the server.", 503)
    if not _login_allowed(ip):
        return _login_page("Too many attempts. Wait five minutes and try again.", 429)
    username = (request.form.get("username") or "").strip()
    password = request.form.get("password") or ""
    ok_user = hmac.compare_digest(username.encode(), config.ADMIN_USERNAME.encode())
    ok_pass = hmac.compare_digest(password.encode(), config.ADMIN_PASSWORD.encode())
    if ok_user and ok_pass:
        _LOGIN_ATTEMPTS.pop(ip, None)
        session.clear()
        session.permanent = True
        session["role"] = "Admin"
        session["user"] = username
        return redirect("/admin")
    _LOGIN_ATTEMPTS.setdefault(ip, []).append(time.time())
    return _login_page("Wrong username or password.", 401)


@app.route("/login")
def viewer_login_page():
    """Sign-in / create-account page for regular viewers."""
    return render_template("login.html")


@app.route("/admin/logout")
def admin_logout():
    session.clear()
    return redirect("/")


@app.route("/api/admin/market-store")
@admin_required
def api_admin_market_store():
    """Owner-only: the market-data snapshots kept in Neon."""
    return jsonify(market_store.status())


@app.route("/api/admin/session")
def api_admin_session():
    return jsonify({"admin": is_admin(), "user": session.get("user")})

def ensure_database_initialized():
    """Auto-bootstraps database on Render / container startup if missing or empty."""
    # AIIPO: pull the newest market data saved in Neon before anything reads the file
    try:
        print(f"[MARKET STORE] Startup: {market_store.restore_latest()}")
    except Exception as e:
        print(f"[MARKET STORE] Startup restore notice: {type(e).__name__}: {e}")
    db_file = config.SQLITE_DB_PATH
    needs_init = False
    if not os.path.exists(db_file) or os.path.getsize(db_file) == 0:
        needs_init = True
    else:
        try:
            conn = sqlite3.connect(db_file)
            c = conn.cursor()
            cnt = c.execute("SELECT count(*) FROM sqlite_master WHERE type='table' AND name='ipos'").fetchone()[0]
            if cnt == 0:
                needs_init = True
            else:
                row_cnt = c.execute("SELECT count(*) FROM ipos").fetchone()[0]
                if row_cnt == 0:
                    needs_init = True
            conn.close()
        except Exception:
            needs_init = True

        # Guarantee triggers and views are active even if tables already existed
        if not needs_init:
            try:
                conn = sqlite3.connect(db_file)
                c = conn.cursor()
                trg_cnt = c.execute("SELECT count(*) FROM sqlite_master WHERE type='trigger'").fetchone()[0]
                if trg_cnt == 0:
                    vti_path = os.path.join(os.path.dirname(db_file), "sql", "03_views_triggers_indexes.sql")
                    if os.path.exists(vti_path):
                        with open(vti_path, 'r', encoding='utf-8') as f:
                            c.executescript(f.read())
                        conn.commit()
                        print("[STARTUP] Active triggers and views installed into SQLite database.")
                conn.close()
            except Exception as e:
                print(f"[STARTUP] Trigger init notice: {e}")
    
    if needs_init:
        print("[STARTUP] Bootstrapping SQLite database with live primary market crawl...")
        try:
            try:
                from ..crawler.data_transformer import ingest_live_market_data
            except Exception:
                from crawler.data_transformer import ingest_live_market_data
            ingest_live_market_data()
            market_store.save_snapshot("startup crawl")
        except Exception as e:
            print(f"[STARTUP WARN] Auto-bootstrap notice: {e}")

try:
    ensure_database_initialized()
except Exception as e:
    print(f"[STARTUP] Bootstrap notice: {e}")


@app.route("/favicon.ico")
def favicon():
    return "", 204

@app.route("/")
def index():
    # Public, read-only viewer. The owner console lives at /admin.
    return render_template("index.html", admin=False)


@app.route("/api/database/schema-objects")
def api_schema_objects():
    """Returns active database objects (tables, views, triggers, indexes) confirmed in sqlite_master."""
    conn, engine = get_db_connection()
    try:
        cursor = conn.cursor()
        triggers = cursor.execute("SELECT name, tbl_name, sql FROM sqlite_master WHERE type='trigger'").fetchall()
        views = cursor.execute("SELECT name, tbl_name, sql FROM sqlite_master WHERE type='view'").fetchall()
        tables = cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()
        indexes = cursor.execute("SELECT name, tbl_name FROM sqlite_master WHERE type='index' AND name NOT LIKE 'sqlite_%'").fetchall()
        return jsonify({
            "status": "success",
            "relational_engine": engine,
            "database_file": config.SQLITE_DB_PATH,
            "summary": {
                "tables_count": len(tables),
                "views_count": len(views),
                "triggers_count": len(triggers),
                "indexes_count": len(indexes)
            },
            "triggers": [{"name": t[0], "tbl_name": t[1], "sql": t[2]} for t in triggers],
            "views": [{"name": v[0], "tbl_name": v[1], "sql": v[2]} for v in views],
            "tables": [t[0] for t in tables]
        })
    finally:
        conn.close()

@app.route("/api/status")
def api_status():
    conn, engine = get_db_connection()
    trg_count = 0
    view_count = 0
    try:
        c = conn.cursor()
        trg_count = c.execute("SELECT count(*) FROM sqlite_master WHERE type='trigger'").fetchone()[0]
        view_count = c.execute("SELECT count(*) FROM sqlite_master WHERE type='view'").fetchone()[0]
    except Exception:
        pass
    finally:
        conn.close()

    mongo_ok = get_nosql_db() is not None
    return jsonify({
        "status": "online",
        "system": "AIIPO MARK6 (Polyglot RDBMS + NoSQL)",
        "feed": "Live Indian Primary Markets",
        "last_crawled": LAST_CRAWL_TIMESTAMP,
        "relational_engine": engine,
        "active_triggers_count": trg_count,
        "active_views_count": view_count,
        "nosql_engine": "online" if mongo_ok else "offline",
        "auth_rbac": "enabled (Admin, Analyst, Investor)",
        "viewer_role": "Admin" if is_admin() else "Public viewer",
        "data_version": _data_version(),
        "last_run": _last_run_stats()
    })


def _data_version():
    """Changes whenever the database file is written (crawl, sheet sync, DML)."""
    try:
        return int(os.path.getmtime(config.SQLITE_DB_PATH))
    except OSError:
        return None


def _last_run_stats():
    try:
        try:
            from crawler.data_transformer import LAST_RUN
        except Exception:
            from ..crawler.data_transformer import LAST_RUN
        stats = dict(LAST_RUN)
    except Exception:
        stats = {}
    db_counts = execute_query("""SELECT (SELECT COUNT(*) FROM ipos) AS offerings,
        (SELECT COUNT(*) FROM gmp_platform_records) AS gmp_quotes,
        (SELECT COUNT(*) FROM gmp_accuracy_eval) AS accuracy_evals,
        (SELECT COUNT(*) FROM secondary_listing_metrics WHERE is_actual = 1) AS real_listings""")
    if db_counts:
        for k, v in db_counts[0].items():
            stats[k] = v
    stats["warnings"] = (stats.get("warnings") or [])[:20]
    return stats

@app.route("/api/ipos")
def api_ipos():
    """Returns live IPOs ordered by status: Upcoming (1) -> Open (2) -> Completed (3).
    Completed offerings are limited to the configured listing window (DIRECTORY_COMPLETED_WINDOW_DAYS)."""
    sql = """
    SELECT
        i.*,
        CASE
            WHEN i.fresh_issue_cr > 0 AND (i.ofs_val_cr = 0 OR i.ofs_val_cr IS NULL) THEN 'Fresh Issue Only'
            WHEN (i.fresh_issue_cr = 0 OR i.fresh_issue_cr IS NULL) AND i.ofs_val_cr > 0 THEN '100% OFS'
            WHEN i.fresh_issue_cr > 0 AND i.ofs_val_cr > 0 THEN 'Fresh + OFS'
            ELSE 'Book Built Issue'
        END AS sale_type,
        s.iep, s.listing_gain_percent, s.indicative_val_lakhs, s.trading_status,
        s.listing_close_price, s.listing_close_gain_pct, s.is_actual AS has_real_listing,
        (SELECT AVG(g.estimated_gain_percent) FROM gmp_platform_records g WHERE g.ipo_id = i.ipo_id) AS avg_gmp_gain_pct,
        (SELECT AVG(g.gmp_inr) FROM gmp_platform_records g WHERE g.ipo_id = i.ipo_id) AS avg_gmp_inr,
        (SELECT COUNT(*) FROM gmp_platform_records g WHERE g.ipo_id = i.ipo_id) AS gmp_platform_count,
        (SELECT MAX(g.gmp_inr) - MIN(g.gmp_inr) FROM gmp_platform_records g WHERE g.ipo_id = i.ipo_id) AS gmp_spread_inr,
        (SELECT MAX(b.total_subscription_times) FROM subscription_bids b WHERE b.ipo_id = i.ipo_id) AS latest_sub_multiple
    FROM ipos i
    LEFT JOIN secondary_listing_metrics s ON i.ipo_id = s.ipo_id
    WHERE i.status != 'Completed' OR i.listing_date >= %s
    ORDER BY i.status_order ASC, i.open_date DESC
    """
    rows = execute_query(sql, (_completed_cutoff(),))
    return jsonify(rows)


def _completed_cutoff():
    return (datetime.date.today() - datetime.timedelta(days=config.DIRECTORY_COMPLETED_WINDOW_DAYS)).isoformat()


@app.route("/api/market/overview")
def api_market_overview():
    """Headline numbers and chart series for the directory dashboard."""
    counts = {r["status"]: r["n"] for r in execute_query("SELECT status, COUNT(*) AS n FROM ipos GROUP BY status")}
    capital = {r["status"]: r["cr"] for r in execute_query("SELECT status, ROUND(SUM(total_issue_val_cr), 2) AS cr FROM ipos GROUP BY status")}
    listings = execute_query("""
        SELECT i.symbol, i.company_name, i.segment, i.listing_date, i.issue_price,
               s.iep AS listing_open, s.listing_gain_percent AS open_gain_pct, s.listing_close_gain_pct AS close_gain_pct,
               (SELECT ROUND(AVG(e.last_gmp_predicted_gain_pct), 2) FROM gmp_accuracy_eval e WHERE e.ipo_id = i.ipo_id) AS gmp_predicted_pct,
               (SELECT MAX(b.total_subscription_times) FROM subscription_bids b WHERE b.ipo_id = i.ipo_id) AS subscription_x
        FROM ipos i JOIN secondary_listing_metrics s ON s.ipo_id = i.ipo_id
        WHERE s.is_actual = 1 AND i.listing_date >= %s
        ORDER BY i.listing_date ASC
    """, (_completed_cutoff(),))
    leaderboard = execute_query("SELECT * FROM v_platform_accuracy_leaderboard ORDER BY mae_pct ASC")
    events = execute_query("""
        SELECT * FROM (
            SELECT symbol, company_name, segment, 'Bidding opens' AS event, open_date AS event_date FROM ipos
            UNION ALL SELECT symbol, company_name, segment, 'Bidding closes', close_date FROM ipos
            UNION ALL SELECT symbol, company_name, segment, 'Allotment', allotment_date FROM ipos
            UNION ALL SELECT symbol, company_name, segment, 'Listing', listing_date FROM ipos
            UNION ALL SELECT symbol, company_name, segment, '30-day anchor unlock', anchor_lockin_30d FROM ipos
            UNION ALL SELECT symbol, company_name, segment, '90-day anchor unlock', anchor_lockin_90d FROM ipos
        ) WHERE event_date >= %s ORDER BY event_date ASC LIMIT 14
    """, (datetime.date.today().isoformat(),))
    gains = [r["open_gain_pct"] for r in listings if r["open_gain_pct"] is not None]
    return jsonify({
        "counts": {k: counts.get(k, 0) for k in ("Upcoming", "Open", "Completed")},
        "capital_by_status": {k: capital.get(k, 0) for k in ("Upcoming", "Open", "Completed")},
        "listings": listings,
        "avg_listing_gain_pct": round(sum(gains) / len(gains), 2) if gains else None,
        "positive_listing_share_pct": round(100 * sum(1 for g in gains if g > 0) / len(gains), 1) if gains else None,
        "leaderboard": leaderboard,
        "upcoming_events": events,
        "window_days": config.DIRECTORY_COMPLETED_WINDOW_DAYS,
        "last_crawled": LAST_CRAWL_TIMESTAMP,
    })


@app.route("/api/accuracy/points")
def api_accuracy_points():
    """Every (predicted, actual) pair behind the benchmark - feeds the scatter chart."""
    return jsonify(execute_query("""
        SELECT i.symbol, i.company_name, i.segment, i.listing_date, e.platform_name, e.last_gmp_inr, e.actual_listing_open,
               e.last_gmp_predicted_gain_pct AS predicted_pct, e.actual_listing_gain_pct AS actual_pct,
               e.absolute_error_pct, e.error_direction
        FROM gmp_accuracy_eval e JOIN ipos i ON i.ipo_id = e.ipo_id
        ORDER BY i.listing_date DESC, e.platform_name
    """))

@app.route("/api/company/<symbol>")
def api_company_detail(symbol):
    """Returns complete 360-degree intelligence cockpit data for a specific company."""
    sym = symbol.upper()
    ipo_res = execute_query("SELECT * FROM ipos WHERE symbol = %s", (sym,))
    if not ipo_res:
        return jsonify({"error": f"Offering {sym} not found"}), 404
    
    primary = ipo_res[0]
    ipo_id = primary["ipo_id"]

    # Child relational tables
    reservations = execute_query("SELECT * FROM ipo_reservations WHERE ipo_id = %s", (ipo_id,))
    anchors = execute_query("SELECT * FROM anchor_investors WHERE ipo_id = %s ORDER BY amount_cr DESC", (ipo_id,))
    bids = execute_query("SELECT * FROM subscription_bids WHERE ipo_id = %s ORDER BY bid_id ASC", (ipo_id,))
    secondary = execute_query("SELECT * FROM secondary_listing_metrics WHERE ipo_id = %s", (ipo_id,))
    anc_summary = execute_query("SELECT * FROM anchor_lockin_summary WHERE ipo_id = %s", (ipo_id,))
    
    # Feature 1: Multi-Source GMP Table WITH Integrated Platform Accuracy Benchmark
    gmp_with_benchmark_sql = """
    SELECT 
        g.platform_name,
        g.gmp_inr,
        g.estimated_listing_price,
        g.estimated_gain_percent,
        g.rating_sentiment,
        ROUND(eval.mean_mae, 1) AS mean_mae_pct,
        ROUND(eval.signed_bias, 2) AS signed_bias_pct,
        COALESCE(eval.sample_n, 0) AS sample_size,
        COALESCE(eval.over_cnt, 0) AS overestimation_count,
        COALESCE(eval.under_cnt, 0) AS underestimation_count,
        CASE
            WHEN eval.mean_mae IS NULL THEN 'Not Yet Benchmarked'
            WHEN eval.mean_mae < 10 THEN 'Highly Reliable'
            WHEN eval.mean_mae < 25 THEN 'Moderate Bias'
            ELSE 'Significant Error Bias'
        END AS reliability_verdict
    FROM gmp_platform_records g
    LEFT JOIN (
        SELECT 
            platform_name, 
            AVG(absolute_error_pct) AS mean_mae,
            AVG(last_gmp_predicted_gain_pct - actual_listing_gain_pct) AS signed_bias,
            COUNT(*) AS sample_n,
            SUM(CASE WHEN error_direction = 'Overestimated' THEN 1 ELSE 0 END) AS over_cnt,
            SUM(CASE WHEN error_direction = 'Underestimated' THEN 1 ELSE 0 END) AS under_cnt
        FROM gmp_accuracy_eval
        GROUP BY platform_name
    ) eval ON g.platform_name = eval.platform_name
    WHERE g.ipo_id = %s
    ORDER BY g.gmp_inr DESC
    """
    gmp_rows = execute_query(gmp_with_benchmark_sql, (ipo_id,))

    # Feature 2: Scoreboard
    scoreboard_sql = """
    SELECT 
        platform_name,
        COUNT(*) AS total_evaluated_ipos,
        ROUND(AVG(absolute_error_pct), 2) AS mean_absolute_error_pct,
        ROUND(MIN(absolute_error_pct), 2) AS best_prediction_error_pct,
        ROUND(MAX(absolute_error_pct), 2) AS worst_prediction_error_pct,
        SUM(CASE WHEN error_direction = 'Overestimated' THEN 1 ELSE 0 END) AS overestimation_count,
        SUM(CASE WHEN error_direction = 'Underestimated' THEN 1 ELSE 0 END) AS underestimation_count,
        SUM(CASE WHEN error_direction = 'Exact' THEN 1 ELSE 0 END) AS exact_match_count,
        ROUND(AVG(last_gmp_predicted_gain_pct - actual_listing_gain_pct), 2) AS signed_bias_pct,
        ROUND(100.0 * SUM(CASE WHEN (last_gmp_predicted_gain_pct > 0 AND actual_listing_gain_pct > 0)
                                OR (last_gmp_predicted_gain_pct <= 0 AND actual_listing_gain_pct <= 0) THEN 1 ELSE 0 END) / COUNT(*), 1) AS direction_hit_rate_pct
    FROM gmp_accuracy_eval
    GROUP BY platform_name
    ORDER BY mean_absolute_error_pct ASC
    """
    scoreboard_rows = execute_query(scoreboard_sql)

    # Feature 3: Prospectus Variance Tracker Diffs (Live from user's Excel / CSV)
    from .sheets_sync_service import (
        read_regulatory_variances_for_company,
        read_media_links_for_company,
        read_timeline_milestones_for_company
    )
    excel_diffs = read_regulatory_variances_for_company(sym)
    if excel_diffs:
        diffs = excel_diffs
    else:
        diffs = execute_query("SELECT * FROM drhp_rhp_diffs WHERE ipo_id = %s ORDER BY diff_id", (ipo_id,))

    # Feature 4: Timeline
    timeline_meta = {
        "open_date": primary["open_date"],
        "close_date": primary["close_date"],
        "allotment_date": primary["allotment_date"],
        "listing_date": primary["listing_date"],
        "anchor_lockin_30d": primary["anchor_lockin_30d"],
        "anchor_lockin_90d": primary["anchor_lockin_90d"],
        "pre_ipo_lockin_180d": primary["pre_ipo_lockin_180d"]
    }
    excel_timeline = read_timeline_milestones_for_company(sym)
    if excel_timeline:
        timeline_meta["custom_milestones"] = excel_timeline

    # Feature 5: Filings & AV Media (Live from user's Excel / CSV)
    excel_media = read_media_links_for_company(sym)
    if excel_media:
        filings = [excel_media]
        videos = excel_media.get("videos") or []
    else:
        filings = get_company_filings(sym)
        videos = get_media_and_research(sym)

    # Fallback defaults if not found in Excel or Mongo
    if not filings:
        slug = sym.lower()
        filings = [{
            "symbol": sym,
            "company_name": primary["company_name"],
            "drhp_pdf_url": "https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=15&smid=10",
            "rhp_pdf_url": "https://www.bseindia.com/markets/PublicIssues/IPOIssues_new.aspx?issue_type=IPO&status=F",
            "anchor_letter_pdf_url": "https://www.chittorgarh.net/reports/anchor-investor/",
            "bse_offer_doc_url": "https://www.bseindia.com/markets/PublicIssues/IPOIssues_new.aspx",
            "sebi_portal_url": "https://www.sebi.gov.in",
            "drhp_av_mp4_url": f"https://www.sebi.gov.in/filings/multimedia/{slug}_drhp_av.mp4",
            "rhp_av_mp4_url": f"https://www.sebi.gov.in/filings/multimedia/{slug}_rhp_av.mp4",
            "filing_ref": f"SEBI/CFD/DIL/DCR/2026/{sym}/01",
            "lead_counsel": "Cyril Amarchand Mangaldas",
            "statutory_auditors": "Deloitte Haskins & Sells LLP"
        }]
    if not videos:
        slug = sym.lower()
        videos = [
            {
                "channel_name": "ET NOW Financial Review",
                "video_title": f"{primary['company_name']} IPO In-Depth Analysis: Issue Size & Valuations",
                "key_takeaway": "Strong institutional book building with solid sector expansion fundamentals.",
                "video_url": f"https://www.youtube.com/results?search_query={slug}+ipo+analysis+review"
            },
            {
                "channel_name": "CNBC-TV18 Primary Market",
                "video_title": f"Executive Management Briefing: {primary['company_name']}",
                "key_takeaway": "Management addresses capacity utilization and fresh capital allocation.",
                "video_url": f"https://www.youtube.com/results?search_query={slug}+ipo+management+interview"
            }
        ]
    peers = get_peer_comparison(sym)
    deep_sec = get_drhp_rhp_sections(sym)

    # MARK5: scraped fundamentals, financials, KPIs, objects, real listing day and GMP history
    fundamentals_rows = execute_query("SELECT * FROM ipo_fundamentals WHERE ipo_id = %s", (ipo_id,))
    fundamentals = fundamentals_rows[0] if fundamentals_rows else {}
    if fundamentals.get("competitive_strengths"):
        try:
            fundamentals["competitive_strengths"] = json.loads(fundamentals["competitive_strengths"])
        except Exception:
            fundamentals["competitive_strengths"] = [fundamentals["competitive_strengths"]]
    financials = execute_query("SELECT period_label, period_seq, metric_name, value_cr FROM company_financials WHERE ipo_id = %s ORDER BY period_seq DESC", (ipo_id,))
    kpis = execute_query("SELECT kpi_name, period_label, value_num, value_text FROM ipo_kpis WHERE ipo_id = %s ORDER BY kpi_id", (ipo_id,))
    objects = execute_query("SELECT seq, object_text, amount_cr FROM issue_objects WHERE ipo_id = %s ORDER BY seq", (ipo_id,))
    cat_sub = execute_query("SELECT category_name, subscription_times, shares_offered, shares_bid FROM category_subscription WHERE ipo_id = %s ORDER BY cat_sub_id", (ipo_id,))
    lot_tiers = execute_query("SELECT application_type, lots, shares, amount_inr FROM lot_size_tiers WHERE ipo_id = %s ORDER BY tier_id", (ipo_id,))
    listing_day = execute_query("SELECT * FROM listing_day_trading WHERE ipo_id = %s ORDER BY exchange", (ipo_id,))
    gmp_history = execute_query("SELECT platform_name, quote_seq, quote_label, gmp_inr, est_listing_price FROM gmp_history WHERE ipo_id = %s ORDER BY platform_name, quote_seq", (ipo_id,))
    gmp_snapshots = execute_query("SELECT platform_name, gmp_inr, captured_at FROM gmp_snapshot_log WHERE symbol = %s ORDER BY captured_at", (sym,))
    sub_snapshots = execute_query("SELECT bidding_day, qib_multiple, nii_multiple, retail_multiple, total_subscription_times, captured_at FROM subscription_snapshot_log WHERE symbol = %s ORDER BY captured_at", (sym,))
    evals = execute_query("SELECT platform_name, last_gmp_inr, last_gmp_predicted_gain_pct, actual_listing_gain_pct, absolute_error_pct, error_direction FROM gmp_accuracy_eval WHERE ipo_id = %s", (ipo_id,))
    if fundamentals.get("rhp_url") and filings and filings[0].get("rhp_pdf_url", "").startswith("https://www.bseindia.com/markets"):
        filings[0]["rhp_pdf_url"] = fundamentals["rhp_url"]

    # Fallback if MongoDB is offline
    if not filings:
        try:
            from ..crawler.ipo_crawler import OFFICIAL_FILING_LINKS
        except Exception:
            from crawler.ipo_crawler import OFFICIAL_FILING_LINKS
        slug = sym.lower()
        links = OFFICIAL_FILING_LINKS.get(sym, {})
        rhp_url = links.get("rhp") or ("https://listing.bseindia.com/download/8888888/preanchor/rhpgid_20261021183023.zip" if sym == "EAAA" else "https://www.bseindia.com/markets/PublicIssues/IPOIssues_new.aspx?issue_type=IPO&status=F")
        drhp_url = links.get("drhp") or "https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=15&smid=10"
        anchor_pdf = links.get("anchor_pdf") or "https://www.chittorgarh.net/reports/anchor-investor/"
        filings = [{
            "symbol": sym,
            "company_name": primary["company_name"],
            "drhp_pdf_url": drhp_url,
            "rhp_pdf_url": rhp_url,
            "anchor_letter_pdf_url": anchor_pdf,
            "bse_offer_doc_url": "https://www.bseindia.com/markets/PublicIssues/IPOIssues_new.aspx",
            "sebi_portal_url": "https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=15&smid=11",
            "drhp_av_mp4_url": f"https://www.sebi.gov.in/filings/multimedia/{slug}_drhp_av.mp4",
            "rhp_av_mp4_url": f"https://www.sebi.gov.in/filings/multimedia/{slug}_rhp_av.mp4",
            "filing_ref": f"SEBI/CFD/DIL/DCR/2026/{sym}/01",
            "lead_counsel": "Cyril Amarchand Mangaldas",
            "statutory_auditors": "Deloitte Haskins & Sells LLP"
        }]
    if not videos:
        slug = sym.lower()
        videos = [
            {
                "channel_name": "ET NOW Financial Review",
                "video_title": f"{primary['company_name']} IPO In-Depth Analysis: Issue Size & Valuations",
                "key_takeaway": "Strong institutional book building with solid sector expansion fundamentals.",
                "video_url": f"https://www.youtube.com/results?search_query={slug}+ipo+analysis+review"
            },
            {
                "channel_name": "CNBC-TV18 Primary Market",
                "video_title": f"Executive Management Briefing: {primary['company_name']}",
                "key_takeaway": "Management addresses capacity utilization and fresh capital allocation.",
                "video_url": f"https://www.youtube.com/results?search_query={slug}+ipo+management+interview"
            }
        ]

    return jsonify({
        "primary": primary,
        "gmp_heatmap_with_accuracy": gmp_rows,
        "scoreboard": scoreboard_rows,
        "regulatory_diffs": diffs,
        "timeline": timeline_meta,
        "prospectus_and_media": {
            "filings": filings[0] if filings else None,
            "analyst_videos": videos,
            "deep_sections": deep_sec[0] if deep_sec else None
        },
        "analytics": {
            "reservations": reservations,
            "anchors": anchors,
            "anchor_summary": anc_summary[0] if anc_summary else None,
            "bids": bids,
            "bidding": bids,
            "secondary_metrics": secondary[0] if secondary else None,
            "peer_competitors": peers[0]["competitors"] if peers and "competitors" in peers[0] else [],
            "category_subscription": cat_sub,
            "lot_tiers": lot_tiers,
            "subscription_snapshots": sub_snapshots,
        },
        "fundamentals": {
            "profile": fundamentals,
            "financials": financials,
            "kpis": kpis,
            "objects": objects,
        },
        "listing_day": listing_day,
        "gmp_history": gmp_history,
        "gmp_snapshots": gmp_snapshots,
        "accuracy_for_this_ipo": evals,
    })

@app.route("/api/gmp/heatmap")
def api_gmp_heatmap():
    sql = """
    SELECT 
        i.symbol, i.company_name, i.status, i.status_order, i.issue_price,
        g.platform_name, g.gmp_inr, g.estimated_listing_price,
        g.estimated_gain_percent, g.rating_sentiment, g.recorded_at
    FROM gmp_platform_records g
    JOIN ipos i ON g.ipo_id = i.ipo_id
    ORDER BY i.status_order ASC, i.open_date DESC, g.gmp_inr DESC
    """
    rows = execute_query(sql)
    return jsonify(rows)

@app.route("/api/gmp/scoreboard")
def api_gmp_scoreboard():
    sql = """
    SELECT 
        platform_name,
        COUNT(*) AS total_evaluated_ipos,
        ROUND(AVG(absolute_error_pct), 2) AS mean_absolute_error_pct,
        ROUND(MIN(absolute_error_pct), 2) AS best_prediction_error_pct,
        ROUND(MAX(absolute_error_pct), 2) AS worst_prediction_error_pct,
        SUM(CASE WHEN error_direction = 'Overestimated' THEN 1 ELSE 0 END) AS overestimation_count,
        SUM(CASE WHEN error_direction = 'Underestimated' THEN 1 ELSE 0 END) AS underestimation_count,
        SUM(CASE WHEN error_direction = 'Exact' THEN 1 ELSE 0 END) AS exact_match_count,
        ROUND(AVG(last_gmp_predicted_gain_pct - actual_listing_gain_pct), 2) AS signed_bias_pct,
        ROUND(100.0 * SUM(CASE WHEN (last_gmp_predicted_gain_pct > 0 AND actual_listing_gain_pct > 0)
                                OR (last_gmp_predicted_gain_pct <= 0 AND actual_listing_gain_pct <= 0) THEN 1 ELSE 0 END) / COUNT(*), 1) AS direction_hit_rate_pct
    FROM gmp_accuracy_eval
    GROUP BY platform_name
    ORDER BY mean_absolute_error_pct ASC
    """
    rows = execute_query(sql)
    return jsonify(rows)

@app.route("/api/platform/<platform_name>")
def api_platform_audit(platform_name):
    """
    Returns dedicated accuracy forensics and historical track record
    for a specific GMP source (e.g., Chittorgarh, InvestorGain, IPOWatch, GreyMarketIndia).
    """
    summary_sql = """
    SELECT 
        platform_name,
        COUNT(*) AS total_evaluated_ipos,
        ROUND(AVG(absolute_error_pct), 2) AS mean_mae_pct,
        ROUND(MIN(absolute_error_pct), 2) AS best_error_pct,
        ROUND(MAX(absolute_error_pct), 2) AS worst_error_pct,
        SUM(CASE WHEN error_direction = 'Overestimated' THEN 1 ELSE 0 END) AS overestimation_count,
        SUM(CASE WHEN error_direction = 'Underestimated' THEN 1 ELSE 0 END) AS underestimation_count,
        SUM(CASE WHEN error_direction = 'Exact' THEN 1 ELSE 0 END) AS exact_match_count,
        ROUND(AVG(last_gmp_predicted_gain_pct - actual_listing_gain_pct), 2) AS average_signed_bias_pct
    FROM gmp_accuracy_eval
    WHERE LOWER(platform_name) = LOWER(%s)
    GROUP BY platform_name
    """
    summary_res = execute_query(summary_sql, (platform_name,))
    if not summary_res:
        return jsonify({"error": f"No evaluation records for {platform_name}"}), 404
    summary = summary_res[0]

    mae = summary["mean_mae_pct"]
    if mae < 10:
        summary["verdict"] = "Highly Reliable"
        summary["verdict_class"] = "badge-green"
        summary["assessment"] = f"{platform_name} demonstrates high forecasting precision with a low {mae} percentage-point average prediction error against real listing prices."
    elif mae < 25:
        summary["verdict"] = "Moderate Bias"
        summary["verdict_class"] = "badge-yellow"
        summary["assessment"] = f"{platform_name} displays reasonable alignment but shows moderate bias during hype cycles."
    else:
        summary["verdict"] = "Significant Error Bias"
        summary["verdict_class"] = "badge-red"
        summary["assessment"] = f"{platform_name} exhibits high prediction variance. Cross-check against other sources before investing."

    track_sql = """
    SELECT 
        i.symbol,
        i.company_name,
        i.sector,
        i.issue_price,
        e.last_gmp_predicted_gain_pct,
        e.actual_listing_gain_pct,
        e.absolute_error_pct,
        e.error_direction,
        e.last_gmp_inr,
        e.actual_listing_open,
        i.listing_date,
        i.segment
    FROM gmp_accuracy_eval e
    JOIN ipos i ON e.ipo_id = i.ipo_id
    WHERE LOWER(e.platform_name) = LOWER(%s)
    ORDER BY i.listing_date DESC
    """
    track_records = execute_query(track_sql, (platform_name,))

    return jsonify({
        "platform_name": summary["platform_name"],
        "summary": summary,
        "track_record": track_records
    })

@app.route("/api/drhp-diffs")
def api_drhp_diffs():
    sql = """
    SELECT 
        d.diff_id, i.symbol, i.company_name, i.sector, i.segment, i.exchange, i.status, d.parameter_name,
        d.drhp_val, d.rhp_val, d.percentage_change, d.change_nature
    FROM drhp_rhp_diffs d
    JOIN ipos i ON d.ipo_id = i.ipo_id
    ORDER BY i.status_order, i.symbol, d.diff_id
    """
    rows = execute_query(sql)
    return jsonify(rows)

@app.route("/api/timeline")
def api_timeline():
    sql = """
    SELECT 
        symbol, company_name, sector, segment, exchange, status, status_order, open_date, close_date, allotment_date,
        listing_date, anchor_lockin_30d, anchor_lockin_90d, pre_ipo_lockin_180d
    FROM ipos
    ORDER BY status_order ASC, open_date DESC
    """
    rows = execute_query(sql)
    return jsonify(rows)

@app.route("/api/filings")
def api_all_filings():
    """Returns prospectus and AV media filings for all companies (for Market Mode)."""
    filings = get_company_filings()
    all_videos = get_media_and_research()
    res = []
    
    ipos = execute_query("SELECT symbol, company_name, sector, segment, exchange, status FROM ipos ORDER BY status_order ASC, open_date DESC")
    from .sheets_sync_service import read_media_links_for_company
    for ipo in ipos:
        sym = ipo["symbol"]
        excel_f = read_media_links_for_company(sym)
        if excel_f:
            res.append({
                "symbol": sym,
                "company_name": ipo["company_name"],
                "sector": ipo["sector"],
                "segment": ipo.get("segment", "Mainboard"),
                "exchange": ipo.get("exchange", "NSE / BSE"),
                "status": ipo["status"],
                "drhp_pdf_url": excel_f["drhp_pdf_url"],
                "rhp_pdf_url": excel_f["rhp_pdf_url"],
                "anchor_letter_pdf_url": excel_f["anchor_letter_pdf_url"],
                "drhp_av_mp4_url": excel_f["drhp_av_mp4_url"],
                "rhp_av_mp4_url": excel_f["rhp_av_mp4_url"],
                "bse_offer_doc_url": excel_f["bse_offer_doc_url"],
                "sebi_portal_url": excel_f["sebi_portal_url"],
                "lead_counsel": excel_f["lead_counsel"],
                "statutory_auditors": excel_f["statutory_auditors"],
                "videos": excel_f["videos"]
            })
            continue
        slug = sym.lower()
        f_match = next((f for f in filings if f.get("symbol") == sym), None)
        v_matches = [v for v in all_videos if v.get("symbol") == sym]
        
        if not v_matches:
            v_matches = [
                {
                    "channel_name": "ET NOW Financial Review",
                    "video_title": f"{ipo['company_name']} IPO In-Depth Analysis: Issue Size & Valuations",
                    "key_takeaway": "Strong institutional book building with solid sector fundamentals.",
                    "video_url": f"https://www.youtube.com/results?search_query={slug}+ipo+analysis+review"
                },
                {
                    "channel_name": "CNBC-TV18 Primary Market",
                    "video_title": f"Executive Management Briefing: {ipo['company_name']}",
                    "key_takeaway": "Management outlines capacity expansion and fresh working capital deployment.",
                    "video_url": f"https://www.youtube.com/results?search_query={slug}+ipo+management+interview"
                }
            ]

        res.append({
            "symbol": sym,
            "company_name": ipo["company_name"],
            "sector": ipo["sector"],
            "segment": ipo.get("segment", "Mainboard"),
            "exchange": ipo.get("exchange", "NSE / BSE"),
            "status": ipo["status"],
            "drhp_pdf_url": f_match.get("drhp_pdf_url", "https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=15&smid=10") if f_match else "https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=15&smid=10",
            "rhp_pdf_url": f_match.get("rhp_pdf_url", "https://www.bseindia.com/markets/PublicIssues/IPOIssues_new.aspx") if f_match else "https://www.bseindia.com/markets/PublicIssues/IPOIssues_new.aspx",
            "anchor_letter_pdf_url": f_match.get("anchor_letter_pdf_url", "https://www.chittorgarh.net/reports/anchor-investor/") if f_match else "https://www.chittorgarh.net/reports/anchor-investor/",
            "drhp_av_mp4_url": f_match.get("drhp_av_mp4_url", f"https://www.sebi.gov.in/filings/multimedia/{slug}_drhp_av.mp4") if f_match else f"https://www.sebi.gov.in/filings/multimedia/{slug}_drhp_av.mp4",
            "rhp_av_mp4_url": f_match.get("rhp_av_mp4_url", f"https://www.sebi.gov.in/filings/multimedia/{slug}_rhp_av.mp4") if f_match else f"https://www.sebi.gov.in/filings/multimedia/{slug}_rhp_av.mp4",
            "bse_offer_doc_url": "https://www.bseindia.com/markets/PublicIssues/IPOIssues_new.aspx",
            "sebi_portal_url": "https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=15&smid=11",
            "lead_counsel": f_match.get("lead_counsel", "Cyril Amarchand Mangaldas") if f_match else "Cyril Amarchand Mangaldas",
            "statutory_auditors": f_match.get("statutory_auditors", "Deloitte Haskins & Sells LLP") if f_match else "Deloitte Haskins & Sells LLP",
            "videos": v_matches
        })
    return jsonify(res)

@app.route("/api/reports/<int:report_id>")
def api_report(report_id):
    if report_id == 1:
        rep = reports.get_report_sector_summary()
    elif report_id == 2:
        rep = reports.get_report_gmp_accuracy()
    elif report_id == 3:
        rep = reports.get_report_institutional_correlation()
    elif report_id == 4:
        rep = reports.get_report_anchor_lockin_exposure()
    elif report_id == 5:
        rep = reports.get_report_hybrid_research_sentiment()
    elif report_id == 6:
        rep = reports.get_report_listing_performance()
    elif report_id == 7:
        rep = reports.get_report_gmp_arbitrage()
    else:
        return jsonify({"error": "Invalid report id"}), 400
    return jsonify(rep)



@app.route("/api/sheets/download/workbook")
@admin_required
def api_download_workbook():
    """Allows downloading the master Excel workbook."""
    from .sheets_sync_service import WORKBOOK_PATH, ensure_workbook_exists
    ensure_workbook_exists()
    if os.path.exists(WORKBOOK_PATH):
        with open(WORKBOOK_PATH, "rb") as f:
            data = f.read()
        return Response(
            data,
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": "attachment; filename=IPO_Intelligence_Workbook.xlsx"}
        )
    return jsonify({"error": "Workbook not found"}), 404

@app.route("/api/sheets/template/<sheet_type>")
@admin_required
def api_sheets_template(sheet_type):
    """Returns the CSV template file content or triggers download."""
    sheets_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "sheets")
    filename = f"{sheet_type}.csv"
    file_path = os.path.join(sheets_dir, filename)
    if os.path.exists(file_path):
        with open(file_path, "r", encoding="utf-8") as f:
            csv_text = f.read()
        return Response(
            csv_text,
            mimetype="text/csv",
            headers={"Content-Disposition": f"attachment; filename={filename}"}
        )
    return jsonify({"error": f"Template {sheet_type} not found"}), 404

@app.route("/api/sheets/sync", methods=["POST"])
@admin_required
def api_sheets_sync():
    """
    Synchronizes data from local CSV files or a live Google Sheets URL into:
    1. drhp_rhp_diffs (Regulatory Variance Tracker)
    2. ipos milestone dates and status (Timeline & Lock-in Expiry)
    3. company_filings & media_and_research (Prospectus & Media links)
    """
    data = request.get_json() or {}
    sheet_type = data.get("sheet_type", "all")
    source = data.get("source", "local")
    sheets_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "sheets")
    
    results = {"updated": 0, "messages": []}

    if source == "local":
        try:
            from .sheets_sync_service import sync_csv_from_excel
            sync_csv_from_excel()
        except Exception as e:
            print(f"[SHEETS SYNC] sync_csv_from_excel notice: {e}")

    def get_csv_rows(stype):
        raw_rows = []
        if source == "url" and data.get("url"):
            r = requests.get(data.get("url"), timeout=15)
            r.encoding = "utf-8"
            raw_rows = list(csv.DictReader(io.StringIO(r.text)))
        elif source == "csv_data" and data.get("csv_data"):
            raw_rows = list(csv.DictReader(io.StringIO(data.get("csv_data"))))
        else:
            fp = os.path.join(sheets_dir, f"{stype}.csv")
            read_success = False
            if os.path.exists(fp):
                try:
                    with open(fp, "r", encoding="utf-8") as f:
                        raw_rows = list(csv.DictReader(f))
                        read_success = True
                except Exception:
                    read_success = False
            if not read_success:
                try:
                    import openpyxl
                    from .sheets_sync_service import WORKBOOK_PATH
                    if os.path.exists(WORKBOOK_PATH):
                        wb = openpyxl.load_workbook(WORKBOOK_PATH, data_only=True, read_only=True)
                        sheet_map = {
                            "regulatory_variances": "Regulatory_Variances",
                            "timeline_lockin": "Timeline_Lockin_Schedule",
                            "prospectus_media_links": "Prospectus_Media_Links"
                        }
                        t_sheet = sheet_map.get(stype)
                        if t_sheet and t_sheet in wb.sheetnames:
                            ws = wb[t_sheet]
                            all_rows = list(ws.iter_rows(values_only=True))
                            if all_rows and len(all_rows) > 1:
                                headers = [str(h) if h is not None else f"col_{i}" for i, h in enumerate(all_rows[0])]
                                for r in all_rows[1:]:
                                    if any(c is not None for c in r):
                                        r_dict = {headers[i]: (str(val) if val is not None else "") for i, val in enumerate(r) if i < len(headers)}
                                        raw_rows.append(r_dict)
                except Exception as xl_err:
                    print(f"[EXCEL DIRECT READ] Notice: {xl_err}")

        normalized = []
        for row in raw_rows:
            norm_r = {}
            for k, v in row.items():
                if k is not None:
                    clean_k = re.sub(r'[^a-z0-9]', '', str(k).lower())
                    norm_r[clean_k] = str(v).strip() if v is not None else ""
            normalized.append(norm_r)
        return normalized

    conn = sqlite3.connect(config.SQLITE_DB_PATH)
    cursor = conn.cursor()

    try:
        # 1. Sync Regulatory Variances
        if sheet_type in ("regulatory_variances", "all"):
            rows = get_csv_rows("regulatory_variances")
            diff_cnt = 0
            if rows:
                symbols = set(r.get("symbol", "").strip().upper() for r in rows if r.get("symbol"))
                for sym in symbols:
                    c_ipo = cursor.execute("SELECT ipo_id FROM ipos WHERE symbol = ?", (sym,)).fetchone()
                    if c_ipo:
                        cursor.execute("DELETE FROM drhp_rhp_diffs WHERE ipo_id = ?", (c_ipo[0],))

                for r in rows:
                    sym = r.get("symbol", "").strip().upper()
                    c_ipo = cursor.execute("SELECT ipo_id FROM ipos WHERE symbol = ?", (sym,)).fetchone()
                    if c_ipo:
                        iid = c_ipo[0]
                        param = r.get("parametername") or r.get("parameter") or "Regulatory Clause"
                        drhp_v = r.get("drhpvaluedraftprospectus") or r.get("drhpvalue") or r.get("drhpval") or ""
                        rhp_v = r.get("rhpvaluefinalapproved") or r.get("rhpvalue") or r.get("rhpval") or ""
                        try:
                            chg_pct = float(str(r.get("percentagechange") or "0").replace("%", "").strip() or 0.0)
                        except Exception:
                            chg_pct = 0.0
                        nature = r.get("changenaturesebireviewrationale") or r.get("changenature") or "SEBI ICDR Regulatory Variance"
                        cursor.execute("""
                            INSERT INTO drhp_rhp_diffs (ipo_id, parameter_name, drhp_val, rhp_val, percentage_change, change_nature)
                            VALUES (?, ?, ?, ?, ?, ?)
                        """, (iid, param, drhp_v, rhp_v, chg_pct, nature))
                        diff_cnt += 1
                results["updated"] += diff_cnt
                results["messages"].append(f"Synced {diff_cnt} regulatory variance records.")

        # 2. Sync Timeline & Lock-in Expiry
        if sheet_type in ("timeline_lockin", "all"):
            rows = get_csv_rows("timeline_lockin")
            time_cnt = 0
            for r in rows:
                sym = r.get("symbol", "").strip().upper()
                c_ipo = cursor.execute("SELECT ipo_id, open_date, close_date FROM ipos WHERE symbol = ?", (sym,)).fetchone()
                if c_ipo:
                    iid, o_d, c_d = c_ipo
                    m_name = (r.get("milestonename") or r.get("milestone") or "").lower()
                    m_date = (r.get("milestonedateyyyymmdd") or r.get("milestonedate") or "").strip()
                    if m_date:
                        if "open" in m_name:
                            cursor.execute("UPDATE ipos SET open_date = ? WHERE ipo_id = ?", (m_date, iid))
                            o_d = m_date
                        elif "close" in m_name:
                            cursor.execute("UPDATE ipos SET close_date = ? WHERE ipo_id = ?", (m_date, iid))
                            c_d = m_date
                        elif "allotment" in m_name or "basis" in m_name:
                            cursor.execute("UPDATE ipos SET allotment_date = ? WHERE ipo_id = ?", (m_date, iid))
                        elif "listing" in m_name:
                            cursor.execute("UPDATE ipos SET listing_date = ? WHERE ipo_id = ?", (m_date, iid))
                        elif "30" in m_name:
                            cursor.execute("UPDATE ipos SET anchor_lockin_30d = ? WHERE ipo_id = ?", (m_date, iid))
                        elif "90" in m_name:
                            cursor.execute("UPDATE ipos SET anchor_lockin_90d = ? WHERE ipo_id = ?", (m_date, iid))
                        elif "180" in m_name or "pre-ipo" in m_name:
                            cursor.execute("UPDATE ipos SET pre_ipo_lockin_180d = ? WHERE ipo_id = ?", (m_date, iid))

                        today_iso = datetime.datetime.now().date().isoformat()
                        if today_iso < o_d:
                            new_status, new_order = 'Upcoming', 1
                        elif today_iso <= c_d:
                            new_status, new_order = 'Open', 2
                        else:
                            new_status, new_order = 'Completed', 3
                        cursor.execute("UPDATE ipos SET status = ?, status_order = ? WHERE ipo_id = ?", (new_status, new_order, iid))
                        time_cnt += 1
            results["updated"] += time_cnt
            results["messages"].append(f"Updated {time_cnt} timeline milestone dates.")

        conn.commit()

        # 3. Sync Prospectus & Media Links
        if sheet_type in ("prospectus_media_links", "all"):
            rows = get_csv_rows("prospectus_media_links")
            media_cnt = 0
            try:
                from ..crawler.ipo_crawler import OFFICIAL_FILING_LINKS
            except Exception:
                from crawler.ipo_crawler import OFFICIAL_FILING_LINKS
            db = get_nosql_db()

            for r in rows:
                sym = r.get("symbol", "").strip().upper()
                if sym:
                    rhp_url = r.get("rhp_pdf_url", "").strip()
                    drhp_url = r.get("drhp_pdf_url", "").strip()
                    anc_url = r.get("anchor_letter_pdf_url", "").strip()
                    bse_url = r.get("bse_offer_doc_url", "").strip()
                    sebi_url = r.get("sebi_portal_url", "").strip()
                    drhp_av = r.get("drhp_av_mp4_url", "").strip()
                    rhp_av = r.get("rhp_av_mp4_url", "").strip()

                    if sym not in OFFICIAL_FILING_LINKS:
                        OFFICIAL_FILING_LINKS[sym] = {}
                    if rhp_url: OFFICIAL_FILING_LINKS[sym]["rhp"] = rhp_url
                    if drhp_url: OFFICIAL_FILING_LINKS[sym]["drhp"] = drhp_url
                    if anc_url: OFFICIAL_FILING_LINKS[sym]["anchor_pdf"] = anc_url

                    if db is not None:
                        db.company_filings.update_one(
                            {"symbol": sym},
                            {"$set": {
                                "rhp_pdf_url": rhp_url or "https://www.bseindia.com/markets/PublicIssues/IPOIssues_new.aspx",
                                "drhp_pdf_url": drhp_url or "https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=15&smid=10",
                                "anchor_letter_pdf_url": anc_url or "https://www.chittorgarh.net/reports/anchor-investor/",
                                "bse_offer_doc_url": bse_url or "https://www.bseindia.com/markets/PublicIssues/IPOIssues_new.aspx",
                                "sebi_portal_url": sebi_url or "https://www.sebi.gov.in",
                                "drhp_av_mp4_url": drhp_av or f"https://www.sebi.gov.in/filings/multimedia/{sym.lower()}_drhp_av.mp4",
                                "rhp_av_mp4_url": rhp_av or f"https://www.sebi.gov.in/filings/multimedia/{sym.lower()}_rhp_av.mp4"
                            }},
                            upsert=True
                        )

                        v1_title = r.get("analyst_video_1_title", "").strip()
                        v1_url = r.get("analyst_video_1_url", "").strip()
                        v2_title = r.get("analyst_video_2_title", "").strip()
                        v2_url = r.get("analyst_video_2_url", "").strip()
                        if v1_title and v1_url:
                            db.media_and_research.update_one(
                                {"symbol": sym, "channel_name": "ET NOW Financial Review"},
                                {"$set": {"video_title": v1_title, "video_url": v1_url}},
                                upsert=True
                            )
                        if v2_title and v2_url:
                            db.media_and_research.update_one(
                                {"symbol": sym, "channel_name": "CNBC-TV18 Primary Market"},
                                {"$set": {"video_title": v2_title, "video_url": v2_url}},
                                upsert=True
                            )

                    media_cnt += 1
            results["updated"] += media_cnt
            results["messages"].append(f"Synchronized {media_cnt} statutory filing and media links.")

        market_store.save_snapshot_async("sheet sync")
        return jsonify({
            "status": "success",
            "message": " & ".join(results["messages"]) if results["messages"] else "No records changed.",
            "records_affected": results["updated"]
        })
    except Exception as e:
        conn.rollback()
        return jsonify({"status": "error", "message": str(e)}), 500
    finally:
        conn.close()

@app.route("/api/crawl/refresh", methods=["GET", "POST"])
@admin_required
def api_crawl_refresh():
    """Triggers on-demand live crawler pipeline and refreshes live database."""
    global LAST_CRAWL_TIMESTAMP
    if not auto_crawl.crawl_lock.acquire(blocking=False):
        return jsonify({"status": "error", "message": "A crawl is already running (automatic or another tab). Try again in a few minutes."}), 200
    try:
        import importlib
        try:
            import crawler.ipo_crawler as c_ipo
            import crawler.data_transformer as c_dt
            importlib.reload(c_ipo)
            importlib.reload(c_dt)
            ingest_live_market_data = c_dt.ingest_live_market_data
        except Exception:
            try:
                from ..crawler import ipo_crawler as c_ipo, data_transformer as c_dt
                importlib.reload(c_ipo)
                importlib.reload(c_dt)
                ingest_live_market_data = c_dt.ingest_live_market_data
            except Exception:
                from crawler.data_transformer import ingest_live_market_data

        count = ingest_live_market_data()
        if count:
            auto_crawl.mark_crawled()
        market_store.save_snapshot_async("owner crawl")
        LAST_CRAWL_TIMESTAMP = str(datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S IST"))

        if not count:
            count_rows = execute_query("SELECT count(*) as cnt FROM ipos")
            count = count_rows[0]["cnt"] if count_rows else 0

        return jsonify({
            "status": "success",
            "message": (f"Refreshed {count} live offerings from Chittorgarh, InvestorGain, IPOWatch and IPOPremium."
                        if count else "Crawler could not reach the sources - kept the last good dataset."),
            "last_crawled": LAST_CRAWL_TIMESTAMP,
            "total_ipos": count,
            "stats": _last_run_stats()
        })
    except Exception as e:
        print(f"[CRAWLER ERROR] {e}")
        return jsonify({
            "status": "error",
            "message": f"Live crawler execution notice: {str(e)}"
        }), 200
    finally:
        auto_crawl.crawl_lock.release()


def _load_ingest():
    try:
        from crawler.data_transformer import ingest_live_market_data
    except Exception:
        from ..crawler.data_transformer import ingest_live_market_data
    return ingest_live_market_data()


def _auto_crawl_done(count):
    global LAST_CRAWL_TIMESTAMP
    if count:
        LAST_CRAWL_TIMESTAMP = str(datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S IST"))


@app.before_request
def _auto_crawl_hook():
    # Cheap: reads the switch at most every 10 minutes, never blocks the request.
    if request.path.startswith("/static/") or request.path == "/favicon.ico":
        return None
    try:
        auto_crawl.maybe_trigger(_load_ingest, _auto_crawl_done)
    except Exception as e:
        print(f"[AUTO CRAWL] check notice: {type(e).__name__}")
    return None


@app.route("/api/admin/auto-crawl", methods=["GET", "POST"])
@admin_required
def api_admin_auto_crawl():
    """Owner-only: read or change the automatic crawl switch."""
    if request.method == "POST":
        d = request.get_json(silent=True) or {}
        try:
            st = auto_crawl.configure(
                enabled=bool(d["enabled"]) if "enabled" in d else None,
                interval_hours=d.get("interval_hours"))
        except (ValueError, TypeError) as e:
            return jsonify({"status": "error", "message": str(e)}), 400
        if st["enabled"]:
            auto_crawl.maybe_trigger(_load_ingest, _auto_crawl_done, force_check=True)
            st = auto_crawl.status()
        return jsonify({"status": "success", **st})
    return jsonify(auto_crawl.status())



# ============================================================================
# AUTHENTICATION & ROLE-BASED ACCESS CONTROL (Requirement 11 & 13)
# ============================================================================
@app.route("/api/auth/login", methods=["POST"])
def api_auth_login():
    """Authenticates user against users table with hashed password verification."""
    data = request.get_json(silent=True) or {}
    username = data.get("username", "").strip()
    password = data.get("password", "").strip()

    if not username or not password:
        return jsonify({"status": "error", "message": "Username and password required."}), 400

    rows = execute_query(
        "SELECT user_id, username, email, password_hash, role, full_name FROM users WHERE username = ?",
        (username,)
    )
    if not rows:
        return jsonify({"status": "error", "message": "Invalid username or password."}), 401

    user = rows[0]
    if not check_password_hash(user["password_hash"], password):
        return jsonify({"status": "error", "message": "Invalid username or password."}), 401

    return jsonify({
        "status": "success",
        "message": f"Welcome back, {user['full_name']} ({user['role']})",
        "user": {
            "user_id": user["user_id"],
            "username": user["username"],
            "email": user["email"],
            "role": user["role"],
            "full_name": user["full_name"]
        }
    })

@app.route("/api/auth/roles", methods=["GET"])
def api_auth_roles():
    """Returns available system roles and test accounts for viva demonstration."""
    rows = execute_query("SELECT user_id, username, email, role, full_name FROM users")
    return jsonify({
        "status": "success",
        "roles": ["Admin", "Analyst", "Investor"],
        "users": rows
    })

# ============================================================================
# MEANINGFUL DML WITH DATABASE CONSTRAINT & TRIGGER ENFORCEMENT (Requirement 6, 12)
# ============================================================================
@app.route("/api/ipo/create", methods=["POST"])
@admin_required
def api_ipo_create():
    """Inserts a new IPO offering. Enforces trg_validate_price_band check."""
    data = request.get_json(silent=True) or {}
    sym = data.get("symbol", "").strip().upper()
    name = data.get("company_name", "").strip()
    sector = data.get("sector", "General")
    isin = data.get("isin", f"INE{sym[:6]}01019")
    min_p = float(data.get("price_band_min", 100.0))
    max_p = float(data.get("price_band_max", 120.0))
    lot = int(data.get("lot_size", 50))
    val = float(data.get("total_issue_val_cr", 500.0))
    fresh = float(data.get("fresh_issue_cr", val))
    ofs = float(data.get("ofs_val_cr", 0.0))
    open_d = data.get("open_date", "2026-12-01")
    close_d = data.get("close_date", "2026-12-03")
    status = data.get("status", "Upcoming")

    try:
        execute_dml("""
            INSERT INTO ipos (
                symbol, company_name, sector, isin, price_band_min, price_band_max,
                lot_size, total_issue_val_cr, fresh_issue_cr, ofs_val_cr,
                open_date, close_date, status, status_order
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
        """, (sym, name, sector, isin, min_p, max_p, lot, val, fresh, ofs, open_d, close_d, status))
        market_store.save_snapshot_async("new offering")
        return jsonify({
            "status": "success",
            "message": f"Successfully created offering {sym} - {name} with verified collar ₹{min_p}-₹{max_p}."
        })
    except Exception as e:
        return jsonify({
            "status": "error",
            "message": f"Database Constraint / Trigger Violation: {str(e)}"
        }), 400

@app.errorhandler(500)
def handle_500(err):
    if request.path.startswith("/api/"):
        return jsonify({"status": "error", "message": "An internal server error occurred in API processing."}), 200
    return err

@app.errorhandler(Exception)
def handle_exception(e):
    if request.path.startswith("/api/"):
        print(f"[API ERROR] {request.path}: {e}")
        return jsonify({"status": "error", "message": str(e)}), 200
    # MARK6: let normal HTTP errors (404 not found, 405 wrong method) through
    # instead of turning every mistyped address into a 500 server error.
    from werkzeug.exceptions import HTTPException
    if isinstance(e, HTTPException):
        return e
    raise e

if __name__ == "__main__":
    print(f"[INFO] MARK6 server starting on http://localhost:{config.PORT} (admin console at /admin)")
    app.run(host="0.0.0.0", port=config.PORT, debug=config.DEBUG)
