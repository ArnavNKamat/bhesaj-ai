"""Database connection helpers.

Every connection turns on SQLite foreign-key enforcement (it is OFF by default
in SQLite) and returns rows that can be read by column name.
"""

import sqlite3
from pathlib import Path

from flask import current_app, g

SCHEMA_FILE = Path(__file__).resolve().parent / "schema.sql"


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


def create_tables(connection):
    """Create all tables and indexes from schema.sql (safe to run repeatedly)."""
    connection.executescript(SCHEMA_FILE.read_text(encoding="utf-8"))
    connection.execute("PRAGMA foreign_keys = ON")  # executescript may reset session state
    connection.commit()


def init_app(app):
    """Hook the database helpers into the Flask app."""
    app.teardown_appcontext(close_db)
