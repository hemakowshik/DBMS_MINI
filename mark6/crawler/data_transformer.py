"""
Data Transformer & Pipeline Ingestion Engine (MARK5)
Normalises live scraped IPO data into the relational SQLite schema
(BCNF tables + views + triggers) and the MongoDB document lake.

Safety: the crawl runs FIRST. The database is only rebuilt when the crawl
returns offerings, so a network outage never wipes the last good dataset.
"""

import os
import sys
import json
import sqlite3
import datetime

import pymongo

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from backend import config  # noqa: E402
from .ipo_crawler import get_comprehensive_real_market_catalog, OFFICIAL_FILING_LINKS, CRAWL_LOG  # noqa: E402

DB_PATH = config.SQLITE_DB_PATH
SCHEMA_PATH = config.SCHEMA_PATH
MONGO_URI = config.MONGO_URI
MONGO_DB_NAME = config.MONGO_DB_NAME

LAST_RUN = {"offerings": 0, "gmp_quotes": 0, "accuracy_evals": 0, "real_listings": 0, "warnings": []}


def init_live_db(conn):
    with open(SCHEMA_PATH, 'r', encoding='utf-8') as f:
        conn.executescript(f.read())
    conn.commit()
    print("[PIPELINE] Relational SQLite schema initialised (tables, views, indexes, triggers).")


def get_mongo_db():
    try:
        client = pymongo.MongoClient(MONGO_URI, serverSelectionTimeoutMS=1500)
        client.admin.command('ping')
        return client[MONGO_DB_NAME]
    except Exception:
        return None


def _sentiment(gain_pct):
    if gain_pct >= 25:
        return "Strong Bullish"
    if gain_pct > 0:
        return "Moderate Bullish"
    if gain_pct == 0:
        return "Neutral"
    return "Bearish"


