-- ====================================================================
-- IPO Intelligence & Market Surveillance Platform (Live Database Schema)
-- Hybrid Relational Engine (SQLite 3 / MySQL Compatible)
-- Includes: BCNF Tables, Foreign Keys, Views, Indexes, and Triggers
-- ====================================================================

DROP TRIGGER IF EXISTS trg_validate_price_band;
DROP TRIGGER IF EXISTS trg_validate_price_band_update;
DROP TRIGGER IF EXISTS trg_audit_ipo_status_change;

DROP VIEW IF EXISTS v_active_gmp_arbitrage;
DROP VIEW IF EXISTS v_anchor_lockin_supply_shock;
DROP VIEW IF EXISTS v_institutional_demand_discovery;
DROP VIEW IF EXISTS v_offering_complete_dossier;

DROP VIEW IF EXISTS v_platform_accuracy_leaderboard;
DROP VIEW IF EXISTS v_listing_performance;

DROP TABLE IF EXISTS gmp_history;
DROP TABLE IF EXISTS listing_day_trading;
DROP TABLE IF EXISTS category_subscription;
DROP TABLE IF EXISTS issue_objects;
DROP TABLE IF EXISTS ipo_kpis;
DROP TABLE IF EXISTS company_financials;
DROP TABLE IF EXISTS lot_size_tiers;
DROP TABLE IF EXISTS ipo_fundamentals;
DROP TABLE IF EXISTS drhp_rhp_diffs;
DROP TABLE IF EXISTS gmp_accuracy_eval;
DROP TABLE IF EXISTS gmp_platform_records;
DROP TABLE IF EXISTS secondary_listing_metrics;
DROP TABLE IF EXISTS subscription_bids;
DROP TABLE IF EXISTS anchor_lockin_summary;
DROP TABLE IF EXISTS anchor_investors;
DROP TABLE IF EXISTS ipo_reservations;
DROP TABLE IF EXISTS ipos;

