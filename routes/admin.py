"""Administrator pages: manage users, facilities and medicines.

Every route is restricted to the Administrator role on the server.
"""

import sqlite3

from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from database.db import get_db
from models import facility as facility_model
from models import medicine as medicine_model
from models import public_requests as public_requests_model
from models import user as user_model
from models.public_requests import OnboardingError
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


@bp.route("/requests")
@roles_required(ROLE_ADMIN)
def requests_inbox():
    db = get_db()
    status_filter = (request.args.get("status") or "").strip().lower() or None
    all_requests = public_requests_model.list_manager_requests(db, status_filter=None, limit=120)
    pending_requests = [r for r in all_requests if r["status"] == "pending"]
    reviewed_requests = [r for r in all_requests if r["status"] != "pending"]
    if status_filter == "pending":
        displayed_reviewed = []
    elif status_filter in {"approved", "rejected"}:
        reviewed_requests = [r for r in reviewed_requests if r["status"] == status_filter]
        displayed_reviewed = reviewed_requests
    else:
        displayed_reviewed = reviewed_requests

    return render_template(
        "admin_requests.html",
        pending_requests=pending_requests,
        reviewed_requests=displayed_reviewed,
        pending_count=len(pending_requests),
        messages=public_requests_model.list_admin_messages(db, limit=60),
        outbox=public_requests_model.list_email_outbox(db, limit=40),
        status_filter=status_filter or "all",
    )


@bp.route("/requests/<int:req_id>/approve", methods=["POST"])
@roles_required(ROLE_ADMIN)
def approve_request(req_id: int):
    db = get_db()
    try:
        result = public_requests_model.approve_manager_request(
            db,
            req_id=req_id,
            reviewer_user_id=g.user["id"],
            final_username=request.form.get("final_username"),
            initial_password=request.form.get("initial_password"),
            pharmacy_code=request.form.get("pharmacy_code"),
            admin_notes=request.form.get("admin_notes"),
            login_url=url_for("auth.login", _external=True),
        )
    except OnboardingError as exc:
        flash(str(exc), "error")
        return redirect(url_for("admin.requests_inbox"))

    email_status = result["email_result"]["delivery_status"]
    extra = " and created the new listed location" if result["created_new_facility"] else ""
    flash(
        f"Approved manager '{result['username']}' for {result['facility_name']}{extra}. "
        f"Temporary password: {result['password']} (notification: {email_status}).",
        "success",
    )
    return redirect(url_for("admin.requests_inbox"))


@bp.route("/requests/<int:req_id>/reject", methods=["POST"])
@roles_required(ROLE_ADMIN)
def reject_request(req_id: int):
    db = get_db()
    try:
        result = public_requests_model.reject_manager_request(
            db,
            req_id=req_id,
            reviewer_user_id=g.user["id"],
            admin_notes=request.form.get("admin_notes"),
        )
    except OnboardingError as exc:
        flash(str(exc), "error")
        return redirect(url_for("admin.requests_inbox"))

    flash(
        f"Declined manager application #{req_id} "
        f"(notification: {result['email_result']['delivery_status']}).",
        "info",
    )
    return redirect(url_for("admin.requests_inbox"))


@bp.route("/messages/<int:msg_id>/resolve", methods=["POST"])
@roles_required(ROLE_ADMIN)
def toggle_message_resolved(msg_id: int):
    db = get_db()
    try:
        new_state = public_requests_model.toggle_message_resolved(db, msg_id)
    except OnboardingError as exc:
        flash(str(exc), "error")
        return redirect(url_for("admin.requests_inbox"))

    flash("Public message marked resolved." if new_state else "Public message reopened.", "success")
    return redirect(url_for("admin.requests_inbox"))
