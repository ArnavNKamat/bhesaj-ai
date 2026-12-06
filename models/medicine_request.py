"""Medicine fulfillment requests and closed-facility night queue model."""

from models import inventory as inventory_model
from services.operating_hours import (
    evaluate_facility_hours,
    find_nearest_open_alternatives,
    resolve_effective_time,
)
from services.validation import FACILITY_TYPES


STATUS_LABELS = {
    "dispatched": "Dispatched now",
    "queued_until_open": "Queued until open",
    "ready_for_pickup": "Ready now",
    "received": "Received",
    "cancelled": "Cancelled",
}


class RequestValidationError(ValueError):
    """Raised when a medicine request payload fails validation."""


class RequestConflictError(RuntimeError):
    """Raised when a request state transition conflicts with facility operating hours."""


def _serialize_request_row(row, effective_now):
    hours = evaluate_facility_hours(
        {
            "is_24_hours": row["source_is_24_hours"],
            "open_hour": row["source_open_hour"],
            "close_hour": row["source_close_hour"],
        },
        now=effective_now,
    )
    status = row["status"]
    return {
        "id": row["id"],
        "source_facility_id": row["source_facility_id"],
        "source_facility_code": row["source_code"],
        "source_facility_name": row["source_name"],
        "source_facility_type": row["source_facility_type"],
        "source_facility_type_label": FACILITY_TYPES.get(
            row["source_facility_type"], row["source_facility_type"]
        ),
        "source_is_pharmacy": row["source_facility_type"] == "pharmacy",
        "source_hours_display": hours["hours_display"],
        "source_is_open_now": hours["is_open"],
        "source_next_open_label": hours["next_open_label"],
        "target_facility_id": row["target_facility_id"],
        "target_facility_name": row["target_name"],
        "medicine_id": row["medicine_id"],
        "medicine_code": row["medicine_code"],
        "medicine_name": row["medicine_name"],
        "medicine_unit": row["medicine_unit"],
        "quantity": int(row["quantity"]),
        "requested_by": row["requested_by"],
        "requested_by_name": row["requested_by_name"],
        "status": status,
        "status_label": STATUS_LABELS.get(status, status),
        "source_was_open": bool(row["source_was_open"]),
        "scheduled_release_at": row["scheduled_release_at"],
        "received_at": row["received_at"],
        "notes": row["notes"] or "",
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "can_receive": status in ("dispatched", "ready_for_pickup"),
        "can_cancel": status in ("dispatched", "queued_until_open", "ready_for_pickup"),
    }


def _fetch_request_by_id(db, request_id):
    return db.execute(
        """
        SELECT r.*,
               sf.code AS source_code, sf.name AS source_name,
               sf.facility_type AS source_facility_type,
               sf.is_24_hours AS source_is_24_hours,
               sf.open_hour AS source_open_hour,
               sf.close_hour AS source_close_hour,
               tf.name AS target_name,
               m.code AS medicine_code, m.name AS medicine_name, m.unit AS medicine_unit,
               u.full_name AS requested_by_name
        FROM medicine_requests r
        JOIN facilities sf ON sf.id = r.source_facility_id
        LEFT JOIN facilities tf ON tf.id = r.target_facility_id
        JOIN medicines m ON m.id = r.medicine_id
        JOIN users u ON u.id = r.requested_by
        WHERE r.id = ?
        """,
        (request_id,),
    ).fetchone()


def sync_queued_requests(db, now=None):
    """Promote queued requests to ready_for_pickup once release time is reached and facility is open."""
    effective_now = resolve_effective_time(now=now)
    now_str = effective_now.strftime("%Y-%m-%dT%H:%M:%S")
    queued_rows = db.execute(
        """
        SELECT r.id, r.scheduled_release_at,
               sf.is_24_hours, sf.open_hour, sf.close_hour
        FROM medicine_requests r
        JOIN facilities sf ON sf.id = r.source_facility_id
        WHERE r.status = 'queued_until_open'
        """
    ).fetchall()

    promoted = 0
    for row in queued_rows:
        release_at = row["scheduled_release_at"]
        if not release_at or now_str < release_at:
            continue
        hours = evaluate_facility_hours(row, effective_now)
        if not hours["is_open"]:
            continue
        db.execute(
            """
            UPDATE medicine_requests
            SET status = 'ready_for_pickup', updated_at = ?
            WHERE id = ? AND status = 'queued_until_open'
            """,
            (now_str, row["id"]),
        )
        promoted += 1

    if promoted:
        db.commit()
    return promoted


