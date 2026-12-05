# AIIPO: Indian IPO intelligence

*Formerly "IPOWatch Live Intelligence", which began as a DBMS experiential-learning project. The current version is **MARK6** in [`mark6/`](mark6/README_MARK6.md).*

## Original course project
**Course**: Database Management Systems (CS304 / UE23CS252)  
**Faculty Evaluator / Course Instructor**: Dr. Nagasundari S, Department of AIML / CSE, PES University  
**Syllabus Track Selected**: **Option 1: SQL Database (MySQL 8.0) + NoSQL Database (MongoDB 8.0)**  
**Student Team**:
1. **Hema Kowshik G** (SRN: PES1UG24AM106)
2. **Gayathri Priya V**  
**Repository**: `https://github.com/hemakowshik/DBMS_MINI.git`  
**Target Directory**: `C:\DBMS_MINI`

---

## 📦 Versions in this repository

Every version lives in its own top-level folder and runs on its own port, so they can be compared side by side. Older folders are never edited by later versions.

| Version | Folder | Port | What it adds |
|---|---|---|---|
| **MARK6: AIIPO (current, deployed)** | [`mark6/`](mark6/README_MARK6.md) | 5006 | AIIPO branding, "Ledger" redesign: sidebar app, company cockpit drawer, Ctrl+K search, live auto-refresh, public read-only viewer + password-protected owner console (`/admin`), viewer accounts with watchlists stored in Neon Postgres, Database & sync view, accuracy fallback so every GMP platform stays benchmarked |
| MARK5 | [`mark5/`](mark5/README_MARK5.md) | 5004 | Real-data crawler (Chittorgarh, InvestorGain, IPOWatch, IPOPremium, NSE/BSE listing prices), fundamentals, accuracy benchmark on real listings |
| MARK4 | [`mark4/`](mark4/) | 5003 | Python live cockpit, dual-mode terminal, Google Sheets / CSV sync |
| Next.js frontend | [`frontend_nextjs/`](frontend_nextjs/) | 3000 | Next.js 14 terminal with RBAC and DML forms |
| V3 live dashboard | [`v3_live_dashboard/`](v3_live_dashboard/) | - | Earlier live dashboard |
| V2 dashboard | [`v2_dashboard/`](v2_dashboard/) | - | First dashboard |
| Shared SQL | [`database/sql/`](database/sql/) | - | MySQL 8 master deploy, procedures, functions, views, triggers |

### Run MARK6 (latest)
```powershell
cd C:\DBMS_MINI\mark6
python run_mark6.py
```
Public viewer: `http://127.0.0.1:5006/` · Owner console: `http://127.0.0.1:5006/admin` (password from `ADMIN_PASSWORD` or the git-ignored `mark6/.env`) · Viewer sign-up: `http://127.0.0.1:5006/login`

---

## 🌟 Architecture & Paradigm Compliance (Level 3 Rubric)

| Rubric Requirement | Implementation in MARK4 Platform | Reference Code / Object |
|---|---|---|
| **SQL Database (Mandatory)** | **MySQL 8.0+ / SQLite 3**: 10 BCNF tables, 3 Triggers, 2 Stored Procedures, 2 Stored Functions, 4 Views, 14 B-Tree Indexes. | `database/sql/00_mysql_master_deploy.sql`, `mark4/database/schema_live.sql` |
| **NoSQL Database (Mandatory - Option 1)** | **MongoDB 8.0+**: 4 Collections (`company_filings`, `media_and_research`, `peer_comparison_matrix`, `drhp_rhp_deep_sections`). | `mark4/database/mongodb/` |
| **Web Frontend (Requirement 9)** | **Next.js 14 Web Application**: High-performance financial terminal with Role-Based Access Control, live market tables, and interactive DML forms. | `frontend_nextjs/` (`http://localhost:3000`) |
| **Advanced Features (Req 7)** | **Transactions, Views, Stored Procedures, Triggers, Indexes, NoSQL Aggregation** (6 production features). | `database/sql/05_stored_procedures_functions.sql` |
| **Auth & Security (Req 11, 13)** | **PBKDF2/SHA-256 Hashed Passwords**, Role-Based Access Control (`Admin`, `Analyst`, `Investor`), `.env` environment isolation. | `users` table, `/api/auth/login`, `.env.example` |

---

## 🚀 Quick Execution Guide

### 1. Launch Next.js Web Frontend (Port 3000)
```powershell
cd C:\DBMS_MINI\frontend_nextjs
npm run dev
```
*Opens interactive Next.js Terminal on `http://localhost:3000`.*

### 2. Launch MARK4 Backend & Python Live Cockpit (Port 5003)
```powershell
cd C:\DBMS_MINI
python mark4/run_mark4.py
```
*Opens MARK4 Live Cockpit on `http://127.0.0.1:5003`.*

### 3. Run Stand-Alone Live Market Scraper
```powershell
python C:\DBMS_MINI\mark4\crawl_now.py
```
*Concurrently scrapes 26 primary market offerings across 8 threads and updates both SQL & MongoDB.*

### 4. Deploy Relational Database in MySQL 8.0
```powershell
# In PowerShell:
Get-Content C:\DBMS_MINI\database\sql\00_mysql_master_deploy.sql | & "C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe" -u root -p
```

---

## 🧪 Viva Demonstration Guide for Dr. Nagasundari S

1. **Option 1 Dual-Engine Architecture**:
   - Explain to Dr. Nagasundari S: *"We chose Option 1 from your syllabus: MySQL 8.0 for ACID relational transactions and MongoDB 8.0 for unstructured SEBI prospectuses and multimedia roadshows."*
2. **Demonstrate Active Database Triggers**:
   - Query live schema objects via browser: [`http://127.0.0.1:5003/api/database/schema-objects`](http://127.0.0.1:5003/api/database/schema-objects).
   - Proves `trg_validate_price_band` and `trg_audit_ipo_status_change` are active inside `sqlite_master` / MySQL.
3. **Demonstrate Database Constraint Enforcement**:
   - In Next.js app ("Add Offering" tab): enter Min Price = ₹500 and Max Price = ₹400.
   - The trigger aborts with: `Integrity Violation: price_band_max cannot be strictly less than price_band_min`.
4. **Demonstrate NoSQL Document Lake (MongoDB)**:
   - Click **"NoSQL Document Lake (MongoDB)"** tab in Next.js or query `GET /api/filings`.
   - Shows polymorphic documents: SEBI DRHP PDFs, RHP PDFs, anchor allotment letters, auditor disclosures, and direct video walkthrough links.
5. **Demonstrate Role-Based Access Control**:
   - Switch between **Admin**, **Analyst**, and **Investor** to demonstrate authorization boundaries.
