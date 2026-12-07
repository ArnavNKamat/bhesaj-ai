# BHESAJ AI — Predict. Prevent. Protect.

BHESAJ AI is a **Goa-inspired simulated Medicine Supply Intelligence Platform** designed to demonstrate how healthcare networks can monitor medicine inventory, predict shortages, reduce expiry wastage, coordinate inter-facility redistribution, and model daytime vs. 24-hour dispensary availability.

> **Demonstration Environment — 100% Synthetic Data**
> 1. BHESAJ is a **Goa-inspired simulated medicine supply intelligence platform**.
> 2. **All operational facilities, pharmacies, staff, contacts, and inventory records are synthetic.** No real pharmacies, real storefront photographs, real phone numbers, real patients, or real-world availability claims are used.
> 3. The interactive Goa map uses **illustrative demonstration locations** and synthetic coordinates.
> 4. Demand forecasting (WMA `1:2:3`), safety-stock estimates (`Z=1.65`), stockout projections, and FEFO expiry wastage calculations operate exclusively on **simulated consumption and batch history**.
> 5. The read-only **AI Assistant** answers questions strictly from the application's synthetic demonstration database and never claims real-world pharmacy availability.

## Tech Stack

Python · Flask · SQLite · HTML5 · CSS3 · Vanilla JavaScript · Leaflet (illustrative map) · Canvas Charts · Werkzeug (password hashing) · pytest

## Synthetic Goa Demonstration Network

`database/seed.py` and `database/goa_pharmacies_data.py` populate a coherent, completely fictional healthcare distribution network inspired by North and South Goa:

- **10 Fictional Health Centres & Hospitals** (`FAC-PNJ` .. `FAC-PRN`): e.g. *Panaji Central Health Centre*, *Bambolim Medical Institute Store*, *Margao District Health Centre*, *Mapusa Regional Health Centre*, *Ponda Primary Health Centre*, *Vasco Community Health Centre*, *Canacona Primary Health Centre*, *Bicholim Community Health Centre*, *Curchorem Primary Health Centre*, and *Pernem Rural Clinic*.
- **12 Fictional Pharmacies** (`PHM-PNJ` .. `PHM-PRN`): 8 in North Goa and 4 in South Goa, including **4 24-hour night-duty shift dispensaries** and **8 daytime shift dispensaries** to model overnight request queuing.
- **15 Essential Medicines** (`MED-001` .. `MED-015`) with synthetic FEFO batches, 30-day consumption histories, deliveries, and intentional demonstration scenarios (critical Paracetamol shortage at Panaji, Bambolim surplus, Ponda Azithromycin expiry wastage, Canacona ORS short expiry, Margao delayed Amoxicillin delivery, Pernem insufficient-history edge case).
- **Custom BHESAJ Vector Visuals**: All facility and dispensary cards use bespoke navy/teal/white SVG illustrations under `static/img/illustrations/` (zero external image scraping, zero stock/real storefront photos).

## Windows Setup & Run (PowerShell)

Requires Python 3.10+ (`python --version`).

```powershell
# 1. Go to the project folder
cd bhesaj-ai

# 2. Create and activate a virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1
#    (If PowerShell blocks activation once:
#     Set-ExecutionPolicy -Scope CurrentUser RemoteSigned)

# 3. Install dependencies
pip install -r requirements.txt

# 4. Create your local environment file and set a secret key
copy .env.example .env
python -c "import secrets; print(secrets.token_hex(32))"
#    Paste the generated value after SECRET_KEY= in .env

# 5. Initialize SQLite tables and load synthetic Goa demo data
python -m database.init_db
python -m database.seed

# 6. Start the local server
python app.py
```

Open <http://127.0.0.1:5000> in your browser.

Useful commands:

```powershell
python -m pytest                    # run the full automated test suite
python -m database.seed --reset     # wipe and reseed the synthetic demo database
python -m database.init_db --reset  # recreate empty database tables
```

## Optional Environment Variables (`.env`)

