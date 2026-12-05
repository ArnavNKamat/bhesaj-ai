"""Build the inventory audit trail for data that existed before it was tracked.

Used in two places:
    * database/seed.py - so the synthetic sample data comes with a complete history.
    * database/db.py upgrade_schema - so a Phase 1 database gains a history when it
      is upgraded to Phase 2.

The history is derived from what is already stored: each batch's receipt, then every
consumption row drawn from it. If the batch's current quantity still differs from that
running balance, one clearly-labelled reconciliation adjustment closes the gap, so the
audit trail always adds up to the real stock.
"""

from datetime import datetime, timezone

INSERT_SQL = (
    "INSERT INTO inventory_transactions (facility_id, medicine_id, batch_id, user_id,"
    " transaction_type, quantity_change, previous_quantity, new_quantity, consumption_id,"
    " delivery_id, notes, created_at) VALUES (?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?)"
)


def backfill_transaction_history(connection):
    """Create audit rows for existing batches. Does nothing if history already exists.

    Returns the number of rows created. user_id is left NULL (shown as "System").
    """
    already_has_history = connection.execute(
        "SELECT COUNT(*) FROM inventory_transactions").fetchone()[0]
    if already_has_history:
        return 0

    created = 0
    batches = connection.execute("SELECT * FROM inventory_batches ORDER BY id").fetchall()
    for batch in batches:
        delivery = connection.execute(
            "SELECT id FROM deliveries WHERE batch_id = ? AND status = 'delivered'"
            " ORDER BY id LIMIT 1", (batch["id"],)).fetchone()
        receipt_type = "delivery_receipt" if delivery else "batch_created"

        balance = batch["quantity_received"]
        connection.execute(INSERT_SQL, (
            batch["facility_id"], batch["medicine_id"], batch["id"], receipt_type,
            balance, 0, balance, None, delivery["id"] if delivery else None,
            "Opening record created from existing stock data",
            f"{batch['received_date']} 09:00:00"))
        created += 1

        usages = connection.execute(
            "SELECT id, quantity, consumption_date FROM consumption WHERE batch_id = ?"
            " ORDER BY consumption_date, id", (batch["id"],)).fetchall()
        for usage in usages:
            previous, balance = balance, balance - usage["quantity"]
            connection.execute(INSERT_SQL, (
                batch["facility_id"], batch["medicine_id"], batch["id"], "consumption",
                -usage["quantity"], previous, balance, usage["id"], None,
                "Daily consumption (existing record)", f"{usage['consumption_date']} 18:00:00"))
            created += 1

        if balance != batch["quantity_remaining"]:
            difference = batch["quantity_remaining"] - balance
            connection.execute(INSERT_SQL, (
                batch["facility_id"], batch["medicine_id"], batch["id"], "adjustment",
                difference, balance, batch["quantity_remaining"], None, None,
                "Reconciliation: stored quantity did not match recorded movements",
                datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")))
            created += 1

    connection.commit()
    return created
