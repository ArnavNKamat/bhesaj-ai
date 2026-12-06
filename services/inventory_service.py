"""Inventory presentation and transactional stock operations (FEFO, adjustments, audit)."""

import sqlite3
from datetime import date

from database.db import transaction
from models import inventory as inventory_model
from models import transaction as transaction_model
from services.dashboard_service import stock_level

EXPIRING_SOON_DAYS = 30
VALID_EXPIRY_FILTERS = ("ok", "expiring", "expired")
VALID_STOCK_FILTERS = ("ok", "low", "critical")


class InventoryError(Exception):
    """Domain error during an inventory write; carries a user-facing message."""

    def __init__(self, message, field=None):
        super().__init__(message)
        self.message = message
        self.field = field


class InsufficientStockError(InventoryError):
    """Raised when requested consumption exceeds usable non-expired batch stock."""

    def __init__(self, available, requested):
        super().__init__(
            f"Insufficient usable stock: requested {requested} units, "
            f"but only {available} non-expired units are available.",
            field="quantity",
        )
        self.available = available
        self.requested = requested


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
    stock_levels = {}
    for row in inventory_model.stock_summary(db, today_text, facility_id):
        item = dict(row)
        item["level"] = stock_level(item["units"], item["low_stock_threshold"])
        stock_levels[(item["facility_id"], item["medicine_id"])] = item["level"]
        stock_rows.append(item)

    batch_rows = []
    for row in inventory_model.list_batches(db, facility_id):
        item = dict(row)
        item["expiry_status"] = expiry_status(item["expiry_date"], today)
        item["days_left"] = (date.fromisoformat(item["expiry_date"]) - today).days
        item["stock_level"] = stock_levels.get(
            (item["facility_id"], item["medicine_id"]),
            stock_level(item["quantity_remaining"], item["low_stock_threshold"]),
        )
        batch_rows.append(item)
    return stock_rows, batch_rows


def get_inventory_dashboard(db, facility_id=None, category=None, search=None,
                            expiry_filter=None, stock_filter=None, today=None):
    """Build KPI summary cards, filtered stock/batch tables, and recent activity."""
    today = today or date.today()
    today_text = today.isoformat()

    # Unfiltered rows for KPI totals (always reflect the user's full facility/network scope).
    all_stock, all_batches = get_inventory_view(db, facility_id=facility_id, today=today)
    stock_levels = {(r["facility_id"], r["medicine_id"]): r["level"] for r in all_stock}

    medicines_available = len({r["medicine_id"] for r in all_stock if r["units"] > 0})
    low_stock_medicines = len({r["medicine_id"] for r in all_stock if r["level"] != "ok"})
    expiring_batches = sum(
        1 for b in all_batches
        if b["quantity_remaining"] > 0 and b["expiry_status"] == "expiring"
    )
    expired_batches = sum(
        1 for b in all_batches
        if b["quantity_remaining"] > 0 and b["expiry_status"] == "expired"
    )
    kpis = {
        "medicines_available": medicines_available,
        "total_units": inventory_model.total_usable_units(db, today_text, facility_id),
        "low_stock_medicines": low_stock_medicines,
        "expiring_batches": expiring_batches,
        "expired_batches": expired_batches,
    }

    # Filtered stock summary and batches.
    filtered_stock = []
    for row in inventory_model.stock_summary(
        db, today_text, facility_id=facility_id, category=category, search=search
    ):
        item = dict(row)
        item["level"] = stock_level(item["units"], item["low_stock_threshold"])
        if stock_filter and item["level"] != stock_filter:
            continue
        filtered_stock.append(item)

    filtered_batches = []
    for row in inventory_model.list_batches(
        db, facility_id=facility_id, category=category, search=search
    ):
        item = dict(row)
        item["expiry_status"] = expiry_status(item["expiry_date"], today)
        item["days_left"] = (date.fromisoformat(item["expiry_date"]) - today).days
        item["stock_level"] = stock_levels.get(
            (item["facility_id"], item["medicine_id"]),
            stock_level(item["quantity_remaining"], item["low_stock_threshold"]),
        )
        if expiry_filter and item["expiry_status"] != expiry_filter:
            continue
        if stock_filter and item["stock_level"] != stock_filter:
            continue
        filtered_batches.append(item)

    recent_activity = transaction_model.list_transactions(
        db, facility_id=facility_id, limit=10
    )

    return {
        "kpis": kpis,
        "stock_rows": filtered_stock,
        "batch_rows": filtered_batches,
        "recent_activity": recent_activity,
        "today": today_text,
    }


def create_batch_with_audit(db, facility_id, medicine_id, batch_number, quantity,
                            received_date, expiry_date, user_id, notes=None,
                            manufacturing_date=None, supplier_name=None):
    """Create a batch and write its opening audit record inside one transaction."""
    with transaction(db):
        batch_id = inventory_model.create_batch(
            db, facility_id, medicine_id, batch_number, quantity,
            received_date, expiry_date,
            manufacturing_date=manufacturing_date,
            supplier_name=supplier_name,
            commit=False,
        )
        transaction_model.record_transaction(
            db, facility_id, medicine_id, batch_id, user_id,
            transaction_type="batch_created",
            quantity_change=quantity,
            previous_quantity=0,
            new_quantity=quantity,
            notes=notes or "New inventory batch added",
            commit=False,
        )
    return batch_id


