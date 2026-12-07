"""Public contact-admin messages, manager onboarding requests, and approval workflows."""

from datetime import datetime
import re
import secrets
import sqlite3
import string

from flask import current_app, has_app_context

from config import Config
from models import facility as facility_model
from models import user as user_model
from models.user import ROLE_FACILITY_MANAGER
from services import auth_service
from services.email_service import send_email
from services.validation import FACILITY_TYPES, USERNAME_PATTERN


EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
VALID_DISTRICTS = {"North Goa", "South Goa"}
VALID_REQUEST_TYPES = {"existing_location", "new_pharmacy"}

GOA_TOWN_COORDS = {
    "panaji": (15.4950, 73.8280),
    "dona paula": (15.4625, 73.8095),
    "miramar": (15.4790, 73.8120),
    "taleigao": (15.4755, 73.8315),
    "santa cruz": (15.4830, 73.8450),
    "bambolim": (15.4585, 73.8565),
    "old goa": (15.5015, 73.9120),
    "porvorim": (15.5345, 73.8260),
    "mapusa": (15.5925, 73.8105),
    "calangute": (15.5445, 73.7635),
    "candolim": (15.5185, 73.7685),
    "baga": (15.5565, 73.7575),
    "anjuna": (15.5735, 73.7435),
    "siolim": (15.6190, 73.7685),
    "aldona": (15.5920, 73.8740),
    "saligao": (15.5535, 73.7920),
    "bicholim": (15.5945, 73.9515),
    "sanquelim": (15.5655, 74.0065),
    "valpoi": (15.5325, 74.1365),
    "pernem": (15.7205, 73.7960),
    "ponda": (15.4015, 74.0105),
    "marcel": (15.5135, 73.9610),
    "curti": (15.4125, 74.0285),
    "margao": (15.2765, 73.9610),
    "fatorda": (15.2945, 73.9605),
    "navelim": (15.2565, 73.9685),
    "benaulim": (15.2565, 73.9315),
    "colva": (15.2805, 73.9250),
    "varca": (15.2245, 73.9365),
    "cuncolim": (15.1745, 73.9960),
    "verna": (15.3565, 73.9320),
    "vasco da gama": (15.3965, 73.8165),
    "chicalim": (15.4015, 73.8545),
    "dabolim": (15.3845, 73.8440),
    "zuarinagar": (15.3765, 73.8795),
    "quepem": (15.2165, 74.0795),
    "curchorem": (15.2635, 74.1135),
    "canacona": (15.0185, 74.0215),
    "palolem": (15.0102, 74.0218),
}


class OnboardingError(ValueError):
    """Raised when a public message or manager request review action fails validation."""


def admin_contact_email():
    if has_app_context() and "ADMIN_CONTACT_EMAIL" in current_app.config:
        return current_app.config["ADMIN_CONTACT_EMAIL"]
    return getattr(Config, "ADMIN_CONTACT_EMAIL", "admin@bhesaj.goa.in")


def _generate_temp_password(length=12):
    alphabet = string.ascii_letters + string.digits
    raw = "".join(secrets.choice(alphabet) for _ in range(length - 2))
    return f"Bh{raw}!"


def _resolve_goa_coords(district, town=None, lat_raw=None, lon_raw=None):
    if lat_raw not in (None, "") and lon_raw not in (None, ""):
        lat = float(lat_raw)
        lon = float(lon_raw)
        return round(lat, 4), round(lon, 4)

    if town:
        key = town.strip().lower()
        if key in GOA_TOWN_COORDS:
            base_lat, base_lon = GOA_TOWN_COORDS[key]
            # Slight deterministic jitter so concurrent townsfolk pins stay clickable
            jitter_lat = (secrets.randbelow(7) - 3) * 0.0012
            jitter_lon = (secrets.randbelow(7) - 3) * 0.0012
            return round(base_lat + jitter_lat, 4), round(base_lon + jitter_lon, 4)

    if district == "South Goa":
        return 15.2780, 73.9620
    return 15.4950, 73.8280


def _generate_unique_facility_code(db, facility_type):
    prefix = "PHM" if facility_type == "pharmacy" else "FAC"
    existing = {r["code"] for r in db.execute("SELECT code FROM facilities").fetchall()}
    for n in range(1, 9999):
        candidate = f"{prefix}-USR{n:02d}"
        if candidate not in existing:
            return candidate
    raise OnboardingError("Unable to allocate unique facility code.")


# -- Public Messages -> Admin Email -------------------------------------------

