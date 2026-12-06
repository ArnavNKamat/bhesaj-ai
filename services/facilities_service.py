"""Facilities overview and drilldown helpers."""

from datetime import date

from models import delivery as delivery_model
from models import facility as facility_model
from models import inventory as inventory_model
from models import medicine as medicine_model
from models import pharmacy_inquiry as pharmacy_inquiry_model
from services.analytics_service import build_intelligence_report
from services.dashboard_service import build_facility_comparison, stock_level
from services.operating_hours import resolve_effective_time


def get_facilities_overview(
    db, facility_id=None, today=None, now=None, include_pharmacies=False
):
    """Return facility cards grouped by district plus summary metrics and operating hours."""
    effective_now = resolve_effective_time(now=now)
    today = today or date.today()
    today_text = today.isoformat()
    active_facilities = [
        dict(r)
        for r in facility_model.list_facilities(db, active_only=True)
        if facility_id is None
        or r["id"] == facility_id
        or (include_pharmacies and r["facility_type"] == "pharmacy")
    ]
    data_scope_id = None if (include_pharmacies and facility_id is not None) else facility_id
    stock_rows = [dict(r) for r in inventory_model.stock_summary(db, today_text, data_scope_id)]
    report = build_intelligence_report(db, facility_id=data_scope_id, today=today)
    all_incoming = delivery_model.list_deliveries(
        db, facility_id=data_scope_id, status_filter="incoming", limit=200
    )

    comparison = build_facility_comparison(
        db, active_facilities, stock_rows, report, all_incoming, now=effective_now
    )

    by_district = {}
    for row in comparison:
        by_district.setdefault(row["district"], []).append(row)

    kpis = {
        "total_facilities": len(comparison),
        "pharmacies_count": sum(1 for r in comparison if r["is_pharmacy"]),
        "open_now_count": sum(1 for r in comparison if r["is_open"]),
        "open_24h_count": sum(1 for r in comparison if r["is_24_hours"]),
        "closed_now_count": sum(1 for r in comparison if not r["is_open"]),
        "open_pharmacies_count": sum(1 for r in comparison if r["is_pharmacy"] and r["is_open"]),
        "critical_facilities": sum(1 for r in comparison if r["health_status"] == "critical"),
        "attention_facilities": sum(
            1 for r in comparison if r["health_status"] in ("critical", "warning")
        ),
        "healthy_facilities": sum(1 for r in comparison if r["health_status"] == "healthy"),
    }

    return {
        "kpis": kpis,
        "facilities": comparison,
        "by_district": by_district,
        "today": today_text,
        "effective_time": effective_now.strftime("%H:%M"),
        "effective_hour": effective_now.hour,
    }


def get_facility_detail(db, facility_id, today=None, now=None):
    """Return inventory, needed medicines, intelligence, deliveries, and inquiries for one location."""
    today = today or date.today()
    today_text = today.isoformat()
    facility = facility_model.get_facility(db, facility_id)
    if facility is None:
        return None

    overview = get_facilities_overview(db, facility_id=facility_id, today=today, now=now)
    summary = overview["facilities"][0] if overview["facilities"] else None
    report = build_intelligence_report(db, facility_id=facility_id, today=today)
    batches = [dict(r) for r in inventory_model.list_batches(db, facility_id=facility_id)]
    deliveries = delivery_model.list_deliveries(
        db, facility_id=facility_id, status_filter="incoming", limit=50
    )

    stock_rows = [dict(r) for r in inventory_model.stock_summary(db, today_text, facility_id)]
    by_med = {int(r["medicine_id"]): r for r in stock_rows}
    all_meds = medicine_model.list_medicines(db, active_only=True)

    stocked_items = []
    needed_items = []
    for med in all_meds:
        row = by_med.get(med["id"])
        units = int(row["units"] or 0) if row else 0
        threshold = int(med["low_stock_threshold"])
        lvl = stock_level(units, threshold)
        if units > 0:
            stocked_items.append({
                "medicine_id": med["id"],
                "medicine_code": med["code"],
                "medicine_name": med["name"],
                "generic_name": med["generic_name"],
                "strength": med["strength"],
                "unit": med["unit"],
                "units": units,
                "threshold": threshold,
                "level": lvl,
                "next_expiry": row["next_expiry"] if row else None,
            })
        if units == 0 or lvl != "ok":
            needed_items.append({
                "medicine_id": med["id"],
                "medicine_code": med["code"],
                "medicine_name": med["name"],
                "unit": med["unit"],
                "units": units,
                "threshold": threshold,
                "shortfall": max(threshold - units, 1),
                "need_type": "out_of_stock" if units == 0 else "low_stock",
                "level": "no_stock" if units == 0 else lvl,
            })

    inquiries = pharmacy_inquiry_model.list_inquiries(db, facility_id=facility_id, limit=20)

    return {
        "facility": dict(facility),
        "summary": summary,
        "stocked_items": stocked_items,
        "needed_items": needed_items,
        "inquiries": inquiries,
        "stockouts": report["stockouts"],
        "expiries": report["expiries"],
        "forecasts": report["forecasts"],
        "batches": batches,
        "deliveries": deliveries,
        "today": today_text,
    }
