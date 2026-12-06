"""Overview dashboard and real-time JSON chart endpoints."""

from flask import Blueprint, abort, g, jsonify, render_template, request

from database.db import get_db
from models import medicine as medicine_model
from routes.inventory import resolve_facility_scope
from services.access_control import login_required
from services.dashboard_service import (
    get_dashboard_data,
    get_medicine_consumption_series,
)
from services.operating_hours import resolve_effective_time

bp = Blueprint("dashboard", __name__)

VALID_DAYS_RANGES = {7, 14, 21, 30}


def _parse_days_arg(default_days=21):
    if "days" not in request.args:
        return default_days if default_days in VALID_DAYS_RANGES else 21
    raw = request.args.get("days", "").strip()
    if raw.isdigit() and int(raw) in VALID_DAYS_RANGES:
        return int(raw)
    abort(400, description="Invalid date range.")


def _parse_at_hour_arg():
    raw = request.args.get("at_hour", "").strip()
    if not raw:
        return None
    try:
        return resolve_effective_time(at_hour=raw)
    except ValueError as exc:
        abort(400, description=str(exc))


@bp.route("/dashboard")
@login_required
def index():
    db = get_db()
    facility_id, _ = resolve_facility_scope(db)
    days_range = _parse_days_arg(g.user_prefs.get("preferred_days", 21))
    effective_now = _parse_at_hour_arg()
    data = get_dashboard_data(
        db,
        g.user,
        selected_facility_id=facility_id,
        days_range=days_range,
        prefs=g.user_prefs,
        now=effective_now,
    )
    return render_template("dashboard.html", data=data)


@bp.route("/api/dashboard/charts")
@login_required
def api_charts():
    """Return real backend-computed KPIs and chart series for the overview dashboard."""
    db = get_db()
    facility_id, _ = resolve_facility_scope(db)
    days_range = _parse_days_arg(g.user_prefs.get("preferred_days", 21))
    effective_now = _parse_at_hour_arg()
    data = get_dashboard_data(
        db,
        g.user,
        selected_facility_id=facility_id,
        days_range=days_range,
        prefs=g.user_prefs,
        now=effective_now,
    )
    return jsonify(
        kpis=data["kpis"],
        charts=data["charts"],
        ai_briefing=data["ai_briefing"],
        priority_actions=data["priority_actions"],
        recent_alerts=data["recent_alerts"],
        network_activity=data["network_activity"],
        redistribution_opportunities=data["redistribution_opportunities"],
        upcoming_deliveries=data["upcoming_deliveries"],
        map_markers=data["map_markers"],
        widgets=data["widgets"],
        low_stock_count=len(data["low_stock"]),
        scope_label=data["scope_label"],
        today=data["today"],
        effective_time=data["effective_time"],
        effective_hour=data["effective_hour"],
    )


@bp.route("/api/dashboard/medicine-series/<int:medicine_id>")
@login_required
def api_medicine_series(medicine_id):
    """Return historical daily consumption and Module A forecast for one medicine."""
    db = get_db()
    if medicine_model.get_medicine(db, medicine_id) is None:
        abort(404)
    facility_id, _ = resolve_facility_scope(db)
    days_range = _parse_days_arg(g.user_prefs.get("preferred_days", 21))
    series = get_medicine_consumption_series(
        db, medicine_id, facility_id=facility_id, days_range=days_range
    )
    return jsonify(series)
