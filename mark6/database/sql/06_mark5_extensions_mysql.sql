-- ====================================================================
-- MARK5 extensions (MySQL 8 syntax) - run after 00_mysql_master_deploy.sql
-- New tables for data the MARK5 crawler scrapes: fundamentals, financials,
-- KPIs, objects, category subscription, lot tiers, real listing-day trading,
-- GMP history, and persistent crawl-over-crawl snapshot logs.
-- ====================================================================
USE ipo_intelligence_db;

ALTER TABLE ipos
    ADD COLUMN refund_date DATE, ADD COLUMN demat_credit_date DATE,
    ADD COLUMN nse_symbol VARCHAR(30), ADD COLUMN issue_type VARCHAR(40),
    ADD COLUMN chittorgarh_id INT, ADD COLUMN chittorgarh_slug VARCHAR(120);
ALTER TABLE ipo_reservations ADD COLUMN parent_category VARCHAR(50);
ALTER TABLE subscription_bids ADD COLUMN is_reconstructed INT NOT NULL DEFAULT 0;
ALTER TABLE secondary_listing_metrics
    ADD COLUMN listing_close_price DECIMAL(10,2), ADD COLUMN listing_close_gain_pct DECIMAL(8,2),
    ADD COLUMN day_high DECIMAL(10,2), ADD COLUMN day_low DECIMAL(10,2), ADD COLUMN is_actual INT NOT NULL DEFAULT 0;
ALTER TABLE gmp_accuracy_eval ADD COLUMN last_gmp_inr DECIMAL(10,2), ADD COLUMN actual_listing_open DECIMAL(10,2);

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
    fin_id INT PRIMARY KEY AUTO_INCREMENT,
    ipo_id INT NOT NULL,
    period_label VARCHAR(30) NOT NULL,
    period_seq INT NOT NULL,
    metric_name VARCHAR(60) NOT NULL,
    value_cr DECIMAL(14,2),
    UNIQUE KEY uq_fin (ipo_id, period_label, metric_name),
    FOREIGN KEY (ipo_id) REFERENCES ipos(ipo_id) ON DELETE CASCADE
);

-- 11. Key performance indicators (ROE, ROCE, D/E, margins ...)
CREATE TABLE ipo_kpis (
    kpi_id INT PRIMARY KEY AUTO_INCREMENT,
    ipo_id INT NOT NULL,
    kpi_name VARCHAR(40) NOT NULL,
    period_label VARCHAR(30) NOT NULL,
    value_num DECIMAL(12,2),
    value_text VARCHAR(30),
    FOREIGN KEY (ipo_id) REFERENCES ipos(ipo_id) ON DELETE CASCADE
);

-- 12. Objects of the issue with the earmarked amount
CREATE TABLE issue_objects (
    object_id INT PRIMARY KEY AUTO_INCREMENT,
    ipo_id INT NOT NULL,
    seq INT NOT NULL,
    object_text TEXT NOT NULL,
    amount_cr DECIMAL(12,2),
    FOREIGN KEY (ipo_id) REFERENCES ipos(ipo_id) ON DELETE CASCADE
);

-- 13. Category-wise subscription including bNII / sNII / employee splits
CREATE TABLE category_subscription (
    cat_sub_id INT PRIMARY KEY AUTO_INCREMENT,
    ipo_id INT NOT NULL,
    category_name VARCHAR(60) NOT NULL,
    subscription_times DECIMAL(10,2) NOT NULL,
    shares_offered BIGINT,
    shares_bid BIGINT,
    FOREIGN KEY (ipo_id) REFERENCES ipos(ipo_id) ON DELETE CASCADE
);

-- 14. Application lot tiers (Retail min/max, sHNI, bHNI)
CREATE TABLE lot_size_tiers (
    tier_id INT PRIMARY KEY AUTO_INCREMENT,
    ipo_id INT NOT NULL,
    application_type VARCHAR(40) NOT NULL,
    lots INT,
    shares INT,
    amount_inr DECIMAL(14,2),
    FOREIGN KEY (ipo_id) REFERENCES ipos(ipo_id) ON DELETE CASCADE
);

-- 15. Real listing-day trading per exchange (Open / High / Low / Last)
CREATE TABLE listing_day_trading (
    trade_id INT PRIMARY KEY AUTO_INCREMENT,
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
    hist_id INT PRIMARY KEY AUTO_INCREMENT,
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
    snap_id INT PRIMARY KEY AUTO_INCREMENT,
    symbol VARCHAR(15) NOT NULL,
    platform_name VARCHAR(60) NOT NULL,
    gmp_inr DECIMAL(10,2) NOT NULL,
    captured_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS subscription_snapshot_log (
    snap_id INT PRIMARY KEY AUTO_INCREMENT,
    symbol VARCHAR(15) NOT NULL,
    bidding_day INT NOT NULL,
    qib_multiple DECIMAL(10,2),
    nii_multiple DECIMAL(10,2),
    retail_multiple DECIMAL(10,2),
    total_subscription_times DECIMAL(10,2),
    captured_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);


CREATE INDEX idx_fin_ipo ON company_financials(ipo_id, period_seq);
CREATE INDEX idx_kpis_ipo ON ipo_kpis(ipo_id);
CREATE INDEX idx_objects_ipo ON issue_objects(ipo_id);
CREATE INDEX idx_catsub_ipo ON category_subscription(ipo_id);
CREATE INDEX idx_tiers_ipo ON lot_size_tiers(ipo_id);
CREATE INDEX idx_listing_trade_ipo ON listing_day_trading(ipo_id);
CREATE INDEX idx_gmp_hist_ipo ON gmp_history(ipo_id, platform_name, quote_seq);
CREATE INDEX idx_gmp_snap_symbol ON gmp_snapshot_log(symbol, platform_name, captured_at);
CREATE INDEX idx_sub_snap_symbol ON subscription_snapshot_log(symbol, bidding_day, captured_at);

-- View 5: Platform accuracy leaderboard (MAE, signed bias, direction hit-rate)
CREATE OR REPLACE VIEW v_platform_accuracy_leaderboard AS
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
CREATE OR REPLACE VIEW v_listing_performance AS
SELECT
    i.symbol, i.company_name, i.segment, i.sector, i.issue_price, i.listing_date,
    s.iep AS listing_open, s.listing_gain_percent AS open_gain_pct,
    s.listing_close_price, s.listing_close_gain_pct, s.day_high, s.day_low
FROM ipos i
JOIN secondary_listing_metrics s ON i.ipo_id = s.ipo_id
WHERE s.is_actual = 1;

