# AIIPO (MARK6)

*Formerly "IPOWatch Intelligence". The product name is now **AIIPO**; "IPOWatch" below refers only to the ipowatch.in GMP data source.*

Multi-source Indian IPO intelligence: grey-market (GMP) forecasts from three platforms are
benchmarked against **real NSE / BSE listing prices**, alongside subscription, anchors,
fundamentals, timelines, filings and SQL / MongoDB analytics.

MARK6 is a separate copy of MARK5 with a new interface, a public / owner split and viewer
accounts. MARK4 and MARK5 are unchanged and still run on ports 5003 and 5004.

---

## Run it

```powershell
cd C:\DBMS_MINI\mark6
python run_mark6.py          # http://127.0.0.1:5006
python crawl_now.py          # re-crawl from the terminal at any time
```

| Page | URL | Who |
|---|---|---|
| Public dashboard (read-only, auto-refreshes) | `/` | anyone |
| Sign in / create account | `/login` | anyone (username + password only) |
| Owner console (re-crawl, Owner tools, Sheets / CSV sync, templates, account list) | `/admin` | owner only |

| Setting | Value |
|---|---|
| Port | `5006` (env `PORT`) |
| SQLite (market data) | `mark6/database/ipo_intelligence_mark6.db` |
| Viewer accounts | Neon Postgres via `DATABASE_URL`; fallback `mark6/database/accounts.db` (git-ignored) |
| MongoDB | `ipo_nosql_mark6_db` (optional; the relational store is authoritative) |
| Owner password | env `ADMIN_PASSWORD` (Render dashboard) or `mark6/.env` locally (git-ignored) |

`mark6/.env` format:
```
ADMIN_USERNAME=admin
ADMIN_PASSWORD=choose-something-long
SECRET_KEY=any-long-random-string
```

---

## The novelty (unchanged)

**Multi-source GMP + forecast-accuracy forensics.** For every listed IPO, each platform's
last GMP before listing becomes an implied gain and is compared with the real gain at the
listing-day open. Platforms are ranked by mean absolute error (percentage points), signed
bias (runs hot / conservative) and direction hit-rate. In MARK6 this lives in the
**Accuracy lab**, on the overview leaderboard and inside every company cockpit.

---

## What changed in MARK6

### Interface ("Ledger" look, chosen from a live demo of three directions)
- Warm paper / charcoal ink with one lime accent, Geist + Geist Mono, light and dark themes.
  Built from the Ramp brand reference and the Taste v1 rules in `mark5a/.claude/skills`;
  chart colours validated for colour-blind separation with the dataviz palette checker.
- Sidebar app with hash routing (`#overview`, `#ipos`, `#accuracy`, `#heatmap`, `#variance`,
  `#timeline`, `#filings`, `#reports`, `#data`, `#company/SYMBOL`), so the back button and
  shared links work.
- The company cockpit is a right-hand drawer over any page, with previous / next (J / K),
  copy link and a watch star.
- Ctrl+K or `/` opens a command palette: jump to any company, page, platform or action.
- IPO directory gets status and board filters with live counts.
- **Owner tools** page (admin only): last crawl statistics, crawler warnings, Sheets / CSV
  sync and the list of user accounts. Visitors never see it.
- Reports show a chart and the full result table (the query text is no longer displayed).
- Skeleton loaders, empty states, toasts, keyboard focus styles, reduced-motion support,
  mobile layout with a slide-in sidebar.

All MARK5 features are kept: company-first and market-comparison modes, all six cockpit
features (GMP & accuracy, subscription & anchors, fundamentals, timeline & lock-in,
regulatory variance, prospectus & media), inline accuracy benchmark, platform forensics
modal, prospectus inspector, variance and repository trees, heatmap, Gantt calendar, seven
SQL / MongoDB reports and Google Sheets / CSV sync.

### Two dashboards
- `/` is read-only: no crawl button, no spreadsheet tools, no edit buttons. It polls
  `/api/status` every 30 seconds and reloads its data when the database changes, so
  viewers see the owner's updates live.
- `/admin` requires the owner password. The server, not just the page, blocks
  `/api/crawl/refresh`, `/api/sheets/sync`, `/api/sheets/template/*`,
  `/api/sheets/download/workbook` and `/api/ipo/create` for anyone else (HTTP 403).
  Sign-in attempts are rate-limited.

### Viewer accounts
- Anyone can create an account with a username and password (no email or phone).
- Passwords are stored only as salted scrypt hashes; no endpoint returns a hash, and every
  account endpoint acts only on the signed-in user's own row.
- Account menu (top-right): profile & username, change password, watchlist, preferences
  (theme, start page), sign out, delete account.
- **Storage:** when `DATABASE_URL` is set, accounts live in **Neon Postgres** (free tier),
  so they survive Render restarts and redeploys and work from any device. Without it they
  fall back to the local, git-ignored `database/accounts.db`. On first start with Neon, any
  local accounts are copied across (hashes included).
- Connection strings come from `neon deploy` (written into the git-ignored `mark6/.env`).
  On Render, add `DATABASE_URL` under Environment. Never commit or paste them.
- The app uses the pooled `DATABASE_URL` for requests and `DATABASE_URL_UNPOOLED` only to
  create tables, as the Neon Postgres skill recommends.

### Market data survives restarts
The pages, reports and crawler still use the SQLite market database. When
`DATABASE_URL` is set, `backend/market_store.py` saves a compressed copy of it to Neon
(table `market_db_snapshots`, newest 5 kept) after every crawl, spreadsheet sync or new
offering. On startup the server restores the newest copy before serving pages, so a Render
restart or redeploy no longer reverts to the copy in GitHub. If the local file has changes
Neon doesn't (for example a crawl made offline), it is uploaded instead of overwritten.
Owner tools lists the saved copies.

### Crawler
`crawler/ipo_crawler.py` matches MARK5 except the IPOPremium column fix below. One fix in `data_transformer.py`:
GMP boards drop an IPO shortly after it lists, so a platform could vanish from the accuracy
benchmark. MARK6 falls back to that platform's last quote in the persistent
`gmp_snapshot_log` (preferring one captured on or before listing day), which keeps all three
platforms benchmarked.

IPOPremium renamed its GMP column to "Unlisted Price" (the expected listing price). The
crawler now reads that public column and converts it back to GMP (unlisted price minus the
upper price band), so IPOPremium is a live source again.

### Automatic crawl (owner switch)
Owner tools has an **Automatic crawl** switch, Off by default, with an interval of 6 hours
to 3 days. When On and the data is older than the interval, the next visit to the site
starts one background crawl (free hosts sleep, so no external scheduler is needed). The
switch is stored in Neon so it survives restarts, and owner and automatic crawls never
run at the same time.

---

## Design process
`design-demos/demo.html` is the clickable demo used to choose the look: three directions
(Ledger, Night Desk, Fintech Paper) by two layouts (sidebar, single page), on real data.