def create_admin_message(db, sender_name, sender_email, subject, message, sender_phone=None):
    """Validate, persist, and email a public contact message to the site Administrator."""
    errors = {}
    name = (sender_name or "").strip()
    email = (sender_email or "").strip().lower()
    phone = (sender_phone or "").strip()[:40] or None
    clean_subject = (subject or "").strip()
    clean_msg = (message or "").strip()

    if not 2 <= len(name) <= 100:
        errors["sender_name"] = "Please enter your full name (2-100 characters)."
    if not email or len(email) > 120 or not EMAIL_RE.match(email):
        errors["sender_email"] = "Please enter a valid email address."
    if not 2 <= len(clean_subject) <= 160:
        errors["subject"] = "Subject must be between 2 and 160 characters."
    if not 2 <= len(clean_msg) <= 1500:
        errors["message"] = "Message must be between 2 and 1,500 characters."
    if errors:
        return None, errors

    recipient = admin_contact_email()
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cur = db.execute(
        """
        INSERT INTO admin_messages (
            sender_name, sender_email, sender_phone, subject,
            message, recipient_email, email_status, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, 'logged_local', ?)
        """,
        (name, email, phone, clean_subject, clean_msg, recipient, now_str),
    )
    msg_id = cur.lastrowid
    db.commit()

    email_body = (
        f"New inquiry submitted via BHESAJ Goa public portal:\n\n"
        f"From: {name} <{email}>\n"
        f"Phone: {phone or 'Not provided'}\n"
        f"Subject: {clean_subject}\n\n"
        f"Message:\n{clean_msg}\n"
    )
    mail_res = send_email(
        db,
        recipient,
        f"[BHESAJ Contact] {clean_subject}",
        email_body,
        related_type="admin_message",
        related_id=msg_id,
    )
    db.execute(
        "UPDATE admin_messages SET email_status = ? WHERE id = ?",
        (mail_res["delivery_status"], msg_id),
    )
    db.commit()

    row = db.execute("SELECT * FROM admin_messages WHERE id = ?", (msg_id,)).fetchone()
    return dict(row), {}


