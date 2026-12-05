"""Password hashing and login checks."""

from werkzeug.security import check_password_hash, generate_password_hash

from models import user as user_model

# Checked when the username does not exist, so that "unknown user" and
# "wrong password" take about the same time and reveal nothing to attackers.
_DUMMY_HASH = generate_password_hash("not-a-real-password")


def hash_password(password):
    """Return a salted Werkzeug hash for storage. Plain passwords are never stored."""
    return generate_password_hash(password)


def authenticate(db, username, password):
    """Return the user row if the credentials are valid and the account is active."""
    user = user_model.get_by_username(db, username)
    if user is None:
        check_password_hash(_DUMMY_HASH, password)
        return None
    password_ok = check_password_hash(user["password_hash"], password)
    if not password_ok or not user["is_active"]:
        return None
    return user
