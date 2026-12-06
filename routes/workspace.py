"""Supporting navigation workspaces: Smart Redistribution preview, Procurement Planning, Settings."""

import os

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)
from werkzeug.security import check_password_hash

from database.db import get_db
from intelligence.expiry import DEFAULT_EXPIRY_THRESHOLDS
from intelligence.forecasting import METHOD_NAME
from intelligence.stockout import (
    DEFAULT_HORIZON_DAYS,
    DEFAULT_LEAD_TIME_DAYS,
    DEFAULT_RISK_THRESHOLDS,
    SAFETY_STOCK_Z,
)
from models import delivery as delivery_model
from models import inventory as inventory_model
from models import preferences as preferences_model
from models import user as user_model
from models.user import ROLE_LABELS
from routes.inventory import resolve_facility_scope
from services.access_control import login_required
from services.analytics_service import build_intelligence_report
from services.auth_service import hash_password
from services.dashboard_service import (
    find_redistribution_opportunities,
    scope_facility_id,
)
from services.validation import (
    validate_password_change,
    validate_preferences_form,
    validate_profile_update,
)

bp = Blueprint("workspace", __name__)


@bp.route("/redistribution/")
@login_required
def redistribution():
    """Read-only Surplus & Shortage Matching Overview (execution scheduled for Phase 4)."""
    db = get_db()
    forced_facility_id = scope_facility_id(g.user)
    facility_id, facilities = resolve_facility_scope(db)

    # Always compute network-wide intelligence to match surplus <-> shortage, then scope display.
    report = build_intelligence_report(db, facility_id=None)
    stock_rows = [dict(r) for r in inventory_model.stock_summary(db, report["today"], None)]
    all_opps = find_redistribution_opportunities(report, stock_rows)

    scope_id = forced_facility_id if forced_facility_id is not None else facility_id
    if scope_id is not None:
        opportunities = [
            o for o in all_opps
            if o["shortage_facility_id"] == scope_id or o["surplus_facility_id"] == scope_id
        ]
    else:
        opportunities = all_opps

    transfers = db.execute(
        """
        SELECT t.*, m.name AS medicine_name,
               f1.name AS from_facility_name, f2.name AS to_facility_name
        FROM transfers t
        JOIN medicines m ON m.id = t.medicine_id
        JOIN facilities f1 ON f1.id = t.from_facility_id
        JOIN facilities f2 ON f2.id = t.to_facility_id
        WHERE (? IS NULL OR t.from_facility_id = ? OR t.to_facility_id = ?)
        ORDER BY t.created_at DESC
        """,
        (scope_id, scope_id, scope_id),
    ).fetchall()

    return render_template(
        "redistribution.html",
        opportunities=opportunities,
        transfers=transfers,
        facilities=facilities,
        selected_facility_id=facility_id,
        today=report["today"],
    )


@bp.route("/procurement/")
@login_required
def procurement():
    """Replenishment needs and incoming procurement/delivery status overview."""
    db = get_db()
    facility_id, facilities = resolve_facility_scope(db)
    report = build_intelligence_report(db, facility_id=facility_id)

    replenishment_needs = [
        r for r in report["stockouts"]
        if r["needs_replenishment"]
    ]
    incoming = delivery_model.list_deliveries(
        db, facility_id=facility_id, status_filter="incoming", limit=100
    )
    purchase_requests = db.execute(
        """
        SELECT p.*, f.name AS facility_name, m.name AS medicine_name, m.unit
        FROM procurement p
        JOIN facilities f ON f.id = p.facility_id
        JOIN medicines m ON m.id = p.medicine_id
        WHERE (? IS NULL OR p.facility_id = ?)
        ORDER BY p.created_at DESC
        """,
        (facility_id, facility_id),
    ).fetchall()

    return render_template(
        "procurement.html",
        needs=replenishment_needs,
        incoming=incoming,
        purchase_requests=purchase_requests,
        facilities=facilities,
        selected_facility_id=facility_id,
        today=report["today"],
    )


