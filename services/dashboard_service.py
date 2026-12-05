"""Builds the numbers shown on the dashboard."""

from datetime import date

from models import delivery as delivery_model
from models import inventory as inventory_model
from models.user import ROLE_FACILITY_MANAGER

# A facility holding less than this share of the low-stock threshold is "critical".
CRITICAL_RATIO = 0.5


def scope_facility_id(user):
    """Facility managers only see their own facility; other roles see the network."""
    return user["facility_id"] if user["role"] == ROLE_FACILITY_MANAGER else None


def stock_level(units, threshold):
    """Classify stock as 'ok', 'low' or 'critical' (threshold 0 never alerts)."""
    if threshold <= 0 or units >= threshold:
        return "ok"
    return "critical" if units < threshold * CRITICAL_RATIO else "low"


def get_dashboard_data(db, user, today=None):
    """Collect everything the dashboard template needs for this user."""
    today = today or date.today()
    today_text = today.isoformat()
    facility_id = scope_facility_id(user)

    if facility_id is None:
        total_facilities = db.execute(
            "SELECT COUNT(*) FROM facilities WHERE is_active = 1").fetchone()[0]
    else:
        total_facilities = 1
    total_medicines = db.execute(
        "SELECT COUNT(*) FROM medicines WHERE is_active = 1").fetchone()[0]

    low_stock = []
    for row in inventory_model.stock_summary(db, today_text, facility_id):
        level = stock_level(row["units"], row["low_stock_threshold"])
        if level != "ok":
            low_stock.append({**dict(row), "level": level})
    # Most urgent first: smallest stock relative to its threshold.
    low_stock.sort(key=lambda item: item["units"] / item["low_stock_threshold"])

    return {
        "scope_label": user["facility_name"] if facility_id else "All facilities",
        "total_facilities": total_facilities,
        "total_medicines": total_medicines,
        "total_units": inventory_model.total_usable_units(db, today_text, facility_id),
        "low_stock": low_stock,
        "upcoming_deliveries": delivery_model.list_upcoming(db, facility_id, limit=10),
        "today": today_text,
    }
