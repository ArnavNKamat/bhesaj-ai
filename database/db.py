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
    connection.commit()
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
