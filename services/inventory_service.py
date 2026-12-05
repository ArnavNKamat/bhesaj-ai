"""Inventory presentation helpers (adds status labels to raw query rows)."""

from datetime import date

from models import inventory as inventory_model
from services.dashboard_service import stock_level

EXPIRING_SOON_DAYS = 30


def expiry_status(expiry_date_text, today):
    """Return 'expired', 'expiring' (within 30 days) or 'ok' for an ISO date string."""
    days_left = (date.fromisoformat(expiry_date_text) - today).days
    if days_left < 0:
        return "expired"
    return "expiring" if days_left <= EXPIRING_SOON_DAYS else "ok"


def get_inventory_view(db, facility_id=None, today=None):
    """Return (stock_rows, batch_rows) ready for the inventory template."""
    today = today or date.today()
    today_text = today.isoformat()

    stock_rows = []
    for row in inventory_model.stock_summary(db, today_text, facility_id):
        item = dict(row)
        item["level"] = stock_level(item["units"], item["low_stock_threshold"])
        stock_rows.append(item)

    batch_rows = []
    for row in inventory_model.list_batches(db, facility_id):
        item = dict(row)
        item["expiry_status"] = expiry_status(item["expiry_date"], today)
        batch_rows.append(item)
    return stock_rows, batch_rows
