"""Dedicated Goa Pharmacies Directory, Medicine Availability/Needs & Contact routes."""

import math

from flask import Blueprint, abort, g, jsonify, render_template, request

from database.db import get_db
from models import medicine as medicine_model
from models import pharmacy_inquiry as pharmacy_inquiry_model
from services.access_control import login_required
from services.dashboard_service import scope_facility_id
from services.facilities_service import get_facilities_overview
from services.operating_hours import resolve_effective_time

bp = Blueprint("pharmacies", __name__, url_prefix="/pharmacies")

VALID_DISTRICTS = {"North Goa", "South Goa"}
VALID_AVAILABILITY = {"", "open", "24h", "closed"}
VALID_STOCK_STATES = {"", "has", "needs", "low"}
PER_PAGE = 18


def _parse_int_arg(name):
    raw = request.args.get(name, "").strip()
    if not raw:
        return None
    if raw.isdigit():
        return int(raw)
    abort(400, description=f"Invalid {name} parameter.")


@bp.route("/")
@login_required
def index():
    db = get_db()
    forced_facility_id = scope_facility_id(g.user)

    district = request.args.get("district", "").strip()
    town = request.args.get("town", "").strip()
    availability = request.args.get("availability", "").strip()
    search = request.args.get("q", "").strip()
    stock_state = request.args.get("stock_state", "").strip()
    raw_at_hour = request.args.get("at_hour", "").strip()
    medicine_id = _parse_int_arg("medicine_id")
    page = _parse_int_arg("page") or 1

    if district and district not in VALID_DISTRICTS:
        abort(400, description="Unknown Goa district.")
    if availability not in VALID_AVAILABILITY:
        abort(400, description="Invalid availability filter.")
    if stock_state not in VALID_STOCK_STATES:
        abort(400, description="Invalid stock filter.")
    if page < 1:
        abort(400, description="Invalid page number.")

    effective_now = None
    if raw_at_hour:
        try:
            effective_now = resolve_effective_time(at_hour=raw_at_hour)
        except ValueError as exc:
            abort(400, description=str(exc))

    overview = get_facilities_overview(db, facility_id=None, now=effective_now)
    all_pharmacies = [r for r in overview["facilities"] if r["is_pharmacy"]]
    medicines = [dict(m) for m in medicine_model.list_medicines(db, active_only=True)]

    if medicine_id is not None and not any(m["id"] == medicine_id for m in medicines):
        abort(404)

    towns = sorted({p["town"] for p in all_pharmacies if p.get("town")})
    kpis = {
        "total_pharmacies": len(all_pharmacies),
        "open_now": sum(1 for p in all_pharmacies if p["is_open"]),
        "open_24h": sum(1 for p in all_pharmacies if p["is_24_hours"]),
        "closed_now": sum(1 for p in all_pharmacies if not p["is_open"]),
        "needing_restock": sum(
            1
            for p in all_pharmacies
            if p["missing_medicines"] or p["low_stock_medicines"]
        ),
    }

    needle = search.lower()
    filtered = []
    for p in all_pharmacies:
        if district and p["district"] != district:
            continue
        if town and (p.get("town") or "").lower() != town.lower():
            continue
        if availability == "open" and not p["is_open"]:
            continue
        if availability == "24h" and not p["is_24_hours"]:
            continue
        if availability == "closed" and p["is_open"]:
            continue
        if needle:
            haystack = " ".join([
                p["name"],
                p["code"],
                p.get("town") or "",
                p.get("address") or "",
                p.get("phone") or "",
                p.get("email") or "",
            ]).lower()
            if needle not in haystack:
                continue

        if medicine_id is not None:
            med_entry = next(
                (sm for sm in p["stocked_medicines"] if sm["medicine_id"] == medicine_id),
                None,
            )
            if stock_state == "has" and med_entry is None:
                continue
            if stock_state == "needs" and med_entry is not None and med_entry["level"] == "ok":
                continue
            if stock_state == "low" and (med_entry is None or med_entry["level"] == "ok"):
                continue
            elif stock_state == "" and med_entry is None:
                continue
        elif stock_state == "low" and not p["low_stock_medicines"]:
            continue
        elif stock_state == "needs" and not (p["missing_medicines"] or p["low_stock_medicines"]):
            continue

        filtered.append(p)

    # Sort alphabetically by town & name unless sorting by low stock issues
    filtered.sort(key=lambda r: (0 if r["is_open"] else 1, r["town"], r["name"]))

    total_filtered = len(filtered)
    total_pages = max(1, math.ceil(total_filtered / PER_PAGE))
    if page > total_pages:
        page = total_pages
    start_idx = (page - 1) * PER_PAGE
    paginated = filtered[start_idx:start_idx + PER_PAGE]

    inquiries = pharmacy_inquiry_model.list_inquiries(
        db,
        facility_id=forced_facility_id,
        user_id=g.user["id"] if forced_facility_id is not None else None,
        limit=20,
    )

    return render_template(
        "pharmacies.html",
        kpis=kpis,
        pharmacies=paginated,
        all_pharmacies=all_pharmacies,
        total_filtered=total_filtered,
        page=page,
        total_pages=total_pages,
        towns=towns,
        medicines=medicines,
        inquiries=inquiries,
        selected_district=district,
        selected_town=town,
        selected_availability=availability,
        selected_at_hour=raw_at_hour,
        selected_medicine_id=medicine_id,
        selected_stock_state=stock_state,
        search=search,
        effective_time=overview["effective_time"],
        today=overview["today"],
    )


@bp.route("/api/live")
@login_required
def api_live():
    """Real-time Goa pharmacy open/closed statuses, stock need counts & inquiries."""
    db = get_db()
    forced_facility_id = scope_facility_id(g.user)
    raw_at_hour = request.args.get("at_hour", "").strip()
    effective_now = None
    if raw_at_hour:
        try:
            effective_now = resolve_effective_time(at_hour=raw_at_hour)
        except ValueError as exc:
            abort(400, description=str(exc))

    overview = get_facilities_overview(db, facility_id=None, now=effective_now)
    all_pharmacies = [r for r in overview["facilities"] if r["is_pharmacy"]]
    kpis = {
        "total_pharmacies": len(all_pharmacies),
        "open_now": sum(1 for p in all_pharmacies if p["is_open"]),
        "open_24h": sum(1 for p in all_pharmacies if p["is_24_hours"]),
        "closed_now": sum(1 for p in all_pharmacies if not p["is_open"]),
        "needing_restock": sum(
            1
            for p in all_pharmacies
            if p["missing_medicines"] or p["low_stock_medicines"]
        ),
    }
    statuses = {
        str(p["facility_id"]): {
            "is_open": p["is_open"],
            "is_24_hours": p["is_24_hours"],
            "open_status": p["open_status"],
            "open_status_label": p["open_status_label"],
            "hours_display": p["hours_display"],
            "medicines_stocked": p["medicines_stocked"],
            "missing_count": len(p["missing_medicines"]),
            "low_count": len(p["low_stock_medicines"]),
        }
        for p in all_pharmacies
    }
    inquiries = pharmacy_inquiry_model.list_inquiries(
        db,
        facility_id=forced_facility_id,
        user_id=g.user["id"] if forced_facility_id is not None else None,
        limit=20,
    )
    return jsonify(
        effective_time=overview["effective_time"],
        today=overview["today"],
        kpis=kpis,
        statuses=statuses,
        inquiries=[dict(row) for row in inquiries],
    )
