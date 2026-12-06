"""Medicine catalogue queries."""


def list_medicines(db, active_only=False):
    """Return medicines ordered by name."""
    sql = "SELECT * FROM medicines"
    if active_only:
        sql += " WHERE is_active = 1"
    return db.execute(sql + " ORDER BY name").fetchall()


def get_medicine(db, medicine_id):
    """Return one medicine row or None."""
    return db.execute("SELECT * FROM medicines WHERE id = ?", (medicine_id,)).fetchone()


def list_categories(db):
    """Return sorted distinct categories for active medicines."""
    rows = db.execute(
        "SELECT DISTINCT category FROM medicines WHERE is_active = 1 ORDER BY category"
    ).fetchall()
    return [row["category"] for row in rows]


def create_medicine(db, code, name, generic_name, category, unit, low_stock_threshold,
                    strength=None, dosage_form=None):
    """Insert a medicine. Raises sqlite3.IntegrityError if the code already exists."""
    cursor = db.execute(
        "INSERT INTO medicines (code, name, generic_name, strength, dosage_form,"
        " category, unit, low_stock_threshold) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (code, name, generic_name, strength, dosage_form, category, unit,
         low_stock_threshold),
    )
    db.commit()
    return cursor.lastrowid
