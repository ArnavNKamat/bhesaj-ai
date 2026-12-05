"""Inventory pages.

* Everyone signed in can view inventory, but a Facility Manager only ever sees
  (and can only change) their own facility - enforced here on the server.
* Only Facility Managers can add batches, and always to their own facility.
"""

import sqlite3
from datetime import date

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from database.db import get_db
from models import facility as facility_model
from models import inventory as inventory_model
from models import medicine as medicine_model
from models.user import ROLE_FACILITY_MANAGER
from services.access_control import login_required, roles_required
from services.dashboard_service import scope_facility_id
from services.inventory_service import get_inventory_view
from services.validation import validate_new_batch

bp = Blueprint("inventory", __name__, url_prefix="/inventory")


@bp.route("/")
@login_required
def index():
    db = get_db()
    forced_facility_id = scope_facility_id(g.user)  # set for facility managers only
    facilities = []
    facility_id = forced_facility_id

    requested = request.args.get("facility_id", "").strip()
    if forced_facility_id is not None:
        # A manager may not look at another facility, even by editing the URL.
        if requested and requested != str(forced_facility_id):
            abort(403)
    else:
        facilities = facility_model.list_facilities(db, active_only=True)
        if requested:
            valid_ids = {str(row["id"]) for row in facilities}
            if requested not in valid_ids:
                abort(400, description="Unknown facility.")
            facility_id = int(requested)

    stock_rows, batch_rows = get_inventory_view(db, facility_id)
    return render_template("inventory.html", stock_rows=stock_rows, batch_rows=batch_rows,
                           facilities=facilities, selected_facility_id=facility_id)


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
                # The facility always comes from the logged-in user, never from the form.
                inventory_model.create_batch(
                    db, g.user["facility_id"], clean["medicine_id"], clean["batch_number"],
                    clean["quantity"], date.today().isoformat(), clean["expiry_date"])
            except sqlite3.IntegrityError:
                errors["batch_number"] = "This batch number already exists for that medicine."
            else:
                flash("Inventory batch added.", "success")
                return redirect(url_for("inventory.index"))
        status = 400

    return render_template("inventory_new.html", medicines=medicines, errors=errors,
                           form=form, tomorrow=date.today().isoformat()), status
