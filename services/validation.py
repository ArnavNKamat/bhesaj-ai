"""Input validation for every form in the application.

Each validate_* function returns (clean_values, errors):
    clean_values - dict of cleaned data (only trustworthy if errors is empty)
    errors       - dict mapping field name -> human-readable message
"""

import re
from datetime import date

from models.delivery import INCOMING_STATUSES, MUTABLE_STATUSES
from models.user import ROLE_FACILITY_MANAGER, ROLE_LABELS

FACILITY_TYPES = {
    "district_hospital": "District Hospital",
    "community_health_centre": "Community Health Centre",
    "primary_health_centre": "Primary Health Centre",
    "clinic": "Clinic",
    "pharmacy": "Pharmacy",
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


def _optional_text(form, field, label, errors, max_len=500):
    """Read an optional trimmed text field and check max length."""
    value = (form.get(field) or "").strip()
    if len(value) > max_len:
        errors[field] = f"{label} must be at most {max_len} characters."
    return value or None


def _select_id(form, field, label, valid_ids, errors):
    """Read an integer foreign-key ID and ensure it belongs to valid_ids."""
    raw = (form.get(field) or "").strip()
    if raw.isdigit() and int(raw) in valid_ids:
        return int(raw)
    errors[field] = f"Choose a valid {label.lower()} from the list."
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
    town = _optional_text(form, "town", "Town", errors, max_len=80)
    address = _optional_text(form, "address", "Address", errors, max_len=240)
    phone = _optional_text(form, "phone", "Phone", errors, max_len=40)
    email = _optional_text(form, "email", "Email", errors, max_len=120)
    if email and ("@" not in email or "." not in email.split("@", 1)[-1]):
        errors["email"] = "Enter a valid contact email address."
    image_url = _optional_text(form, "image_url", "Photo URL", errors, max_len=240)
    if image_url and not image_url.startswith("/static/"):
        errors["image_url"] = "Photo URL must reference a local /static/ image asset."
    facility_type = form.get("facility_type") or ""
    if facility_type not in FACILITY_TYPES:
        errors["facility_type"] = "Choose a valid facility type."

    is_24_hours = form.get("is_24_hours") in ("1", "true", "on", "yes", True)
    if is_24_hours:
        open_hour, close_hour = 0, 24
    else:
        open_raw = (form.get("open_hour") or "8").strip()
        close_raw = (form.get("close_hour") or "20").strip()
        if not open_raw.isdigit() or not 0 <= int(open_raw) <= 23:
            errors["open_hour"] = "Opening hour must be between 0 and 23."
            open_hour = 8
        else:
            open_hour = int(open_raw)
        if not close_raw.isdigit() or not 1 <= int(close_raw) <= 24:
            errors["close_hour"] = "Closing hour must be between 1 and 24."
            close_hour = 20
        else:
            close_hour = int(close_raw)
        if not errors.get("open_hour") and not errors.get("close_hour") and open_hour == close_hour:
            errors["close_hour"] = "Closing hour must differ from opening hour unless marked 24 hours."

    return {
        "code": code,
        "name": name,
        "district": district,
        "town": town,
        "address": address,
        "phone": phone,
        "email": email,
        "image_url": image_url,
        "facility_type": facility_type,
        "is_24_hours": 1 if is_24_hours else 0,
        "open_hour": open_hour,
        "close_hour": close_hour,
    }, errors


def validate_new_medicine(form):
    """Validate the admin "create medicine" form."""
    errors = {}
    code = _code(form, "code", "Medicine code", errors)
    name = _text(form, "name", "Name", errors, 2, 120)
    generic_name = _text(form, "generic_name", "Generic name", errors, 2, 120)
    strength = _optional_text(form, "strength", "Strength", errors, max_len=60)
    dosage_form = _optional_text(form, "dosage_form", "Dosage form", errors, max_len=60)
    category = _text(form, "category", "Category", errors, 2, 60)
    unit = form.get("unit") or ""
    if unit not in MEDICINE_UNITS:
        errors["unit"] = "Choose a valid unit."
    threshold = _integer(form, "low_stock_threshold", "Low-stock threshold", errors,
                         0, MAX_QUANTITY)
    return {"code": code, "name": name, "generic_name": generic_name,
            "strength": strength, "dosage_form": dosage_form, "category": category,
            "unit": unit, "low_stock_threshold": threshold}, errors


def validate_new_batch(form, valid_medicine_ids, today=None):
    """Validate the facility manager's "add inventory batch" form."""
    today = today or date.today()
    errors = {}

    medicine_id = _select_id(form, "medicine_id", "Medicine", valid_medicine_ids, errors)

    batch_number = (form.get("batch_number") or "").strip()
    if not BATCH_PATTERN.match(batch_number):
        errors["batch_number"] = "Batch number must be 2-40 characters: letters, digits, . _ -"

    quantity = _integer(form, "quantity", "Quantity", errors, 1, MAX_QUANTITY)

    expiry = _date(form, "expiry_date", "Expiry date", errors)
    if expiry is not None and expiry <= today:
        errors["expiry_date"] = "Expiry date must be in the future."

    mfg_raw = (form.get("manufacturing_date") or "").strip()
    manufacturing_date = None
    if mfg_raw:
        mfg = _date(form, "manufacturing_date", "Manufacturing date", errors)
        if mfg is not None and mfg > today:
            errors["manufacturing_date"] = "Manufacturing date cannot be in the future."
        elif mfg is not None:
            manufacturing_date = mfg.isoformat()

    supplier_name = _optional_text(form, "supplier_name", "Supplier", errors, max_len=120)
    notes = _optional_text(form, "notes", "Notes", errors)

    return {"medicine_id": medicine_id, "batch_number": batch_number, "quantity": quantity,
            "expiry_date": expiry.isoformat() if expiry else None,
            "manufacturing_date": manufacturing_date, "supplier_name": supplier_name,
            "notes": notes}, errors


def validate_admin_new_batch(form, valid_medicine_ids, valid_facility_ids, today=None):
    """Validate the administrator's "add inventory batch" form (includes facility)."""
    clean, errors = validate_new_batch(form, valid_medicine_ids, today=today)
    facility_id = _select_id(form, "facility_id", "Facility", valid_facility_ids, errors)
    clean["facility_id"] = facility_id
    return clean, errors


def validate_edit_batch(form, today=None):
    """Validate updating batch metadata (batch number, received date, expiry date)."""
    today = today or date.today()
    errors = {}

    batch_number = (form.get("batch_number") or "").strip()
    if not BATCH_PATTERN.match(batch_number):
        errors["batch_number"] = "Batch number must be 2-40 characters: letters, digits, . _ -"

    received = _date(form, "received_date", "Received date", errors)
    if received is not None and received > today:
        errors["received_date"] = "Received date cannot be in the future."

    expiry = _date(form, "expiry_date", "Expiry date", errors)
    if received is not None and expiry is not None and expiry <= received:
        errors["expiry_date"] = "Expiry date must be after the received date."

    notes = _optional_text(form, "notes", "Notes", errors)
    return {
        "batch_number": batch_number,
        "received_date": received.isoformat() if received else None,
        "expiry_date": expiry.isoformat() if expiry else None,
        "notes": notes,
    }, errors


def validate_adjust_batch(form):
    """Validate a stock adjustment (increase/decrease + mandatory reason)."""
    errors = {}
    adjustment_type = (form.get("adjustment_type") or "").strip()
    if adjustment_type not in {"increase", "decrease"}:
        errors["adjustment_type"] = "Choose whether to increase or decrease stock."

    quantity = _integer(form, "quantity", "Adjustment quantity", errors, 1, MAX_QUANTITY)
    notes = _text(form, "notes", "Reason / notes", errors, 3, 500)

    quantity_change = None
    if quantity is not None and adjustment_type in {"increase", "decrease"}:
        quantity_change = quantity if adjustment_type == "increase" else -quantity

    return {
        "adjustment_type": adjustment_type,
        "quantity": quantity,
        "quantity_change": quantity_change,
        "notes": notes,
    }, errors


def validate_consumption(form, valid_medicine_ids, valid_facility_ids,
                         forced_facility_id=None, today=None):
    """Validate recording daily medicine consumption (FEFO)."""
    today = today or date.today()
    errors = {}

    if forced_facility_id is not None:
        facility_id = forced_facility_id
    else:
        facility_id = _select_id(form, "facility_id", "Facility", valid_facility_ids, errors)

    medicine_id = _select_id(form, "medicine_id", "Medicine", valid_medicine_ids, errors)
    quantity = _integer(form, "quantity", "Quantity consumed", errors, 1, MAX_QUANTITY)

    consumption_date = _date(form, "consumption_date", "Consumption date", errors)
    if consumption_date is not None and consumption_date > today:
        errors["consumption_date"] = "Consumption date cannot be in the future."

    notes = _optional_text(form, "notes", "Notes", errors)

    return {
        "facility_id": facility_id,
        "medicine_id": medicine_id,
        "quantity": quantity,
        "consumption_date": consumption_date.isoformat() if consumption_date else None,
        "notes": notes,
    }, errors


def validate_receive_delivery(form, valid_batch_ids, today=None):
    """Validate marking an incoming delivery as received."""
    today = today or date.today()
    errors = {}

    received_quantity = _integer(form, "received_quantity", "Received quantity", errors,
                                 1, MAX_QUANTITY)
    delivered_date = _date(form, "delivered_date", "Delivered date", errors)
    if delivered_date is not None and delivered_date > today:
        errors["delivered_date"] = "Delivered date cannot be in the future."

    batch_mode = (form.get("batch_mode") or "new").strip()
    if batch_mode not in {"new", "existing"}:
        errors["batch_mode"] = "Choose how to associate this delivery with a batch."

    batch_number = (form.get("batch_number") or "").strip()
    expiry = None
    existing_batch_id = None

    if batch_mode == "existing":
        existing_batch_id = _select_id(form, "existing_batch_id", "Existing batch",
                                       valid_batch_ids, errors)
    elif batch_mode == "new":
        if not BATCH_PATTERN.match(batch_number):
            errors["batch_number"] = "Batch number must be 2-40 characters: letters, digits, . _ -"
        expiry = _date(form, "expiry_date", "Expiry date", errors)
        if expiry is not None:
            if delivered_date is not None and expiry <= delivered_date:
                errors["expiry_date"] = "Expiry date must be after the delivered date."
            elif expiry < today:
                errors["expiry_date"] = "Expiry date cannot already be expired."

    notes = _optional_text(form, "notes", "Notes", errors)

    return {
        "received_quantity": received_quantity,
        "delivered_date": delivered_date.isoformat() if delivered_date else None,
        "batch_mode": batch_mode,
        "batch_number": batch_number,
        "expiry_date": expiry.isoformat() if expiry else None,
        "existing_batch_id": existing_batch_id,
        "notes": notes,
    }, errors


def validate_new_delivery(form, valid_medicine_ids, valid_facility_ids,
                          forced_facility_id=None):
    """Validate scheduling a new incoming delivery."""
    errors = {}

    if forced_facility_id is not None:
        facility_id = forced_facility_id
    else:
        facility_id = _select_id(form, "facility_id", "Facility", valid_facility_ids, errors)

    medicine_id = _select_id(form, "medicine_id", "Medicine", valid_medicine_ids, errors)
    supplier_name = _text(form, "supplier_name", "Supplier name", errors, 2, 120)
    quantity = _integer(form, "quantity", "Expected quantity", errors, 1, MAX_QUANTITY)
    expected_date = _date(form, "expected_date", "Expected date", errors)

    status = (form.get("status") or "scheduled").strip()
    if status not in INCOMING_STATUSES:
        errors["status"] = "Choose a valid incoming delivery status."

    notes = _optional_text(form, "notes", "Notes", errors)

    return {
        "facility_id": facility_id,
        "medicine_id": medicine_id,
        "supplier_name": supplier_name,
        "quantity": quantity,
        "expected_date": expected_date.isoformat() if expected_date else None,
        "status": status,
        "notes": notes,
    }, errors


def validate_delivery_status(form):
    """Validate updating the status of an unreceived delivery."""
    errors = {}
    status = (form.get("status") or "").strip()
    if status not in MUTABLE_STATUSES:
        errors["status"] = "Choose a valid delivery status."
    notes = _optional_text(form, "notes", "Notes", errors)
    return {"status": status, "notes": notes}, errors


def validate_profile_update(form):
    """Validate updating the signed-in user's display name."""
    errors = {}
    full_name = _text(form, "full_name", "Display name", errors, 2, 100)
    return {"full_name": full_name}, errors


def validate_password_change(form):
    """Validate current, new, and confirmation password fields."""
    errors = {}
    current_password = form.get("current_password") or ""
    new_password = form.get("new_password") or ""
    confirm_password = form.get("confirm_password") or ""

    if not current_password:
        errors["current_password"] = "Enter your current password."
    if not MIN_PASSWORD_LENGTH <= len(new_password) <= MAX_PASSWORD_LENGTH:
        errors["new_password"] = (
            f"New password must be {MIN_PASSWORD_LENGTH}-{MAX_PASSWORD_LENGTH} characters."
        )
    elif new_password == current_password:
        errors["new_password"] = "New password must differ from your current password."
    if confirm_password != new_password:
        errors["confirm_password"] = "Password confirmation does not match."

    return {
        "current_password": current_password,
        "new_password": new_password,
    }, errors


def validate_preferences_form(form, section="preferences"):
    """Validate persisted workspace appearance, notification, or widget preferences."""
    from models.preferences import (
        DEFAULT_WIDGETS,
        NOTIFICATION_FIELDS,
        VALID_DENSITIES,
        VALID_LANDINGS,
        VALID_PREFERRED_DAYS,
        VALID_THEMES,
    )

    errors = {}
    clean = {}

    if section == "preferences":
        theme = (form.get("theme") or "light").strip().lower()
        density = (form.get("density") or "comfortable").strip().lower()
        default_landing = (form.get("default_landing") or "dashboard").strip().lower()
        days_raw = str(form.get("preferred_days") or "21").strip()

        if theme not in VALID_THEMES:
            errors["theme"] = "Choose light, dark, or system theme."
        if density not in VALID_DENSITIES:
            errors["density"] = "Choose comfortable or compact density."
        if default_landing not in VALID_LANDINGS:
            errors["default_landing"] = "Choose a valid landing workspace."
        if not days_raw.isdigit() or int(days_raw) not in VALID_PREFERRED_DAYS:
            errors["preferred_days"] = "Choose 7, 14, 21, or 30 days."

        if not errors:
            clean["theme"] = theme
            clean["density"] = density
            clean["default_landing"] = default_landing
            clean["preferred_days"] = int(days_raw)
    elif section == "notifications":
        for field in NOTIFICATION_FIELDS:
            clean[field] = form.get(field) in ("1", "true", "on", "yes", True)
    elif section == "widgets":
        clean["widgets"] = {
            key: form.get(f"widget_{key}") in ("1", "true", "on", "yes", True)
            for key in DEFAULT_WIDGETS
        }

    return clean, errors

