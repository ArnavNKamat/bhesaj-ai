"""Analytics service: coordinates Modules A, B, and C without N+1 queries."""

from datetime import date

from intelligence.expiry import EXPIRY_RISK_ORDER, analyze_expiry_for_pair
from intelligence.forecasting import (
    compute_forecast_from_daily_map,
    load_daily_consumption_map,
)
from intelligence.stockout import (
    DEFAULT_HORIZON_DAYS,
    DEFAULT_LEAD_TIME_DAYS,
    predict_stockout,
)
from models import delivery as delivery_model
from models import facility as facility_model
from models import medicine as medicine_model

STOCKOUT_RISK_ORDER = {
    "CRITICAL": 0,
    "HIGH": 1,
    "MEDIUM": 2,
    "LOW": 3,
    "INSUFFICIENT_DATA": 4,
    "SAFE": 5,
}


def _load_batches_by_pair(db, facility_id=None):
    """Fetch all non-empty batches grouped by (facility_id, medicine_id)."""
    rows = db.execute(
        """
        SELECT b.id, b.facility_id, b.medicine_id, b.batch_number,
               b.quantity_remaining, b.received_date, b.expiry_date
        FROM inventory_batches b
        JOIN facilities f ON f.id = b.facility_id
        JOIN medicines m ON m.id = b.medicine_id
        WHERE f.is_active = 1 AND m.is_active = 1
          AND b.quantity_remaining > 0
          AND (:facility_id IS NULL OR b.facility_id = :facility_id)
        ORDER BY b.expiry_date ASC, b.id ASC
        """,
        {"facility_id": facility_id},
    ).fetchall()
    grouped = {}
    for row in rows:
        grouped.setdefault((row["facility_id"], row["medicine_id"]), []).append(dict(row))
    return grouped


def _load_incoming_deliveries_by_pair(db, facility_id=None):
    """Fetch all unreceived incoming deliveries grouped by (facility_id, medicine_id)."""
    rows = db.execute(
        """
        SELECT id, facility_id, medicine_id, supplier_name, quantity, expected_date, status
        FROM deliveries
        WHERE status IN (?, ?, ?)
          AND (? IS NULL OR facility_id = ?)
        ORDER BY expected_date ASC, id ASC
        """,
        (*delivery_model.INCOMING_STATUSES, facility_id, facility_id),
    ).fetchall()
    grouped = {}
    for row in rows:
        grouped.setdefault((row["facility_id"], row["medicine_id"]), []).append(dict(row))
    return grouped


def build_intelligence_report(db, facility_id=None, today=None,
                              horizon_days=DEFAULT_HORIZON_DAYS,
                              lead_time_days=DEFAULT_LEAD_TIME_DAYS):
    """Compute forecasts, stockout projections, expiry analysis, and KPIs in one pass.

    Completely read-only: never writes to the database.
    """
    today = today or date.today()

    facilities = [
        dict(r) for r in facility_model.list_facilities(db, active_only=True)
        if facility_id is None or r["id"] == facility_id
    ]
    medicines = [dict(r) for r in medicine_model.list_medicines(db, active_only=True)]

    consumption_map = load_daily_consumption_map(db, today, facility_id=facility_id)
    batches_map = _load_batches_by_pair(db, facility_id=facility_id)
    deliveries_map = _load_incoming_deliveries_by_pair(db, facility_id=facility_id)

    forecasts = []
    stockouts = []
    expiries = []

    for fac in facilities:
        for med in medicines:
            key = (fac["id"], med["id"])
            daily_map = consumption_map.get(key, {})
            batches = batches_map.get(key, [])
            deliveries = deliveries_map.get(key, [])

            # Skip pairs that have never had stock, consumption, or incoming deliveries.
            if not daily_map and not batches and not deliveries:
                continue

            fc = compute_forecast_from_daily_map(
                daily_map,
                today=today,
                facility_name=fac["name"],
                medicine_name=med["name"],
            )
            fc_row = {
                "facility_id": fac["id"],
                "facility_code": fac["code"],
                "facility_name": fac["name"],
                "medicine_id": med["id"],
                "medicine_code": med["code"],
                "medicine_name": med["name"],
                "category": med["category"],
                "unit": med["unit"],
                **fc,
            }
            forecasts.append(fc_row)

            so = predict_stockout(
                batches=batches,
                deliveries=deliveries,
                forecast=fc,
                today=today,
                facility_name=fac["name"],
                medicine_name=med["name"],
                horizon_days=horizon_days,
                lead_time_days=lead_time_days,
            )
            so_row = {
                "facility_id": fac["id"],
                "facility_code": fac["code"],
                "facility_name": fac["name"],
                "medicine_id": med["id"],
                "medicine_code": med["code"],
                "medicine_name": med["name"],
                "category": med["category"],
                "unit": med["unit"],
                **so,
            }
            stockouts.append(so_row)

            exp_rows = analyze_expiry_for_pair(
                batches=batches,
                forecast=fc,
                today=today,
                facility_name=fac["name"],
                medicine_name=med["name"],
            )
            for er in exp_rows:
                er["facility_code"] = fac["code"]
                er["medicine_code"] = med["code"]
                er["category"] = med["category"]
                er["unit"] = med["unit"]
                expiries.append(er)

    # Sort outputs most-urgent first.
    stockouts.sort(key=lambda r: (
        STOCKOUT_RISK_ORDER[r["risk_level"]],
        r["days_remaining"] if r["days_remaining"] is not None else 9999,
        r["facility_name"],
        r["medicine_name"],
    ))
    expiries.sort(key=lambda r: (
        EXPIRY_RISK_ORDER[r["expiry_risk"]],
        r["days_until_expiry"],
        r["facility_name"],
        r["medicine_name"],
    ))
    forecasts.sort(key=lambda r: (r["facility_name"], r["medicine_name"]))

    critical_stockouts = sum(1 for r in stockouts if r["risk_level"] == "CRITICAL")
    high_stockouts = sum(1 for r in stockouts if r["risk_level"] == "HIGH")
    batches_nearing_expiry = sum(
        1 for r in expiries if 0 <= r["days_until_expiry"] <= 30
    )
    total_wastage = sum(
        r["estimated_wastage"] for r in expiries if r["estimated_wastage"] is not None
    )
    facilities_attention = len({
        r["facility_id"] for r in stockouts if r["needs_replenishment"]
    })

    kpis = {
        "critical_stockout_count": critical_stockouts,
        "high_stockout_count": high_stockouts,
        "batches_nearing_expiry": batches_nearing_expiry,
        "estimated_wastage_units": total_wastage,
        "facilities_needing_attention": facilities_attention,
    }

    return {
        "today": today.isoformat(),
        "horizon_days": horizon_days,
        "lead_time_days": lead_time_days,
        "kpis": kpis,
        "forecasts": forecasts,
        "stockouts": stockouts,
        "expiries": expiries,
    }
