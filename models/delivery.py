"""Delivery queries."""

# Deliveries that have been promised but have not arrived yet.
INCOMING_STATUSES = ("scheduled", "in_transit", "delayed")
PENDING_STATUSES = ("scheduled", "in_transit")
MUTABLE_STATUSES = ("scheduled", "in_transit", "delayed", "cancelled")
ALL_STATUSES = ("scheduled", "in_transit", "delayed", "delivered", "cancelled")


def list_upcoming(db, facility_id=None, limit=10):
    """Return undelivered deliveries, soonest expected date first."""
    return db.execute(
        """
        SELECT d.id, d.supplier_name, d.quantity, d.expected_date, d.status,
               f.name AS facility_name, m.name AS medicine_name, m.unit
        FROM deliveries d
        JOIN facilities f ON f.id = d.facility_id
        JOIN medicines m ON m.id = d.medicine_id
        WHERE d.status IN (?, ?, ?)
          AND (? IS NULL OR d.facility_id = ?)
        ORDER BY d.expected_date, f.name
        LIMIT ?
        """,
        (*INCOMING_STATUSES, facility_id, facility_id, limit),
    ).fetchall()


def count_upcoming(db, facility_id=None):
    """Number of undelivered deliveries."""
    return db.execute(
        "SELECT COUNT(*) FROM deliveries WHERE status IN (?, ?, ?)"
        " AND (? IS NULL OR facility_id = ?)",
        (*INCOMING_STATUSES, facility_id, facility_id),
    ).fetchone()[0]


def list_deliveries(db, facility_id=None, status_filter=None, search=None, limit=200):
    """Return deliveries with optional facility, status group and text filters."""
    status_groups = {
        "pending": ("scheduled", "in_transit"),
        "incoming": ("scheduled", "in_transit", "delayed"),
        "scheduled": ("scheduled",),
        "in_transit": ("in_transit",),
        "delayed": ("delayed",),
        "delivered": ("delivered",),
        "received": ("delivered",),
        "cancelled": ("cancelled",),
    }
    allowed_statuses = status_groups.get(status_filter) if status_filter else None
    like = f"%{search.strip()}%" if search and search.strip() else None

    clauses = ["(:facility_id IS NULL OR d.facility_id = :facility_id)"]
    params = {"facility_id": facility_id, "like": like, "limit": limit}

    if allowed_statuses:
        placeholders = ", ".join(f":st_{i}" for i in range(len(allowed_statuses)))
        clauses.append(f"d.status IN ({placeholders})")
        for i, st in enumerate(allowed_statuses):
            params[f"st_{i}"] = st

    if like:
        clauses.append(
            "(m.name LIKE :like OR f.name LIKE :like OR d.supplier_name LIKE :like"
            " OR COALESCE(b.batch_number, '') LIKE :like)"
        )

    where_sql = " AND ".join(clauses)
    return db.execute(
        f"""
        SELECT d.id, d.facility_id, d.medicine_id, d.batch_id, d.supplier_name,
               d.quantity, d.received_quantity, d.expected_date, d.delivered_date,
               d.status, d.notes, d.created_at,
               f.name AS facility_name, m.name AS medicine_name, m.category, m.unit,
               b.batch_number
        FROM deliveries d
        JOIN facilities f ON f.id = d.facility_id
        JOIN medicines m ON m.id = d.medicine_id
        LEFT JOIN inventory_batches b ON b.id = d.batch_id
        WHERE {where_sql}
        ORDER BY
            CASE WHEN d.status IN ('scheduled', 'in_transit', 'delayed') THEN 0 ELSE 1 END,
            d.expected_date ASC,
            d.id DESC
        LIMIT :limit
        """,
        params,
    ).fetchall()


def get_delivery(db, delivery_id):
    """Return full details for one delivery, or None."""
    return db.execute(
        """
        SELECT d.*, f.code AS facility_code, f.name AS facility_name, f.district,
               m.code AS medicine_code, m.name AS medicine_name, m.category, m.unit,
               b.batch_number, b.expiry_date AS batch_expiry_date,
               u.full_name AS received_by_name
        FROM deliveries d
        JOIN facilities f ON f.id = d.facility_id
        JOIN medicines m ON m.id = d.medicine_id
        LEFT JOIN inventory_batches b ON b.id = d.batch_id
        LEFT JOIN users u ON u.id = d.received_by
        WHERE d.id = ?
        """,
        (delivery_id,),
    ).fetchone()


def create_delivery(db, facility_id, medicine_id, supplier_name, quantity, expected_date,
                    status="scheduled", notes=None, commit=True):
    """Create an incoming delivery."""
    cursor = db.execute(
        "INSERT INTO deliveries (facility_id, medicine_id, supplier_name, quantity,"
        " expected_date, status, notes) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (facility_id, medicine_id, supplier_name, quantity, expected_date, status, notes),
    )
    if commit:
        db.commit()
    return cursor.lastrowid


def mark_received(db, delivery_id, batch_id, received_quantity, delivered_date,
                  received_by, notes=None, commit=False):
    """Mark an incoming delivery as delivered. Returns affected row count (1 or 0)."""
    cursor = db.execute(
        """
        UPDATE deliveries
        SET status = 'delivered',
            batch_id = ?,
            received_quantity = ?,
            delivered_date = ?,
            received_by = ?,
            notes = COALESCE(?, notes)
        WHERE id = ?
          AND status IN ('scheduled', 'in_transit', 'delayed')
          AND delivered_date IS NULL
        """,
        (batch_id, received_quantity, delivered_date, received_by, notes, delivery_id),
    )
    if commit:
        db.commit()
    return cursor.rowcount


def update_status(db, delivery_id, new_status, notes=None, commit=True):
    """Update status of a non-delivered delivery. Returns affected row count."""
    cursor = db.execute(
        """
        UPDATE deliveries
        SET status = ?,
            notes = COALESCE(?, notes)
        WHERE id = ?
          AND status IN ('scheduled', 'in_transit', 'delayed')
        """,
        (new_status, notes, delivery_id),
    )
    if commit:
        db.commit()
    return cursor.rowcount
