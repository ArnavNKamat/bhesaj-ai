# BHESAJ AI — Predict. Prevent. Protect.

BHESAJ AI is an AI-powered **Medicine Supply Intelligence Platform** that helps healthcare
facilities monitor medicine inventory, spot shortages and surplus, reduce expiry wastage, and
share stock across facilities.

> **Project status: Phase 3 — Predictive Stockout & Expiry Intelligence.**
> Adds transparent, rule-based demand forecasting, day-by-day FEFO stockout projection,
> safety-stock planning estimates, batch expiry wastage simulation, and the `/analytics/`
> dashboard. Redistribution, procurement planning, and the AI assistant are **not** built yet.

All data in this repository is **synthetic**. No real facilities, patients or healthcare data
are used or stored.

## Tech stack

Python · Flask · SQLite · HTML5 · CSS3 · vanilla JavaScript · Werkzeug (password hashing) · pytest

## Windows setup and run (PowerShell)

Requires Python 3.10 or newer (`python --version`).

```powershell
# 1. Go to the project folder
cd bhesaj-ai

# 2. Create and activate a virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1
#    (If PowerShell blocks the script, run once:
#     Set-ExecutionPolicy -Scope CurrentUser RemoteSigned)

# 3. Install dependencies
pip install -r requirements.txt

# 4. Create your local settings file and set a secret key
copy .env.example .env
python -c "import secrets; print(secrets.token_hex(32))"
#    Paste the printed value after SECRET_KEY= in the .env file

# 5. Create the database tables, then load the synthetic demo data
python -m database.init_db
python -m database.seed

# 6. Start the app
python app.py
```

Open <http://127.0.0.1:5000> in your browser.

Useful extras:

```powershell
python -m pytest                    # run the automated tests
python -m database.seed --reset     # wipe the database and reseed from scratch
python -m database.init_db --reset  # delete the database and create empty tables
```

## Demo accounts

The seed script creates these accounts. All share one password for local demos:

| Username | Role | Sees |
|---|---|---|
| `admin` | Administrator | Everything, plus Users / Facilities / Medicines pages |
| `manager.a` | Facility Manager | Panaji Central Health Centre only (can add batches) |
| `manager.b` | Facility Manager | Margao District Health Centre only |
| `manager.c` | Facility Manager | Ponda Primary Health Centre only |
| `coordinator` | Supply Coordinator | Goa network-wide inventory & intelligence |

Default password: `BhesajDemo@2026`. To use a different one, set `BHESAJ_DEMO_PASSWORD` in
`.env` before running `python -m database.seed --reset`. These are demonstration accounts only —
create your own users and never reuse this password anywhere real.

## What works in Phase 2

- **Login / logout** with Werkzeug-hashed passwords and signed session cookies.
- **Server-side roles** (checked on every request, not just hidden in the menu):
  - *Administrator* — manages users, facilities and medicines; manages inventory, batches,
    consumption and deliveries across all active facilities; views full activity history.
  - *Facility Manager* — views and manages batches, FEFO consumption, deliveries and activity
    history for **their own facility only**.
  - *Supply Coordinator* — read-only network-wide visibility across inventory, batches,
    deliveries and audit history.
- **Inventory Management Dashboard** (`/inventory/`) — displays medicines available, usable
  inventory units, low-stock medicines, batches nearing expiry (≤30 days), expired batches
  (excluded from usable totals), recent activity, and filters by search query, category,
  facility, expiry status, and stock status.
- **Batch Management** — add batches, inspect batch details and history, edit batch metadata
  (without silently overwriting quantities), and record audited stock adjustments (`0 <= remaining <= received`).
- **FEFO Consumption Recording** (`/inventory/consume`) — deducts stock from eligible
  non-expired batches ordered earliest expiry first, splits across batches when needed, and
  rolls back atomically if total usable stock is insufficient.
- **Incoming Deliveries** (`/inventory/deliveries/`) — schedule shipments, track status
  (`scheduled`, `in_transit`, `delayed`, `delivered`, `cancelled`), receive actual quantities
  into a new or existing batch inside a transaction, and block duplicate receipts.
