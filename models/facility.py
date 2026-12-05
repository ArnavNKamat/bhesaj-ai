"""Facility queries."""


def list_facilities(db, active_only=False):
    """Return facilities ordered by name."""
    sql = "SELECT * FROM facilities"
    if active_only:
        sql += " WHERE is_active = 1"
    return db.execute(sql + " ORDER BY name").fetchall()


def get_facility(db, facility_id):
    """Return one facility row or None."""
    return db.execute("SELECT * FROM facilities WHERE id = ?", (facility_id,)).fetchone()


def create_facility(db, code, name, facility_type, district):
    """Insert a facility. Raises sqlite3.IntegrityError if the code already exists."""
    cursor = db.execute(
        "INSERT INTO facilities (code, name, facility_type, district) VALUES (?, ?, ?, ?)",
        (code, name, facility_type, district),
    )
    db.commit()
    return cursor.lastrowid