def update_batch_with_audit(db, batch_id, batch_number, received_date, expiry_date,
                            user_id, notes=None):
    """Update non-quantity metadata on an existing batch inside a transaction."""
    with transaction(db):
        batch = inventory_model.get_batch(db, batch_id)
        if batch is None:
            raise InventoryError("Batch not found.")

        first_used = inventory_model.earliest_consumption_date(db, batch_id)
        if first_used and received_date > first_used:
            raise InventoryError(
                f"Received date cannot be after the earliest consumption ({first_used}).",
                field="received_date",
            )

        changes = []
        if batch_number != batch["batch_number"]:
            changes.append(f"batch {batch['batch_number']} -> {batch_number}")
        if received_date != batch["received_date"]:
            changes.append(f"received {batch['received_date']} -> {received_date}")
        if expiry_date != batch["expiry_date"]:
            changes.append(f"expiry {batch['expiry_date']} -> {expiry_date}")

        if not changes and not notes:
            return batch

        try:
            inventory_model.update_batch_details(
                db, batch_id, batch_number, received_date, expiry_date, commit=False
            )
        except sqlite3.IntegrityError as exc:
            raise InventoryError(
                "This batch number already exists for that medicine at this facility.",
                field="batch_number",
            ) from exc

        summary = "; ".join(changes) if changes else "Metadata reviewed"
        audit_note = f"{summary}. {notes}".strip() if notes else summary
        qty = batch["quantity_remaining"]
        transaction_model.record_transaction(
            db, batch["facility_id"], batch["medicine_id"], batch_id, user_id,
            transaction_type="batch_updated",
            quantity_change=0,
            previous_quantity=qty,
            new_quantity=qty,
            notes=audit_note[:500],
            commit=False,
        )
    return inventory_model.get_batch(db, batch_id)


def adjust_batch_with_audit(db, batch_id, quantity_change, user_id, notes):
    """Apply an explicit stock adjustment (+/-) and record it in the audit trail."""
    if quantity_change == 0:
        raise InventoryError("Adjustment change cannot be zero.", field="quantity_change")

    with transaction(db):
        batch = inventory_model.get_batch(db, batch_id)
        if batch is None:
            raise InventoryError("Batch not found.")

        previous_qty = batch["quantity_remaining"]
        new_qty = previous_qty + quantity_change
        if new_qty < 0:
            raise InventoryError(
                f"Cannot reduce stock below 0 (current remaining: {previous_qty}).",
                field="quantity_change",
            )
        if new_qty > batch["quantity_received"]:
            raise InventoryError(
                f"Remaining quantity ({new_qty}) cannot exceed received quantity "
                f"({batch['quantity_received']}).",
                field="quantity_change",
            )

        inventory_model.set_batch_remaining(db, batch_id, new_qty, commit=False)
        transaction_model.record_transaction(
            db, batch["facility_id"], batch["medicine_id"], batch_id, user_id,
            transaction_type="adjustment",
            quantity_change=quantity_change,
            previous_quantity=previous_qty,
            new_quantity=new_qty,
            notes=notes,
            commit=False,
        )
    return new_qty


def record_fefo_consumption(db, facility_id, medicine_id, quantity, consumption_date,
                            user_id, notes=None, today=None):
    """Consume `quantity` units using FEFO (earliest non-expired expiry first).

    All batch updates, consumption rows, and audit logs run in one transaction;
    if total usable stock is insufficient, nothing is modified.
    """
    today_text = (today or date.today()).isoformat()
    if quantity <= 0:
        raise InventoryError("Quantity consumed must be at least 1.", field="quantity")

    with transaction(db):
        eligible = inventory_model.eligible_batches_for_fefo(
            db, facility_id, medicine_id, today_text
        )
        available = sum(row["quantity_remaining"] for row in eligible)
        if available < quantity:
            raise InsufficientStockError(available=available, requested=quantity)

        remaining_to_take = quantity
        allocations = []
        for batch in eligible:
            if remaining_to_take == 0:
                break
            prev_qty = batch["quantity_remaining"]
            taken = min(prev_qty, remaining_to_take)
            new_qty = prev_qty - taken

            inventory_model.set_batch_remaining(db, batch["id"], new_qty, commit=False)
            consumption_id = inventory_model.insert_consumption(
                db, facility_id, medicine_id, batch["id"], taken, consumption_date,
                commit=False,
            )
            audit_note = (notes or "").strip() or f"FEFO consumption on {consumption_date}"
            transaction_model.record_transaction(
                db, facility_id, medicine_id, batch["id"], user_id,
                transaction_type="consumption",
                quantity_change=-taken,
                previous_quantity=prev_qty,
                new_quantity=new_qty,
                consumption_id=consumption_id,
                notes=audit_note[:500],
                commit=False,
            )
            allocations.append({
                "batch_id": batch["id"],
                "batch_number": batch["batch_number"],
                "expiry_date": batch["expiry_date"],
                "taken": taken,
                "remaining_after": new_qty,
            })
            remaining_to_take -= taken

    return allocations
