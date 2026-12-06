"""Facilities overview, interactive Goa map API, medicine requests, and drilldown routes."""

from flask import Blueprint, abort, g, jsonify, render_template, request, url_for

from database.db import get_db
from models import inventory as inventory_model
from models import medicine as medicine_model
from models import medicine_request as medicine_request_model
from models import pharmacy_inquiry as pharmacy_inquiry_model
from models.medicine_request import RequestConflictError, RequestValidationError
from models.pharmacy_inquiry import InquiryValidationError
from services.access_control import login_required
from services.dashboard_service import scope_facility_id
from services.facilities_service import get_facilities_overview, get_facility_detail
from services.operating_hours import evaluate_facility_hours, resolve_effective_time
from services.validation import FACILITY_TYPES

bp = Blueprint("facilities", __name__, url_prefix="/facilities")

VALID_DISTRICTS = {"North Goa", "South Goa"}
VALID_AVAILABILITY = {"", "open", "24h", "closed"}
VALID_TYPE_FILTERS = {"", "pharmacy", "health_centre"} | set(FACILITY_TYPES.keys())


def _parse_at_hour_arg(payload=None):
    raw = request.args.get("at_hour")
    if (raw is None or str(raw).strip() == "") and isinstance(payload, dict):
        raw = payload.get("at_hour")
    if raw is None or str(raw).strip() == "":
        return None
    try:
        return resolve_effective_time(at_hour=raw)
    except ValueError as exc:
        abort(400, description=str(exc))


def _parse_map_filters():
    district = request.args.get("district", "").strip()
    facility_type = request.args.get("facility_type", "").strip()
    availability = request.args.get("availability", "").strip()
    search = request.args.get("q", "").strip()
    if district and district not in VALID_DISTRICTS:
        abort(400, description="Unknown Goa district filter.")
    if facility_type not in VALID_TYPE_FILTERS:
        abort(400, description="Unknown facility type filter.")
    if availability not in VALID_AVAILABILITY:
        abort(400, description="Unknown availability filter.")
    return district, facility_type, availability, search


def _build_marker_payload(
    facilities,
    district_filter="",
    query="",
    facility_type_filter="",
    availability_filter="",
):
    """Filter facilities and format verified marker payloads for the Goa map."""
    needle = query.strip().lower()
    markers = []
    for f in facilities:
        if district_filter and f["district"] != district_filter:
            continue
        if facility_type_filter == "pharmacy" and f["facility_type"] != "pharmacy":
            continue
        if facility_type_filter == "health_centre" and f["facility_type"] == "pharmacy":
            continue
        if (
            facility_type_filter
            and facility_type_filter not in ("pharmacy", "health_centre")
            and f["facility_type"] != facility_type_filter
        ):
            continue
        if availability_filter == "open" and not f["is_open"]:
            continue
        if availability_filter == "24h" and not f["is_24_hours"]:
            continue
        if availability_filter == "closed" and f["is_open"]:
            continue

        type_label = FACILITY_TYPES.get(f["facility_type"], f["facility_type"])
        if (
            needle
            and needle not in f["name"].lower()
            and needle not in (f["town"] or "").lower()
            and needle not in f["code"].lower()
            and needle not in type_label.lower()
        ):
            continue
        if f.get("latitude") is None or f.get("longitude") is None:
            continue
        markers.append({
            "id": f["facility_id"],
            "code": f["code"],
            "name": f["name"],
            "town": f["town"],
            "district": f["district"],
            "address": f.get("address") or "",
            "phone": f.get("phone") or "",
            "email": f.get("email") or "",
            "image_url": f.get("image_url") or "",
            "facility_type": type_label,
            "facility_type_key": f["facility_type"],
            "is_pharmacy": f["is_pharmacy"],
            "is_24_hours": f["is_24_hours"],
            "is_open": f["is_open"],
            "open_status": f["open_status"],
            "open_status_label": f["open_status_label"],
            "hours_display": f["hours_display"],
            "next_open_at": f["next_open_at"],
            "next_open_label": f["next_open_label"],
            "latitude": f["latitude"],
            "longitude": f["longitude"],
            "health_status": f["health_status"],
            "health_label": f["health_label"],
            "medicines_stocked": f["medicines_stocked"],
            "missing_medicines": f.get("missing_medicines", []),
            "total_units": f["total_units"],
            "critical_alerts": f["critical_alerts"],
            "expiry_alerts": f["expiry_alerts"],
            "incoming_deliveries": f["incoming_deliveries"],
            "detail_url": url_for("facilities.detail", facility_id=f["facility_id"]),
        })
    return markers


