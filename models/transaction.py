"""Inventory transaction audit log queries (append-only)."""

TRANSACTION_LABELS = {
    "batch_created": "Batch created",
    "delivery_receipt": "Delivery received",
    "consumption": "Consumption",
    "adjustment": "Stock adjustment",
    "batch_updated": "Batch updated",
}


def record_transaction(db, facility_id, medicine_id, batch_id, user_id, transaction_type,
                       quantity_change, previous_quantity, new_quantity,
                       consumption_id=None, delivery_id=None, notes=None, commit=False):
    """Insert an append-only audit record in inventory_transactions."""
    cursor = db.execute(
        """
        INSERT INTO inventory_transactions (
            facility_id, medicine_id, batch_id, user_id, transaction_type,
            quantity_change, previous_quantity, new_quantity,
            consumption_id, delivery_id, notes
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (facility_id, medicine_id, batch_id, user_id, transaction_type,
         quantity_change, previous_quantity, new_quantity,
         consumption_id, delivery_id, notes),
    )
    if commit:
        db.commit()
    return cursor.lastrowid


def list_transactions(db, facility_id=None, batch_id=None, medicine_id=None,
                      transaction_type=None, search=None, limit=100):
    """Return audit records newest-first, optionally filtered."""
    like = f"%{search.strip()}%" if search and search.strip() else None
    return db.execute(
        """
        SELECT t.id, t.facility_id, t.medicine_id, t.batch_id, t.user_id,
               t.transaction_type, t.quantity_change, t.previous_quantity,
               t.new_quantity, t.consumption_id, t.delivery_id, t.notes, t.created_at,
               f.name AS facility_name, m.name AS medicine_name, m.unit,
               b.batch_number,
               COALESCE(u.full_name, 'System') AS actor_name,
               u.username AS actor_username
        FROM inventory_transactions t
        JOIN facilities f ON f.id = t.facility_id
        JOIN medicines m ON m.id = t.medicine_id
        JOIN inventory_batches b ON b.id = t.batch_id
        LEFT JOIN users u ON u.id = t.user_id
        WHERE (:facility_id IS NULL OR t.facility_id = :facility_id)
          AND (:batch_id IS NULL OR t.batch_id = :batch_id)
          AND (:medicine_id IS NULL OR t.medicine_id = :medicine_id)
          AND (:transaction_type IS NULL OR t.transaction_type = :transaction_type)
          AND (:like IS NULL OR m.name LIKE :like OR b.batch_number LIKE :like
               OR f.name LIKE :like OR COALESCE(t.notes, '') LIKE :like)
        ORDER BY t.created_at DESC, t.id DESC
        LIMIT :limit
        """,
        {
            "facility_id": facility_id,
            "batch_id": batch_id,
            "medicine_id": medicine_id,
            "transaction_type": transaction_type,
            "like": like,
            "limit": limit,
        },
    ).fetchall()
