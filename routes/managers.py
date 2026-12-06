"""Facility & Pharmacy Manager access management for Administrators and Supply Coordinators."""

import sqlite3

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

from database.db import get_db
from models import facility as facility_model
from models import user as user_model
from models.user import ROLE_ADMIN, ROLE_FACILITY_MANAGER, ROLE_SUPPLY_COORDINATOR
from services.access_control import roles_required
from services.auth_service import hash_password
from services.validation import FACILITY_TYPES, validate_new_user

bp = Blueprint("managers", __name__, url_prefix="/managers")


def _split_locations(facilities):
    pharmacies = [f for f in facilities if f["facility_type"] == "pharmacy"]
    centres = [f for f in facilities if f["facility_type"] != "pharmacy"]
    return pharmacies, centres


def _require_managed_account(db, user_id):
    account = user_model.get_by_id(db, user_id)
    if account is None:
        abort(404)
    if account["role"] != ROLE_FACILITY_MANAGER:
        abort(403)
    return account


@bp.route("/", methods=["GET", "POST"])
@roles_required(ROLE_ADMIN, ROLE_SUPPLY_COORDINATOR)
def index():
    db = get_db()
    facilities = facility_model.list_facilities(db, active_only=True)
    pharmacies, centres = _split_locations(facilities)
    errors, form, status = {}, {}, 200

    if request.method == "POST":
        form = request.form.to_dict()
        payload = dict(form)
        # Coordinators and Admins use this page specifically to create Health Centre / Pharmacy Managers.
        payload["role"] = ROLE_FACILITY_MANAGER
        clean, errors = validate_new_user(payload, {row["id"] for row in facilities})
        if not errors:
            try:
                user_model.create_user(
                    db,
                    clean["username"],
                    clean["full_name"],
                    hash_password(clean["password"]),
                    ROLE_FACILITY_MANAGER,
                    clean["facility_id"],
                )
            except sqlite3.IntegrityError:
                errors["username"] = "That username is already taken."
            else:
                assigned = next(
                    (f["name"] for f in facilities if f["id"] == clean["facility_id"]),
                    "assigned location",
                )
                flash(
                    f"Manager '{clean['username']}' created and assigned to {assigned}.",
                    "success",
                )
                return redirect(url_for("managers.index"))
        status = 400

    managers = user_model.list_users(db, role_filter=ROLE_FACILITY_MANAGER)
    return render_template(
        "managers.html",
        managers=managers,
        pharmacies=pharmacies,
        centres=centres,
        facility_types=FACILITY_TYPES,
        errors=errors,
        form=form,
    ), status


@bp.route("/<int:user_id>/update", methods=["POST"])
@roles_required(ROLE_ADMIN, ROLE_SUPPLY_COORDINATOR)
def update_manager(user_id):
    db = get_db()
    account = _require_managed_account(db, user_id)
    facilities = facility_model.list_facilities(db, active_only=True)
    valid_ids = {f["id"] for f in facilities}

    full_name = (request.form.get("full_name") or "").strip()
    raw_fac = (request.form.get("facility_id") or "").strip()
    if not 2 <= len(full_name) <= 100:
        flash("Full name must be between 2 and 100 characters.", "error")
        return redirect(url_for("managers.index")), 400
    if not raw_fac.isdigit() or int(raw_fac) not in valid_ids:
        flash("Please choose a valid health centre or pharmacy.", "error")
        return redirect(url_for("managers.index")), 400

    fac_id = int(raw_fac)
    user_model.update_user_assignment(db, account["id"], full_name, fac_id)
    flash(f"Updated location and profile for '{account['username']}'.", "success")
    return redirect(url_for("managers.index"))


@bp.route("/<int:user_id>/toggle", methods=["POST"])
@roles_required(ROLE_ADMIN, ROLE_SUPPLY_COORDINATOR)
def toggle_access(user_id):
    db = get_db()
    account = _require_managed_account(db, user_id)
    new_active = not bool(account["is_active"])
    user_model.set_user_active(db, account["id"], new_active)
    state = "enabled" if new_active else "suspended"
    flash(f"Sign-in access for '{account['username']}' {state}.", "success")
    return redirect(url_for("managers.index"))


@bp.route("/<int:user_id>/reset-password", methods=["POST"])
@roles_required(ROLE_ADMIN, ROLE_SUPPLY_COORDINATOR)
def reset_password(user_id):
    db = get_db()
    account = _require_managed_account(db, user_id)
    password = request.form.get("password") or ""
    if not 8 <= len(password) <= 128:
        flash("Temporary password must be between 8 and 128 characters.", "error")
        return redirect(url_for("managers.index")), 400
    user_model.update_password_hash(db, account["id"], hash_password(password))
    flash(f"Password updated for '{account['username']}'.", "success")
    return redirect(url_for("managers.index"))
