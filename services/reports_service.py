"""Reporting and safe CSV export builders."""

import csv
import io
from datetime import date

from models import delivery as delivery_model
from models import facility as facility_model
from models import inventory as inventory_model
from services.analytics_service import build_intelligence_report
from services.dashboard_service import (
    build_facility_comparison,
    find_redistribution_opportunities,
    stock_level,
)

REPORT_META = {
    "inventory_summary": {
        "title": "Inventory Summary Report",
        "description": "Current usable stock per facility and medicine against minimum thresholds.",
    },
    "stockout_risk": {
        "title": "Predictive Stockout Risk Report",
        "description": "Day-by-day FEFO projection, safety stock, and predicted stockout dates.",
    },
    "expiry_report": {
        "title": "Expiry & Wastage Exposure Report",
        "description": "Batch-level expiry tiers, days remaining, and FEFO-simulated potential wastage.",
    },
    "facility_comparison": {
        "title": "Facility Comparison Report",
        "description": "Cross-facility inventory health, shortages, expiry exposure, and incoming shipments.",
    },
    "redistribution": {
        "title": "Redistribution Opportunities Report",
        "description": "Read-only candidate matches pairing surplus facilities with shortage facilities.",
    },
}


def _csv_safe(value):
    """Neutralize spreadsheet formula injection when exporting text to CSV."""
    if value is None:
        return ""
    text = str(value)
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return f"'{text}"
    return text


def build_report_data(db, report_type, facility_id=None, today=None):
    """Return {title, description, columns, rows} for the requested report_type."""
    if report_type not in REPORT_META:
        raise ValueError(f"Unknown report type: {report_type}")

    today = today or date.today()
    today_text = today.isoformat()
    meta = REPORT_META[report_type]

    if report_type == "inventory_summary":
        stock_rows = inventory_model.stock_summary(db, today_text, facility_id=facility_id)
        columns = ["Facility", "Medicine", "Strength", "Dosage Form", "Category",
                   "Usable Units", "Min Threshold", "Next Expiry", "Stock Status"]
        rows = [
            [
                r["facility_name"],
                r["medicine_name"],
                r["strength"] or "",
                r["dosage_form"] or "",
                r["category"],
                r["units"],
                r["low_stock_threshold"],
                r["next_expiry"] or "—",
                stock_level(r["units"], r["low_stock_threshold"]).upper(),
            ]
            for r in stock_rows
        ]
    elif report_type == "stockout_risk":
        report = build_intelligence_report(db, facility_id=facility_id, today=today)
        columns = ["Facility", "Medicine", "Usable Stock", "Forecast Daily Demand",
                   "Safety Stock", "Days Remaining", "Predicted Stockout Date",
                   "Risk Level", "Safety Breach"]
        rows = [
            [
                r["facility_name"],
                r["medicine_name"],
                r["usable_stock"],
                r["daily_demand"],
                r["safety_stock"] if r["safety_stock"] is not None else "Unavailable",
                r["days_remaining"] if r["days_remaining"] is not None else "—",
                r["predicted_stockout_date"] or "—",
                r["risk_level"],
                "Yes" if r["safety_stock_breach"] else "No",
            ]
            for r in report["stockouts"]
        ]
    elif report_type == "expiry_report":
        report = build_intelligence_report(db, facility_id=facility_id, today=today)
        columns = ["Facility", "Medicine", "Batch Number", "Remaining Units",
                   "Expiry Date", "Days Until Expiry", "Estimated Wastage", "Expiry Risk"]
        rows = [
            [
                e["facility_name"],
                e["medicine_name"],
                e["batch_number"],
                e["quantity_remaining"],
                e["expiry_date"],
                e["days_until_expiry"],
                e["estimated_wastage"] if e["estimated_wastage"] is not None else "—",
                e["expiry_risk"],
            ]
            for e in report["expiries"]
        ]
    elif report_type == "facility_comparison":
        active_facilities = [
            dict(r) for r in facility_model.list_facilities(db, active_only=True)
            if facility_id is None or r["id"] == facility_id
        ]
        stock_rows = [dict(r) for r in inventory_model.stock_summary(db, today_text, facility_id)]
        report = build_intelligence_report(db, facility_id=facility_id, today=today)
        all_incoming = delivery_model.list_deliveries(
            db, facility_id=facility_id, status_filter="incoming", limit=200
        )
        comp = build_facility_comparison(db, active_facilities, stock_rows, report, all_incoming)
        columns = ["Code", "Facility", "Town", "District", "Medicines Stocked",
                   "Total Units", "Critical Alerts", "High Alerts", "Expiry Alerts",
                   "Incoming Deliveries", "Health Status"]
        rows = [
            [
                c["code"], c["name"], c["town"], c["district"], c["medicines_stocked"],
                c["total_units"], c["critical_alerts"], c["high_alerts"],
                c["expiry_alerts"], c["incoming_deliveries"], c["health_label"],
            ]
            for c in comp
        ]
    else:  # redistribution
        stock_rows = [dict(r) for r in inventory_model.stock_summary(db, today_text, facility_id)]
        report = build_intelligence_report(db, facility_id=facility_id, today=today)
        opps = find_redistribution_opportunities(report, stock_rows)
        columns = ["Medicine", "Shortage Facility", "Shortage Units", "Days Left",
                   "Risk Level", "Surplus Facility", "Surplus Units", "Suggested Transfer"]
        rows = [
            [
                o["medicine_name"],
                o["shortage_facility"],
                o["shortage_units"],
                o["shortage_days"] if o["shortage_days"] is not None else "—",
                o["risk_level"],
                o["surplus_facility"],
                o["surplus_units"],
                f"{o['suggested_quantity']} {o['unit']}s",
            ]
            for o in opps
        ]

    return {
        "type": report_type,
        "title": meta["title"],
        "description": meta["description"],
        "columns": columns,
        "rows": rows,
        "today": today_text,
    }


def export_report_csv(db, report_type, facility_id=None, today=None):
    """Render the requested report as a formula-safe CSV string."""
    data = build_report_data(db, report_type, facility_id=facility_id, today=today)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(data["columns"])
    for row in data["rows"]:
        writer.writerow([_csv_safe(cell) for cell in row])
    return buf.getvalue()
