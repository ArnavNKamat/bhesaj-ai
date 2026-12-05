"""Health-check endpoint (public, reveals no sensitive information)."""

import sqlite3

from flask import Blueprint, jsonify

from database.db import get_db

bp = Blueprint("health", __name__)


@bp.route("/health")
def health():
    """Return 200 when the app and database respond, 503 otherwise."""
    try:
        get_db().execute("SELECT 1").fetchone()
    except sqlite3.Error:
        return jsonify(status="error", database="unavailable"), 503
    return jsonify(status="ok", database="ok", app="BHESAJ AI")
