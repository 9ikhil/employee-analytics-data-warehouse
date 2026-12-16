# Enterprise Employee Analytics & Data Warehouse System

An end-to-end **Object-Oriented Python**, **MySQL 8.0 Data Warehouse** (3-schema architecture: Staging → OLTP → OLAP Star Schema with Slowly Changing Dimension Type 2), and **Streamlit Web Application** for workforce operations, project allocations, performance reviews, and historical HR analytics.

---

## Table of Contents

1. [Problem Statement & Objectives](#1-problem-statement--objectives)
2. [Key Features](#2-key-features)
3. [Architecture Overview](#3-architecture-overview)
4. [Technology Stack](#4-technology-stack)
5. [Repository Structure](#5-repository-structure)
6. [Database Architecture](#6-database-architecture)
7. [ETL Workflow & Stored Procedures](#7-etl-workflow--stored-procedures)
8. [SCD Type 2 Implementation & Example](#8-scd-type-2-implementation--example)
9. [Analytical SQL Features](#9-analytical-sql-features)
10. [Python OOP Architecture & Design Patterns](#10-python-oop-architecture--design-patterns)
11. [Streamlit Application Pages](#11-streamlit-application-pages)
12. [Synthetic Data Generation & Dataset Statistics](#12-synthetic-data-generation--dataset-statistics)
13. [Setup & Installation](#13-setup--installation)
14. [Running the Pipeline & Application](#14-running-the-pipeline--application)
15. [Mock / Demo Mode (`USE_MOCK=1`)](#15-mock--demo-mode-use_mock1)
16. [Authentication & Role-Based Access](#16-authentication--role-based-access)
17. [Running Tests](#17-running-tests)
18. [Known Limitations & Architectural Decisions](#18-known-limitations--architectural-decisions)
19. [Deployment Status & Future Work](#19-deployment-status--future-work)
20. [Credits & Dataset Attribution](#20-credits--dataset-attribution)

---

## 1. Problem Statement & Objectives

Operational HR systems optimize for fast day-to-day updates (overwriting a salary or department when an employee transfers), which destroys historical point-in-time context needed for longitudinal performance and attrition analysis. Conversely, running heavy analytical window queries directly against normalized transactional tables degrades operational workloads.

**Project Objectives:**
- Preserve all **1,470** original IBM HR Analytics records while scaling to **100,000** unique employees and **46,754** career-history transitions.
- Separate **raw ingestion** (`employee_staging`), **normalized operations** (`employee_oltp`), and **analytical reporting** (`employee_dwh`).
- Track employee career changes chronologically via **Slowly Changing Dimension Type 2 (SCD2)** in `Dim_Employee` so performance reviews always join to the employee attributes effective on `review_date`.
- Expose clean CRUD and Star Schema analytics through **OOP Python managers** (Singleton DB connection, Factory pattern, entity validation, and mock parity) and a **multipage Streamlit UI**.

---

## 2. Key Features

- **100K+ Deterministic Workforce Synthesizer:** Preserves all 35 original IBM columns verbatim for the 1,470 source rows, adds deterministic Faker names, and generates chronological career histories without overlapping dates.
- **3-Schema MySQL 8.0 Warehouse:** InnoDB schemas with foreign keys, `CHECK` constraints, surrogate dimension keys, and a reserved `project_key = -1` (`No Project`) dimension member.
- **Stored-Procedure ETL & SCD2:** Set-based MySQL 8.0 procedures (`sp_load_dim_department`, `sp_load_dim_project`, `sp_scd2_dim_employee_single`, `sp_scd2_dim_employee`, `sp_load_fact_reviews`, `sp_run_full_etl`).
- **Analytical SQL Views:** CTEs, `DENSE_RANK()`, `ROW_NUMBER()`, `LAG()`, conditional aggregation, and `NULLIF(..., 0)` safe ratios across 6 analytical views.
- **Strict OOP Backend:** Thread-safe `DatabaseConnection` Singleton, `BaseManager` delegation (avoiding Singleton-subclass state collision), `Employee`/`Project`/`Review` dataclasses, `get_managers()` Factory, and in-memory `Mock*Manager` counterparts.
- **Authenticated Streamlit App + RBAC:** Login, role-filtered navigation, backend permission checks, Admin account management, and four role profiles across operational and analytics pages.
- **Streamlit App + Plotly Visualizations:** Home / Overview, Employee Management, Project Management, Performance Reviews, Analytics Dashboard, and Admin user management; dashboard uses DB-side `LIMIT`/`OFFSET` pagination for 97K+ tied top performers.

---

## 3. Architecture Overview

```mermaid
flowchart LR
    RAW["IBM HR CSV<br/>(1,470 rows)"] --> SYN["synthesizer/synthesize.py<br/>(100,000 employees + 46,754 history rows)"]
    SYN --> CSV["data/synthesized/*.csv"]
    CSV --> LOAD["synthesizer/load_staging.py<br/>(Batched executemany)"]
    LOAD --> STG[("MySQL: employee_staging<br/>stg_ibm_employees<br/>stg_employee_history")]

    STG -->|"sql/04_load_oltp_from_staging.sql"| OLTP[("MySQL: employee_oltp<br/>Departments, Employees,<br/>Employee_History, Projects,<br/>Assignments, Reviews")]
    SEED["sql/04b_seed_oltp_operational_data.sql"] --> OLTP

    OLTP -->|"Stored Procedures<br/>(sp_run_full_etl)"| DWH[("MySQL: employee_dwh<br/>Dim_Department, Dim_Employee (SCD2),<br/>Dim_Project, Dim_Date,<br/>Fact_PerformanceReviews")]

    DWH -->|"Views (sql/08_analytics_queries.sql)"| DAL["Python OOP DAL<br/>DatabaseConnection Singleton +<br/>Managers + Factory"]
    OLTP <-->|"CRUD & Transfers"| DAL
    MOCK["_DemoStore + Mock*Managers<br/>(USE_MOCK=1)"] -.->|"Demo Mode"| UI
    DAL --> UI["Streamlit Multipage App<br/>(app/streamlit_app.py + 6 pages)"]
```

---

## 4. Technology Stack

| Layer | Technology | Purpose |
|---|---|---|
| **Language** | Python `3.10.10` | Synthesizer, ETL loader, OOP backend, UI, tests |
| **Database** | MySQL Server `8.0.46` (InnoDB, `utf8mb4`) | Staging, OLTP, and OLAP Star Schema schemas & stored procedures |
| **DB Driver** | `mysql-connector-python>=8.4.0` | Parameterized MySQL connectivity and `callproc` execution |
| **Data & Synthesis** | `pandas>=2.2.0,<3.0.0`, `numpy>=2.0.0,<3.0.0`, `Faker>=24.0.0` | Data synthesis, normalization, DataFrame returns |
| **Frontend & Charts** | `streamlit>=1.35.0` (`1.65.0` verified), `plotly>=5.20.0`, `altair>=5.0.0` | Multipage web app and interactive Plotly visualizations |
| **Config & Secrets** | `python-dotenv>=1.0.0`, Streamlit `st.secrets` | Environment and deployment configuration |
| **Testing** | `pytest>=8.0.0`, `streamlit.testing.v1.AppTest` | Unit, SQL/live DB integration, and Streamlit UI tests |

---

## 5. Repository Structure

```text
Mini_Project/
├── README.md
├── requirements.txt
├── pytest.ini
├── .gitignore
├── .env.example
├── .streamlit/
│   └── secrets.toml.example
├── app/
│   ├── streamlit_app.py                 # Multipage navigation shell & entrypoint
│   ├── shell.py                         # Session-scoped AppShellState, secret redaction, banners
│   └── pages/
│       ├── 0_Home_Overview.py           # Runtime status, capabilities, OLTP vs DWH guide
│       ├── 1_Employee_Management.py     # Directory, onboarding, updates, dept transfer + SCD2
│       ├── 2_Project_Management.py      # Project CRUD, assignment rules, >100% allocation warnings
│       ├── 3_Performance_Reviews.py     # Paginated review directory, submission, detail/update
│       ├── 4_Analytics_Dashboard.py     # Plotly dashboard, DENSE_RANK pagination, SCD2 explorer
│       └── 5_User_Admin.py              # Admin-only user and role management
├── data/
│   ├── raw/
│   │   ├── SOURCE.md                    # Dataset URL, SHA-256 checksum, validation notes
│   │   └── WA_Fn-UseC_-HR-Employee-Attrition.csv  # (gitignored)
│   └── synthesized/                     # Generated CSVs (gitignored)
├── docs/
│   ├── PROJECT_REPORT.md                # Formal technical & academic report
│   ├── DEMO_GUIDE.md                    # Evaluation & Workbench SQL demo walkthrough
│   └── diagrams/
│       ├── er_oltp.drawio / er_oltp.mmd
│       └── star_olap.drawio / star_olap.mmd
├── sql/
│   ├── 01_ddl_staging.sql               # employee_staging schema & tables
│   ├── 02_ddl_oltp.sql                  # employee_oltp schema & normalized tables
│   ├── 03_ddl_olap.sql                  # employee_dwh Star Schema & -1 No Project seed
│   ├── 04_load_oltp_from_staging.sql    # Staging -> OLTP Departments, Employees, Employee_History
│   ├── 04b_seed_oltp_operational_data.sql  # Deterministic seed: 18 Projects, Assignments, Reviews
│   ├── 05_sp_dimensions.sql             # sp_load_dim_department, sp_load_dim_project
│   ├── 06_sp_scd2_employee.sql          # sp_scd2_dim_employee_single, sp_scd2_dim_employee
│   ├── 07_sp_facts_and_orchestrator.sql # sp_load_fact_reviews, sp_run_full_etl
│   ├── 08_analytics_queries.sql         # 6 analytical views & reference queries
│   ├── 09_dim_date_seed.sql             # Recursive CTE seeding Dim_Date (2015-01-01..2035-12-31)
│   └── *_verify_*.sql                   # Verification scripts (04, 04b, 05, 06, 07, 08)
├── src/
│   ├── config.py                        # DatabaseConfig dataclass, load_config(), st.secrets fallback
│   ├── db_manager.py                    # DatabaseConnection Singleton & DatabaseError
│   ├── factory.py                       # should_use_mock(), get_managers()
│   ├── entities/                        # _helpers.py, employee.py, project.py, review.py
│   ├── managers/                        # base_manager.py, employee_manager.py, project_manager.py,
│   │                                    # review_manager.py, analytics_manager.py
│   └── mocks/
│       └── mock_managers.py             # _DemoStore & Mock*Manager implementations
├── synthesizer/
│   ├── synthesize.py                    # 1,470 -> 100,000+ employee & SCD2 history generator
│   └── load_staging.py                  # Transactional batched MySQL staging loader
└── tests/                               # Pytest modules, including authentication and RBAC tests
```

---

## 6. Database Architecture

### A. Staging Schema (`employee_staging`) — [`sql/01_ddl_staging.sql`](sql/01_ddl_staging.sql)
| Table | Columns | Verified Rows | Purpose |
|---|---|---:|---|
| `stg_ibm_employees` | `stg_id`, all 35 IBM columns, synthetic `FirstName`, `LastName`, `loaded_at` (`UNIQUE(EmployeeNumber)`) | 100,000 | Raw staging copy of source + synthesized workforce records |
| `stg_employee_history` | `history_id`, `employee_id`, `department`, `job_role`, `job_level`, `monthly_income`, `effective_date`, `created_at` | 46,754 | Pre-snapshot career transitions for SCD2 timeline reconstruction |

### B. Operational Schema (`employee_oltp`) — [`sql/02_ddl_oltp.sql`](sql/02_ddl_oltp.sql)
Normalized 3NF transactional tables (`InnoDB`, `CHECK` constraints, FKs):
- `Departments` (`3` rows): `department_id` PK, `department_name` UK.
- `Employees` (`100,000` rows): `employee_id` PK, names, demographics, `job_role`, `job_level` (`1–5`), `monthly_income` (`>0`), `hire_date`, `years_at_company`, `attrition` (`Y/N`), `overtime` (`Y/N`), `department_id` FK, nullable self-referencing `manager_id` FK.
- `Employee_History` (`46,754` rows): Append-only log (`history_id`, `employee_id`, `department_id`, `job_role`, `job_level`, `monthly_income`, `effective_date`).
- `Projects` (`18` rows): `project_id`, `project_name`, `department_id`, `start_date`, nullable `end_date`, `status` (`Planned`, `Active`, `On Hold`, `Completed`, `Cancelled`), `budget`.
- `Assignments` (`90,130` rows): Bridge table linking `Employees` and `Projects` with `role_on_project`, `allocation_pct` (`(0, 100]`), `assigned_date`, nullable `end_date`.
- `Reviews` (`100,000` rows): `review_id`, `employee_id`, nullable `project_id`, `review_date`, `performance_rating` (`1–5`), `job_satisfaction` (`1–4`), `work_life_balance` (`1–4`), `environment_satisfaction` (`1–4`), `reviewer_comments`.

### C. Analytical Star Schema (`employee_dwh`) — [`sql/03_ddl_olap.sql`](sql/03_ddl_olap.sql)
- `Dim_Department` (`3` rows): Surrogate `department_key`, business `department_id` UK, `department_name`.
- `Dim_Employee` (`146,754` rows): Surrogate `employee_key`, non-unique business `employee_id`, tracked attributes, `attrition`/`overtime` (nullable for historical rows), `start_date`, `end_date` (`9999-12-31` if active), `is_current` (`0`/`1`).
- `Dim_Project` (`19` rows): `18` OLTP projects + reserved `project_key = -1` (`'No Project'`, `project_id = -1`).
- `Dim_Date` (`7,670` rows): Integer `YYYYMMDD` `date_key` covering `2015-01-01` through `2035-12-31`.
- `Fact_PerformanceReviews` (`100,000` rows): Grain = 1 row per `Reviews.review_id` (`uq_fact_review_id`), linking `employee_key`, `department_key`, `project_key` (`-1` when OLTP `project_id IS NULL`), `date_key`, 4 rating measures, and `attrition_flag`.

*(Diagrams: [`docs/diagrams/er_oltp.mmd`](docs/diagrams/er_oltp.mmd), [`docs/diagrams/er_oltp.drawio`](docs/diagrams/er_oltp.drawio), [`docs/diagrams/star_olap.mmd`](docs/diagrams/star_olap.mmd), [`docs/diagrams/star_olap.drawio`](docs/diagrams/star_olap.drawio).)*

---

## 7. ETL Workflow & Stored Procedures

| Script / Procedure | Purpose | Idempotency & Transaction Strategy |
|---|---|---|
| `sql/04_load_oltp_from_staging.sql` | Loads `Departments`, `Employees`, `Employee_History` from staging | Explicit `START TRANSACTION`/`COMMIT` with `WHERE NOT EXISTS` |
| `sql/04b_seed_oltp_operational_data.sql` | Deterministic seed for 18 `Projects`, 90,130 `Assignments`, 100,000 `Reviews` | CRC32 hashing + `WHERE NOT EXISTS` |
| `sp_load_dim_department()` | Syncs `Departments` → `Dim_Department` | Null-safe `<=>` updates + `INSERT ... WHERE NOT EXISTS` (preserves surrogate keys) |
| `sp_load_dim_project()` | Syncs `Projects` → `Dim_Project` | Preserves surrogate keys and protects `project_key = -1` |
| `sp_scd2_dim_employee_single(p_employee_id)` | Reconstructs initial timeline or expires & inserts incremental version for 1 employee | Handles same-day updates in place (`2b`), missing dept guards (`SIGNAL 45000`) |
| `sp_scd2_dim_employee()` | Set-based full SCD2 initial reconstruction + incremental sync for 100K+ rows | Avoids slow 100K cursor loops via CTEs and `ROW_NUMBER()`/`LEAD()` |
| `sp_load_fact_reviews()` | Loads/synchronizes `Fact_PerformanceReviews` | Integrity guards (`SIGNAL 45000`), `COALESCE(project_id, -1)`, `<=>` change sync |
| `sp_run_full_etl()` | Orchestrates Dept → Project → Employee SCD2 → Fact Reviews | Step-atomic (each child SP commits/rolls back independently); safe to rerun |

---

## 8. SCD Type 2 Implementation & Example

When an employee's `department_id`, `job_role`, `job_level`, or `monthly_income` changes via `EmployeeManager.update_employee_department()`:
1. Inside an OLTP transaction, the prior OLTP state is appended to `employee_oltp.Employee_History` with `effective_date`, and `employee_oltp.Employees` is updated.
2. After OLTP commits, `sp_scd2_dim_employee_single(employee_id)` expires the prior active `Dim_Employee` row (`is_current = 0`, `end_date = effective_date - 1 day`) and inserts the new current row (`is_current = 1`, `end_date = '9999-12-31'`).

Example verified timeline (`employee_id = 35` in `employee_dwh.vw_employee_scd_history`):
- **Versions 1–3 (`is_current = 0`):** Sequential historical `start_date`/`end_date` intervals with `attrition = NULL` and `overtime = NULL` (since `Employee_History` does not record historical attrition/overtime).
- **Version 4 (`is_current = 1`):** Active state through `9999-12-31` with `attrition` and `overtime` populated from `employee_oltp.Employees`.

During `sp_load_fact_reviews()`, each review joins `Dim_Employee` using `r.review_date BETWEEN de.start_date AND de.end_date` and sets `Fact_PerformanceReviews.department_key` from that historical `Dim_Employee` version's `department_id`.

---

## 9. Analytical SQL Features

Defined in [`sql/08_analytics_queries.sql`](sql/08_analytics_queries.sql):

| View | SQL Techniques | Purpose |
|---|---|---|
| `vw_kpi_summary` | CTEs, `CROSS JOIN`, conditional aggregation, `NULLIF` | Global headcount, reviews, avg rating, snapshot attrition, active projects |
| `vw_kpi_by_department` | CTEs, `LEFT JOIN`, `COALESCE`, `NULLIF` | Department headcount & review reconciliation |
| `vw_yoy_performance_trend` | CTE + `LAG() OVER (PARTITION BY department_name ORDER BY year)` | Yearly review counts, avg rating, prior year rating, YoY delta |
| `vw_top_performers_by_department` | CTE + `DENSE_RANK()` + `ROW_NUMBER()` tie-breaker | Ranks employees within each department without collapsing ties |
| `vw_attrition_risk_by_department` | Current-row filter (`is_current = 1`), conditional aggregation, `NULLIF` | Observed snapshot attrition, overtime %, and satisfaction averages |
| `vw_project_bottlenecks` | CTEs, `DENSE_RANK()`, `CASE` classification, `NULLIF` | Allocation %, review coverage %, workload rank, bottleneck indicator |
| `vw_employee_scd_history` | `ROW_NUMBER() OVER (PARTITION BY employee_id ORDER BY start_date, employee_key)` | Chronological SCD2 timeline per employee |

---

## 10. Python OOP Architecture & Design Patterns

- **Singleton (`src/db_manager.py`):** `DatabaseConnection` uses double-checked locking (`threading.Lock`) to reuse per-schema MySQL connections (`staging`, `oltp`, `dwh`) with stale-connection `ping(reconnect=True)` recovery, `transaction()` commit/rollback context manager, and secret-safe `DatabaseError`.
- **Delegation over Singleton Inheritance Collision (`src/managers/base_manager.py`):** `BaseManager` delegates queries/writes via `self.db` (`DatabaseConnection.get_instance()`) rather than overwriting `_instance`, so `EmployeeManager`, `ProjectManager`, `ReviewManager`, and `AnalyticsManager` remain distinct instantiable manager objects sharing one `DatabaseConnection`.
- **Entities (`src/entities/`):** `Employee`, `Project`, `Review` dataclasses enforce schema-aligned bounds (`job_level 1–5`, `performance_rating 1–5`, satisfaction `1–4`, `allocation_pct (0, 100]`, date coercion) alongside shared helpers in `_helpers.py` (`DIM_DATE_MIN = 2015-01-01` to `DIM_DATE_MAX = 2035-12-31`).
- **Factory & Mock Parity (`src/factory.py`, `src/mocks/mock_managers.py`):** `get_managers()` inspects `should_use_mock()` (`USE_MOCK=1` or `st.secrets["USE_MOCK"]`) to return either live MySQL managers or shared-`_DemoStore` mock managers without opening MySQL connections in demo mode.
- **OLTP/DWH Split Failure Handling (`src/managers/employee_manager.py`):** `update_employee_department(..., return_details=True)` returns `DepartmentChangeResult(updated, oltp_committed, dwh_synced, error_message)` (and default callers raise `SCD2SyncError`) so the UI reports OLTP commit success separately if the downstream DWH procedure fails.

---

## 11. Streamlit Application Pages

Entrypoint: [`app/streamlit_app.py`](app/streamlit_app.py) (`st.navigation` + session-cached `AppShellState` in [`app/shell.py`](app/shell.py)).

| Page | Key Workflows |
|---|---|
| **Home / Overview** (`0_Home_Overview.py`) | Runtime mode banner (`Real MySQL` vs `[DEMO] Mock Mode`), configured schemas, OLTP vs DWH overview, navigation guide |
| **Employee Management** (`1_Employee_Management.py`) | Paginated directory & ID/name search, onboarding (`Employee`), attribute updates (read-only ID/Dept), dedicated department transfer + OLTP/DWH split status + SCD2 timeline |
| **Project Management** (`2_Project_Management.py`) | Searchable/filterable directory, project creation & updates (read-only ID), employee assignment with pre-submit existing allocations + non-blocking `>100%` warning, assignment directory |
| **Performance Reviews** (`3_Performance_Reviews.py`) | Paginated review directory (Employee/Project/Date-range filters), review submission with employee lookup & `"No Project (NULL)"`, individual inspection & controlled updates |
| **Analytics Dashboard** (`4_Analytics_Dashboard.py`) | KPI cards, Plotly YoY line chart, DB-side paginated `DENSE_RANK` top performers (`top_performers_summary` + `LIMIT`/`OFFSET`), Plotly attrition bar chart with descriptive disclaimer, Plotly project bottlenecks chart, single-employee SCD2 explorer, `@st.cache_data(ttl=300)` + **Refresh Analytics Data** |

---

## 12. Synthetic Data Generation & Dataset Statistics

- **Original Dataset (`data/raw/WA_Fn-UseC_-HR-Employee-Attrition.csv`):** `1,470` rows × `35` columns (`0` missing values, `0` duplicates, `EmployeeNumber` `1..2068`). All 35 IBM columns are preserved verbatim for these 1,470 rows.
- **Synthesized Employees (`data/synthesized/employees_synthesized.csv`, `16.24 MB`):** Scaled to **`100,000` unique employees** (`EmployeeNumber` `1..100,000` gaps filled cleanly, matching empirical IBM joint distributions) plus deterministic Faker `FirstName` and `LastName`.
- **Synthesized History (`data/synthesized/employee_history_synthesized.csv`, `2.92 MB`):** **`46,754` historical records** across `25%` (`25,000`) of employees (`1`–`3` chronological career moves each prior to `2025-12-31`, no duplicate effective dates per employee).
- **Seeded Operational & DWH Totals (Live MySQL):** `Departments: 3`, `Projects: 18` (`10 Active`), `Assignments: 90,130`, `Reviews: 100,000`, `Dim_Department: 3`, `Dim_Project: 19` (incl. `-1`), `Dim_Date: 7,670`, `Dim_Employee: 146,754`, `Fact_PerformanceReviews: 100,000`. Global KPI: `avg_rating = 3.1548`, observed `attrition_count = 16,211` (`16.21%`).

---

## 13. Setup & Installation

### Prerequisites
- Python `3.10` (`C:\Users\HP\AppData\Local\Programs\Python\Python310\python.exe` on Windows)
- MySQL Server `8.0` running locally (optional if running exclusively in `USE_MOCK=1` demo mode)
- Original IBM HR CSV placed at `data/raw/WA_Fn-UseC_-HR-Employee-Attrition.csv` (required only if re-running the data synthesizer)

### 1. Virtual Environment & Dependencies
```powershell
C:\Users\HP\AppData\Local\Programs\Python\Python310\python.exe -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### 2. Environment & Secrets Configuration
Copy `.env.example` to `.env` (never commit `.env` or real passwords):
```powershell
Copy-Item .env.example .env
```
Edit `.env`:
- Set `DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASSWORD`, `DB_NAME_STAGING`, `DB_NAME_OLTP`, `DB_NAME_DWH`.
- Set `USE_MOCK=0` for real MySQL or `USE_MOCK=1` for demonstration mode.

For Streamlit Cloud-style config, copy `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml` (also gitignored) and fill in `[database]` credentials.

### 3. MySQL Schema & ETL Execution Order
Run the SQL scripts in MySQL Workbench or `mysql` CLI in this exact sequence (after loading staging via Python in step 14):
1. `sql/01_ddl_staging.sql` (creates `employee_staging` tables)
2. `sql/02_ddl_oltp.sql` (creates `employee_oltp` tables)
3. `sql/03_ddl_olap.sql` (creates `employee_dwh` tables + `-1` `No Project` member)
4. `sql/09_dim_date_seed.sql` (seeds `Dim_Date` for `2015-01-01..2035-12-31`)
5. *(Run `python -m synthesizer.synthesize` and `python -m synthesizer.load_staging` here)*
6. `sql/04_load_oltp_from_staging.sql`
7. `sql/04b_seed_oltp_operational_data.sql`
8. `sql/05_sp_dimensions.sql`
9. `sql/06_sp_scd2_employee.sql`
10. `sql/07_sp_facts_and_orchestrator.sql`
11. Execute `CALL employee_dwh.sp_run_full_etl();`
12. `sql/08_analytics_queries.sql` (creates analytical views)

---

## 14. Running the Pipeline & Application

```powershell
# Activate virtual environment
.\.venv\Scripts\Activate.ps1

# 1. Generate 100,000 employees + 46,754 SCD2 history CSVs
python -m synthesizer.synthesize --target-count 100000 --seed 42

# 2. Load staging CSVs into MySQL employee_staging (use --truncate only for full reload)
python -m synthesizer.load_staging --batch-size 5000 --truncate

# 3. Launch the Streamlit application
streamlit run app/streamlit_app.py
```

---

## 15. Mock / Demo Mode (`USE_MOCK=1`)

To evaluate the application without installing or connecting to MySQL:
```powershell
$env:USE_MOCK="1"
streamlit run app/streamlit_app.py
```
- The sidebar displays `[DEMO] Mock Mode` and all pages show a `[DEMO]` warning banner stating that changes stay in the in-memory `_DemoStore` for the current session and are **not persisted to MySQL**.
- The login screen offers a clearly marked demo role selector for Admin, HR, Project Manager, or Analyst. These are demo identities, not production accounts.
- Clicking **Reset Demo Session** in the sidebar restores initial fixture records cleanly.

---

## 16. Authentication & Role-Based Access

Real mode (`USE_MOCK=0`) requires the RBAC tables in `employee_oltp`. Apply the existing OLTP schema first, then run `sql/10_ddl_rbac.sql` with a MySQL account allowed to create the tables. The migration is idempotent and seeds only role definitions; it does not create a default user or password.

Create the first Admin interactively after applying the migration:
```powershell
python -m src.bootstrap_admin
```
The command prompts for a username and password without echoing the password. Passwords must be at least 12 characters and are stored as salted PBKDF2-HMAC-SHA256 hashes. Do not put an Admin password in source control, `.env.example`, or deployment configuration. Additional accounts and role changes are managed from the Admin-only **User & Role Management** page.

| Role | Home | Employees | Projects | Reviews | Analytics | User management |
|---|---|---|---|---|---|---|
| Admin | View | Full access | Full access | Full access | Full access | Full access |
| HR | View | Full access | Read-only | Read-only | Full access | No access |
| Project Manager | View | Directory only | Full access | View and submit | KPI/project sections | No access |
| Analyst | View | No access | No access | No access | Read-only | No access |

Navigation visibility and page guards are backed by permission checks in the managers. Directly invoking a protected manager operation without the appropriate authenticated principal is denied. Real mode fails closed when the migration is absent; the app does not silently switch to demo mode or run DDL at startup.

### Railway deployment

- Set `USE_MOCK=0` and provide `DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASSWORD`, `DB_NAME_STAGING`, `DB_NAME_OLTP`, and `DB_NAME_DWH` as Railway variables (or configure the equivalent Streamlit secrets).
- Use a MySQL application account with the required runtime access. Apply the schema and RBAC migration as a deliberate deployment step using an account with DDL permissions; do not grant the web process broader privileges just to make startup migrations succeed.
- Run `python -m src.bootstrap_admin` once against the Railway database from a trusted environment with the deployment's database settings. Do not enable public access until the migration and first Admin account are ready.
- If auth setup is incomplete or the database is unavailable, real mode displays a setup/connection error rather than exposing unauthenticated pages.

## 17. Running Tests

```powershell
# Run full suite (unit tests, SQL/live MySQL verification, Streamlit AppTest, E2E QA)
pytest -v

# Run UI & integration tests only (mock + isolated live checks)
pytest -v tests/test_streamlit_shell.py tests/test_employee_management_ui.py tests/test_project_management_ui.py tests/test_performance_reviews_ui.py tests/test_analytics_dashboard_ui.py tests/test_e2e_integration.py
```
Live MySQL tests require a configured database and any repository-provided source datasets; tests that need unavailable local fixtures may be skipped or fail with a setup-specific message.

---

## 18. Known Limitations & Architectural Decisions

- **Immediate vs. Batch ETL Synchronization:** `EmployeeManager.add_employee(..., sync_dwh=True)`, `update_employee()`, and `update_employee_department()` immediately invoke `sp_scd2_dim_employee_single` for `Dim_Employee`. However, `ProjectManager` and `ReviewManager` write only to `employee_oltp`; new OLTP `Projects` and `Reviews` require running `sp_load_dim_project()`, `sp_load_fact_reviews()`, or `sp_run_full_etl()` to appear in `employee_dwh` views.
- **OLTP-First Commit on Department Change:** MySQL stored procedures cannot join a Python outer transaction because `sp_scd2_dim_employee_single` executes `START TRANSACTION`/`COMMIT`. If OLTP commits and DWH sync fails, `DepartmentChangeResult` / `SCD2SyncError` explicitly surfaces the split outcome.
- **Descriptive Snapshot Attrition Semantics:** `Fact_PerformanceReviews.attrition_flag` and `vw_attrition_risk_by_department` reflect the observed dataset snapshot (`Employees.attrition`), **not** point-in-time historical attrition or a predictive model; using `attrition_flag` to predict historical reviews introduces target leakage.
- **Unavailable Source Fields:** The IBM dataset omits employee names (synthesized via Faker for current snapshots and mapped to historical `Dim_Employee` rows), supervisor reporting IDs (`Employees.manager_id` seeded as `NULL`), and historical attrition/overtime (`NULL` on `Dim_Employee` rows where `is_current = 0`).
- **Assignment Concurrency:** `ProjectManager.assign_employee()` locks `Employees` and matching `Assignments` via `SELECT ... FOR UPDATE`, but MySQL 8.0 has no cross-row exclusion constraint at the DDL level for writers bypassing `ProjectManager`.

---

## 19. Deployment Status & Future Work

- **Current Status:** Verified locally against **MySQL Server 8.0.46** and **Streamlit 1.65.0** (plus `[DEMO]` mock mode). Cloud MySQL provisioning and Streamlit Community Cloud deployment are **not yet executed**.
- **Planned Next Steps:** Provision a managed Cloud MySQL 8.0 instance with TLS (`DB_SSL_CA`), execute schema/ETL scripts (`01`–`09`) remotely, configure `.streamlit/secrets.toml` in Streamlit Community Cloud, and schedule automated ETL refreshes for newly entered OLTP reviews and projects.

---

## 20. Credits & Dataset Attribution

- **Original Dataset:** *IBM HR Analytics Employee Attrition & Performance* (`WA_Fn-UseC_-HR-Employee-Attrition.csv`, 1,470 records, 35 columns — see [`data/raw/SOURCE.md`](data/raw/SOURCE.md)).
- **Synthetic Names & Scaling:** Deterministic augmentation generated with `Faker`, `numpy`, and `pandas` in [`synthesizer/synthesize.py`](synthesizer/synthesize.py).
