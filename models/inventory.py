"""Inventory batch and consumption queries.

"Usable" stock means batches that have not passed their expiry date.
`today` is always passed in as an ISO date string so queries stay testable.
A facility_id of None means "all facilities".
"""


def stock_summary(db, today, facility_id=None, category=None, search=None):
    """Return usable units per facility/medicine with threshold and next expiry date."""
    like = f"%{search.strip()}%" if search and search.strip() else None
    return db.execute(
        """
        SELECT f.id AS facility_id, f.name AS facility_name, f.town, f.district,
               m.id AS medicine_id, m.code AS medicine_code, m.name AS medicine_name,
               m.generic_name, m.strength, m.dosage_form,
               m.category, m.unit, m.low_stock_threshold,
               COALESCE(SUM(CASE WHEN b.expiry_date >= :today
                                 THEN b.quantity_remaining ELSE 0 END), 0) AS units,
               MIN(CASE WHEN b.expiry_date >= :today AND b.quantity_remaining > 0
                        THEN b.expiry_date END) AS next_expiry
        FROM inventory_batches b
        JOIN facilities f ON f.id = b.facility_id
        JOIN medicines m ON m.id = b.medicine_id
        WHERE f.is_active = 1 AND m.is_active = 1
          AND (:facility_id IS NULL OR f.id = :facility_id)
          AND (:category IS NULL OR m.category = :category)
          AND (:like IS NULL OR m.name LIKE :like OR m.code LIKE :like
               OR m.generic_name LIKE :like OR f.name LIKE :like
               OR b.batch_number LIKE :like)
        GROUP BY f.id, m.id
        ORDER BY f.name, m.name
        """,
        {"today": today, "facility_id": facility_id, "category": category, "like": like},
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


def list_batches(db, facility_id=None, category=None, search=None):
    """Return every batch (earliest expiry first) with facility and medicine details."""
    like = f"%{search.strip()}%" if search and search.strip() else None
    return db.execute(
        """
        SELECT b.id, b.facility_id, b.medicine_id, b.batch_number,
               b.quantity_received, b.quantity_remaining,
               b.received_date, b.expiry_date, b.manufacturing_date, b.supplier_name,
               b.created_at,
               f.name AS facility_name, f.town, f.district, m.code AS medicine_code,
               m.name AS medicine_name, m.generic_name, m.strength, m.dosage_form,
               m.category, m.unit, m.low_stock_threshold
        FROM inventory_batches b
        JOIN facilities f ON f.id = b.facility_id
        JOIN medicines m ON m.id = b.medicine_id
        WHERE (:facility_id IS NULL OR b.facility_id = :facility_id)
          AND (:category IS NULL OR m.category = :category)
          AND (:like IS NULL OR m.name LIKE :like OR m.code LIKE :like
               OR m.generic_name LIKE :like OR f.name LIKE :like
               OR b.batch_number LIKE :like)
        ORDER BY b.expiry_date, f.name, m.name
        """,
        {"facility_id": facility_id, "category": category, "like": like},
    ).fetchall()


def get_batch(db, batch_id):
    """Return one batch joined with facility and medicine details, or None."""
    return db.execute(
        """
        SELECT b.id, b.facility_id, b.medicine_id, b.batch_number,
               b.quantity_received, b.quantity_remaining,
               b.received_date, b.expiry_date, b.manufacturing_date, b.supplier_name,
               b.created_at,
               f.code AS facility_code, f.name AS facility_name, f.district, f.town,
               m.code AS medicine_code, m.name AS medicine_name,
               m.generic_name, m.strength, m.dosage_form,
               m.category, m.unit, m.low_stock_threshold
        FROM inventory_batches b
        JOIN facilities f ON f.id = b.facility_id
        JOIN medicines m ON m.id = b.medicine_id
        WHERE b.id = ?
        """,
        (batch_id,),
    ).fetchone()


def list_facility_medicine_batches(db, facility_id, medicine_id, today):
    """Return non-expired batches for one facility & medicine (used when receiving deliveries)."""
    return db.execute(
        """
        SELECT id, batch_number, quantity_received, quantity_remaining, received_date, expiry_date
        FROM inventory_batches
        WHERE facility_id = ? AND medicine_id = ? AND expiry_date >= ?
        ORDER BY expiry_date, id
        """,
        (facility_id, medicine_id, today),
    ).fetchall()


def create_batch(db, facility_id, medicine_id, batch_number, quantity, received_date,
                 expiry_date, manufacturing_date=None, supplier_name=None, commit=True):
    """Insert a new batch holding `quantity` units.

    Raises sqlite3.IntegrityError if (facility, medicine, batch_number) already exists.
    """
    cursor = db.execute(
        "INSERT INTO inventory_batches (facility_id, medicine_id, batch_number,"
        " quantity_received, quantity_remaining, received_date, expiry_date,"
        " manufacturing_date, supplier_name)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (facility_id, medicine_id, batch_number, quantity, quantity, received_date,
         expiry_date, manufacturing_date, supplier_name),
    )
    if commit:
        db.commit()
    return cursor.lastrowid


def update_batch_details(db, batch_id, batch_number, received_date, expiry_date, commit=False):
    """Update editable metadata on an existing batch (never overwrites quantities)."""
    db.execute(
        "UPDATE inventory_batches SET batch_number = ?, received_date = ?, expiry_date = ?"
        " WHERE id = ?",
        (batch_number, received_date, expiry_date, batch_id),
    )
    if commit:
        db.commit()


def earliest_consumption_date(db, batch_id):
    """Return the earliest consumption date recorded against this batch, or None."""
    row = db.execute(
        "SELECT MIN(consumption_date) AS first_date FROM consumption WHERE batch_id = ?",
        (batch_id,),
    ).fetchone()
    return row["first_date"] if row else None


def set_batch_remaining(db, batch_id, new_remaining, commit=False):
    """Set quantity_remaining on a batch (caller must enforce 0 <= new <= received)."""
    db.execute(
        "UPDATE inventory_batches SET quantity_remaining = ? WHERE id = ?",
        (new_remaining, batch_id),
    )
    if commit:
        db.commit()


def add_to_batch(db, batch_id, added_quantity, commit=False):
    """Increase both quantity_received and quantity_remaining when stock arrives into a batch."""
    db.execute(
        "UPDATE inventory_batches"
        " SET quantity_received = quantity_received + ?,"
        "     quantity_remaining = quantity_remaining + ?"
        " WHERE id = ?",
        (added_quantity, added_quantity, batch_id),
    )
    if commit:
        db.commit()


def eligible_batches_for_fefo(db, facility_id, medicine_id, today):
    """Return non-empty, non-expired batches ordered earliest expiry first (FEFO)."""
    return db.execute(
        """
        SELECT id, batch_number, quantity_remaining, received_date, expiry_date
        FROM inventory_batches
        WHERE facility_id = ? AND medicine_id = ?
          AND quantity_remaining > 0
          AND expiry_date >= ?
        ORDER BY expiry_date ASC, id ASC
        """,
        (facility_id, medicine_id, today),
    ).fetchall()


def insert_consumption(db, facility_id, medicine_id, batch_id, quantity, consumption_date,
                       commit=False):
    """Insert a consumption record linked to the supplying batch."""
    cursor = db.execute(
        "INSERT INTO consumption (facility_id, medicine_id, batch_id, quantity,"
        " consumption_date) VALUES (?, ?, ?, ?, ?)",
        (facility_id, medicine_id, batch_id, quantity, consumption_date),
    )
    if commit:
        db.commit()
    return cursor.lastrowid