def _insert_offering(cur, item, eval_records):
    fresh_val = item.get("fresh_issue_cr") or 0.0
    ofs_val = item.get("ofs_val_cr") or 0.0
    cur.execute("""
        INSERT INTO ipos (
            symbol, company_name, sector, isin, price_band_min, price_band_max,
            lot_size, total_issue_val_cr, fresh_issue_cr, ofs_val_cr,
            open_date, close_date, allotment_date, listing_date,
            status, status_order, registrar_name, brlm_lead_manager,
            exchange, segment, face_value, issue_price, bse_code,
            anchor_lockin_30d, anchor_lockin_90d, pre_ipo_lockin_180d,
            refund_date, demat_credit_date, nse_symbol, issue_type, chittorgarh_id, chittorgarh_slug
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
    """, (
        item["symbol"], item["company_name"], item["sector"], item["isin"],
        item["price_band_min"], item["price_band_max"], item["lot_size"],
        item["total_issue_val_cr"], fresh_val, ofs_val,
        item["open_date"], item["close_date"], item.get("allotment_date"), item.get("listing_date"),
        item["status"], item["status_order"], item.get("registrar_name"), item.get("brlm_lead_manager"),
        item.get("exchange", "NSE / BSE"), item.get("segment", "Mainboard"), item.get("face_value", 10.0),
        item.get("issue_price"), item.get("bse_code"),
        item.get("anchor_lockin_30d"), item.get("anchor_lockin_90d"), item.get("pre_ipo_lockin_180d"),
        item.get("refund_date"), item.get("demat_credit_date"), item.get("nse_symbol"), item.get("issue_type"),
        item.get("chittorgarh_id"), item.get("slug"),
    ))
    ipo_id = cur.lastrowid
    issue_price = item.get("issue_price") or item["price_band_max"]

    for q in item.get("quotas", []):
        cur.execute("""INSERT INTO ipo_reservations (ipo_id, category_name, quota_percent, shares_reserved, min_investment_inr, parent_category)
                       VALUES (?,?,?,?,?,?)""", (ipo_id, q["category"], q["quota"], q["shares"], q["min_inv"], q.get("parent")))

    for a in item.get("anchors", []):
        cur.execute("""INSERT INTO anchor_investors (ipo_id, investor_name, investor_category, shares_allocated, amount_cr, lockin_period_days, lockin_expiry_date)
                       VALUES (?,?,?,?,?,?,?)""", (ipo_id, a["name"], a["cat"], a["shares"], a["amt"], a["days"], a["date"] or item["close_date"]))

    s = item.get("anchor_summary")
    if s:
        cur.execute("""INSERT INTO anchor_lockin_summary (ipo_id, lead_text, bid_date, anchor_price, qib_allotment_pct, shares_locked_30d, shares_locked_90d)
                       VALUES (?,?,?,?,?,?,?)""", (ipo_id, s.get("lead_text"), s.get("bid_date"), s.get("anchor_price"),
                                                    s.get("qib_allotment_pct"), s.get("shares_locked_30d"), s.get("shares_locked_90d")))

    for b in item.get("bids", []):
        cur.execute("""INSERT INTO subscription_bids (ipo_id, day_number, qib_multiple, nii_multiple, retail_multiple, total_subscription_times, is_reconstructed)
                       VALUES (?,?,?,?,?,?,?)""", (ipo_id, b["day"], b["qib"], b["nii"], b["retail"], b["total"], b.get("reconstructed", 0)))

    for c in item.get("category_subscription", []):
        cur.execute("""INSERT INTO category_subscription (ipo_id, category_name, subscription_times, shares_offered, shares_bid)
                       VALUES (?,?,?,?,?)""", (ipo_id, c["category"], c["times"], c.get("offered"), c.get("bid")))

    for t in item.get("lot_tiers", []):
        cur.execute("INSERT INTO lot_size_tiers (ipo_id, application_type, lots, shares, amount_inr) VALUES (?,?,?,?,?)",
                    (ipo_id, t["application_type"], t["lots"], t["shares"], t["amount_inr"]))

    for f in item.get("financials", []):
        cur.execute("""INSERT OR IGNORE INTO company_financials (ipo_id, period_label, period_seq, metric_name, value_cr)
                       VALUES (?,?,?,?,?)""", (ipo_id, f["period"], f["seq"], f["metric"], f["value"]))

    for k in item.get("kpis", []):
        cur.execute("INSERT INTO ipo_kpis (ipo_id, kpi_name, period_label, value_num, value_text) VALUES (?,?,?,?,?)",
                    (ipo_id, k["kpi"], k["period"], k["value_num"], k["value_text"]))

    for o in item.get("objects_list", []):
        cur.execute("INSERT INTO issue_objects (ipo_id, seq, object_text, amount_cr) VALUES (?,?,?,?)",
                    (ipo_id, o["seq"], o["text"], o["amount"]))

    for tr in item.get("listing_trades", []):
        cur.execute("""INSERT INTO listing_day_trading (ipo_id, exchange, issue_price, open_price, low_price, high_price, last_trade_price)
                       VALUES (?,?,?,?,?,?,?)""", (ipo_id, tr["exchange"], tr.get("issue_price"), tr.get("open_price"),
                                                    tr.get("low_price"), tr.get("high_price"), tr.get("last_trade_price")))

    v, h, r, ct = item.get("valuation", {}), item.get("promoter_holding", {}), item.get("recommendations", {}), item.get("contacts", {})
    cur.execute("""
        INSERT INTO ipo_fundamentals (ipo_id, about_text, competitive_strengths, promoters, eps_pre, eps_post, pe_pre, pe_post,
            mcap_pre_cr, mcap_post_cr, promoter_holding_pre_pct, promoter_holding_post_pct, total_applications, subscription_as_of,
            brokers_subscribe, brokers_may_apply, brokers_neutral, brokers_avoid,
            members_subscribe, members_may_apply, members_neutral, members_avoid,
            company_phone, company_email, company_website, rhp_url, drhp_url)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
    """, (ipo_id, "\n\n".join(item.get("about") or []), json.dumps(item.get("strengths") or []), item.get("promoters"),
          v.get("eps_pre"), v.get("eps_post"), v.get("pe_pre"), v.get("pe_post"), v.get("mcap_pre_cr"), v.get("mcap_post_cr"),
          h.get("pre"), h.get("post"), item.get("total_applications"), item.get("subscription_as_of"),
          r.get("brokers_subscribe", 0), r.get("brokers_may_apply", 0), r.get("brokers_neutral", 0), r.get("brokers_avoid", 0),
          r.get("members_subscribe", 0), r.get("members_may_apply", 0), r.get("members_neutral", 0), r.get("members_avoid", 0),
          ct.get("phone"), ct.get("email"), ct.get("website"), item.get("rhp_url"), item.get("drhp_url")))

    # Secondary listing metrics: REAL exchange prices where the IPO has listed
    listing = item.get("listing")
    if listing and item["status"] == "Completed":
        cur.execute("""INSERT INTO secondary_listing_metrics (ipo_id, iep, listing_gain_percent, indicative_val_lakhs, total_shares_traded,
                         trading_status, listing_close_price, listing_close_gain_pct, day_high, day_low, is_actual)
                       VALUES (?,?,?,?,?,?,?,?,?,?,1)""",
                    (ipo_id, listing["open"], listing["open_gain_pct"], 0, 0, f"Listed ({listing['exchange']})",
                     listing.get("close"), listing.get("close_gain_pct"), listing.get("high"), listing.get("low")))
    else:
        trading_status = "Listing Awaited" if item["status"] == "Completed" else ("Active Bidding" if item["status"] == "Open" else "Discovery Pending")
        cur.execute("""INSERT INTO secondary_listing_metrics (ipo_id, iep, listing_gain_percent, indicative_val_lakhs, total_shares_traded, trading_status, is_actual)
                       VALUES (?,?,?,?,?,?,0)""", (ipo_id, issue_price, 0.0, 0, 0, trading_status))

    # Multi-source GMP: only quotes platforms actually published
    for platform, gmp_val in (item.get("gmp_sources") or {}).items():
        est_price = round(issue_price + gmp_val, 2)
        est_gain = round(gmp_val / issue_price * 100, 2) if issue_price else 0.0
        cur.execute("""INSERT INTO gmp_platform_records (ipo_id, platform_name, gmp_inr, estimated_listing_price, estimated_gain_percent, rating_sentiment)
                       VALUES (?,?,?,?,?,?)""", (ipo_id, platform, gmp_val, est_price, est_gain, _sentiment(est_gain)))
        cur.execute("INSERT INTO gmp_snapshot_log (symbol, platform_name, gmp_inr) VALUES (?,?,?)", (item["symbol"], platform, gmp_val))
        if listing and item["status"] == "Completed":
            actual = listing["open_gain_pct"]
            abs_err = round(abs(est_gain - actual), 2)
            if abs_err <= config.GMP_EXACT_TOLERANCE_PP:
                direction = "Exact"
            else:
                direction = "Overestimated" if est_gain > actual else "Underestimated"
            eval_records.append((ipo_id, platform, est_gain, actual, abs_err, direction, gmp_val, listing["open"]))

    # MARK6: GMP boards drop an IPO soon after it lists, so a platform that quoted it
    # during bidding can be missing from today's crawl. Fall back to that platform's
    # last quote in the persistent snapshot log (captured on or before listing day)
    # so it stays in the accuracy benchmark instead of silently disappearing.
    if listing and item["status"] == "Completed" and issue_price:
        live_platforms = set((item.get("gmp_sources") or {}).keys())
        for platform in ("InvestorGain", "IPOWatch", "IPOPremium"):
            if platform in live_platforms:
                continue
            # Prefer the latest quote captured on/before listing day; otherwise the first
            # quote logged after it (boards keep showing the frozen pre-listing GMP).
            ld = item.get("listing_date")
            row = cur.execute("""SELECT gmp_inr FROM gmp_snapshot_log
                                 WHERE symbol = ? AND platform_name = ? AND ? IS NOT NULL AND date(captured_at) <= ?
                                 ORDER BY snap_id DESC LIMIT 1""", (item["symbol"], platform, ld, ld)).fetchone()
            if not row:
                row = cur.execute("""SELECT gmp_inr FROM gmp_snapshot_log
                                     WHERE symbol = ? AND platform_name = ?
                                     ORDER BY snap_id ASC LIMIT 1""", (item["symbol"], platform)).fetchone()
            if not row:
                continue
            gmp_val = float(row[0])
            est_gain = round(gmp_val / issue_price * 100, 2)
            actual = listing["open_gain_pct"]
            abs_err = round(abs(est_gain - actual), 2)
            if abs_err <= config.GMP_EXACT_TOLERANCE_PP:
                direction = "Exact"
            else:
                direction = "Overestimated" if est_gain > actual else "Underestimated"
            eval_records.append((ipo_id, platform, est_gain, actual, abs_err, direction, gmp_val, listing["open"]))

    for seq, pt in enumerate(item.get("gmp_history") or []):
        cur.execute("""INSERT INTO gmp_history (ipo_id, platform_name, quote_seq, quote_label, gmp_inr, est_listing_price)
                       VALUES (?,?,?,?,?,?)""", (ipo_id, "InvestorGain", seq, pt["label"], pt["gmp"], pt.get("est_listing_price")))

    # Persistent subscription snapshot for live books (builds real day-wise curves across crawls)
    if item["status"] == "Open" and item.get("bids"):
        last = item["bids"][-1]
        cur.execute("""INSERT INTO subscription_snapshot_log (symbol, bidding_day, qib_multiple, nii_multiple, retail_multiple, total_subscription_times)
                       VALUES (?,?,?,?,?,?)""", (item["symbol"], item.get("bidding_stage") or 1, last["qib"], last["nii"], last["retail"], last["total"]))

    # Regulatory variance tracker defaults (CSV / Google Sheets sync overrides these per symbol)
    total = item['total_issue_val_cr'] or 0
    pmin, pmax = item['price_band_min'] or 0, item['price_band_max'] or 0
    diffs = [
        ("Offer for Sale (OFS) Divestment", "Draft SEBI filing", f"₹{ofs_val:,.2f} Cr finalised in RHP",
         round(ofs_val / total * 100, 1) if total else 0.0, "Selling-shareholder component of the final issue"),
        ("Issue Price Discovery Band", f"₹{pmin:g}", f"₹{pmax:g}",
         round((pmax - pmin) / pmin * 100, 1) if pmin else 0.0, "Book-building collar finalised by lead managers"),
        ("Anchor Institutional Carve-Out", "Up to 60% of QIB (ICDR)",
         (item.get("anchor_summary") or {}).get("qib_allotment_pct") or "60% of QIB", 0.0,
         "Institutional allocation locked under the 30d / 90d schedule"),
    ]
    for param, d_v, r_v, pct, nature in diffs:
        cur.execute("""INSERT INTO drhp_rhp_diffs (ipo_id, parameter_name, drhp_val, rhp_val, percentage_change, change_nature)
                       VALUES (?,?,?,?,?,?)""", (ipo_id, param, d_v, r_v, pct, nature))
    return ipo_id


