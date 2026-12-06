"""Pharmacy and health centre contact inquiry persistence model."""

from datetime import datetime


VALID_CONTACT_METHODS = {"email", "phone", "message"}


class InquiryValidationError(ValueError):
    """Raised when a pharmacy contact inquiry fails validation."""


def _serialize_row(row):
    return {
        "id": row["id"],
        "facility_id": row["facility_id"],
        "facility_code": row["facility_code"],
        "facility_name": row["facility_name"],
        "facility_type": row["facility_type"],
        "medicine_id": row["medicine_id"],
        "medicine_name": row["medicine_name"],
        "sender_user_id": row["sender_user_id"],
        "sender_name": row["sender_name"],
        "contact_method": row["contact_method"],
        "subject": row["subject"],
        "message": row["message"],
        "contact_target": row["contact_target"] or "",
        "created_at": row["created_at"],
    }


def _fetch_inquiry(db, inquiry_id):
    return db.execute(
        """
        SELECT i.*,
               f.code AS facility_code, f.name AS facility_name, f.facility_type AS facility_type,
               m.name AS medicine_name,
               u.full_name AS sender_name
        FROM pharmacy_inquiries i
        JOIN facilities f ON f.id = i.facility_id
        LEFT JOIN medicines m ON m.id = i.medicine_id
        JOIN users u ON u.id = i.sender_user_id
        WHERE i.id = ?
        """,
        (inquiry_id,),
    ).fetchone()


def create_inquiry(
    db,
    facility_id,
    sender_user_id,
    contact_method,
    subject,
    message,
    medicine_id=None,
):
    """Record a direct phone, email, or in-app contact message to a pharmacy or facility."""
    fac = db.execute(
        "SELECT id, code, name, facility_type, phone, email FROM facilities WHERE id = ? AND is_active = 1",
        (facility_id,),
    ).fetchone()
    if fac is None:
        raise InquiryValidationError("Selected pharmacy or health centre was not found.")

    method = (contact_method or "message").strip().lower()
    if method not in VALID_CONTACT_METHODS:
        raise InquiryValidationError("Contact method must be email, phone, or message.")

    clean_subject = (subject or "").strip()
    if not 2 <= len(clean_subject) <= 160:
        raise InquiryValidationError("Subject must be between 2 and 160 characters.")

    clean_message = (message or "").strip()
    if not 2 <= len(clean_message) <= 1000:
        raise InquiryValidationError("Message must be between 2 and 1,000 characters.")

    med_id = None
    if medicine_id not in (None, "", "null"):
        try:
            med_id = int(medicine_id)
        except (TypeError, ValueError) as exc:
            raise InquiryValidationError("Selected medicine is invalid.") from exc
        med = db.execute(
            "SELECT id FROM medicines WHERE id = ? AND is_active = 1",
            (med_id,),
        ).fetchone()
        if med is None:
            raise InquiryValidationError("Selected medicine was not found.")

    if method == "email":
        contact_target = fac["email"] or fac["phone"] or fac["name"]
    elif method == "phone":
        contact_target = fac["phone"] or fac["email"] or fac["name"]
    else:
        contact_target = fac["email"] or fac["phone"] or fac["name"]

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cur = db.execute(
        """
        INSERT INTO pharmacy_inquiries (
            facility_id, medicine_id, sender_user_id,
            contact_method, subject, message, contact_target, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            fac["id"],
            med_id,
            sender_user_id,
            method,
            clean_subject,
            clean_message,
            contact_target,
            now_str,
        ),
    )
    db.commit()
    row = _fetch_inquiry(db, cur.lastrowid)
    return _serialize_row(row)


def list_inquiries(db, facility_id=None, user_id=None, limit=30):
    """Return recent pharmacy/facility inquiries newest-first."""
    rows = db.execute(
        """
        SELECT i.*,
               f.code AS facility_code, f.name AS facility_name, f.facility_type AS facility_type,
               m.name AS medicine_name,
               u.full_name AS sender_name
        FROM pharmacy_inquiries i
        JOIN facilities f ON f.id = i.facility_id
        LEFT JOIN medicines m ON m.id = i.medicine_id
        JOIN users u ON u.id = i.sender_user_id
        WHERE (:facility_id IS NULL
               OR i.facility_id = :facility_id
               OR (:user_id IS NOT NULL AND i.sender_user_id = :user_id))
        ORDER BY i.id DESC
        LIMIT :limit
        """,
        {"facility_id": facility_id, "user_id": user_id, "limit": int(limit)},
    ).fetchall()
    return [_serialize_row(r) for r in rows]