@bp.route("/")
@login_required
def index():
    db = get_db()
    forced_facility_id = scope_facility_id(g.user)
    district, facility_type, availability, search = _parse_map_filters()
    effective_now = _parse_at_hour_arg()
    raw_at_hour = request.args.get("at_hour", "").strip()

    overview = get_facilities_overview(
        db, facility_id=forced_facility_id, now=effective_now, include_pharmacies=True
    )
    markers = _build_marker_payload(
        overview["facilities"],
        district_filter=district,
        query=search,
        facility_type_filter=facility_type,
        availability_filter=availability,
    )
    requests_list = medicine_request_model.list_requests(
        db, facility_id=forced_facility_id, limit=25, now=effective_now
    )
    return render_template(
        "facilities.html",
        kpis=overview["kpis"],
        facilities=overview["facilities"],
        by_district=overview["by_district"],
        markers=markers,
        requests_list=requests_list,
        selected_district=district,
        selected_type=facility_type,
        selected_availability=availability,
        selected_at_hour=raw_at_hour,
        effective_time=overview["effective_time"],
        effective_hour=overview["effective_hour"],
        user_facility_id=forced_facility_id,
        search=search,
        facility_types=FACILITY_TYPES,
        today=overview["today"],
    )


@bp.route("/api/markers")
@login_required
def api_markers():
    """Return verified Goa facility & pharmacy marker data respecting role permissions."""
    db = get_db()
    forced_facility_id = scope_facility_id(g.user)
    district, facility_type, availability, search = _parse_map_filters()
    effective_now = _parse_at_hour_arg()

    overview = get_facilities_overview(
        db, facility_id=forced_facility_id, now=effective_now, include_pharmacies=True
    )
    markers = _build_marker_payload(
        overview["facilities"],
        district_filter=district,
        query=search,
        facility_type_filter=facility_type,
        availability_filter=availability,
    )
    return jsonify(
        markers=markers,
        kpis=overview["kpis"],
        effective_time=overview["effective_time"],
        effective_hour=overview["effective_hour"],
    )


@bp.route("/api/stock/<int:facility_id>")
@login_required
def api_facility_stock(facility_id):
    """Return stocked medicines and live operating hours for one facility/pharmacy."""
    db = get_db()
    forced_facility_id = scope_facility_id(g.user)

    effective_now = _parse_at_hour_arg() or resolve_effective_time()
    fac = db.execute(
        "SELECT * FROM facilities WHERE id = ? AND is_active = 1",
        (facility_id,),
    ).fetchone()
    if fac is None:
        abort(404)
    if (
        forced_facility_id is not None
        and facility_id != forced_facility_id
        and fac["facility_type"] != "pharmacy"
    ):
        abort(403)

    hours = evaluate_facility_hours(fac, effective_now)
    rows = inventory_model.stock_summary(db, effective_now.date().isoformat(), facility_id=facility_id)
    items = [
        {
            "medicine_id": r["medicine_id"],
            "medicine_code": r["medicine_code"],
            "medicine_name": r["medicine_name"],
            "generic_name": r["generic_name"],
            "strength": r["strength"],
            "unit": r["unit"],
            "units": int(r["units"]),
            "next_expiry": r["next_expiry"],
        }
        for r in rows
        if int(r["units"] or 0) > 0
    ]
    stocked_ids = {int(r["medicine_id"]) for r in rows if int(r["units"] or 0) > 0}
    missing_medicines = [
        m["name"]
        for m in medicine_model.list_medicines(db, active_only=True)
        if m["id"] not in stocked_ids
    ]
    return jsonify(
        facility={
            "id": fac["id"],
            "code": fac["code"],
            "name": fac["name"],
            "address": fac["address"] or "",
            "phone": fac["phone"] or "",
            "email": fac["email"] or "",
            "image_url": fac["image_url"] or "",
            "facility_type": FACILITY_TYPES.get(fac["facility_type"], fac["facility_type"]),
            "is_pharmacy": fac["facility_type"] == "pharmacy",
            **hours,
        },
        items=items,
        missing_medicines=missing_medicines,
        effective_time=effective_now.strftime("%H:%M"),
        effective_hour=effective_now.hour,
    )


@bp.route("/api/requests", methods=["GET", "POST"])
@login_required
def api_requests():
    """List medicine requests or submit a new dispatch/night-queued medicine request."""
    db = get_db()
    forced_facility_id = scope_facility_id(g.user)

    if request.method == "GET":
        effective_now = _parse_at_hour_arg() or resolve_effective_time()
        items = medicine_request_model.list_requests(
            db, facility_id=forced_facility_id, limit=30, now=effective_now
        )
        return jsonify(
            requests=items,
            effective_time=effective_now.strftime("%H:%M"),
            effective_hour=effective_now.hour,
        )

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        payload = request.form.to_dict()

    effective_now = _parse_at_hour_arg(payload) or resolve_effective_time()
    try:
        source_facility_id = int(payload.get("source_facility_id", 0))
        medicine_id = int(payload.get("medicine_id", 0))
    except (TypeError, ValueError):
        return jsonify(error="Valid facility and medicine IDs are required."), 400

    source_fac = db.execute(
        "SELECT id, facility_type FROM facilities WHERE id = ? AND is_active = 1",
        (source_facility_id,),
    ).fetchone()
    if forced_facility_id is not None and (
        source_fac is None
        or (
            source_facility_id != forced_facility_id
            and source_fac["facility_type"] != "pharmacy"
        )
    ):
        abort(403)

    target_raw = payload.get("target_facility_id")
    target_facility_id = None
    if target_raw not in (None, "", "null"):
        try:
            target_facility_id = int(target_raw)
        except (TypeError, ValueError):
            return jsonify(error="Invalid receiving facility ID."), 400
    elif forced_facility_id is not None and source_facility_id != forced_facility_id:
        target_facility_id = forced_facility_id

    try:
        result = medicine_request_model.create_request(
            db,
            source_facility_id=source_facility_id,
            medicine_id=medicine_id,
            quantity=payload.get("quantity"),
            user_id=g.user["id"],
            target_facility_id=target_facility_id,
            notes=payload.get("notes"),
            now=effective_now,
        )
    except RequestValidationError as exc:
        return jsonify(error=str(exc)), 400

    return jsonify(result), 201


