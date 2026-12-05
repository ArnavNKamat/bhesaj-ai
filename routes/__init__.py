"""Routes package: one Flask blueprint per area of the application."""

from routes import admin, analytics, auth, dashboard, deliveries, health, inventory


def register_blueprints(app):
    """Attach every blueprint to the Flask app."""
    for module in (auth, dashboard, inventory, deliveries, analytics, admin, health):
        app.register_blueprint(module.bp)
