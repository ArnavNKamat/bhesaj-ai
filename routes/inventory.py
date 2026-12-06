"""Inventory management routes: dashboard, batches, FEFO consumption, audit log.

* Facility Managers see and modify only their own facility (enforced server-side).
* Administrators manage inventory across all active facilities.
* Supply Coordinators have read-only network-wide visibility.
"""

import sqlite3
from datetime import date

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from database.db import get_db
from models import facility as facility_model
from models import inventory as inventory_model
from models import medicine as medicine_model
from models import transaction as transaction_model
from models.transaction import TRANSACTION_LABELS
from models.user import ROLE_ADMIN, ROLE_FACILITY_MANAGER
from services.access_control import login_required, roles_required
from services.dashboard_service import scope_facility_id
from services.inventory_service import (
    VALID_EXPIRY_FILTERS,
    VALID_STOCK_FILTERS,
    InventoryError,
    adjust_batch_with_audit,
    create_batch_with_audit,
    expiry_status,
    get_inventory_dashboard,
    record_fefo_consumption,
    update_batch_with_audit,
)
from services.validation import (
    validate_adjust_batch,
    validate_admin_new_batch,
    validate_consumption,
    validate_edit_batch,
    validate_new_batch,
)

bp = Blueprint("inventory", __name__, url_prefix="/inventory")


def resolve_facility_scope(db):
    """Determine (facility_id, facilities_for_filter) respecting user role."""
    forced_facility_id = scope_facility_id(g.user)
    facilities = []
    facility_id = forced_facility_id

    requested = request.args.get("facility_id", "").strip()
    if forced_facility_id is not None:
        if requested and requested != str(forced_facility_id):
            abort(403)
    else:
        facilities = facility_model.list_facilities(db, active_only=True)
        if requested:
            valid_ids = {str(row["id"]) for row in facilities}
            if requested not in valid_ids:
                abort(400, description="Unknown facility.")
            facility_id = int(requested)
    return facility_id, facilities


def _get_batch_for_user(db, batch_id):
    """Fetch batch or 404; enforce facility isolation (403) for Facility Managers."""
    batch = inventory_model.get_batch(db, batch_id)
    if batch is None:
        abort(404)
    forced_facility_id = scope_facility_id(g.user)
    if forced_facility_id is not None and batch["facility_id"] != forced_facility_id:
        abort(403)
    return batch


VALID_EXPIRY_WINDOWS = {"expired", "7", "15", "30", "60", "safe"}
SORT_KEY_MAP = {
    "medicine": lambda b: b["medicine_name"].lower(),
    "facility": lambda b: b["facility_name"].lower(),
    "batch": lambda b: b["batch_number"].lower(),
    "remaining": lambda b: b["quantity_remaining"],
    "expiry": lambda b: b["expiry_date"],
    "stock": lambda b: {"critical": 0, "low": 1, "ok": 2}.get(b["stock_level"], 9),
}