- `SECRET_KEY` — required in non-test environments to sign session cookies.
- `ADMIN_CONTACT_EMAIL`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_USE_TLS` — optional SMTP relay for demonstration Contact Admin and onboarding notifications (defaults cleanly to logging locally in `email_outbox`).
- `GEMINI_API_KEY` / `BHESAJ_GEMINI_MODEL` (default `gemini-2.5-flash`) — optional Google Gemini API phrasing for the read-only AI Assistant.
- `OPENAI_API_KEY` or `BHESAJ_LLM_API_KEY` + `BHESAJ_LLM_ENDPOINT` (`BHESAJ_LLM_MODEL`) — optional OpenAI-compatible LLM phrasing (falls back cleanly to verified Python Q&A when unset).

## Seeded Accounts

| Username | Display Label | Role | Scope |
|---|---|---|---|
| `admin` | Administrator | Administrator | Full network, Users, Facilities, Medicines, and Requests & Inbox (`/admin/requests`) |
| `manager.a` | Manager (Panaji) | Facility Manager | Panaji Central Health Centre only (strictly isolated) |
| `manager.b` | Manager (Margao) | Facility Manager | Margao District Health Centre only (strictly isolated) |
| `manager.c` | Manager (Ponda) | Facility Manager | Ponda Primary Health Centre only (strictly isolated) |
| `coordinator` | Supply Coordinator | Supply Coordinator | Goa network-wide inventory, analytics, redistribution, procurement & manager access |

Default seeded password: `BhesajDemo@2026` (override via `BHESAJ_DEMO_PASSWORD` before seeding).

## Core Features

- **Public Portal (`/`)**: Includes a clear **Simulated Data** notice, live network counters, medicine availability finder (`/api/public/medicine-search`), illustrative Goa map (`/api/public/map`), **Contact Admin** form (`/contact-admin`), and **Request Manager Access** (`/apply-manager`).
- **Role-Based Access Control & Strict Isolation**: Server-side role enforcement across `admin`, `supply_coordinator`, and `facility_manager`, CSRF protection on every state-changing POST, Werkzeug password hashing, and strict CSP headers (zero inline styles or scripts).
- **Inventory, FEFO Consumption & Audit Log (`/inventory/`)**: Batch-level management, earliest-expiry-first consumption deductions, transactional delivery receipts (`/deliveries/`), and append-only `inventory_transactions` history.
- **Real-Time Clock & Background Sync**: Live ticking clock (`static/js/app.js`) and silent 15s/20s background polling across `/dashboard`, `/facilities/`, `/pharmacies/` (`/pharmacies/api/live`), and `/` without reloading the page.
- **Simulated Night Shift & Request Queue (`/facilities/`)**: Time-of-day preview (`Live`, `11:00`, `23:00`, `02:00`) and closed-facility medicine request queuing (`queued_until_open` -> `ready_for_pickup` / `dispatched`).
- **Predictive Supply Intelligence (`/analytics/`)**:
  - **Demand Forecasting (`/analytics/forecasting`)**: Weighted Moving Average (`1:2:3` over 3 complete 7-day periods).
  - **Stockout Projection (`/analytics/stockout`)**: Day-by-day FEFO simulation and 7-day safety stock (`Z=1.65`).
  - **Expiry Wastage (`/analytics/expiry`)**: Projected unused units across `<=7d`, `<=15d`, `<=30d`, and `<=60d` windows.
- **Redistribution, Procurement, Reports & Settings**: Surplus-to-shortage advisory transfers (`/redistribution/`), replenishment planning (`/procurement/`), formula-safe CSV exports (`/reports/`), and Light/Dark theme + density + widget preferences (`/settings/`).
- **Read-Only Site-Wide AI Assistant (`/api/assistant/ask`)**: Answers site navigation, facility/dispensary stock, analytics, and follow-up questions strictly from synthetic database truth, honoring Facility Manager isolation and optional Gemini/OpenAI phrasing.

## Project Structure

```text
bhesaj-ai/
├── app.py                        Flask app factory, CSP & request hooks
├── config.py                     Environment configuration (no secrets in code)
├── requirements.txt
├── pytest.ini
├── .env.example                  Template for local .env (ignored by Git)
├── database/
│   ├── schema.sql                SQLite schema, constraints, triggers & indexes
│   ├── db.py                     Connection helper & safe schema upgrades
│   ├── goa_pharmacies_data.py    12 fictional Goa demonstration pharmacies
│   ├── seed.py                   Synthetic Goa demo dataset generator (22 nodes)
│   ├── history.py                Audit-trail backfill
│   └── init_db.py                Database initializer
├── intelligence/                 Read-only arithmetic prediction engines
│   ├── forecasting.py            Weighted Moving Average (1:2:3)
│   ├── stockout.py               Day-by-day FEFO stockout & safety stock
│   └── expiry.py                 FEFO batch expiry wastage simulation
├── models/                       Parameterized SQL data-access modules
├── routes/                       Flask blueprints (public, auth, dashboard, inventory,
│                                 deliveries, analytics, facilities, pharmacies,
│                                 managers, reports, workspace, assistant, admin, health)
├── services/                     Business logic, RBAC, email outbox & AI assistant
├── templates/                    Jinja2 HTML5 templates (zero inline styles/emojis)
├── static/
│   ├── brand/                    BHESAJ SVG logos & favicon
│   ├── img/illustrations/        6 bespoke navy/teal/white healthcare SVG illustrations
│   ├── css/style.css             Responsive light/dark design system
│   ├── js/                       CSP-safe vanilla JS modules & Canvas charts
│   └── vendor/leaflet/           Local Leaflet library for illustrative Goa map
└── tests/                        Comprehensive pytest suite including synthetic-data integrity
```

## Security Notes

- No secrets in source code; `.env` and `instance/` are ignored by Git.
- Parameterized SQL queries throughout; strict CSRF enforcement and `Content-Security-Policy: default-src 'self'`.
- Demonstration system only — do not enter real patient information, real pharmacy registrations, or production passwords.