def list_admin_messages(db, limit=50):
    return [
        dict(r)
        for r in db.execute(
            "SELECT * FROM admin_messages ORDER BY is_resolved ASC, id DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
    ]


def toggle_message_resolved(db, msg_id):
    row = db.execute("SELECT id, is_resolved FROM admin_messages WHERE id = ?", (msg_id,)).fetchone()
    if row is None:
        raise OnboardingError("Message not found.")
    new_val = 0 if row["is_resolved"] else 1
    db.execute("UPDATE admin_messages SET is_resolved = ? WHERE id = ?", (new_val, msg_id))
    db.commit()
    return new_val


# -- Manager Access Requests & Unlisted Pharmacy Onboarding -------------------

def create_manager_request(db, form, valid_facility_ids):
    """Validate and store a public request to manage an existing or newly proposed location."""
    errors = {}
    applicant_name = (form.get("applicant_name") or "").strip()
    desired_username = (form.get("desired_username") or "").strip().lower()
    applicant_email = (form.get("applicant_email") or "").strip().lower()
    applicant_phone = (form.get("applicant_phone") or "").strip()[:40] or None
    request_type = (form.get("request_type") or "existing_location").strip()
    license_number = (form.get("license_number") or "").strip()[:80] or None
    notes = (form.get("notes") or "").strip()[:800] or None

    if not 2 <= len(applicant_name) <= 100:
        errors["applicant_name"] = "Full name must be 2-100 characters."
    if not USERNAME_PATTERN.match(desired_username):
        errors["desired_username"] = "Username must be 3-50 characters (a-z, 0-9, dot, dash, underscore)."
    elif user_model.get_by_username(db, desired_username) is not None:
        errors["desired_username"] = "That username is already registered."
    elif db.execute(
        "SELECT 1 FROM manager_requests WHERE desired_username = ? AND status = 'pending'",
        (desired_username,),
    ).fetchone():
        errors["desired_username"] = "A pending request already uses that username."

    if not applicant_email or len(applicant_email) > 120 or not EMAIL_RE.match(applicant_email):
        errors["applicant_email"] = "Enter a valid email address so login details can be sent."

    if request_type not in VALID_REQUEST_TYPES:
        errors["request_type"] = "Choose whether you are applying for a listed location or adding a new pharmacy."

    facility_id = None
    proposed_name = None
    proposed_facility_type = "pharmacy"
    proposed_district = None
    proposed_town = None
    proposed_address = None
    proposed_phone = None
    proposed_email = None
    proposed_is_24h = 0
    proposed_open_hour = 8
    proposed_close_hour = 20
    proposed_lat = None
    proposed_lon = None

    if request_type == "existing_location":
        raw_fac = (form.get("facility_id") or "").strip()
        if not raw_fac.isdigit() or int(raw_fac) not in valid_facility_ids:
            errors["facility_id"] = "Select an existing listed Goa pharmacy or health centre."
        else:
            facility_id = int(raw_fac)
    elif request_type == "new_pharmacy":
        proposed_name = (form.get("proposed_name") or "").strip()
        proposed_facility_type = (form.get("proposed_facility_type") or "pharmacy").strip()
        proposed_district = (form.get("proposed_district") or "").strip()
        proposed_town = (form.get("proposed_town") or "").strip()
        proposed_address = (form.get("proposed_address") or "").strip()
        proposed_phone = (form.get("proposed_phone") or "").strip()
        proposed_email = (form.get("proposed_email") or "").strip().lower() or applicant_email

        if not 2 <= len(proposed_name) <= 120:
            errors["proposed_name"] = "Pharmacy / facility name must be 2-120 characters."
        if proposed_facility_type not in FACILITY_TYPES:
            errors["proposed_facility_type"] = "Choose a valid location type."
        if proposed_district not in VALID_DISTRICTS:
            errors["proposed_district"] = "Choose North Goa or South Goa."
        if not 2 <= len(proposed_town) <= 80:
            errors["proposed_town"] = "Enter the Goa town or village name."
        if not 4 <= len(proposed_address) <= 240:
            errors["proposed_address"] = "Enter the street address (4-240 characters)."
        if not 6 <= len(proposed_phone) <= 40:
            errors["proposed_phone"] = "Enter a valid contact phone number."
        if proposed_email and not EMAIL_RE.match(proposed_email):
            errors["proposed_email"] = "Enter a valid location email address."

        proposed_is_24h = 1 if form.get("proposed_is_24_hours") in ("1", "true", "on", "yes", True) else 0
        if proposed_is_24h:
            proposed_open_hour, proposed_close_hour = 0, 24
        else:
            open_raw = (form.get("proposed_open_hour") or "8").strip()
            close_raw = (form.get("proposed_close_hour") or "21").strip()
            if not open_raw.isdigit() or not 0 <= int(open_raw) <= 23:
                errors["proposed_open_hour"] = "Opening hour must be 0-23."
            else:
                proposed_open_hour = int(open_raw)
            if not close_raw.isdigit() or not 1 <= int(close_raw) <= 24:
                errors["proposed_close_hour"] = "Closing hour must be 1-24."
            else:
                proposed_close_hour = int(close_raw)
            if not errors.get("proposed_open_hour") and not errors.get("proposed_close_hour") and proposed_open_hour == proposed_close_hour:
                errors["proposed_close_hour"] = "Closing hour must differ from opening hour unless Open 24h."

        raw_lat = (form.get("proposed_latitude") or "").strip()
        raw_lon = (form.get("proposed_longitude") or "").strip()
        if raw_lat or raw_lon:
            try:
                lat_val = float(raw_lat)
                lon_val = float(raw_lon)
                if not (14.8 <= lat_val <= 15.9 and 73.5 <= lon_val <= 74.4):
                    errors["proposed_latitude"] = "Coordinates must fall within Goa (lat 14.8-15.9, lon 73.5-74.4)."
                else:
                    proposed_lat, proposed_lon = round(lat_val, 4), round(lon_val, 4)
            except ValueError:
                errors["proposed_latitude"] = "Latitude and longitude must be valid numbers."

    if errors:
        return None, errors

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cur = db.execute(
        """
        INSERT INTO manager_requests (
            applicant_name, desired_username, applicant_email, applicant_phone,
            request_type, facility_id,
            proposed_name, proposed_facility_type, proposed_district, proposed_town,
            proposed_address, proposed_phone, proposed_email,
            proposed_is_24_hours, proposed_open_hour, proposed_close_hour,
            proposed_latitude, proposed_longitude, license_number, notes,
            status, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)
        """,
        (
            applicant_name, desired_username, applicant_email, applicant_phone,
            request_type, facility_id,
            proposed_name, proposed_facility_type, proposed_district, proposed_town,
            proposed_address, proposed_phone, proposed_email,
            proposed_is_24h, proposed_open_hour, proposed_close_hour,
            proposed_lat, proposed_lon, license_number, notes,
            now_str,
        ),
    )
    req_id = cur.lastrowid
    db.commit()

    created = get_manager_request(db, req_id)
    target_desc = (
        f"NEW UNLISTED LOCATION: {proposed_name} ({proposed_town}, {proposed_district})"
        if request_type == "new_pharmacy"
        else f"EXISTING LOCATION: {created['facility_name']}"
    )
    send_email(
        db,
        admin_contact_email(),
        f"[BHESAJ Onboarding] Manager access request from {applicant_name}",
        (
            f"A new manager access request requires Admin review:\n\n"
            f"Request ID: #{req_id}\n"
            f"Applicant: {applicant_name} ({desired_username})\n"
            f"Email: {applicant_email}\n"
            f"Phone: {applicant_phone or 'N/A'}\n"
            f"Target: {target_desc}\n"
            f"Drug License / Reg: {license_number or 'N/A'}\n"
            f"Notes: {notes or 'None'}\n\n"
            f"Review and confirm at /admin/requests"
        ),
        related_type="manager_request",
        related_id=req_id,
    )
    return created, {}


def get_manager_request(db, req_id):
    row = db.execute(
        """
        SELECT r.*,
               f.name AS facility_name, f.code AS facility_code, f.town AS facility_town,
               cf.name AS created_facility_name, cf.code AS created_facility_code,
               cu.username AS created_username,
               ru.full_name AS reviewed_by_name
        FROM manager_requests r
        LEFT JOIN facilities f ON f.id = r.facility_id
        LEFT JOIN facilities cf ON cf.id = r.created_facility_id
        LEFT JOIN users cu ON cu.id = r.created_user_id
        LEFT JOIN users ru ON ru.id = r.reviewed_by
        WHERE r.id = ?
        """,
        (req_id,),
    ).fetchone()
    return dict(row) if row else None


def list_manager_requests(db, status_filter=None, limit=100):
    sql = """
        SELECT r.*,
               f.name AS facility_name, f.code AS facility_code, f.town AS facility_town,
               cf.name AS created_facility_name, cf.code AS created_facility_code,
               cu.username AS created_username,
               ru.full_name AS reviewed_by_name
        FROM manager_requests r
        LEFT JOIN facilities f ON f.id = r.facility_id
        LEFT JOIN facilities cf ON cf.id = r.created_facility_id
        LEFT JOIN users cu ON cu.id = r.created_user_id
        LEFT JOIN users ru ON ru.id = r.reviewed_by
    """
    params = []
    if status_filter:
        sql += " WHERE r.status = ?"
        params.append(status_filter)
    sql += " ORDER BY CASE r.status WHEN 'pending' THEN 0 ELSE 1 END, r.id DESC LIMIT ?"
    params.append(int(limit))
    return [dict(r) for r in db.execute(sql, params).fetchall()]


def count_pending_requests(db):
    row = db.execute("SELECT COUNT(*) FROM manager_requests WHERE status = 'pending'").fetchone()
    return int(row[0] if row else 0)


def approve_manager_request(
    db,
    req_id,
    reviewer_user_id,
    final_username=None,
    initial_password=None,
    pharmacy_code=None,
    admin_notes=None,
    login_url="/login",
):
    """Approve a pending request, add unlisted pharmacy if needed, create manager & email login details."""
    req = get_manager_request(db, req_id)
    if req is None:
        raise OnboardingError("Manager request not found.")
    if req["status"] != "pending":
        raise OnboardingError(f"Request #{req_id} has already been {req['status']}.")

    username = (final_username or req["desired_username"] or "").strip().lower()
    if not USERNAME_PATTERN.match(username):
        raise OnboardingError("Username must be 3-50 characters (a-z, 0-9, dot, dash, underscore).")
    if user_model.get_by_username(db, username) is not None:
        raise OnboardingError(f"Username '{username}' is already taken.")

    password = (initial_password or "").strip()
    if password:
        if not 8 <= len(password) <= 128:
            raise OnboardingError("Password must be 8-128 characters if provided.")
    else:
        password = _generate_temp_password()

    created_new_facility = False
    assigned_facility_id = req["facility_id"]
    assigned_facility_name = req.get("facility_name") or ""

    if req["request_type"] == "new_pharmacy":
        fac_type = req["proposed_facility_type"] or "pharmacy"
        code = (pharmacy_code or "").strip().upper()
        if code:
            if not 2 <= len(code) <= 20:
                raise OnboardingError("Facility code must be 2-20 characters.")
        else:
            code = _generate_unique_facility_code(db, fac_type)

        lat, lon = _resolve_goa_coords(
            req["proposed_district"],
            req["proposed_town"],
            req["proposed_latitude"],
            req["proposed_longitude"],
        )
        if fac_type == "pharmacy":
            default_img = (
                "/static/img/illustrations/facility-pharmacy-24h.svg"
                if req["proposed_is_24_hours"]
                else "/static/img/illustrations/facility-pharmacy-day.svg"
            )
        elif fac_type == "district_hospital":
            default_img = "/static/img/illustrations/facility-hospital.svg"
        elif fac_type == "clinic":
            default_img = "/static/img/illustrations/facility-clinic.svg"
        else:
            default_img = "/static/img/illustrations/facility-health-centre.svg"
        try:
            assigned_facility_id = facility_model.create_facility(
                db,
                code=code,
                name=req["proposed_name"],
                facility_type=fac_type,
                district=req["proposed_district"],
                town=req["proposed_town"],
                latitude=lat,
                longitude=lon,
                is_24_hours=req["proposed_is_24_hours"],
                open_hour=req["proposed_open_hour"],
                close_hour=req["proposed_close_hour"],
                address=req["proposed_address"],
                phone=req["proposed_phone"],
                email=req["proposed_email"],
                image_url=default_img,
            )
        except sqlite3.IntegrityError as exc:
            raise OnboardingError(f"Facility code '{code}' already exists.") from exc
        assigned_facility_name = req["proposed_name"]
        created_new_facility = True
    else:
        fac = facility_model.get_facility(db, assigned_facility_id)
        if fac is None:
            raise OnboardingError("Referenced facility no longer exists.")
        assigned_facility_name = fac["name"]

    new_user_id = user_model.create_user(
        db,
        username=username,
        full_name=req["applicant_name"],
        password_hash=auth_service.hash_password(password),
        role=ROLE_FACILITY_MANAGER,
        facility_id=assigned_facility_id,
    )

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    clean_notes = (admin_notes or "").strip()[:500] or None
    db.execute(
        """
        UPDATE manager_requests
        SET status = 'approved',
            reviewed_by = ?,
            reviewed_at = ?,
            admin_notes = ?,
            created_facility_id = ?,
            created_user_id = ?
        WHERE id = ?
        """,
        (
            reviewer_user_id,
            now_str,
            clean_notes,
            assigned_facility_id if created_new_facility else None,
            new_user_id,
            req_id,
        ),
    )
    db.commit()

    email_res = send_email(
        db,
        req["applicant_email"],
        f"BHESAJ Access Approved — {assigned_facility_name}",
        (
            f"Hello {req['applicant_name']},\n\n"
            f"Your request to manage {assigned_facility_name} on BHESAJ has been approved by the Administrator.\n\n"
            f"Sign-in URL: {login_url}\n"
            f"Username: {username}\n"
            f"Temporary Password: {password}\n\n"
            f"Please sign in and update your password in Settings.\n"
            f"{('Admin note: ' + clean_notes) if clean_notes else ''}"
        ),
        related_type="manager_approved",
        related_id=req_id,
    )

    return {
        "request": get_manager_request(db, req_id),
        "username": username,
        "password": password,
        "facility_id": assigned_facility_id,
        "facility_name": assigned_facility_name,
        "created_new_facility": created_new_facility,
        "email_result": email_res,
    }


def reject_manager_request(db, req_id, reviewer_user_id, admin_notes=None):
    req = get_manager_request(db, req_id)
    if req is None:
        raise OnboardingError("Manager request not found.")
    if req["status"] != "pending":
        raise OnboardingError(f"Request #{req_id} has already been {req['status']}.")

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    clean_notes = (admin_notes or "").strip()[:500] or None
    db.execute(
        """
        UPDATE manager_requests
        SET status = 'rejected',
            reviewed_by = ?,
            reviewed_at = ?,
            admin_notes = ?
        WHERE id = ?
        """,
        (reviewer_user_id, now_str, clean_notes, req_id),
    )
    db.commit()

    email_res = send_email(
        db,
        req["applicant_email"],
        "BHESAJ Manager Request Update",
        (
            f"Hello {req['applicant_name']},\n\n"
            f"Your BHESAJ manager access request (#{req_id}) was not approved at this time.\n"
            f"{('Reason: ' + clean_notes) if clean_notes else ''}\n"
            f"If you have questions, reply via the Contact Admin form on the portal."
        ),
        related_type="manager_rejected",
        related_id=req_id,
    )
    return {"request": get_manager_request(db, req_id), "email_result": email_res}


def list_email_outbox(db, limit=40):
    return [
        dict(r)
        for r in db.execute(
            "SELECT * FROM email_outbox ORDER BY id DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
    ]