@bp.route("/api/requests/<int:request_id>/receive", methods=["POST"])
@login_required
def api_receive_request(request_id):
    """Mark a dispatched or opened queued request as received; 409 if still closed."""
    db = get_db()
    forced_facility_id = scope_facility_id(g.user)
    payload = request.get_json(silent=True) or {}
    effective_now = _parse_at_hour_arg(payload) or resolve_effective_time()

    try:
        updated = medicine_request_model.mark_received(
            db,
            request_id,
            facility_scope_id=forced_facility_id,
            now=effective_now,
        )
    except PermissionError as exc:
        return jsonify(error=str(exc)), 403
    except RequestConflictError as exc:
        return jsonify(error=str(exc)), 409
    except RequestValidationError as exc:
        status_code = 404 if "not found" in str(exc).lower() else 400
        return jsonify(error=str(exc)), status_code

    return jsonify(request=updated, message="Medicine request marked as received.")


@bp.route("/api/requests/<int:request_id>/cancel", methods=["POST"])
@login_required
def api_cancel_request(request_id):
    """Cancel a pending, queued, or dispatched medicine request."""
    db = get_db()
    forced_facility_id = scope_facility_id(g.user)
    payload = request.get_json(silent=True) or {}
    effective_now = _parse_at_hour_arg(payload) or resolve_effective_time()

    try:
        updated = medicine_request_model.cancel_request(
            db,
            request_id,
            facility_scope_id=forced_facility_id,
            now=effective_now,
        )
    except PermissionError as exc:
        return jsonify(error=str(exc)), 403
    except RequestValidationError as exc:
        status_code = 404 if "not found" in str(exc).lower() else 400
        return jsonify(error=str(exc)), status_code

    return jsonify(request=updated, message="Medicine request cancelled.")


@bp.route("/api/inquiries")
@login_required
def api_inquiries():
    """List recent phone/email/in-app contact inquiries visible to the current user."""
    db = get_db()
    forced_facility_id = scope_facility_id(g.user)
    items = pharmacy_inquiry_model.list_inquiries(
        db,
        facility_id=forced_facility_id,
        user_id=g.user["id"] if forced_facility_id is not None else None,
        limit=30,
    )
    return jsonify(inquiries=items)


@bp.route("/api/contact/<int:facility_id>", methods=["POST"])
@login_required
def api_contact_facility(facility_id):
    """Send/log a phone, email, or direct message inquiry to a pharmacy or facility."""
    db = get_db()
    forced_facility_id = scope_facility_id(g.user)
    fac = db.execute(
        "SELECT id, facility_type FROM facilities WHERE id = ? AND is_active = 1",
        (facility_id,),
    ).fetchone()
    if fac is None:
        abort(404)
    if (
        forced_facility_id is not None
        and facility_id != forced_facility_id
        and fac["facility_type"] != "pharmacy"
    ):
        abort(403)

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        payload = request.form.to_dict()

    try:
        inquiry = pharmacy_inquiry_model.create_inquiry(
            db,
            facility_id=facility_id,
            sender_user_id=g.user["id"],
            contact_method=payload.get("contact_method") or "message",
            subject=payload.get("subject") or "",
            message=payload.get("message") or "",
            medicine_id=payload.get("medicine_id"),
        )
    except InquiryValidationError as exc:
        return jsonify(error=str(exc)), 400

    return jsonify(
        inquiry=inquiry,
        message=f"Contact inquiry logged for {inquiry['facility_name']} ({inquiry['contact_method']}).",
    ), 201


@bp.route("/<int:facility_id>")
@login_required
def detail(facility_id):
    db = get_db()
    forced_facility_id = scope_facility_id(g.user)

    effective_now = _parse_at_hour_arg()
    data = get_facility_detail(db, facility_id, now=effective_now)
    if data is None:
        abort(404)
    if (
        forced_facility_id is not None
        and facility_id != forced_facility_id
        and data["facility"]["facility_type"] != "pharmacy"
    ):
        abort(403)

    return render_template(
        "facility_detail.html",
        facility=data["facility"],
        summary=data["summary"],
        stocked_items=data["stocked_items"],
        needed_items=data["needed_items"],
        inquiries=data["inquiries"],
        stockouts=data["stockouts"],
        expiries=data["expiries"],
        forecasts=data["forecasts"],
        batches=data["batches"],
        deliveries=data["deliveries"],
        facility_types=FACILITY_TYPES,
        today=data["today"],
    )
