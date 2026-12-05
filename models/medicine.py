"""Medicine catalogue queries."""


def list_medicines(db, active_only=False):
    """Return medicines ordered by name."""
    sql = "SELECT * FROM medicines"
    if active_only:
        sql += " WHERE is_active = 1"
    return db.execute(sql + " ORDER BY name").fetchall()


def create_medicine(db, code, name, generic_name, category, unit, low_stock_threshold):
    """Insert a medicine. Raises sqlite3.IntegrityError if the code already exists."""
    cursor = db.execute(
        "INSERT INTO medicines (code, name, generic_name, category, unit, low_stock_threshold)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (code, name, generic_name, category, unit, low_stock_threshold),
    )
    db.commit()
    return cursor.lastrowid
