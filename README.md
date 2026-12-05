# BHESAJ AI — Predict. Prevent. Protect.

BHESAJ AI is an AI-powered **Medicine Supply Intelligence Platform** that helps healthcare
facilities monitor medicine inventory, spot shortages and surplus, reduce expiry wastage, and
share stock across facilities.

> **Project status: Phase 1 — Foundation.**
> This phase delivers the database, login/roles, synthetic data and a basic dashboard.
> The AI assistant, stock-out predictions and redistribution algorithms are **not** built yet.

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
| `manager.a` | Facility Manager | Riverside Community Health Centre only (can add batches) |
| `manager.b` | Facility Manager | Hillview District Hospital only |
| `manager.c` | Facility Manager | Lakeshore Primary Health Centre only |
| `coordinator` | Supply Coordinator | Network-wide inventory |

Default password: `BhesajDemo@2026`. To use a different one, set `BHESAJ_DEMO_PASSWORD` in
`.env` before running `python -m database.seed --reset`. These are demonstration accounts only —
create your own users and never reuse this password anywhere real.

## What works in Phase 1

- **Login / logout** with Werkzeug-hashed passwords and signed session cookies.
- **Server-side roles** (checked on every request, not just hidden in the menu):
  - *Administrator* — creates users, facilities and medicines.
  - *Facility Manager* — views and adds inventory batches for **their own facility only**.
  - *Supply Coordinator* — views network-wide inventory. (Supply proposals arrive in a later
    phase; the `transfers` and `procurement` tables are already in the schema.)
- **Dashboard** — total facilities, medicines, usable inventory units, low-stock indicators and
  upcoming deliveries (scoped to the facility for managers).
- **Inventory page** — stock per medicine plus every batch with its expiry date; searchable.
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
│   ├── schema.sql          All 9 tables, constraints and indexes
│   ├── db.py               Connection helper (foreign keys switched on)
│   ├── init_db.py          Creates the tables
│   └── seed.py             Loads synthetic demo data
├── models/                 SQL queries (parameterized), one file per area
│   ├── user.py  facility.py  medicine.py  inventory.py  delivery.py
├── routes/                 Flask blueprints
│   ├── auth.py  dashboard.py  inventory.py  admin.py  health.py
├── services/               Logic shared by the routes
│   ├── auth_service.py     Password hashing and login check
│   ├── access_control.py   @login_required and @roles_required
│   ├── security.py         CSRF token + safe-redirect check
│   ├── validation.py       Form validation
│   ├── dashboard_service.py
│   └── inventory_service.py
├── templates/              Jinja2 HTML pages
├── static/css/style.css
├── static/js/app.js        Password show/hide and table search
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

## Not in Phase 1 (planned for later)

AI assistant · stock-out prediction · redistribution recommendations · editing/deactivating
users, facilities and medicines · supply proposal workflow.
