"""User queries and role constants."""

ROLE_ADMIN = "admin"
ROLE_FACILITY_MANAGER = "facility_manager"
ROLE_SUPPLY_COORDINATOR = "supply_coordinator"

ROLE_LABELS = {
    ROLE_ADMIN: "Administrator",
    ROLE_FACILITY_MANAGER: "Facility Manager",
    ROLE_SUPPLY_COORDINATOR: "Supply Coordinator",
}


def get_by_id(db, user_id):
    """Return the user row with this id (joined with facility details), or None."""
    return db.execute(
        "SELECT u.*, f.name AS facility_name, f.code AS facility_code,"
        " f.facility_type AS facility_type, f.town AS facility_town,"
        " f.district AS facility_district"
        " FROM users u LEFT JOIN facilities f ON f.id = u.facility_id WHERE u.id = ?",
        (user_id,),
    ).fetchone()


def get_by_username(db, username):
    """Return the user row for this (lower-case) username, or None."""
    return db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()


def list_users(db, role_filter=None):
    """Return users with their facility metadata, newest accounts last."""
    sql = (
        "SELECT u.id, u.username, u.full_name, u.role, u.facility_id, u.is_active, u.created_at,"
        " f.name AS facility_name, f.code AS facility_code,"
        " f.facility_type AS facility_type, f.town AS facility_town,"
        " f.district AS facility_district"
        " FROM users u LEFT JOIN facilities f ON f.id = u.facility_id"
    )
    params = []
    if role_filter:
        sql += " WHERE u.role = ?"
        params.append(role_filter)
    return db.execute(sql + " ORDER BY u.id", params).fetchall()


def create_user(db, username, full_name, password_hash, role, facility_id):
    """Insert a user. Raises sqlite3.IntegrityError on duplicates or rule violations."""
    cursor = db.execute(
        "INSERT INTO users (username, full_name, password_hash, role, facility_id)"
        " VALUES (?, ?, ?, ?, ?)",
        (username, full_name, password_hash, role, facility_id),
    )
    db.commit()
    return cursor.lastrowid


def update_user_assignment(db, user_id, full_name, facility_id):
    """Update a manager's display name and assigned health centre or pharmacy."""
    db.execute(
        "UPDATE users SET full_name = ?, facility_id = ? WHERE id = ?",
        (full_name, facility_id, user_id),
    )
    db.commit()


def update_full_name(db, user_id, full_name):
    """Update a user's display name."""
    db.execute(
        "UPDATE users SET full_name = ? WHERE id = ?",
        (full_name, user_id),
    )
    db.commit()


def update_password_hash(db, user_id, password_hash):
    """Persist a newly hashed password for the user."""
    db.execute(
        "UPDATE users SET password_hash = ? WHERE id = ?",
        (password_hash, user_id),
    )
    db.commit()


def set_user_active(db, user_id, is_active):
    """Enable or deactivate an account."""
    db.execute(
        "UPDATE users SET is_active = ? WHERE id = ?",
        (1 if is_active else 0, user_id),
    )
    db.commit()