def list_requests(db, facility_id=None, user_id=None, limit=30, now=None):
    """Return synchronized medicine requests ordered newest-first."""
    effective_now = resolve_effective_time(now=now)
    sync_queued_requests(db, now=effective_now)
    rows = db.execute(
        """
        SELECT r.*,
               sf.code AS source_code, sf.name AS source_name,
               sf.facility_type AS source_facility_type,
               sf.is_24_hours AS source_is_24_hours,
               sf.open_hour AS source_open_hour,
               sf.close_hour AS source_close_hour,
               tf.name AS target_name,
               m.code AS medicine_code, m.name AS medicine_name, m.unit AS medicine_unit,
               u.full_name AS requested_by_name
        FROM medicine_requests r
        JOIN facilities sf ON sf.id = r.source_facility_id
        LEFT JOIN facilities tf ON tf.id = r.target_facility_id
        JOIN medicines m ON m.id = r.medicine_id
        JOIN users u ON u.id = r.requested_by
        WHERE (:facility_id IS NULL
               OR r.source_facility_id = :facility_id
               OR r.target_facility_id = :facility_id)
          AND (:user_id IS NULL OR r.requested_by = :user_id)
        ORDER BY r.id DESC
        LIMIT :limit
        """,
        {"facility_id": facility_id, "user_id": user_id, "limit": int(limit)},
    ).fetchall()
    return [_serialize_request_row(r, effective_now) for r in rows]


def count_queued_requests(db, facility_id=None, now=None):
    """Return active queued + ready_for_pickup request count."""
    effective_now = resolve_effective_time(now=now)
    sync_queued_requests(db, now=effective_now)
    row = db.execute(
        """
        SELECT COUNT(*) AS cnt
        FROM medicine_requests
        WHERE status IN ('queued_until_open', 'ready_for_pickup')
          AND (:facility_id IS NULL
               OR source_facility_id = :facility_id
               OR target_facility_id = :facility_id)
        """,
        {"facility_id": facility_id},
    ).fetchone()
    return int(row["cnt"] if row else 0)


