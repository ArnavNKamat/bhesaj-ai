"""Predictive intelligence routes: dashboard, demand forecasting, stockout, and expiry.

All routes are strictly read-only and enforce existing role and facility scoping:
    * Administrator / Supply Coordinator: network-wide view (filterable by facility).
    * Facility Manager: assigned facility only (403 on other facility IDs).
"""

from flask import Blueprint, abort, g, render_template, request

from database.db import get_db
from intelligence.expiry import EXPIRY_RISK_LABELS
from intelligence.forecasting import CONFIDENCE_LABELS, METHOD_NAME
from intelligence.stockout import (
    DEFAULT_HORIZON_DAYS,
    DEFAULT_LEAD_TIME_DAYS,
    RISK_LABELS,
    SAFETY_STOCK_Z,
)
from routes.inventory import resolve_facility_scope
from services.access_control import login_required
from services.analytics_service import build_intelligence_report

bp = Blueprint("analytics", __name__, url_prefix="/analytics")


def _matches_query(query, *fields):
    if not query:
        return True
    needle = query.lower()
    return any(needle in (str(val or "")).lower() for val in fields)


def _add_weekly_chart_bars(forecasts):
    """Precompute SVG bar heights (0..28 px) from real W1, W2, W3 and forecast weekly values."""
    for fc in forecasts:
        vals = [
            w["total"] if w["total"] is not None else w["observed_partial_total"]
            for w in fc["weeks"]
        ] + [fc["weekly_demand"]]
        peak = max(vals) if vals else 0
        bars = []
        for idx, val in enumerate(vals):
            height = round((val / peak) * 28, 1) if peak > 0 else 0.0
            bars.append({
                "x": idx * 28 + 4,
                "y": round(30 - height, 1),
                "height": height,
                "value": round(val, 1),
                "is_forecast": idx == 3,
            })
        fc["trend_bars"] = bars


@bp.route("/")
@login_required
def index():
    db = get_db()
    facility_id, facilities = resolve_facility_scope(db)
    search = request.args.get("q", "").strip()

    report = build_intelligence_report(db, facility_id=facility_id)

    stockouts = [
        r for r in report["stockouts"]
        if _matches_query(search, r["facility_name"], r["medicine_name"], r["medicine_code"], r["category"])
    ]
    expiries = [
        r for r in report["expiries"]
        if _matches_query(
            search, r["facility_name"], r["medicine_name"], r["batch_number"], r["category"]
        )
    ]

    return render_template(
        "analytics.html",
        kpis=report["kpis"],
        stockouts=stockouts,
        expiries=expiries,
        facilities=facilities,
        selected_facility_id=facility_id,
        search=search,
        today=report["today"],
        horizon_days=report["horizon_days"],
        scope_label=g.user["facility_name"] if g.user["facility_id"] else "All facilities",
    )


@bp.route("/forecasting")
@login_required
def forecasting():
    db = get_db()
    facility_id, facilities = resolve_facility_scope(db)
    search = request.args.get("q", "").strip()
    confidence = request.args.get("confidence", "").strip()
    if confidence and confidence not in CONFIDENCE_LABELS:
        abort(400, description="Invalid confidence filter.")

    report = build_intelligence_report(db, facility_id=facility_id)
    rows = [
        r for r in report["forecasts"]
        if (not confidence or r["confidence"] == confidence)
        and _matches_query(search, r["facility_name"], r["medicine_name"], r["medicine_code"], r["category"])
    ]
    _add_weekly_chart_bars(rows)

    return render_template(
        "analytics_forecasting.html",
        forecasts=rows,
        facilities=facilities,
        confidence_labels=CONFIDENCE_LABELS,
        selected_facility_id=facility_id,
        filters={"q": search, "confidence": confidence},
        method_name=METHOD_NAME,
        today=report["today"],
    )


@bp.route("/stockout")
@login_required
def stockout():
    db = get_db()
    facility_id, facilities = resolve_facility_scope(db)
    search = request.args.get("q", "").strip()
    risk = request.args.get("risk", "").strip().upper()
    if risk and risk not in RISK_LABELS:
        abort(400, description="Invalid stockout risk filter.")

    report = build_intelligence_report(db, facility_id=facility_id)
    rows = [
        r for r in report["stockouts"]
        if (not risk or r["risk_level"] == risk)
        and _matches_query(search, r["facility_name"], r["medicine_name"], r["medicine_code"], r["category"])
    ]

    return render_template(
        "analytics_stockout.html",
        stockouts=rows,
        facilities=facilities,
        risk_labels=RISK_LABELS,
        selected_facility_id=facility_id,
        filters={"q": search, "risk": risk},
        horizon_days=DEFAULT_HORIZON_DAYS,
        lead_time_days=DEFAULT_LEAD_TIME_DAYS,
        z_score=SAFETY_STOCK_Z,
        today=report["today"],
    )


@bp.route("/expiry")
@login_required
def expiry():
    db = get_db()
    facility_id, facilities = resolve_facility_scope(db)
    search = request.args.get("q", "").strip()
    risk = request.args.get("risk", "").strip().upper()
    if risk and risk not in EXPIRY_RISK_LABELS:
        abort(400, description="Invalid expiry risk filter.")

    report = build_intelligence_report(db, facility_id=facility_id)
    rows = [
        r for r in report["expiries"]
        if (not risk or r["expiry_risk"] == risk)
        and _matches_query(
            search, r["facility_name"], r["medicine_name"], r["batch_number"], r["category"]
        )
    ]

    return render_template(
        "analytics_expiry.html",
        expiries=rows,
        facilities=facilities,
        expiry_risk_labels=EXPIRY_RISK_LABELS,
        selected_facility_id=facility_id,
        filters={"q": search, "risk": risk},
        today=report["today"],
    )
