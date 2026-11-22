# IPOWatch Intelligence Terminal (MARK5)

Multi-source Indian IPO intelligence: GMP forecasts from three grey-market platforms are
benchmarked against **real NSE / BSE listing prices**, alongside subscription, anchors,
fundamentals, timelines, filings and SQL / MongoDB analytics.

MARK5 is a separate copy of MARK4. MARK4 is unchanged and can still run on port 5003.

---

## Run it

```powershell
cd C:\DBMS_MINI\mark5
python run_mark5.py          # dashboard on http://127.0.0.1:5004
python crawl_now.py          # re-crawl from the terminal at any time
```

| Setting | Value |
|---|---|
| Port | `5004` (env `PORT`) |
| SQLite | `mark5/database/ipo_intelligence_mark5.db` |
| MongoDB | `ipo_nosql_mark5_db` (optional; the relational store is authoritative) |
| Directory window for listed IPOs | 45 days (env `DIRECTORY_COMPLETED_WINDOW_DAYS`) |

---

## The novelty (unchanged, now on real data)

**Multi-source GMP + forecast-accuracy forensics.** For every listed IPO, each platform's
last GMP before listing is converted to an implied gain and compared with the actual gain
at the listing-day open. The terminal ranks platforms by mean absolute error (percentage
points), signed bias (runs hot / conservative) and direction hit-rate.

What changed in MARK5:

| | MARK4 | MARK5 |
|---|---|---|
| "Actual" listing gain | issue price + a fixed ₹15 | real NSE (else BSE) opening price |
| Third GMP source | InvestorGain × 0.97 | IPOPremium (real published quotes) |
| Missing quotes | filled with a default ₹15 | left out, never invented |
| GMP history | none | full day-by-day InvestorGain series |
| Default MAE when no history | 6.5% shown as fact | "Not yet benchmarked" |

---

## Crawler coverage

Sources: Chittorgarh dossier + subscription page, InvestorGain per-IPO GMP history,
InvestorGain / IPOWatch / IPOPremium GMP boards. Requests use a shared session with retries.
The crawl runs **before** the database is rebuilt, so a network failure keeps the last good data.

Scraped per IPO: price band, issue price, lot size, fresh / OFS split, issue type, real ISIN,
NSE ticker, full timetable (open, close, allotment, refund, demat credit, listing),
category reservations (including employee / shareholder quotas and bNII / sNII),
application lot tiers, named anchor investors and lock-in summary, category-wise
subscription and total applications, broker / member recommendations, restated financials,
KPIs (ROE, ROCE, D/E, margins ...), valuation (EPS, P/E, market cap pre/post), promoter
holding pre/post, objects of the issue with amounts, about / competitive strengths, company
contacts, SEBI RHP link, listing-day Open / High / Low / Last on each exchange, and sector
peers with real P/E, listing gain and LTP.

Day-wise subscription is published only as a final figure, so earlier days are
reconstructed and **flagged** (`is_reconstructed = 1`, shown dashed in charts).
`subscription_snapshot_log` and `gmp_snapshot_log` are never dropped: each crawl appends,
so repeated crawls build real time series.

---

## Database

`database/schema_live.sql` (SQLite) - original tables plus:
`ipo_fundamentals`, `company_financials`, `ipo_kpis`, `issue_objects`,
`category_subscription`, `lot_size_tiers`, `listing_day_trading`, `gmp_history`,
`gmp_snapshot_log`, `subscription_snapshot_log`, and views
`v_platform_accuracy_leaderboard`, `v_listing_performance`.
MySQL equivalent for the new objects: `database/sql/06_mark5_extensions_mysql.sql`.

New API endpoints: `/api/market/overview`, `/api/accuracy/points`, reports 6 and 7.
`/api/company/<symbol>` now also returns `fundamentals`, `listing_day`, `gmp_history`,
`gmp_snapshots` and `accuracy_for_this_ipo`.

---

## Dashboard

All MARK4 features are kept: Company-First and Market Comparison modes, the five cockpit
features, inline accuracy benchmark, platform forensics modal, prospectus inspector,
NotebookLM-style variance and repository trees, reports engine, Google Sheets / CSV sync.

Added: light / dark theme, market overview (KPIs, listing gain vs GMP forecast chart,
accuracy leaderboard, upcoming events), segment filter, GMP trajectory and forecast-vs-reality
charts, bidding curve, category demand, anchor allocation chart, listing-day range,
a new **Fundamentals** cockpit tab, a true heatmap matrix with spread flags,
predicted-vs-actual scatter, a Gantt calendar of bidding windows and lock-in expiries,
and an automatic chart for every report.
