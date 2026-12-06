"""Database connection helpers.

Every connection turns on SQLite foreign-key enforcement (it is OFF by default
in SQLite) and returns rows that can be read by column name.
"""

import sqlite3
from contextlib import contextmanager
from pathlib import Path

from flask import current_app, g

from database.history import backfill_transaction_history

SCHEMA_FILE = Path(__file__).resolve().parent / "schema.sql"

# Columns added to existing tables after Phase 1. CREATE TABLE IF NOT EXISTS cannot add
# columns to a table that already exists, so upgrade_schema() adds them with ALTER TABLE.
# (Table and column names here are fixed constants, never user input.)
ADDED_COLUMNS = {
    "facilities": {
        "town": "TEXT CHECK (town IS NULL OR length(town) BETWEEN 2 AND 80)",
        "latitude": "REAL",
        "longitude": "REAL",
        "address": "TEXT CHECK (address IS NULL OR length(address) <= 240)",
        "phone": "TEXT CHECK (phone IS NULL OR length(phone) <= 40)",
        "email": "TEXT CHECK (email IS NULL OR length(email) <= 120)",
        "image_url": "TEXT CHECK (image_url IS NULL OR length(image_url) <= 240)",
        "is_24_hours": "INTEGER NOT NULL DEFAULT 0 CHECK (is_24_hours IN (0, 1))",
        "open_hour": "INTEGER NOT NULL DEFAULT 8 CHECK (open_hour BETWEEN 0 AND 23)",
        "close_hour": "INTEGER NOT NULL DEFAULT 20 CHECK (close_hour BETWEEN 0 AND 24)",
    },
    "medicines": {
        "strength": "TEXT CHECK (strength IS NULL OR length(strength) <= 60)",
        "dosage_form": "TEXT CHECK (dosage_form IS NULL OR length(dosage_form) <= 60)",
    },
    "inventory_batches": {
        "manufacturing_date": "TEXT CHECK (manufacturing_date IS NULL OR (date(manufacturing_date) IS NOT NULL AND date(manufacturing_date) = manufacturing_date))",
        "supplier_name": "TEXT CHECK (supplier_name IS NULL OR length(supplier_name) <= 120)",
    },
    "deliveries": {
        "received_quantity": "INTEGER CHECK (received_quantity IS NULL OR received_quantity > 0)",
        "received_by": "INTEGER REFERENCES users(id) ON DELETE RESTRICT",
        "notes": "TEXT CHECK (notes IS NULL OR length(notes) <= 500)",
    },
}


def connect(db_path):
    """Open a new SQLite connection with foreign keys enforced."""
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(db_path))
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def get_db():
    """Return the connection for the current request (opened on first use)."""
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE"])
    return g.db


def close_db(error=None):
    """Close the request's connection; registered as a Flask teardown handler."""
    connection = g.pop("db", None)
    if connection is not None:
        connection.close()


@contextmanager
def transaction(connection):
    """Run several statements as one all-or-nothing unit.

        with transaction(db):
            db.execute(...)   # step 1
            db.execute(...)   # step 2  - if anything raises, step 1 is rolled back too

    BEGIN IMMEDIATE takes SQLite's write lock up front, so two requests cannot both
    read the same stock level and then both change it.
    """
    if connection.in_transaction:
        raise RuntimeError("A transaction is already open on this connection")
    connection.execute("BEGIN IMMEDIATE")
    try:
        yield connection
    except BaseException:
        connection.rollback()
        raise
    else:
        connection.commit()


def _existing_columns(connection, table):
    return {row["name"] for row in connection.execute(f"PRAGMA table_info({table})")}