- **Append-only Audit Log** (`/inventory/history`) — records user, facility, medicine, batch,
  transaction type, previous/new quantities, delta and notes in `inventory_transactions`.
- **Overview Dashboard & Chart APIs** (`/dashboard`, `/api/dashboard/charts`,
  `/api/dashboard/medicine-series/<id>`) — Goa network KPIs, inventory health doughnut,
  historical vs. forecasted medicine consumption line chart, stockout risk bars, expiry
  window distribution, facility comparison, surplus-shortage matches, and recent alerts.
- **Facilities, Reports & Workspaces** — Goa North/South facility network overview and
  drilldowns (`/facilities/`), 5 role-scoped reports with CSV export (`/reports/`), read-only
  redistribution preview (`/redistribution/`), procurement planning (`/procurement/`), and
  settings (`/settings/`).
- **Predictive Intelligence (`/analytics/`)** — read-only decision-support views for
  demand forecasting (`/analytics/forecasting`), stockout risk (`/analytics/stockout`), and
  batch expiry wastage (`/analytics/expiry`), strictly scoped by role and facility.
- **Health check** — `GET /health` returns `{"status": "ok"}` (HTTP 503 if the database is down).
- Input validation on every form, CSRF protection on every POST, friendly error pages, and
  security headers (including a strict Content-Security-Policy — no inline scripts or styles).

## Project structure

```
bhesaj-ai/
├── app.py                  Flask app factory and entry point
├── config.py               Settings read from environment variables / .env
├── requirements.txt
├── pytest.ini
├── .env.example            Template for your private .env (never committed)
├── .gitignore
├── database/
│   ├── schema.sql          All 10 tables, constraints, triggers and indexes
│   ├── db.py               Connection helper, transaction manager, schema upgrader
│   ├── history.py          Audit-trail backfill for pre-existing / seeded stock
│   ├── init_db.py          Creates/upgrades the tables safely
│   └── seed.py             Loads synthetic demo data
├── intelligence/           Transparent Phase 3 prediction engines (read-only)
│   ├── forecasting.py        Weighted Moving Average demand forecasting
│   ├── stockout.py           Day-by-day FEFO stockout & safety-stock engine
│   └── expiry.py             FEFO batch expiry & wastage simulation
├── models/                 SQL queries (parameterized), one file per area
│   ├── user.py  facility.py  medicine.py  inventory.py  delivery.py  transaction.py
├── routes/                 Flask blueprints
│   ├── auth.py  dashboard.py  inventory.py  deliveries.py  analytics.py
│   └── facilities.py  reports.py  workspace.py  admin.py  health.py
├── services/               Logic shared by the routes
│   ├── auth_service.py     Password hashing and login check
│   ├── access_control.py   @login_required and @roles_required
│   ├── security.py         CSRF token + safe-redirect check
│   ├── validation.py       Form validation
│   ├── dashboard_service.py  KPIs, charts, facility comparison, alerts
│   ├── inventory_service.py  Dashboard KPIs, FEFO consumption, batch edits/adjustments
│   ├── delivery_service.py   Transactional delivery receipt and status updates
│   ├── analytics_service.py  Bulk-loaded orchestration for Modules A, B, and C
│   ├── facilities_service.py Goa district network overview & facility drilldown
│   └── reports_service.py    Report builders & formula-safe CSV export
├── templates/              Jinja2 HTML pages
├── static/css/style.css    Deep-navy & teal SaaS dashboard styles
├── static/js/app.js        Password toggle, table search, confirmations, batch modal
├── static/js/charts.js     CSP-safe local Canvas chart renderers
└── tests/                  pytest suite
```

## Database relationships

```
facilities 1──* users                 (a facility manager belongs to one facility)
facilities 1──* inventory_batches *──1 medicines
inventory_batches 1──* consumption    (daily usage is drawn from a specific batch)
inventory_batches 1──0..1 deliveries  (a delivered shipment creates its batch)
facilities 1──* deliveries *──1 medicines
facilities 1──* procurement *──1 medicines,  users 1──* procurement (requested_by)
medicines 1──* transfers,  facilities 1──* transfers (from and to),  users 1──* transfers
alerts → optional links to facilities, medicines and inventory_batches
```

