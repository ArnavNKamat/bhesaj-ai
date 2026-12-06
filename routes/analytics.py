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
from models import medicine as medicine_model
from routes.inventory import resolve_facility_scope
from services.access_control import login_required
from services.analytics_service import build_intelligence_report
from services.dashboard_service import get_medicine_consumption_series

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

    medicines = [dict(r) for r in medicine_model.list_medicines(db, active_only=True)]
    selected_med_raw = request.args.get("medicine_id", "").strip()
    valid_med_ids = {m["id"] for m in medicines}
    if selected_med_raw and selected_med_raw.isdigit() and int(selected_med_raw) in valid_med_ids:
        selected_med_id = int(selected_med_raw)
    else:
        selected_med_id = medicines[0]["id"] if medicines else None

    chart_series = (
        get_medicine_consumption_series(db, selected_med_id, facility_id=facility_id, days_range=21)
        if selected_med_id
        else None
    )

    selected_projection = None
    matching_stockouts = [
        s for s in report["stockouts"]
        if s["medicine_id"] == selected_med_id
    ]
    if matching_stockouts:
        if facility_id is not None:
            selected_projection = matching_stockouts[0]
        else:
            selected_projection = matching_stockouts[0]

    return render_template(
        "analytics_forecasting.html",
        forecasts=rows,
        stockouts={
            (s["facility_id"], s["medicine_id"]): s
            for s in report["stockouts"]
        },
        selected_projection=selected_projection,
        facilities=facilities,
        medicines=medicines,
        selected_medicine_id=selected_med_id,
        chart_series=chart_series,
        confidence_labels=CONFIDENCE_LABELS,
        selected_facility_id=facility_id,
        filters={"q": search, "confidence": confidence},
        method_name=METHOD_NAME,
        lead_time_days=DEFAULT_LEAD_TIME_DAYS,
        z_score=SAFETY_STOCK_Z,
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

    stockout_bars = [
        {
            "label": f"{so['medicine_name']} ({so['facility_code']})",
            "facility_name": so["facility_name"],
            "medicine_name": so["medicine_name"],
            "days_remaining": so["days_remaining"],
            "risk_level": so["risk_level"],
        }
        for so in rows
        if so["days_remaining"] is not None
    ][:10]

    return render_template(
        "analytics_stockout.html",
        stockouts=rows,
        stockout_bars=stockout_bars,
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

    # Medicine-wise and facility-wise expiry exposure summaries (from real Python output).
    med_exposure = {}
    fac_exposure = {}
    dist_buckets = {
        "expired": 0, "within_7": 0, "within_15": 0,
        "within_30": 0, "within_60": 0, "safe": 0,
    }
    for e in report["expiries"]:
        d_left = e["days_until_expiry"]
        if d_left < 0:
            dist_buckets["expired"] += 1
        elif d_left <= 7:
            dist_buckets["within_7"] += 1
        elif d_left <= 15:
            dist_buckets["within_15"] += 1
        elif d_left <= 30:
            dist_buckets["within_30"] += 1
        elif d_left <= 60:
            dist_buckets["within_60"] += 1
        else:
            dist_buckets["safe"] += 1

        if e["days_until_expiry"] <= 60 or (e["estimated_wastage"] or 0) > 0:
            m_ent = med_exposure.setdefault(e["medicine_id"], {
                "medicine_name": e["medicine_name"], "category": e["category"],
                "batches_at_risk": 0, "units_remaining": 0, "estimated_wastage": 0,
            })
            m_ent["batches_at_risk"] += 1
            m_ent["units_remaining"] += e["quantity_remaining"]
            m_ent["estimated_wastage"] += (e["estimated_wastage"] or 0)

            f_ent = fac_exposure.setdefault(e["facility_id"], {
                "facility_id": e["facility_id"], "facility_name": e["facility_name"],
                "batches_at_risk": 0, "units_remaining": 0, "estimated_wastage": 0,
            })
            f_ent["batches_at_risk"] += 1
            f_ent["units_remaining"] += e["quantity_remaining"]
            f_ent["estimated_wastage"] += (e["estimated_wastage"] or 0)

    med_sorted = sorted(med_exposure.values(), key=lambda x: -x["estimated_wastage"])
    fac_sorted = sorted(fac_exposure.values(), key=lambda x: -x["estimated_wastage"])
    expiry_charts = {
        "distribution": dist_buckets,
        "by_facility": [
            {"label": f["facility_name"][:18], "name": f["facility_name"],
             "wastage": f["estimated_wastage"], "batches": f["batches_at_risk"]}
            for f in fac_sorted[:8]
        ],
        "by_medicine": [
            {"label": m["medicine_name"][:18], "name": m["medicine_name"],
             "wastage": m["estimated_wastage"], "batches": m["batches_at_risk"]}
            for m in med_sorted[:8]
            if m["estimated_wastage"] > 0 or m["batches_at_risk"] > 0
        ],
    }

    return render_template(
        "analytics_expiry.html",
        expiries=rows,
        all_expiries_count=len(report["expiries"]),
        nearing_30_count=report["kpis"]["batches_nearing_expiry"],
        wastage_total=report["kpis"]["estimated_wastage_units"],
        med_exposure=med_sorted,
        fac_exposure=fac_sorted,
        expiry_charts=expiry_charts,
        facilities=facilities,
        expiry_risk_labels=EXPIRY_RISK_LABELS,
        selected_facility_id=facility_id,
        filters={"q": search, "risk": risk},
        today=report["today"],
    )