def upgrade_schema(connection):
    """Bring a database created by an earlier phase up to the current schema."""
    for table, columns in ADDED_COLUMNS.items():
        present = _existing_columns(connection, table)
        for column, definition in columns.items():
            if column not in present:
                connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

    # Deliveries marked delivered in Phase 1 received exactly what was expected.
    connection.execute("UPDATE deliveries SET received_quantity = quantity"
                       " WHERE status = 'delivered' AND received_quantity IS NULL")

    # Populate verified coordinates for Goa demonstration facilities when missing.
    goa_coords = [
        (15.4989, 73.8278, "FAC-PNJ"),
        (15.4638, 73.8584, "FAC-BMB"),
        (15.2891, 73.9642, "FAC-MRG"),
        (15.6025, 73.8188, "FAC-MAP"),
        (15.3930, 74.0057, "FAC-PND"),
        (15.3994, 73.8408, "FAC-VSC"),
        (15.0200, 74.0200, "FAC-CNC"),
        (15.6000, 73.9500, "FAC-BCH"),
        (15.2603, 74.1083, "FAC-CRC"),
        (15.6896, 73.7926, "FAC-PRN"),
    ]
    connection.executemany(
        "UPDATE facilities SET latitude = ?, longitude = ?"
        " WHERE code = ? AND (latitude IS NULL OR longitude IS NULL)",
        goa_coords,
    )
    connection.commit()

    # Expand facilities.facility_type CHECK constraint in-place to allow 'pharmacy' if needed.
    fac_meta = connection.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'facilities'"
    ).fetchone()
    if fac_meta and "'pharmacy'" not in (fac_meta["sql"] or ""):
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.executescript(
            """
            CREATE TABLE facilities_upgraded (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                code          TEXT NOT NULL UNIQUE CHECK (length(code) BETWEEN 2 AND 20),
                name          TEXT NOT NULL CHECK (length(name) BETWEEN 2 AND 120),
                facility_type TEXT NOT NULL CHECK (facility_type IN
                                ('district_hospital', 'community_health_centre',
                                 'primary_health_centre', 'clinic', 'pharmacy')),
                district      TEXT NOT NULL CHECK (length(district) BETWEEN 2 AND 80),
                town          TEXT CHECK (town IS NULL OR length(town) BETWEEN 2 AND 80),
                latitude      REAL,
                longitude     REAL,
                address       TEXT CHECK (address IS NULL OR length(address) <= 240),
                phone         TEXT CHECK (phone IS NULL OR length(phone) <= 40),
                email         TEXT CHECK (email IS NULL OR length(email) <= 120),
                image_url     TEXT CHECK (image_url IS NULL OR length(image_url) <= 240),
                is_24_hours   INTEGER NOT NULL DEFAULT 0 CHECK (is_24_hours IN (0, 1)),
                open_hour     INTEGER NOT NULL DEFAULT 8 CHECK (open_hour BETWEEN 0 AND 23),
                close_hour    INTEGER NOT NULL DEFAULT 20 CHECK (close_hour BETWEEN 0 AND 24),
                is_active     INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
                created_at    TEXT NOT NULL DEFAULT (datetime('now'))
            );
            INSERT INTO facilities_upgraded (
                id, code, name, facility_type, district, town,
                latitude, longitude, address, phone, email, image_url,
                is_24_hours, open_hour, close_hour, is_active, created_at
            )
            SELECT
                id, code, name, facility_type, district, town,
                latitude, longitude, address, phone, email, image_url,
                is_24_hours, open_hour, close_hour, is_active, created_at
            FROM facilities;
            DROP TABLE facilities;
            ALTER TABLE facilities_upgraded RENAME TO facilities;
            """
        )
        connection.execute("PRAGMA foreign_keys = ON")
        if connection.execute("PRAGMA foreign_key_check").fetchall():
            raise RuntimeError("Foreign key check failed while upgrading facilities table")

    # Populate realistic operating hours on pre-existing health centres when upgrading.
    hours_by_code = [
        (0, 8, 20, "FAC-PNJ"),
        (1, 0, 24, "FAC-BMB"),
        (1, 0, 24, "FAC-MRG"),
        (0, 8, 20, "FAC-MAP"),
        (0, 8, 18, "FAC-PND"),
        (0, 8, 20, "FAC-VSC"),
        (0, 8, 18, "FAC-CNC"),
        (0, 8, 20, "FAC-BCH"),
        (0, 8, 18, "FAC-CRC"),
        (0, 9, 17, "FAC-PRN"),
    ]
    connection.executemany(
        "UPDATE facilities SET is_24_hours = ?, open_hour = ?, close_hour = ?"
        " WHERE code = ?",
        hours_by_code,
    )
    connection.commit()

    from database.seed import sync_goa_pharmacy_directory

    sync_goa_pharmacy_directory(connection)

    # Give pre-existing stock an audit trail (no-op when history already exists).
    backfill_transaction_history(connection)


def create_tables(connection):
    """Create all tables and indexes from schema.sql, then upgrade older databases.

    Safe to run repeatedly.
    """
    connection.executescript(SCHEMA_FILE.read_text(encoding="utf-8"))
    connection.execute("PRAGMA foreign_keys = ON")  # executescript may reset session state
    connection.commit()
    upgrade_schema(connection)


def init_app(app):
    """Hook the database helpers into the Flask app."""
    app.teardown_appcontext(close_db)
