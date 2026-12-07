"""Routes package: one Flask blueprint per area of the application."""

from routes import (
    admin,
    analytics,
    assistant,
    auth,
    dashboard,
    deliveries,
    facilities,
    health,
    inventory,
    managers,
    pharmacies,
    public,
    reports,
    workspace,
)


def register_blueprints(app):
    """Attach every blueprint to the Flask app."""
    for module in (
        public,
        auth,
        dashboard,
        inventory,
        deliveries,
        analytics,
        facilities,
        pharmacies,
        reports,
        workspace,
        assistant,
        managers,
        admin,
        health,
    ):
        app.register_blueprint(module.bp)