def ingest_live_market_data():
    offerings = get_comprehensive_real_market_catalog()
    if not offerings:
        LAST_RUN.update(offerings=0, warnings=list(CRAWL_LOG) or ["Crawler returned no offerings."])
        print("[PIPELINE] Crawl returned nothing - keeping the existing database untouched.")
        return 0

    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        init_live_db(conn)
        cur = conn.cursor()
        eval_records = []
        offerings.sort(key=lambda o: (o["status_order"], o["open_date"]))
        for item in offerings:
            _insert_offering(cur, item, eval_records)
        cur.executemany("""INSERT INTO gmp_accuracy_eval (ipo_id, platform_name, last_gmp_predicted_gain_pct, actual_listing_gain_pct,
                             absolute_error_pct, error_direction, last_gmp_inr, actual_listing_open) VALUES (?,?,?,?,?,?,?,?)""", eval_records)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    LAST_RUN.update(
        offerings=len(offerings),
        gmp_quotes=sum(len(o.get("gmp_sources") or {}) for o in offerings),
        accuracy_evals=len(eval_records),
        real_listings=sum(1 for o in offerings if o.get("listing") and o["status"] == "Completed"),
        warnings=list(CRAWL_LOG),
    )
    print(f"[PIPELINE] SQLite populated at {DB_PATH} - {LAST_RUN['offerings']} offerings, "
          f"{LAST_RUN['gmp_quotes']} GMP quotes, {LAST_RUN['accuracy_evals']} accuracy evaluations.")
    populate_nosql_live(offerings)
    return len(offerings)