-- 1. Main IPO Offerings Table (Chronological status order: 1=Upcoming, 2=Open, 3=Completed)
CREATE TABLE ipos (
    ipo_id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol VARCHAR(15) UNIQUE NOT NULL,
    company_name VARCHAR(150) NOT NULL,
    sector VARCHAR(60) NOT NULL,
    isin VARCHAR(12) NOT NULL,
    price_band_min DECIMAL(10,2) NOT NULL,
    price_band_max DECIMAL(10,2) NOT NULL,
    lot_size INT NOT NULL,
    total_issue_val_cr DECIMAL(12,2) NOT NULL,
    fresh_issue_cr DECIMAL(12,2) NOT NULL,
    ofs_val_cr DECIMAL(12,2) NOT NULL,
    open_date DATE NOT NULL,
    close_date DATE NOT NULL,
    allotment_date DATE,
    listing_date DATE,
    status VARCHAR(20) NOT NULL,
    status_order INT NOT NULL DEFAULT 1,
    registrar_name VARCHAR(100),
    brlm_lead_manager TEXT,
    exchange VARCHAR(30) DEFAULT 'NSE / BSE',
    segment VARCHAR(20) DEFAULT 'Mainboard',
    face_value DECIMAL(6,2) DEFAULT 10.00,
    issue_price DECIMAL(10,2),
    bse_code VARCHAR(20),
    anchor_lockin_30d DATE,
    anchor_lockin_90d DATE,
    pre_ipo_lockin_180d DATE,
    refund_date DATE,
    demat_credit_date DATE,
    nse_symbol VARCHAR(30),
    issue_type VARCHAR(40),
    chittorgarh_id INT,
    chittorgarh_slug VARCHAR(120),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 2. Quota Category Reservations (Retail, QIB, NII)
CREATE TABLE ipo_reservations (
    reservation_id INTEGER PRIMARY KEY AUTOINCREMENT,
    ipo_id INT NOT NULL,
    category_name VARCHAR(50) NOT NULL,
    quota_percent DECIMAL(5,2) NOT NULL,
    shares_reserved BIGINT NOT NULL,
    min_investment_inr DECIMAL(12,2) NOT NULL,
    parent_category VARCHAR(50),
    FOREIGN KEY (ipo_id) REFERENCES ipos(ipo_id) ON DELETE CASCADE
);

-- 3. Anchor Institutional Allocations
CREATE TABLE anchor_investors (
    anchor_id INTEGER PRIMARY KEY AUTOINCREMENT,
    ipo_id INT NOT NULL,
    investor_name VARCHAR(150) NOT NULL,
    investor_category VARCHAR(60) NOT NULL,
    shares_allocated BIGINT NOT NULL,
    amount_cr DECIMAL(10,2) NOT NULL,
    lockin_period_days INT NOT NULL DEFAULT 30,
    lockin_expiry_date DATE NOT NULL,
    FOREIGN KEY (ipo_id) REFERENCES ipos(ipo_id) ON DELETE CASCADE
);

-- 3b. Real Anchor Lock-In Expiry Summary from Chittorgarh
CREATE TABLE anchor_lockin_summary (
    summary_id INTEGER PRIMARY KEY AUTOINCREMENT,
    ipo_id INT NOT NULL,
    lead_text TEXT,
    bid_date VARCHAR(40),
    anchor_price DECIMAL(10,2),
    qib_allotment_pct VARCHAR(20),
    shares_locked_30d BIGINT,
    shares_locked_90d BIGINT,
    FOREIGN KEY (ipo_id) REFERENCES ipos(ipo_id) ON DELETE CASCADE
);

-- 4. Day-by-Day Bidding Multiples (Book Building Progression)
CREATE TABLE subscription_bids (
    bid_id INTEGER PRIMARY KEY AUTOINCREMENT,
    ipo_id INT NOT NULL,
    day_number VARCHAR(40) NOT NULL,
    qib_multiple DECIMAL(8,2) NOT NULL,
    nii_multiple DECIMAL(8,2) NOT NULL,
    retail_multiple DECIMAL(8,2) NOT NULL,
    total_subscription_times DECIMAL(8,2) NOT NULL,
    is_reconstructed INT NOT NULL DEFAULT 0,
    FOREIGN KEY (ipo_id) REFERENCES ipos(ipo_id) ON DELETE CASCADE
);

-- 5. Secondary Market Listing Performance (Price Discovery)
CREATE TABLE secondary_listing_metrics (
    metric_id INTEGER PRIMARY KEY AUTOINCREMENT,
    ipo_id INT NOT NULL,
    iep DECIMAL(10,2) NOT NULL,
    listing_gain_percent DECIMAL(8,2) NOT NULL,
    indicative_val_lakhs DECIMAL(12,2) NOT NULL,
    total_shares_traded INT NOT NULL,
    trading_status VARCHAR(30) DEFAULT 'Traded',
    listing_close_price DECIMAL(10,2),
    listing_close_gain_pct DECIMAL(8,2),
    day_high DECIMAL(10,2),
    day_low DECIMAL(10,2),
    is_actual INT NOT NULL DEFAULT 0,
    FOREIGN KEY (ipo_id) REFERENCES ipos(ipo_id) ON DELETE CASCADE
);

-- 6. Live Multi-Source Grey Market Premium (Surveillance)
CREATE TABLE gmp_platform_records (
    record_id INTEGER PRIMARY KEY AUTOINCREMENT,
    ipo_id INT NOT NULL,
    platform_name VARCHAR(60) NOT NULL,
    gmp_inr DECIMAL(10,2) NOT NULL,
    estimated_listing_price DECIMAL(10,2) NOT NULL,
    estimated_gain_percent DECIMAL(6,2) NOT NULL,
    rating_sentiment VARCHAR(30) NOT NULL,
    recorded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (ipo_id) REFERENCES ipos(ipo_id) ON DELETE CASCADE
);

-- 7. Platform Forecast Accuracy Evaluations (Forensics)
CREATE TABLE gmp_accuracy_eval (
    eval_id INTEGER PRIMARY KEY AUTOINCREMENT,
    ipo_id INT NOT NULL,
    platform_name VARCHAR(60) NOT NULL,
    last_gmp_predicted_gain_pct DECIMAL(6,2) NOT NULL,
    actual_listing_gain_pct DECIMAL(6,2) NOT NULL,
    absolute_error_pct DECIMAL(6,2) NOT NULL,
    error_direction VARCHAR(20) NOT NULL,
    last_gmp_inr DECIMAL(10,2),
    actual_listing_open DECIMAL(10,2),
    FOREIGN KEY (ipo_id) REFERENCES ipos(ipo_id) ON DELETE CASCADE
);

-- 8. Regulatory Prospectus Variance Tracker (DRHP vs RHP Diffs)
CREATE TABLE drhp_rhp_diffs (
    diff_id INTEGER PRIMARY KEY AUTOINCREMENT,
    ipo_id INT NOT NULL,
    parameter_name VARCHAR(100) NOT NULL,
    drhp_val VARCHAR(120) NOT NULL,
    rhp_val VARCHAR(120) NOT NULL,
    percentage_change DECIMAL(6,2) NOT NULL,
    change_nature VARCHAR(150) NOT NULL,
    FOREIGN KEY (ipo_id) REFERENCES ipos(ipo_id) ON DELETE CASCADE
);


-- 9. Company fundamentals scraped from the offer dossier (1:1 with ipos)
CREATE TABLE ipo_fundamentals (
    ipo_id INT PRIMARY KEY,
    about_text TEXT,
    competitive_strengths TEXT,
    promoters TEXT,
    eps_pre DECIMAL(10,2),
    eps_post DECIMAL(10,2),
    pe_pre DECIMAL(10,2),
    pe_post DECIMAL(10,2),
    mcap_pre_cr DECIMAL(14,2),
    mcap_post_cr DECIMAL(14,2),
    promoter_holding_pre_pct DECIMAL(6,2),
    promoter_holding_post_pct DECIMAL(6,2),
    total_applications BIGINT,
    subscription_as_of VARCHAR(80),
    brokers_subscribe INT DEFAULT 0,
    brokers_may_apply INT DEFAULT 0,
    brokers_neutral INT DEFAULT 0,
    brokers_avoid INT DEFAULT 0,
    members_subscribe INT DEFAULT 0,
    members_may_apply INT DEFAULT 0,
    members_neutral INT DEFAULT 0,
    members_avoid INT DEFAULT 0,
    company_phone VARCHAR(60),
    company_email VARCHAR(120),
    company_website VARCHAR(255),
    rhp_url VARCHAR(400),
    drhp_url VARCHAR(400),
    FOREIGN KEY (ipo_id) REFERENCES ipos(ipo_id) ON DELETE CASCADE
);

-- 10. Restated financials in long form: one row per (period, metric)
CREATE TABLE company_financials (
    fin_id INTEGER PRIMARY KEY AUTOINCREMENT,
    ipo_id INT NOT NULL,
    period_label VARCHAR(30) NOT NULL,
    period_seq INT NOT NULL,
    metric_name VARCHAR(60) NOT NULL,
    value_cr DECIMAL(14,2),
    UNIQUE (ipo_id, period_label, metric_name),
    FOREIGN KEY (ipo_id) REFERENCES ipos(ipo_id) ON DELETE CASCADE
);

-- 11. Key performance indicators (ROE, ROCE, D/E, margins ...)
CREATE TABLE ipo_kpis (
    kpi_id INTEGER PRIMARY KEY AUTOINCREMENT,
    ipo_id INT NOT NULL,
    kpi_name VARCHAR(40) NOT NULL,
    period_label VARCHAR(30) NOT NULL,
    value_num DECIMAL(12,2),
    value_text VARCHAR(30),
    FOREIGN KEY (ipo_id) REFERENCES ipos(ipo_id) ON DELETE CASCADE
);

-- 12. Objects of the issue with the earmarked amount
CREATE TABLE issue_objects (
    object_id INTEGER PRIMARY KEY AUTOINCREMENT,
    ipo_id INT NOT NULL,
    seq INT NOT NULL,
    object_text TEXT NOT NULL,
    amount_cr DECIMAL(12,2),
    FOREIGN KEY (ipo_id) REFERENCES ipos(ipo_id) ON DELETE CASCADE
);

-- 13. Category-wise subscription including bNII / sNII / employee splits
CREATE TABLE category_subscription (
    cat_sub_id INTEGER PRIMARY KEY AUTOINCREMENT,
    ipo_id INT NOT NULL,
    category_name VARCHAR(60) NOT NULL,
    subscription_times DECIMAL(10,2) NOT NULL,
    shares_offered BIGINT,
    shares_bid BIGINT,
    FOREIGN KEY (ipo_id) REFERENCES ipos(ipo_id) ON DELETE CASCADE
);

-- 14. Application lot tiers (Retail min/max, sHNI, bHNI)
CREATE TABLE lot_size_tiers (
    tier_id INTEGER PRIMARY KEY AUTOINCREMENT,
    ipo_id INT NOT NULL,
    application_type VARCHAR(40) NOT NULL,
    lots INT,
    shares INT,
    amount_inr DECIMAL(14,2),
    FOREIGN KEY (ipo_id) REFERENCES ipos(ipo_id) ON DELETE CASCADE
);

-- 15. Real listing-day trading per exchange (Open / High / Low / Last)
CREATE TABLE listing_day_trading (
    trade_id INTEGER PRIMARY KEY AUTOINCREMENT,
    ipo_id INT NOT NULL,
    exchange VARCHAR(10) NOT NULL,
    issue_price DECIMAL(10,2),
    open_price DECIMAL(10,2),
    low_price DECIMAL(10,2),
    high_price DECIMAL(10,2),
    last_trade_price DECIMAL(10,2),
    FOREIGN KEY (ipo_id) REFERENCES ipos(ipo_id) ON DELETE CASCADE
);

-- 16. Day-by-day GMP time series (InvestorGain per-IPO history)
CREATE TABLE gmp_history (
    hist_id INTEGER PRIMARY KEY AUTOINCREMENT,
    ipo_id INT NOT NULL,
    platform_name VARCHAR(60) NOT NULL,
    quote_seq INT NOT NULL,
    quote_label VARCHAR(40) NOT NULL,
    gmp_inr DECIMAL(10,2) NOT NULL,
    est_listing_price DECIMAL(10,2),
    FOREIGN KEY (ipo_id) REFERENCES ipos(ipo_id) ON DELETE CASCADE
);

-- 17/18. Persistent crawl-over-crawl snapshot logs.
-- These are NOT dropped on re-crawl: every crawl appends, so the terminal
-- accumulates its own multi-source GMP and subscription time series.
CREATE TABLE IF NOT EXISTS gmp_snapshot_log (
    snap_id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol VARCHAR(15) NOT NULL,
    platform_name VARCHAR(60) NOT NULL,
    gmp_inr DECIMAL(10,2) NOT NULL,
    captured_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS subscription_snapshot_log (
    snap_id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol VARCHAR(15) NOT NULL,
    bidding_day INT NOT NULL,
    qib_multiple DECIMAL(10,2),
    nii_multiple DECIMAL(10,2),
    retail_multiple DECIMAL(10,2),
    total_subscription_times DECIMAL(10,2),
    captured_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- ====================================================================
-- PERFORMANCE OPTIMIZATION B-TREE INDEXES
-- ====================================================================
CREATE INDEX IF NOT EXISTS idx_ipos_symbol ON ipos(symbol);
CREATE INDEX IF NOT EXISTS idx_ipos_status ON ipos(status_order, open_date);
CREATE INDEX IF NOT EXISTS idx_ipos_segment ON ipos(segment);
CREATE INDEX IF NOT EXISTS idx_ipos_dates ON ipos(open_date, close_date, listing_date);

CREATE INDEX IF NOT EXISTS idx_reservations_ipo_id ON ipo_reservations(ipo_id);
CREATE INDEX IF NOT EXISTS idx_anchors_ipo_id ON anchor_investors(ipo_id);
CREATE INDEX IF NOT EXISTS idx_bids_ipo_id ON subscription_bids(ipo_id);
CREATE INDEX IF NOT EXISTS idx_listing_ipo_id ON secondary_listing_metrics(ipo_id);
CREATE INDEX IF NOT EXISTS idx_gmp_platform ON gmp_platform_records(platform_name);
CREATE INDEX IF NOT EXISTS idx_gmp_platform_ipo ON gmp_platform_records(ipo_id, platform_name);
CREATE INDEX IF NOT EXISTS idx_gmp_recorded_at ON gmp_platform_records(recorded_at);
CREATE INDEX IF NOT EXISTS idx_gmp_eval_platform ON gmp_accuracy_eval(platform_name);
CREATE INDEX IF NOT EXISTS idx_eval_ipo_id ON gmp_accuracy_eval(ipo_id);
CREATE INDEX IF NOT EXISTS idx_diffs_ipo_id ON drhp_rhp_diffs(ipo_id);
CREATE INDEX IF NOT EXISTS idx_fin_ipo ON company_financials(ipo_id, period_seq);
CREATE INDEX IF NOT EXISTS idx_kpis_ipo ON ipo_kpis(ipo_id);
CREATE INDEX IF NOT EXISTS idx_objects_ipo ON issue_objects(ipo_id);
CREATE INDEX IF NOT EXISTS idx_catsub_ipo ON category_subscription(ipo_id);
CREATE INDEX IF NOT EXISTS idx_tiers_ipo ON lot_size_tiers(ipo_id);
CREATE INDEX IF NOT EXISTS idx_listing_trade_ipo ON listing_day_trading(ipo_id);
CREATE INDEX IF NOT EXISTS idx_gmp_hist_ipo ON gmp_history(ipo_id, platform_name, quote_seq);
CREATE INDEX IF NOT EXISTS idx_gmp_snap_symbol ON gmp_snapshot_log(symbol, platform_name, captured_at);
CREATE INDEX IF NOT EXISTS idx_sub_snap_symbol ON subscription_snapshot_log(symbol, bidding_day, captured_at);

-- ====================================================================
-- PRODUCTION REPORTING VIEWS
-- ====================================================================

-- View 1: Cross-Platform Grey Market Arbitrage & Spread Surveillance View
CREATE VIEW IF NOT EXISTS v_active_gmp_arbitrage AS
SELECT 
    i.symbol,
    i.company_name,
    i.segment,
    i.price_band_max AS cap_price,
    COUNT(g.record_id) AS active_platforms_reporting,
    MIN(g.gmp_inr) AS min_gmp_inr,
    MAX(g.gmp_inr) AS max_gmp_inr,
    ROUND(AVG(g.gmp_inr), 2) AS mean_gmp_inr,
    (MAX(g.gmp_inr) - MIN(g.gmp_inr)) AS arbitrage_spread_inr,
    ROUND(((MAX(g.gmp_inr) - MIN(g.gmp_inr)) / i.price_band_max) * 100.0, 2) AS spread_dispersion_pct,
    CASE 
        WHEN ((MAX(g.gmp_inr) - MIN(g.gmp_inr)) / i.price_band_max) * 100.0 >= 5.0 THEN 'High Arbitrage Opportunity'
        WHEN ((MAX(g.gmp_inr) - MIN(g.gmp_inr)) / i.price_band_max) * 100.0 >= 2.0 THEN 'Moderate Spread'
        ELSE 'Tight Equilibrium'
    END AS arbitrage_risk_signal
FROM ipos i
JOIN gmp_platform_records g ON i.ipo_id = g.ipo_id
GROUP BY i.symbol, i.company_name, i.segment, i.price_band_max
HAVING COUNT(g.record_id) >= 2;

-- View 2: Two-Tier Institutional Anchor Supply-Shock Liquidity View
CREATE VIEW IF NOT EXISTS v_anchor_lockin_supply_shock AS
SELECT 
    i.symbol,
    i.company_name,
    i.segment,
    a.anchor_price,
    a.shares_locked_30d,
    i.anchor_lockin_30d AS expiry_date_30d,
    ROUND((a.shares_locked_30d * a.anchor_price) / 10000000.0, 2) AS capital_freed_30d_cr,
    a.shares_locked_90d,
    i.anchor_lockin_90d AS expiry_date_90d,
    ROUND((a.shares_locked_90d * a.anchor_price) / 10000000.0, 2) AS capital_freed_90d_cr,
    (a.shares_locked_30d + a.shares_locked_90d) AS total_anchor_shares,
    ROUND(((a.shares_locked_30d + a.shares_locked_90d) * a.anchor_price) / 10000000.0, 2) AS total_anchor_capital_cr
FROM ipos i
JOIN anchor_lockin_summary a ON i.ipo_id = a.ipo_id;

-- View 3: Institutional QIB Demand vs Price Discovery Correlation View
CREATE VIEW IF NOT EXISTS v_institutional_demand_discovery AS
SELECT 
    i.symbol,
    i.company_name,
    i.segment,
    i.total_issue_val_cr,
    MAX(b.qib_multiple) AS peak_qib_oversubscription,
    MAX(b.total_subscription_times) AS peak_composite_subscription,
    i.issue_price,
    s.iep AS equilibrium_open_price,
    s.listing_gain_percent,
    s.trading_status
FROM ipos i
JOIN subscription_bids b ON i.ipo_id = b.ipo_id
JOIN secondary_listing_metrics s ON i.ipo_id = s.ipo_id
GROUP BY i.symbol, i.company_name, i.segment, i.total_issue_val_cr, i.issue_price, s.iep, s.listing_gain_percent, s.trading_status;

-- View 4: Complete Relational Offering Dossier View (BCNF Join)
CREATE VIEW IF NOT EXISTS v_offering_complete_dossier AS
SELECT 
    i.ipo_id,
    i.symbol,
    i.company_name,
    i.segment,
    i.status,
    i.price_band_min,
    i.price_band_max,
    i.lot_size,
    i.total_issue_val_cr,
    i.open_date,
    i.close_date,
    i.listing_date,
    s.iep,
    s.listing_gain_percent,
    als.shares_locked_30d,
    als.shares_locked_90d
FROM ipos i
LEFT JOIN secondary_listing_metrics s ON i.ipo_id = s.ipo_id
LEFT JOIN anchor_lockin_summary als ON i.ipo_id = als.ipo_id;


-- View 5: Platform accuracy leaderboard (MAE, signed bias, direction hit-rate)
CREATE VIEW IF NOT EXISTS v_platform_accuracy_leaderboard AS
SELECT
    platform_name,
    COUNT(*) AS evaluated_ipos,
    ROUND(AVG(absolute_error_pct), 2) AS mae_pct,
    ROUND(AVG(last_gmp_predicted_gain_pct - actual_listing_gain_pct), 2) AS signed_bias_pct,
    ROUND(100.0 * SUM(CASE WHEN (last_gmp_predicted_gain_pct > 0 AND actual_listing_gain_pct > 0)
                            OR (last_gmp_predicted_gain_pct <= 0 AND actual_listing_gain_pct <= 0)
                       THEN 1 ELSE 0 END) / COUNT(*), 1) AS direction_hit_rate_pct
FROM gmp_accuracy_eval
GROUP BY platform_name;

-- View 6: Listing performance with real exchange prices
CREATE VIEW IF NOT EXISTS v_listing_performance AS
SELECT
    i.symbol, i.company_name, i.segment, i.sector, i.issue_price, i.listing_date,
    s.iep AS listing_open, s.listing_gain_percent AS open_gain_pct,
    s.listing_close_price, s.listing_close_gain_pct, s.day_high, s.day_low
FROM ipos i
JOIN secondary_listing_metrics s ON i.ipo_id = s.ipo_id
WHERE s.is_actual = 1;

-- ====================================================================
-- TRANSACTIONAL INTEGRITY TRIGGERS
-- ====================================================================

-- Trigger 1: Validate Price Band Collar on Insert (Floor <= Cap)
CREATE TRIGGER IF NOT EXISTS trg_validate_price_band
BEFORE INSERT ON ipos
FOR EACH ROW
WHEN NEW.price_band_max < NEW.price_band_min
BEGIN
    SELECT RAISE(ABORT, 'Integrity Violation: price_band_max cannot be strictly less than price_band_min');
END;

-- Trigger 2: Validate Price Band Collar on Update (Floor <= Cap)
CREATE TRIGGER IF NOT EXISTS trg_validate_price_band_update
BEFORE UPDATE OF price_band_min, price_band_max ON ipos
FOR EACH ROW
WHEN NEW.price_band_max < NEW.price_band_min
BEGIN
    SELECT RAISE(ABORT, 'Integrity Violation: price_band_max cannot be strictly less than price_band_min');
END;

-- Trigger 3: Automated Timestamp Update on Offering Lifecycle Transition
CREATE TRIGGER IF NOT EXISTS trg_audit_ipo_status_change
AFTER UPDATE OF status ON ipos
FOR EACH ROW
BEGIN
    UPDATE ipos SET created_at = CURRENT_TIMESTAMP WHERE ipo_id = NEW.ipo_id;
END;


-- ----------------------------------------------------------------------------
-- TABLE 10: users (Role-Based Access Control: Admin, Analyst, Investor)
-- Normalization: BCNF (Candidate Key: {user_id}, {username}, {email})
-- Security: Passwords stored as PBKDF2/SHA-256 salted hashes
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY AUTOINCREMENT,
    username VARCHAR(50) UNIQUE NOT NULL,
    email VARCHAR(100) UNIQUE NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    role VARCHAR(20) NOT NULL CHECK (role IN ('Admin', 'Analyst', 'Investor')),
    full_name VARCHAR(100) NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_users_username ON users(username);
CREATE INDEX IF NOT EXISTS idx_users_role ON users(role);
