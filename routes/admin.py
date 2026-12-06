"""Administrator pages: manage users, facilities and medicines.

Every route is restricted to the Administrator role on the server.
"""

import sqlite3

from flask import Blueprint, flash, redirect, render_template, request, url_for

from database.db import get_db
from models import facility as facility_model
from models import medicine as medicine_model
from models import user as user_model
from models.user import ROLE_ADMIN, ROLE_LABELS
from services.access_control import roles_required
from services.auth_service import hash_password
from services.validation import (FACILITY_TYPES, MEDICINE_UNITS, validate_new_facility,
                                 validate_new_medicine, validate_new_user)

bp = Blueprint("admin", __name__, url_prefix="/admin")


@bp.route("/users", methods=["GET", "POST"])
@roles_required(ROLE_ADMIN)
def users():
    db = get_db()
    facilities = facility_model.list_facilities(db, active_only=True)
    pharmacies = [f for f in facilities if f["facility_type"] == "pharmacy"]
    centres = [f for f in facilities if f["facility_type"] != "pharmacy"]
    errors, form, status = {}, {}, 200

    if request.method == "POST":
        form = request.form
        clean, errors = validate_new_user(form, {row["id"] for row in facilities})
        if not errors:
            try:
                user_model.create_user(db, clean["username"], clean["full_name"],
                                       hash_password(clean["password"]), clean["role"],
                                       clean["facility_id"])
            except sqlite3.IntegrityError:
                errors["username"] = "That username is already taken."
            else:
                flash(f"User '{clean['username']}' created.", "success")
                return redirect(url_for("admin.users"))
        status = 400

    return render_template("admin_users.html", users=user_model.list_users(db),
                           facilities=facilities, pharmacies=pharmacies, centres=centres,
                           roles=ROLE_LABELS, errors=errors, form=form), status


@bp.route("/facilities", methods=["GET", "POST"])
@roles_required(ROLE_ADMIN)
def facilities():
    db = get_db()
    errors, form, status = {}, {}, 200

    if request.method == "POST":
        form = request.form
        clean, errors = validate_new_facility(form)
        if not errors:
            try:
                facility_model.create_facility(
                    db,
                    clean["code"],
                    clean["name"],
                    clean["facility_type"],
                    clean["district"],
                    town=clean.get("town"),
                    address=clean.get("address"),
                    phone=clean.get("phone"),
                    email=clean.get("email"),
                    image_url=clean.get("image_url"),
                    is_24_hours=clean["is_24_hours"],
                    open_hour=clean["open_hour"],
                    close_hour=clean["close_hour"],
                )
            except sqlite3.IntegrityError:
                errors["code"] = "That facility code already exists."
            else:
                flash(f"Facility '{clean['name']}' created.", "success")
                return redirect(url_for("admin.facilities"))
        status = 400

    return render_template("admin_facilities.html",
                           facilities=facility_model.list_facilities(db),
                           facility_types=FACILITY_TYPES, errors=errors, form=form), status


@bp.route("/medicines", methods=["GET", "POST"])
@roles_required(ROLE_ADMIN)
def medicines():
    db = get_db()
    errors, form, status = {}, {}, 200

    if request.method == "POST":
        form = request.form
        clean, errors = validate_new_medicine(form)
        if not errors:
            try:
                medicine_model.create_medicine(
                    db, clean["code"], clean["name"], clean["generic_name"],
                    clean["category"], clean["unit"], clean["low_stock_threshold"],
                    strength=clean.get("strength"), dosage_form=clean.get("dosage_form"))
            except sqlite3.IntegrityError:
                errors["code"] = "That medicine code already exists."
            else:
                flash(f"Medicine '{clean['name']}' created.", "success")
                return redirect(url_for("admin.medicines"))
        status = 400

    return render_template("admin_medicines.html",
                           medicines=medicine_model.list_medicines(db),
                           units=MEDICINE_UNITS, errors=errors, form=form), status