@bp.route("/")
@login_required
def index():
    db = get_db()
    facility_id, facilities = resolve_facility_scope(db)
    categories = medicine_model.list_categories(db)

    search = request.args.get("q", "").strip()
    category = request.args.get("category", "").strip()
    expiry_filter = request.args.get("expiry_status", "").strip()
    expiry_window = request.args.get("expiry_window", "").strip()
    stock_filter = request.args.get("stock_status", "").strip()
    sort_by = request.args.get("sort", "expiry").strip()
    sort_dir = request.args.get("dir", "asc").strip().lower()
    page_raw = request.args.get("page", "1").strip()

    if category and category not in categories:
        abort(400, description="Unknown medicine category.")
    if expiry_filter and expiry_filter not in VALID_EXPIRY_FILTERS:
        abort(400, description="Invalid expiry status filter.")
    if expiry_window and expiry_window not in VALID_EXPIRY_WINDOWS:
        abort(400, description="Invalid expiry window filter.")
    if stock_filter and stock_filter not in VALID_STOCK_FILTERS:
        abort(400, description="Invalid stock status filter.")
    if sort_by not in SORT_KEY_MAP:
        sort_by = "expiry"
    if sort_dir not in ("asc", "desc"):
        sort_dir = "asc"
    page = int(page_raw) if page_raw.isdigit() and int(page_raw) >= 1 else 1
    per_page = 25

    view = get_inventory_dashboard(
        db,
        facility_id=facility_id,
        category=category or None,
        search=search or None,
        expiry_filter=expiry_filter or None,
        stock_filter=stock_filter or None,
    )

    batches = view["batch_rows"]
    if expiry_window:
        if expiry_window == "expired":
            batches = [b for b in batches if b["days_left"] < 0]
        elif expiry_window == "safe":
            batches = [b for b in batches if b["days_left"] > 60]
        else:
            max_days = int(expiry_window)
            batches = [b for b in batches if 0 <= b["days_left"] <= max_days]

    batches = sorted(batches, key=SORT_KEY_MAP[sort_by], reverse=(sort_dir == "desc"))
    total_batches = len(batches)
    total_pages = max(1, (total_batches + per_page - 1) // per_page)
    page = min(page, total_pages)
    start_idx = (page - 1) * per_page
    paged_batches = batches[start_idx:start_idx + per_page]

    return render_template(
        "inventory.html",
        kpis=view["kpis"],
        total_batches_all=total_batches,
        stock_rows=view["stock_rows"],
        batch_rows=paged_batches,
        recent_activity=view["recent_activity"],
        facilities=facilities,
        categories=categories,
        selected_facility_id=facility_id,
        filters={
            "q": search,
            "category": category,
            "expiry_status": expiry_filter,
            "expiry_window": expiry_window,
            "stock_status": stock_filter,
            "sort": sort_by,
            "dir": sort_dir,
        },
        pagination={
            "page": page,
            "per_page": per_page,
            "total": total_batches,
            "total_pages": total_pages,
        },
        transaction_labels=TRANSACTION_LABELS,
    )


@bp.route("/new", methods=["GET", "POST"])
@roles_required(ROLE_FACILITY_MANAGER)
def new_batch():
    db = get_db()
    medicines = medicine_model.list_medicines(db, active_only=True)
    errors, form = {}, {}
    status = 200

    if request.method == "POST":
        form = request.form
        clean, errors = validate_new_batch(form, {row["id"] for row in medicines})
        if not errors:
            try:
                # Facility always comes from the logged-in user, never from the form.
                batch_id = create_batch_with_audit(
                    db,
                    g.user["facility_id"],
                    clean["medicine_id"],
                    clean["batch_number"],
                    clean["quantity"],
                    date.today().isoformat(),
                    clean["expiry_date"],
                    g.user["id"],
                    notes=clean.get("notes"),
                    manufacturing_date=clean.get("manufacturing_date"),
                    supplier_name=clean.get("supplier_name"),
                )
            except sqlite3.IntegrityError:
                errors["batch_number"] = "This batch number already exists for that medicine."
            else:
                flash("Inventory batch added.", "success")
                return redirect(url_for("inventory.batch_detail", batch_id=batch_id))
        status = 400

    return render_template(
        "inventory_new.html",
        medicines=medicines,
        facilities=[],
        is_admin_form=False,
        errors=errors,
        form=form,
        tomorrow=date.today().isoformat(),
    ), status


@bp.route("/batches/add", methods=["GET", "POST"])
@roles_required(ROLE_ADMIN)
def admin_new_batch():
    """Allow Administrators to create an inventory batch for any active facility."""
    db = get_db()
    medicines = medicine_model.list_medicines(db, active_only=True)
    facilities = facility_model.list_facilities(db, active_only=True)
    errors, form = {}, {}
    status = 200

    if request.method == "POST":
        form = request.form
        clean, errors = validate_admin_new_batch(
            form,
            {row["id"] for row in medicines},
            {row["id"] for row in facilities},
        )
        if not errors:
            try:
                batch_id = create_batch_with_audit(
                    db,
                    clean["facility_id"],
                    clean["medicine_id"],
                    clean["batch_number"],
                    clean["quantity"],
                    date.today().isoformat(),
                    clean["expiry_date"],
                    g.user["id"],
                    notes=clean.get("notes"),
                    manufacturing_date=clean.get("manufacturing_date"),
                    supplier_name=clean.get("supplier_name"),
                )
            except sqlite3.IntegrityError:
                errors["batch_number"] = "This batch number already exists for that medicine."
            else:
                flash("Inventory batch added.", "success")
                return redirect(url_for("inventory.batch_detail", batch_id=batch_id))
        status = 400

    return render_template(
        "inventory_new.html",
        medicines=medicines,
        facilities=facilities,
        is_admin_form=True,
        errors=errors,
        form=form,
        tomorrow=date.today().isoformat(),
    ), status


@bp.route("/batches/<int:batch_id>")
@login_required
def batch_detail(batch_id):
    db = get_db()
    batch = _get_batch_for_user(db, batch_id)
    today = date.today()
    batch_info = dict(batch)
    batch_info["expiry_status"] = expiry_status(batch["expiry_date"], today)
    batch_info["days_left"] = (date.fromisoformat(batch["expiry_date"]) - today).days

    history = transaction_model.list_transactions(db, batch_id=batch_id, limit=200)
    can_manage = g.user["role"] in (ROLE_ADMIN, ROLE_FACILITY_MANAGER)
    return render_template(
        "batch_detail.html",
        batch=batch_info,
        history=history,
        can_manage=can_manage,
        transaction_labels=TRANSACTION_LABELS,
    )


@bp.route("/batches/<int:batch_id>/edit", methods=["GET", "POST"])
@roles_required(ROLE_ADMIN, ROLE_FACILITY_MANAGER)
def edit_batch(batch_id):
    db = get_db()
    batch = _get_batch_for_user(db, batch_id)
    errors = {}
    form = {
        "batch_number": batch["batch_number"],
        "received_date": batch["received_date"],
        "expiry_date": batch["expiry_date"],
        "notes": "",
    }
    status = 200

    if request.method == "POST":
        form = request.form
        clean, errors = validate_edit_batch(form)
        if not errors:
            try:
                update_batch_with_audit(
                    db,
                    batch_id,
                    clean["batch_number"],
                    clean["received_date"],
                    clean["expiry_date"],
                    g.user["id"],
                    notes=clean["notes"],
                )
            except InventoryError as err:
                errors[err.field or "batch_number"] = err.message
            else:
                flash("Batch details updated.", "success")
                return redirect(url_for("inventory.batch_detail", batch_id=batch_id))
        status = 400

    return render_template("batch_edit.html", batch=batch, errors=errors, form=form), status


@bp.route("/batches/<int:batch_id>/adjust", methods=["GET", "POST"])
@roles_required(ROLE_ADMIN, ROLE_FACILITY_MANAGER)
def adjust_batch(batch_id):
    db = get_db()
    batch = _get_batch_for_user(db, batch_id)
    errors, form = {}, {}
    status = 200

    if request.method == "POST":
        form = request.form
        clean, errors = validate_adjust_batch(form)
        if not errors:
            try:
                new_qty = adjust_batch_with_audit(
                    db,
                    batch_id,
                    clean["quantity_change"],
                    g.user["id"],
                    clean["notes"],
                )
            except InventoryError as err:
                errors[err.field or "quantity"] = err.message
            else:
                flash(
                    f"Stock adjusted. Remaining quantity is now {new_qty} {batch['unit']}s.",
                    "success",
                )
                return redirect(url_for("inventory.batch_detail", batch_id=batch_id))
        status = 400

    return render_template("batch_adjust.html", batch=batch, errors=errors, form=form), status


@bp.route("/consume", methods=["GET", "POST"])
@roles_required(ROLE_ADMIN, ROLE_FACILITY_MANAGER)
def consume():
    db = get_db()
    forced_facility_id = scope_facility_id(g.user)
    facilities = [] if forced_facility_id is not None else facility_model.list_facilities(
        db, active_only=True
    )
    medicines = medicine_model.list_medicines(db, active_only=True)
    today_text = date.today().isoformat()

    errors = {}
    form = {"consumption_date": today_text}
    status = 200

    if request.method == "POST":
        form = request.form
        clean, errors = validate_consumption(
            form,
            valid_medicine_ids={row["id"] for row in medicines},
            valid_facility_ids={row["id"] for row in facilities},
            forced_facility_id=forced_facility_id,
        )
        if not errors:
            try:
                allocations = record_fefo_consumption(
                    db,
                    clean["facility_id"],
                    clean["medicine_id"],
                    clean["quantity"],
                    clean["consumption_date"],
                    g.user["id"],
                    notes=clean["notes"],
                )
            except InventoryError as err:
                errors[err.field or "quantity"] = err.message
            else:
                breakdown = ", ".join(
                    f"{a['batch_number']} ({a['taken']})" for a in allocations
                )
                flash(
                    f"Recorded consumption of {clean['quantity']} units (FEFO: {breakdown}).",
                    "success",
                )
                return redirect(url_for("inventory.index"))
        status = 400

    # Show current usable stock per medicine for quick reference while recording.
    stock_rows = inventory_model.stock_summary(db, today_text, facility_id=forced_facility_id)
    return render_template(
        "consumption_new.html",
        facilities=facilities,
        medicines=medicines,
        stock_rows=stock_rows,
        errors=errors,
        form=form,
        today=today_text,
    ), status


@bp.route("/history")
@login_required
def history():
    db = get_db()
    facility_id, facilities = resolve_facility_scope(db)
    medicines = medicine_model.list_medicines(db, active_only=True)

    search = request.args.get("q", "").strip()
    tx_type = request.args.get("type", "").strip()
    medicine_raw = request.args.get("medicine_id", "").strip()
    medicine_id = None

    if tx_type and tx_type not in TRANSACTION_LABELS:
        abort(400, description="Invalid transaction type.")
    if medicine_raw:
        valid_med_ids = {str(m["id"]) for m in medicines}
        if medicine_raw not in valid_med_ids:
            abort(400, description="Unknown medicine.")
        medicine_id = int(medicine_raw)

    rows = transaction_model.list_transactions(
        db,
        facility_id=facility_id,
        medicine_id=medicine_id,
        transaction_type=tx_type or None,
        search=search or None,
        limit=250,
    )
    return render_template(
        "inventory_history.html",
        transactions=rows,
        facilities=facilities,
        medicines=medicines,
        transaction_labels=TRANSACTION_LABELS,
        selected_facility_id=facility_id,
        filters={
            "q": search,
            "type": tx_type,
            "medicine_id": medicine_id,
        },
    )