def create_request(
    db,
    source_facility_id,
    medicine_id,
    quantity,
    user_id,
    target_facility_id=None,
    notes=None,
    now=None,
):
    """Create a medicine request, dispatching if open or queuing until opening time if closed."""
    effective_now = resolve_effective_time(now=now)
    now_str = effective_now.strftime("%Y-%m-%dT%H:%M:%S")
    today_text = effective_now.date().isoformat()

    try:
        qty = int(quantity)
    except (TypeError, ValueError) as exc:
        raise RequestValidationError("Quantity must be a positive whole number.") from exc
    if qty <= 0 or qty > 100000:
        raise RequestValidationError("Quantity must be between 1 and 100,000 units.")

    source_fac = db.execute(
        "SELECT * FROM facilities WHERE id = ? AND is_active = 1",
        (source_facility_id,),
    ).fetchone()
    if source_fac is None:
        raise RequestValidationError("Selected supplying facility or pharmacy was not found.")

    medicine = db.execute(
        "SELECT * FROM medicines WHERE id = ? AND is_active = 1",
        (medicine_id,),
    ).fetchone()
    if medicine is None:
        raise RequestValidationError("Selected medicine was not found.")

    if target_facility_id is not None:
        target_fac = db.execute(
            "SELECT id FROM facilities WHERE id = ? AND is_active = 1",
            (target_facility_id,),
        ).fetchone()
        if target_fac is None:
            raise RequestValidationError("Receiving facility was not found.")

    stock_rows = inventory_model.stock_summary(db, today_text, facility_id=source_fac["id"])
    stock_match = next((r for r in stock_rows if r["medicine_id"] == medicine["id"]), None)
    available_units = int(stock_match["units"]) if stock_match else 0
    if available_units <= 0:
        raise RequestValidationError(
            f"{medicine['name']} is out of usable stock at {source_fac['name']}."
        )
    if qty > available_units:
        raise RequestValidationError(
            f"Only {available_units:,} unit(s) of {medicine['name']} available at {source_fac['name']}."
        )

    hours = evaluate_facility_hours(source_fac, effective_now)
    clean_notes = (notes or "").strip()[:300] or None

    if hours["is_open"]:
        status = "dispatched"
        source_was_open = 1
        scheduled_release_at = None
        alternatives = []
        message = (
            f"Request dispatched immediately from {source_fac['name']} "
            f"({hours['open_status_label']})."
        )
    else:
        status = "queued_until_open"
        source_was_open = 0
        scheduled_release_at = hours["next_open_at"]
        alternatives = find_nearest_open_alternatives(
            db,
            medicine["id"],
            exclude_facility_id=source_fac["id"],
            ref_lat=source_fac["latitude"],
            ref_lon=source_fac["longitude"],
            now=effective_now,
            limit=3,
        )
        message = (
            f"{source_fac['name']} is currently closed ({hours['hours_display']}). "
            f"Your request is queued and scheduled for release {hours['next_open_label']}."
        )

    cur = db.execute(
        """
        INSERT INTO medicine_requests (
            source_facility_id, target_facility_id, medicine_id, quantity,
            requested_by, status, source_was_open, scheduled_release_at,
            notes, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            source_fac["id"],
            target_facility_id,
            medicine["id"],
            qty,
            user_id,
            status,
            source_was_open,
            scheduled_release_at,
            clean_notes,
            now_str,
            now_str,
        ),
    )
    db.commit()

    created = _fetch_request_by_id(db, cur.lastrowid)
    return {
        "request": _serialize_request_row(created, effective_now),
        "queued": status == "queued_until_open",
        "message": message,
        "alternatives": alternatives,
    }


def mark_received(db, request_id, facility_scope_id=None, now=None):
    """Mark a dispatched or ready request as received; block queued/closed requests with 409."""
    effective_now = resolve_effective_time(now=now)
    now_str = effective_now.strftime("%Y-%m-%dT%H:%M:%S")
    sync_queued_requests(db, now=effective_now)

    row = _fetch_request_by_id(db, request_id)
    if row is None:
        raise RequestValidationError("Medicine request not found.")
    if (
        facility_scope_id is not None
        and row["source_facility_id"] != facility_scope_id
        and row["target_facility_id"] != facility_scope_id
    ):
        raise PermissionError("You do not have permission to modify this request.")

    if row["status"] == "received":
        raise RequestValidationError("This request has already been marked received.")
    if row["status"] == "cancelled":
        raise RequestValidationError("Cancelled requests cannot be marked received.")
    if row["status"] == "queued_until_open":
        hours = evaluate_facility_hours(
            {
                "is_24_hours": row["source_is_24_hours"],
                "open_hour": row["source_open_hour"],
                "close_hour": row["source_close_hour"],
            },
            now=effective_now,
        )
        raise RequestConflictError(
            f"{row['source_name']} is still closed ({hours['hours_display']}). "
            f"Queued request cannot be received yet ({hours['next_open_label']})."
        )

    db.execute(
        """
        UPDATE medicine_requests
        SET status = 'received', received_at = ?, updated_at = ?
        WHERE id = ?
        """,
        (now_str, now_str, request_id),
    )
    db.commit()
    updated = _fetch_request_by_id(db, request_id)
    return _serialize_request_row(updated, effective_now)


def cancel_request(db, request_id, facility_scope_id=None, now=None):
    """Cancel a pending/queued/dispatched medicine request."""
    effective_now = resolve_effective_time(now=now)
    now_str = effective_now.strftime("%Y-%m-%dT%H:%M:%S")

    row = _fetch_request_by_id(db, request_id)
    if row is None:
        raise RequestValidationError("Medicine request not found.")
    if (
        facility_scope_id is not None
        and row["source_facility_id"] != facility_scope_id
        and row["target_facility_id"] != facility_scope_id
    ):
        raise PermissionError("You do not have permission to modify this request.")

    if row["status"] == "received":
        raise RequestValidationError("Received requests cannot be cancelled.")
    if row["status"] == "cancelled":
        raise RequestValidationError("This request is already cancelled.")

    db.execute(
        """
        UPDATE medicine_requests
        SET status = 'cancelled', updated_at = ?
        WHERE id = ?
        """,
        (now_str, request_id),
    )
    db.commit()
    updated = _fetch_request_by_id(db, request_id)
    return _serialize_request_row(updated, effective_now)
