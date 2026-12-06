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


def create_facility(db, code, name, facility_type, district, town=None,
                    latitude=None, longitude=None, is_24_hours=0, open_hour=8,
                    close_hour=20, address=None, phone=None, email=None, image_url=None):
    """Insert a facility. Raises sqlite3.IntegrityError if the code already exists."""
    cursor = db.execute(
        "INSERT INTO facilities (code, name, facility_type, district, town,"
        " latitude, longitude, address, phone, email, image_url,"
        " is_24_hours, open_hour, close_hour)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            code,
            name,
            facility_type,
            district,
            town,
            latitude,
            longitude,
            address,
            phone,
            email,
            image_url,
            1 if is_24_hours else 0,
            int(open_hour),
            int(close_hour),
        ),
    )
    db.commit()
    return cursor.lastrowid
