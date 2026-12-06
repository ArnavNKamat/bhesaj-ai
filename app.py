"""BHESAJ AI - Predict. Prevent. Protect.

Application entry point. Run locally with:  python app.py
"""

import logging
import sqlite3

from flask import Flask, g, jsonify, render_template, request, session

import database.db as database
from config import Config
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
    register_blueprints(app)
    register_request_hooks(app)
    register_error_handlers(app)
    return app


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
    # Bound to localhost only; set FLASK_DEBUG=1 in .env for auto-reload while developing.
    create_app().run(host="127.0.0.1", port=5000, debug=Config.DEBUG)
