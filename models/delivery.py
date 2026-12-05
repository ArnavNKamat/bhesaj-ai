"""Delivery queries."""

# Deliveries that have been promised but have not arrived yet.
INCOMING_STATUSES = ("scheduled", "in_transit", "delayed")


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
