"""Input validation for every form in the application.

Each validate_* function returns (clean_values, errors):
    clean_values - dict of cleaned data (only trustworthy if errors is empty)
    errors       - dict mapping field name -> human-readable message
"""

import re
from datetime import date

from models.user import ROLE_FACILITY_MANAGER, ROLE_LABELS

FACILITY_TYPES = {
    "district_hospital": "District Hospital",
    "community_health_centre": "Community Health Centre",
    "primary_health_centre": "Primary Health Centre",
    "clinic": "Clinic",
}
MEDICINE_UNITS = ["tablet", "capsule", "vial", "sachet", "inhaler", "bottle", "ampoule", "tube"]

USERNAME_PATTERN = re.compile(r"^[a-z0-9._-]{3,50}$")
CODE_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9-]{1,19}$")
BATCH_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{1,39}$")

MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128
MAX_QUANTITY = 1_000_000


# -- small reusable checks ------------------------------------------------------

def _text(form, field, label, errors, min_len=2, max_len=120):
    """Read a trimmed text field and check its length."""
    value = (form.get(field) or "").strip()
    if not min_len <= len(value) <= max_len:
        errors[field] = f"{label} must be {min_len}-{max_len} characters."
    return value


def _integer(form, field, label, errors, minimum, maximum):
    """Read an integer field and check its range. Returns None when invalid."""
    raw = (form.get(field) or "").strip()
    if not re.fullmatch(r"\d{1,9}", raw):
        errors[field] = f"{label} must be a whole number."
        return None
    number = int(raw)
    if not minimum <= number <= maximum:
        errors[field] = f"{label} must be between {minimum} and {maximum:,}."
        return None
    return number


def _date(form, field, label, errors):
    """Read an ISO (YYYY-MM-DD) date field. Returns None when invalid."""
    raw = (form.get(field) or "").strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        try:
            return date.fromisoformat(raw)
        except ValueError:
            pass  # e.g. 2026-02-31 matches the pattern but is not a real date
    errors[field] = f"{label} must be a valid date (YYYY-MM-DD)."
    return None


def _code(form, field, label, errors):
    """Read an identifier such as FAC-D (upper-cased)."""
    value = (form.get(field) or "").strip().upper()
    if not CODE_PATTERN.match(value):
        errors[field] = f"{label} must be 2-20 characters: letters, digits and hyphens."
    return value


# -- form validators -------------------------------------------------------------

def validate_login(form):
    """Check the login form is well-formed (credentials are verified elsewhere)."""
    errors = {}
    username = (form.get("username") or "").strip().lower()
    password = form.get("password") or ""
    if not 3 <= len(username) <= 50:
        errors["username"] = "Enter your username."
    if not 1 <= len(password) <= MAX_PASSWORD_LENGTH:
        errors["password"] = "Enter your password."
    return {"username": username, "password": password}, errors


def validate_new_user(form, valid_facility_ids):
    """Validate the admin "create user" form."""
    errors = {}
    username = (form.get("username") or "").strip().lower()
    if not USERNAME_PATTERN.match(username):
        errors["username"] = "Username must be 3-50 characters: a-z, 0-9, dot, dash, underscore."
    full_name = _text(form, "full_name", "Full name", errors, 2, 100)

    password = form.get("password") or ""
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        errors["password"] = (f"Password must be {MIN_PASSWORD_LENGTH}-"
                              f"{MAX_PASSWORD_LENGTH} characters.")

    role = form.get("role") or ""
    if role not in ROLE_LABELS:
        errors["role"] = "Choose a valid role."

    facility_id = None
    raw_facility = (form.get("facility_id") or "").strip()
    if role == ROLE_FACILITY_MANAGER:
        if not raw_facility.isdigit() or int(raw_facility) not in valid_facility_ids:
            errors["facility_id"] = "A facility manager must be assigned to a facility."
        else:
            facility_id = int(raw_facility)
    # For the other roles any submitted facility is ignored.

    return {"username": username, "full_name": full_name, "password": password,
            "role": role, "facility_id": facility_id}, errors


def validate_new_facility(form):
    """Validate the admin "create facility" form."""
    errors = {}
    code = _code(form, "code", "Facility code", errors)
    name = _text(form, "name", "Name", errors, 2, 120)
    district = _text(form, "district", "District", errors, 2, 80)
    facility_type = form.get("facility_type") or ""
    if facility_type not in FACILITY_TYPES:
        errors["facility_type"] = "Choose a valid facility type."
    return {"code": code, "name": name, "district": district,
            "facility_type": facility_type}, errors


def validate_new_medicine(form):
    """Validate the admin "create medicine" form."""
    errors = {}
    code = _code(form, "code", "Medicine code", errors)
    name = _text(form, "name", "Name", errors, 2, 120)
    generic_name = _text(form, "generic_name", "Generic name", errors, 2, 120)
    category = _text(form, "category", "Category", errors, 2, 60)
    unit = form.get("unit") or ""
    if unit not in MEDICINE_UNITS:
        errors["unit"] = "Choose a valid unit."
    threshold = _integer(form, "low_stock_threshold", "Low-stock threshold", errors,
                         0, MAX_QUANTITY)
    return {"code": code, "name": name, "generic_name": generic_name, "category": category,
            "unit": unit, "low_stock_threshold": threshold}, errors


def validate_new_batch(form, valid_medicine_ids, today=None):
    """Validate the facility manager's "add inventory batch" form."""
    today = today or date.today()
    errors = {}

    medicine_id = None
    raw_medicine = (form.get("medicine_id") or "").strip()
    if raw_medicine.isdigit() and int(raw_medicine) in valid_medicine_ids:
        medicine_id = int(raw_medicine)
    else:
        errors["medicine_id"] = "Choose a medicine from the list."

    batch_number = (form.get("batch_number") or "").strip()
    if not BATCH_PATTERN.match(batch_number):
        errors["batch_number"] = "Batch number must be 2-40 characters: letters, digits, . _ -"

    quantity = _integer(form, "quantity", "Quantity", errors, 1, MAX_QUANTITY)

    expiry = _date(form, "expiry_date", "Expiry date", errors)
    if expiry is not None and expiry <= today:
        errors["expiry_date"] = "Expiry date must be in the future."

    return {"medicine_id": medicine_id, "batch_number": batch_number, "quantity": quantity,
            "expiry_date": expiry.isoformat() if expiry else None}, errors