Key rules enforced by the database itself: foreign keys are switched on for every connection;
`quantity_remaining` is never negative or above `quantity_received`; expiry must be after the
received date; a batch number is unique per facility and medicine; a facility manager must have a
facility (other roles must not); a transfer cannot go from a facility to itself.

## Security notes

- No secrets in the code: `SECRET_KEY` comes from `.env` (ignored by Git).
- Passwords are stored only as salted Werkzeug hashes; login errors never reveal whether the
  username exists.
- All SQL uses `?` / named parameters — user input is never pasted into queries.
- The `instance/` folder (holding the SQLite file) and `.env` are in `.gitignore`.
- The dev server listens on `127.0.0.1` only. For anything beyond a local demo, run behind a
  production server with HTTPS, set `SESSION_COOKIE_SECURE=1`, and add login rate limiting.

## Predictive intelligence methodology (Phase 3)

> **Important:** All predictions are transparent arithmetic estimates derived from historical
> consumption and current inventory records. They are decision-support indicators, **not**
> machine-learning predictions, clinical assessments, or guaranteed service-level outcomes.

### 1. Demand forecasting (`intelligence/forecasting.py`)

Uses a **Weighted Moving Average** across up to three trailing complete 7-day periods ending
yesterday (`today - 1`), so incomplete current-day or partial starter weeks never skew totals:

$$\text{Weighted Weekly Demand} = \frac{1 \cdot D_1 + 2 \cdot D_2 + 3 \cdot D_3}{1 + 2 + 3}$$

$$\text{Daily Demand} = \frac{\text{Weighted Weekly Demand}}{7}, \qquad \text{Monthly Demand (30d)} = \text{Daily Demand} \times 30$$

- Data-quality categories: **High** (3 complete 7-day periods), **Medium** (2 complete periods, weights `1:2`), **Low** (1 complete period), or **Insufficient data** (`< 1` complete 7-day period).
- Missing consumption days are **not** silently treated as zero (the schema stores `quantity > 0` only).

### 2. Stockout projection & safety stock (`intelligence/stockout.py`)

- **Usable inventory:** Non-expired (`expiry_date >= today`), non-empty batches only. Pending deliveries are excluded from current usable stock.
- **Day-by-day FEFO projection (60-day planning horizon):** Starts with current usable batches, drops batches as they expire, adds `scheduled`, `in_transit`, and future `delayed` deliveries only on their valid expected arrival dates (`>= today`), and deducts forecast daily demand in FEFO order. Overdue (`expected_date < today`) and `cancelled` deliveries are excluded.
- **Safety stock planning estimate:** `Safety Stock = Z × Daily Demand Std Dev × √Lead Time`, using `Z = 1.65` (an assumed 95% one-sided planning target, not a real-world guarantee) and `Lead Time = 7 days`. Unavailable when historical data is insufficient.
- **Stockout risk thresholds:** `CRITICAL` (≤ 3 days), `HIGH` (≤ 7 days), `MEDIUM` (≤ 14 days), `LOW` (> 14 days within horizon), `SAFE` (no stockout within 60-day horizon), `INSUFFICIENT_DATA`. Safety-stock breaches are flagged separately.

### 3. Expiry intelligence (`intelligence/expiry.py`)

- Simulates all active batches of a `(facility, medicine)` pair together in FEFO order so earlier-expiring batches absorb demand before later batches.
- **Expiry risk thresholds:** `EXPIRED` (`< 0` days), `CRITICAL` (`0–7` days), `HIGH` (`8–15` days), `WARNING` (`16–30` days), `UPCOMING` (`31–60` days), `SAFE` (`> 60` days **only** when projected demand consumes the batch before expiry; otherwise elevated to `WARNING`), and `INSUFFICIENT_DATA`.
- Predictions never automatically transfer or discard stock.

### Limitations

- Assumes recent 3-week weighted demand continues smoothly over the projection horizon (does not model seasonality, outbreaks, or clinic closures).
- Scheduled incoming deliveries without batch expiry metadata are modeled with a 365-day virtual shelf life once they arrive on their expected date.

## Not in Phase 3 (planned for later)

AI chatbot assistant · automated redistribution recommendations · procurement planning ·
editing/deactivating users, facilities and medicines.
