"""BHESAJ AI - Predict. Prevent. Protect.

Application entry point. Run locally with:  python app.py
"""

import logging
import os
import sqlite3

from flask import Flask, g, jsonify, render_template, request, session
from werkzeug.middleware.proxy_fix import ProxyFix

import database.db as database
from config import Config
from database.init_db import init_database
from database.seed import database_has_data, seed_database
from models import preferences as preferences_model
from models import user as user_model
from models.user import ROLE_ADMIN, ROLE_FACILITY_MANAGER, ROLE_LABELS, ROLE_SUPPLY_COORDINATOR
from routes import register_blueprints
from services.security import check_csrf, get_csrf_token

logger = logging.getLogger("bhesaj")


def create_app(test_config=None):
    """Application factory: builds and configures a Flask app."""
    app = Flask(__name__)
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)

    if not app.config["TESTING"] and not app.config["SECRET_KEY_IS_FROM_ENV"]:
        logger.warning("SECRET_KEY is not set. Using a temporary key; sessions will reset "
                       "on restart. Copy .env.example to .env and set SECRET_KEY.")

    database.init_app(app)
    if app.config.get("AUTO_INIT_DB", not app.config["TESTING"]):
        _ensure_database_ready(app)
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    register_blueprints(app)
    register_request_hooks(app)
    register_error_handlers(app)
    return app


def _ensure_database_ready(app):
    """Initialize schema and seed synthetic data once on cold start if DB is empty.

    Never resets an existing populated database and never runs on per-request paths.
    """
    db_path = app.config["DATABASE"]
    init_database(db_path)
    conn = database.connect(db_path)
    try:
        if not database_has_data(conn):
            seed_database(conn, os.environ.get("BHESAJ_DEMO_PASSWORD"))
            logger.info("Initialized and seeded empty SQLite database at %s", db_path)
    finally:
        conn.close()


def register_request_hooks(app):
    """Per-request setup: current user, CSRF check, template helpers, security headers."""

    @app.before_request
    def load_current_user():
        """Look the signed-in user up on every request (so deactivation takes effect)."""
        g.user = None
        g.user_prefs = preferences_model.default_preferences()
        user_id = session.get("user_id")
        if user_id is None:
            return
        db = database.get_db()
        user = user_model.get_by_id(db, user_id)
        if user is None or not user["is_active"]:
            session.clear()
            return
        g.user = user
        g.user_prefs = preferences_model.get_user_preferences(db, user_id)

    @app.before_request
    def protect_against_csrf():
        check_csrf()

    @app.context_processor
    def inject_template_helpers():
        return {
            "csrf_token": get_csrf_token,
            "role_labels": ROLE_LABELS,
            "ROLE_ADMIN": ROLE_ADMIN,
            "ROLE_FACILITY_MANAGER": ROLE_FACILITY_MANAGER,
            "ROLE_SUPPLY_COORDINATOR": ROLE_SUPPLY_COORDINATOR,
            "user_prefs": getattr(g, "user_prefs", preferences_model.default_preferences()),
        }

    @app.after_request
    def add_security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "img-src 'self' data: https://tile.openstreetmap.org https://*.tile.openstreetmap.org https://server.arcgisonline.com; "
            "frame-ancestors 'none'")
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store"  # keep pages out of caches
        return response


def register_error_handlers(app):
    """Friendly error pages (HTML) or JSON for /health and /api/* endpoints."""
    messages = {
        400: ("Bad request", "The request could not be processed."),
        403: ("Access denied", "Your role does not have permission to view this page."),
        404: ("Page not found", "The page you are looking for does not exist."),
        405: ("Method not allowed", "That action is not allowed for this page."),
        413: ("Request too large", "The submitted data was too large."),
    }

    def render_error(code, description=None):
        title, default_text = messages.get(code, ("Something went wrong", ""))
        if code == 400 and description:
            default_text = description
        if request.path == "/health" or request.path.startswith("/api/"):
            msg = default_text or title
            return jsonify(status="error", error=msg, message=msg), code
        return render_template("error.html", code=code, title=title,
                               message=default_text), code

    for code in messages:
        app.register_error_handler(
            code, lambda error, code=code: render_error(code, getattr(error, "description", None)))

    @app.errorhandler(sqlite3.Error)
    def handle_database_error(error):
        logger.exception("Database error")
        return render_error(500)

    @app.errorhandler(500)
    def handle_server_error(error):
        # Details go to the log only; users never see stack traces or SQL.
        return render_error(500)


if __name__ == "__main__":
    # Honors HOST and PORT env vars (Render supplies PORT); defaults to 0.0.0.0:5000 locally.
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "5000"))
    create_app().run(host=host, port=port, debug=Config.DEBUG)