def populate_nosql_live(offerings):
    """Filings, media, peer matrices and deep prospectus sections into MongoDB."""
    db = get_mongo_db()
    if db is None:
        print("[PIPELINE] MongoDB offline - relational store is authoritative; API serves fallbacks.")
        return
    try:
        for coll in ("company_filings", "media_and_research", "peer_comparison_matrix", "drhp_rhp_deep_sections"):
            db[coll].drop()
        filings, media, peers, deep = [], [], [], []
        now = str(datetime.datetime.now())
        for item in offerings:
            sym, slug = item["symbol"], item.get("slug") or item["symbol"].lower()
            links = OFFICIAL_FILING_LINKS.get(sym, {})
            filings.append({
                "symbol": sym, "company_name": item["company_name"],
                "drhp_pdf_url": item.get("drhp_url") or links.get("drhp") or "https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=15&smid=10",
                "rhp_pdf_url": item.get("rhp_url") or links.get("rhp") or "https://www.bseindia.com/markets/PublicIssues/IPOIssues_new.aspx?issue_type=IPO&status=F",
                "anchor_letter_pdf_url": links.get("anchor_pdf") or f"https://www.chittorgarh.com/ipo_subscription/{slug}/{item.get('chittorgarh_id')}/#anchorinvestorlist",
                "bse_offer_doc_url": "https://www.bseindia.com/markets/PublicIssues/IPOIssues_new.aspx",
                "sebi_portal_url": "https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=15&smid=11",
                "drhp_av_mp4_url": f"https://www.sebi.gov.in/filings/multimedia/{slug}_drhp_av.mp4",
                "rhp_av_mp4_url": f"https://www.sebi.gov.in/filings/multimedia/{slug}_rhp_av.mp4",
                "chittorgarh_url": f"https://www.chittorgarh.com/ipo/{slug}/{item.get('chittorgarh_id')}/",
                "filing_ref": f"SEBI/CFD/DIL/DCR/2026/{sym}/01", "registrar": item.get("registrar_name"),
                "lead_managers": item.get("lead_managers"), "scraped_at": now,
            })
            q = item['company_name'].replace(' ', '+')
            media.extend([
                {"symbol": sym, "channel_name": "ET NOW Financial Review",
                 "video_title": f"{item['company_name']} IPO analysis: issue size & valuation",
                 "key_takeaway": f"Promoters: {(item.get('promoters') or '')[:80]}. Objects: {(item.get('objects') or '')[:90]}",
                 "video_url": f"https://www.youtube.com/results?search_query={q}+ipo+analysis"},
                {"symbol": sym, "channel_name": "CNBC-TV18 Primary Market",
                 "video_title": f"Management briefing: {item['company_name']}",
                 "key_takeaway": f"BRLM: {(item.get('brlm_lead_manager') or '')[:80]}. Registrar: {item.get('registrar_name')}",
                 "video_url": f"https://www.youtube.com/results?search_query={q}+ipo+management+interview"},
                {"symbol": sym, "channel_name": "Zee Business Market Gurukul",
                 "video_title": f"{item['company_name']} IPO: apply or avoid?",
                 "key_takeaway": f"Price band ₹{item['price_band_min']:g}-₹{item['price_band_max']:g}. Multi-source GMP surveillance.",
                 "video_url": f"https://www.youtube.com/results?search_query={q}+ipo+review"},
            ])
            peers.append({"symbol": sym, "sector": item["sector"], "competitors": item.get("peers") or []})
            deep.append({
                "symbol": sym, "about": item.get("about") or [], "competitive_strengths": item.get("strengths") or [],
                "promoters": item.get("promoters"), "objects_of_issue": item.get("objects_list") or [],
                "financials": item.get("financials") or [], "kpis": item.get("kpis") or [],
                "valuation": item.get("valuation") or {}, "lot_tiers": item.get("lot_tiers") or [],
                "gmp_history": item.get("gmp_history") or [],
            })
        db.company_filings.insert_many(filings)
        db.media_and_research.insert_many(media)
        db.peer_comparison_matrix.insert_many(peers)
        db.drhp_rhp_deep_sections.insert_many(deep)
        print(f"[PIPELINE] MongoDB document lake populated ({len(filings)} filings, {len(media)} media docs).")
    except Exception as e:
        print(f"[WARN] MongoDB ingestion notice: {e}")


if __name__ == "__main__":
    ingest_live_market_data()