def _build_safe_app_config():
    """Return non-secret runtime configuration metadata for Settings."""
    lifetime = current_app.config.get("PERMANENT_SESSION_LIFETIME")
    lifetime_hours = int(lifetime.total_seconds() // 3600) if lifetime else 8
    max_content = current_app.config.get("MAX_CONTENT_LENGTH") or 65536
    return {
        "session_lifetime_hours": lifetime_hours,
        "csrf_enabled": bool(current_app.config.get("CSRF_ENABLED", True)),
        "session_cookie_httponly": bool(current_app.config.get("SESSION_COOKIE_HTTPONLY", True)),
        "session_cookie_samesite": str(current_app.config.get("SESSION_COOKIE_SAMESITE", "Lax")),
        "max_content_kb": int(max_content // 1024),
        "llm_configured": bool(
            os.environ.get("BHESAJ_LLM_API_KEY") and os.environ.get("BHESAJ_LLM_ENDPOINT")
        ),
    }


def _settings_context(profile_errors=None, password_errors=None, prefs_errors=None, form_values=None):
    return {
        "user": g.user,
        "role_label": ROLE_LABELS.get(g.user["role"], g.user["role"]),
        "prefs": g.user_prefs,
        "valid_landings": preferences_model.VALID_LANDINGS,
        "valid_days": preferences_model.VALID_PREFERRED_DAYS,
        "widget_labels": preferences_model.WIDGET_LABELS,
        "profile_errors": profile_errors or {},
        "password_errors": password_errors or {},
        "prefs_errors": prefs_errors or {},
        "form_values": form_values or {},
        "app_config": _build_safe_app_config(),
        "stockout_thresholds": DEFAULT_RISK_THRESHOLDS,
        "expiry_thresholds": DEFAULT_EXPIRY_THRESHOLDS,
        "horizon_days": DEFAULT_HORIZON_DAYS,
        "lead_time_days": DEFAULT_LEAD_TIME_DAYS,
        "z_score": SAFETY_STOCK_Z,
        "method_name": METHOD_NAME,
    }


def _parse_explicit_bool(value):
    """Parse boolean strictly without Python's truthiness pitfall on 'false'."""
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        norm = value.strip().lower()
        if norm in ("1", "true", "on", "yes"):
            return True
        if norm in ("0", "false", "off", "no"):
            return False
    raise ValueError("Invalid boolean value.")


@bp.route("/settings/", methods=["GET", "POST"])
@login_required
def settings():
    """Account profile, password, workspace preferences, notifications, and system parameters."""
    if request.method == "POST":
        db = get_db()
        action = (request.form.get("action") or "").strip()

        if action == "profile":
            clean, errors = validate_profile_update(request.form)
            if errors:
                return render_template(
                    "settings.html",
                    **_settings_context(
                        profile_errors=errors,
                        form_values={"full_name": request.form.get("full_name", "")},
                    ),
                ), 400
            user_model.update_full_name(db, g.user["id"], clean["full_name"])
            flash("Display name updated.", "success")
            return redirect(url_for("workspace.settings"))

        if action == "password":
            clean, errors = validate_password_change(request.form)
            if not errors and not check_password_hash(
                g.user["password_hash"], clean["current_password"]
            ):
                errors["current_password"] = "Current password is incorrect."
            if errors:
                return render_template(
                    "settings.html",
                    **_settings_context(password_errors=errors),
                ), 400
            user_model.update_password_hash(db, g.user["id"], hash_password(clean["new_password"]))
            flash("Password updated successfully.", "success")
            return redirect(url_for("workspace.settings"))

        if action == "preferences":
            clean, errors = validate_preferences_form(request.form, section="preferences")
            if errors:
                return render_template(
                    "settings.html",
                    **_settings_context(
                        prefs_errors=errors,
                        form_values=dict(request.form),
                    ),
                ), 400
            g.user_prefs = preferences_model.upsert_user_preferences(db, g.user["id"], clean)
            flash("Workspace preferences saved.", "success")
            return redirect(url_for("workspace.settings"))

        if action == "notifications":
            clean, _ = validate_preferences_form(request.form, section="notifications")
            g.user_prefs = preferences_model.upsert_user_preferences(db, g.user["id"], clean)
            flash("Notification preferences saved.", "success")
            return redirect(url_for("workspace.settings"))

        if action == "widgets":
            clean, _ = validate_preferences_form(request.form, section="widgets")
            g.user_prefs = preferences_model.upsert_user_preferences(db, g.user["id"], clean)
            flash("Dashboard widget preferences saved.", "success")
            return redirect(url_for("workspace.settings"))

        if action == "widgets_reset":
            g.user_prefs = preferences_model.upsert_user_preferences(
                db, g.user["id"], {"widgets": dict(preferences_model.DEFAULT_WIDGETS)}
            )
            flash("Dashboard widgets restored to default.", "success")
            return redirect(url_for("workspace.settings"))

        abort(400, description="Unknown settings action.")

    return render_template("settings.html", **_settings_context())


@bp.route("/api/preferences/ui", methods=["POST"])
@login_required
def api_preferences_ui():
    """Persist lightweight UI state changes (sidebar collapse, theme, density)."""
    if request.is_json:
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify(error="Invalid JSON payload."), 400
    else:
        payload = request.form

    updates = {}
    if "sidebar_collapsed" in payload:
        try:
            updates["sidebar_collapsed"] = _parse_explicit_bool(payload["sidebar_collapsed"])
        except ValueError:
            return jsonify(error="Invalid value for sidebar_collapsed."), 400

    if "theme" in payload:
        raw_theme = payload["theme"]
        theme = raw_theme.strip().lower() if isinstance(raw_theme, str) else ""
        if theme not in preferences_model.VALID_THEMES:
            return jsonify(error="Invalid theme selection."), 400
        updates["theme"] = theme

    if "density" in payload:
        raw_density = payload["density"]
        density = raw_density.strip().lower() if isinstance(raw_density, str) else ""
        if density not in preferences_model.VALID_DENSITIES:
            return jsonify(error="Invalid density selection."), 400
        updates["density"] = density

    if not updates:
        return jsonify(error="No valid UI preference fields provided."), 400

    saved_prefs = preferences_model.upsert_user_preferences(get_db(), g.user["id"], updates)
    g.user_prefs = saved_prefs
    return jsonify(preferences=saved_prefs), 200
