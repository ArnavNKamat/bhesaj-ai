"""Inventory batch queries.

"Usable" stock means batches that have not passed their expiry date.
`today` is always passed in as an ISO date string so queries stay testable.
A facility_id of None means "all facilities".
"""


def stock_summary(db, today, facility_id=None):
    """Return usable units per facility/medicine with threshold and next expiry date."""
    return db.execute(
        """
        SELECT f.id AS facility_id, f.name AS facility_name,
               m.id AS medicine_id, m.name AS medicine_name, m.unit,
               m.low_stock_threshold,
               COALESCE(SUM(CASE WHEN b.expiry_date >= :today
                                 THEN b.quantity_remaining ELSE 0 END), 0) AS units,
               MIN(CASE WHEN b.expiry_date >= :today AND b.quantity_remaining > 0
                        THEN b.expiry_date END) AS next_expiry
        FROM inventory_batches b
        JOIN facilities f ON f.id = b.facility_id
        JOIN medicines m ON m.id = b.medicine_id
        WHERE f.is_active = 1 AND m.is_active = 1
          AND (:facility_id IS NULL OR f.id = :facility_id)
        GROUP BY f.id, m.id
        ORDER BY f.name, m.name
        """,
        {"today": today, "facility_id": facility_id},
    ).fetchall()


def total_usable_units(db, today, facility_id=None):
    """Sum of non-expired units across active facilities and medicines."""
    row = db.execute(
        """
        SELECT COALESCE(SUM(b.quantity_remaining), 0) AS total
        FROM inventory_batches b
        JOIN facilities f ON f.id = b.facility_id
        JOIN medicines m ON m.id = b.medicine_id
        WHERE b.expiry_date >= :today AND f.is_active = 1 AND m.is_active = 1
          AND (:facility_id IS NULL OR f.id = :facility_id)
        """,
        {"today": today, "facility_id": facility_id},
    ).fetchone()
    return row["total"]


def list_batches(db, facility_id=None):
    """Return every batch (earliest expiry first) with facility and medicine names."""
    return db.execute(
        """
        SELECT b.id, b.batch_number, b.quantity_received, b.quantity_remaining,
               b.received_date, b.expiry_date,
               f.name AS facility_name, m.name AS medicine_name, m.unit
        FROM inventory_batches b
        JOIN facilities f ON f.id = b.facility_id
        JOIN medicines m ON m.id = b.medicine_id
        WHERE (:facility_id IS NULL OR b.facility_id = :facility_id)
        ORDER BY b.expiry_date, f.name, m.name
        """,
        {"facility_id": facility_id},
    ).fetchall()


def create_batch(db, facility_id, medicine_id, batch_number, quantity, received_date,
                 expiry_date):
    """Insert a new batch holding `quantity` units.

    Raises sqlite3.IntegrityError if (facility, medicine, batch_number) already exists.
    """
    cursor = db.execute(
        "INSERT INTO inventory_batches (facility_id, medicine_id, batch_number,"
        " quantity_received, quantity_remaining, received_date, expiry_date)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (facility_id, medicine_id, batch_number, quantity, quantity, received_date,
         expiry_date),
    )
    db.commit()
    return cursor.lastrowid
