"""Incoming delivery routes: list, schedule, detail, receipt, and status updates."""

from datetime import date

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from database.db import get_db
from models import delivery as delivery_model
from models import facility as facility_model
from models import inventory as inventory_model
from models import medicine as medicine_model
from models.user import ROLE_ADMIN, ROLE_FACILITY_MANAGER
from routes.inventory import resolve_facility_scope
from services.access_control import login_required, roles_required
from services.dashboard_service import scope_facility_id
from services.delivery_service import DeliveryError, change_delivery_status, receive_delivery
from services.validation import (
    validate_delivery_status,
    validate_new_delivery,
    validate_receive_delivery,
)

bp = Blueprint("deliveries", __name__, url_prefix="/inventory/deliveries")

DELIVERY_STATUS_FILTERS = {
    "incoming": "All incoming",
    "pending": "Pending (scheduled / in transit)",
    "delayed": "Delayed",
    "received": "Received",
    "cancelled": "Cancelled",
}

STATUS_LABELS = {
    "scheduled": "Pending (Scheduled)",
    "in_transit": "In transit",
    "delayed": "Delayed",
    "delivered": "Received",
    "cancelled": "Cancelled",
}


def _get_delivery_for_user(db, delivery_id):
    """Fetch a delivery or 404; enforce facility isolation for Facility Managers."""
    delivery = delivery_model.get_delivery(db, delivery_id)
    if delivery is None:
        abort(404)
    forced_facility_id = scope_facility_id(g.user)
    if forced_facility_id is not None and delivery["facility_id"] != forced_facility_id:
        abort(403)
    return delivery


@bp.route("/")
@login_required
def index():
    db = get_db()
    facility_id, facilities = resolve_facility_scope(db)
    status_filter = request.args.get("status", "").strip()
    search = request.args.get("q", "").strip()

    if status_filter and status_filter not in DELIVERY_STATUS_FILTERS:
        abort(400, description="Invalid delivery status filter.")

    deliveries = delivery_model.list_deliveries(
        db,
        facility_id=facility_id,
        status_filter=status_filter or None,
        search=search or None,
    )
    can_manage = g.user["role"] in (ROLE_ADMIN, ROLE_FACILITY_MANAGER)
    return render_template(
        "deliveries.html",
        deliveries=deliveries,
        facilities=facilities,
        status_filters=DELIVERY_STATUS_FILTERS,
        selected_facility_id=facility_id,
        filters={"status": status_filter, "q": search},
        can_manage=can_manage,
    )


@bp.route("/new", methods=["GET", "POST"])
@roles_required(ROLE_ADMIN, ROLE_FACILITY_MANAGER)
def new_delivery():
    db = get_db()
    forced_facility_id = scope_facility_id(g.user)
    facilities = [] if forced_facility_id is not None else facility_model.list_facilities(
        db, active_only=True
    )
    medicines = medicine_model.list_medicines(db, active_only=True)
    errors, form = {}, {"expected_date": date.today().isoformat(), "status": "scheduled"}
    status_code = 200

    if request.method == "POST":
        form = request.form
        clean, errors = validate_new_delivery(
            form,
            valid_medicine_ids={m["id"] for m in medicines},
            valid_facility_ids={f["id"] for f in facilities},
            forced_facility_id=forced_facility_id,
        )
        if not errors:
            delivery_id = delivery_model.create_delivery(
                db,
                clean["facility_id"],
                clean["medicine_id"],
                clean["supplier_name"],
                clean["quantity"],
                clean["expected_date"],
                status=clean["status"],
                notes=clean["notes"],
            )
            flash("Incoming delivery scheduled.", "success")
            return redirect(url_for("deliveries.detail", delivery_id=delivery_id))
        status_code = 400

    return render_template(
        "delivery_new.html",
        facilities=facilities,
        medicines=medicines,
        errors=errors,
        form=form,
    ), status_code


def _render_detail(db, delivery, receive_errors=None, receive_form=None,
                   status_errors=None, http_status=200):
    today_text = date.today().isoformat()
    existing_batches = inventory_model.list_facility_medicine_batches(
        db, delivery["facility_id"], delivery["medicine_id"], today_text
    )
    can_manage = g.user["role"] in (ROLE_ADMIN, ROLE_FACILITY_MANAGER)
    is_incoming = delivery["status"] in delivery_model.INCOMING_STATUSES
    default_receive = {
        "received_quantity": str(delivery["quantity"]),
        "delivered_date": today_text,
        "batch_mode": "new",
        "batch_number": "",
        "expiry_date": "",
        "existing_batch_id": "",
        "notes": "",
    }
    return render_template(
        "delivery_detail.html",
        delivery=delivery,
        existing_batches=existing_batches,
        can_manage=can_manage,
        is_incoming=is_incoming,
        receive_errors=receive_errors or {},
        receive_form=receive_form or default_receive,
        status_errors=status_errors or {},
        status_labels=STATUS_LABELS,
        today=today_text,
    ), http_status


@bp.route("/<int:delivery_id>")
@login_required
def detail(delivery_id):
    db = get_db()
    delivery = _get_delivery_for_user(db, delivery_id)
    return _render_detail(db, delivery)


@bp.route("/<int:delivery_id>/receive", methods=["POST"])
@roles_required(ROLE_ADMIN, ROLE_FACILITY_MANAGER)
def receive(delivery_id):
    db = get_db()
    delivery = _get_delivery_for_user(db, delivery_id)
    today_text = date.today().isoformat()
    existing_batches = inventory_model.list_facility_medicine_batches(
        db, delivery["facility_id"], delivery["medicine_id"], today_text
    )
    valid_batch_ids = {b["id"] for b in existing_batches}

    clean, errors = validate_receive_delivery(request.form, valid_batch_ids)
    if errors:
        return _render_detail(
            db, delivery, receive_errors=errors, receive_form=request.form, http_status=400
        )

    try:
        batch_id = receive_delivery(
            db,
            delivery_id=delivery_id,
            user_id=g.user["id"],
            received_quantity=clean["received_quantity"],
            delivered_date=clean["delivered_date"],
            batch_mode=clean["batch_mode"],
            batch_number=clean["batch_number"],
            expiry_date=clean["expiry_date"],
            existing_batch_id=clean["existing_batch_id"],
            notes=clean["notes"],
        )
    except DeliveryError as err:
        errors[err.field or "general"] = err.message
        flash(err.message, "error")
        return _render_detail(
            db, delivery, receive_errors=errors, receive_form=request.form, http_status=400
        )

    flash(
        f"Delivery #{delivery_id} received ({clean['received_quantity']} units added to inventory).",
        "success",
    )
    return redirect(url_for("inventory.batch_detail", batch_id=batch_id))


@bp.route("/<int:delivery_id>/status", methods=["POST"])
@roles_required(ROLE_ADMIN, ROLE_FACILITY_MANAGER)
def update_status(delivery_id):
    db = get_db()
    delivery = _get_delivery_for_user(db, delivery_id)
    clean, errors = validate_delivery_status(request.form)
    if errors:
        return _render_detail(db, delivery, status_errors=errors, http_status=400)

    try:
        change_delivery_status(db, delivery_id, clean["status"], notes=clean["notes"])
    except DeliveryError as err:
        flash(err.message, "error")
        return _render_detail(db, delivery, status_errors={"status": err.message}, http_status=400)

    flash(f"Delivery status updated to {STATUS_LABELS[clean['status']]}.", "success")
    return redirect(url_for("deliveries.detail", delivery_id=delivery_id))
