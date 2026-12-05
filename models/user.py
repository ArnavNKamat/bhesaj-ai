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
    """Return the user row with this id (joined with the facility name), or None."""
    return db.execute(
        "SELECT u.*, f.name AS facility_name FROM users u"
        " LEFT JOIN facilities f ON f.id = u.facility_id WHERE u.id = ?",
        (user_id,),
    ).fetchone()


def get_by_username(db, username):
    """Return the user row for this (lower-case) username, or None."""
    return db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()


def list_users(db):
    """Return all users with their facility name, newest accounts last."""
    return db.execute(
        "SELECT u.id, u.username, u.full_name, u.role, u.is_active, u.created_at,"
        " f.name AS facility_name FROM users u"
        " LEFT JOIN facilities f ON f.id = u.facility_id ORDER BY u.id"
    ).fetchall()


def create_user(db, username, full_name, password_hash, role, facility_id):
    """Insert a user. Raises sqlite3.IntegrityError on duplicates or rule violations."""
    cursor = db.execute(
        "INSERT INTO users (username, full_name, password_hash, role, facility_id)"
        " VALUES (?, ?, ?, ?, ?)",
        (username, full_name, password_hash, role, facility_id),
    )
    db.commit()
    return cursor.lastrowid
