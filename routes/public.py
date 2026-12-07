"""Public introductory landing portal, Goa pharmacy map, medicine search, contact-admin & manager application."""

from datetime import date

from flask import (
    Blueprint,
    abort,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)

from database.db import get_db
from models import facility as facility_model
from models import inventory as inventory_model
from models import medicine as medicine_model
from models import preferences as preferences_model
from models import public_requests as public_requests_model
from services.operating_hours import evaluate_facility_hours, resolve_effective_time
from services.validation import FACILITY_TYPES

bp = Blueprint("public", __name__)

VALID_DISTRICTS = {"North Goa", "South Goa"}
VALID_AVAILABILITY = {"", "open", "24h", "closed"}
VALID_TYPE_FILTERS = {"", "pharmacy", "health_centre"} | set(FACILITY_TYPES.keys())


def _parse_at_hour():
    raw = request.args.get("at_hour", "").strip()
    if not raw:
        return None
    try:
        return resolve_effective_time(at_hour=raw)
    except ValueError as exc:
        abort(400, description=str(exc))


def _public_network_snapshot(db, now=None):
    """Build sanitized public markers & KPIs across all Goa facilities and pharmacies."""
    effective_now = resolve_effective_time(now=now)
    today_text = date.today().isoformat()

    facilities = [dict(r) for r in facility_model.list_facilities(db, active_only=True)]
    medicines = [dict(r) for r in medicine_model.list_medicines(db, active_only=True)]
    stock_rows = [dict(r) for r in inventory_model.stock_summary(db, today_text, None)]

    stocked_by_fac = {f["id"]: {} for f in facilities}
    for row in stock_rows:
        if int(row["units"] or 0) > 0:
            stocked_by_fac.setdefault(row["facility_id"], {})[int(row["medicine_id"])] = {
                "units": int(row["units"]),
                "threshold": int(row["low_stock_threshold"]),
            }

    markers = []
    for f in facilities:
        if f.get("latitude") is None or f.get("longitude") is None:
            continue
        hours = evaluate_facility_hours(f, effective_now)
        fac_stock = stocked_by_fac.get(f["id"], {})
        missing_meds = [m["name"] for m in medicines if m["id"] not in fac_stock]
        markers.append({
            "id": f["id"],
            "code": f["code"],
            "name": f["name"],
            "town": f["town"] or f["district"],
            "district": f["district"],
            "address": f.get("address") or "",
            "phone": f.get("phone") or "",
            "email": f.get("email") or "",
            "image_url": f.get("image_url") or "",
            "facility_type": FACILITY_TYPES.get(f["facility_type"], f["facility_type"]),
            "facility_type_key": f["facility_type"],
            "is_pharmacy": f["facility_type"] == "pharmacy",
            "is_24_hours": hours["is_24_hours"],
            "is_open": hours["is_open"],
            "open_status": hours["open_status"],
            "open_status_label": hours["open_status_label"],
            "hours_display": hours["hours_display"],
            "next_open_label": hours["next_open_label"],
            "latitude": f["latitude"],
            "longitude": f["longitude"],
            "medicines_stocked": len(fac_stock),
            "missing_medicines": missing_meds,
            "stocked_med_ids": list(fac_stock.keys()),
        })

    pharmacies = [m for m in markers if m["is_pharmacy"]]
    kpis = {
        "total_locations": len(markers),
        "total_pharmacies": len(pharmacies),
        "total_centres": len(markers) - len(pharmacies),
        "open_now_count": sum(1 for m in markers if m["is_open"]),
        "open_pharmacies_count": sum(1 for p in pharmacies if p["is_open"]),
        "open_24h_pharmacies": sum(1 for p in pharmacies if p["is_24_hours"]),
        "closed_pharmacies_count": sum(1 for p in pharmacies if not p["is_open"]),
        "total_medicines": len(medicines),
    }
    return {
        "markers": markers,
        "medicines": medicines,
        "stocked_by_fac": stocked_by_fac,
        "kpis": kpis,
        "towns": sorted({p["town"] for p in pharmacies if p.get("town")}),
        "effective_time": effective_now.strftime("%H:%M"),
        "effective_hour": effective_now.hour,
    }


def _search_public_medicines(snapshot, query="", town="", availability=""):
    """Find matching medicines and which Goa pharmacies stock them."""
    q = (query or "").strip().lower()
    town_needle = (town or "").strip().lower()
    avail = (availability or "").strip()

    medicines = snapshot["medicines"]
    if q:
        matched_meds = [
            m
            for m in medicines
            if q in m["name"].lower()
            or q in m["code"].lower()
            or q in m["generic_name"].lower()
            or q in m["category"].lower()
        ]
    else:
        matched_meds = []

    pharmacies = [m for m in snapshot["markers"] if m["is_pharmacy"]]
    if town_needle:
        pharmacies = [p for p in pharmacies if (p.get("town") or "").lower() == town_needle]
    if avail == "open":
        pharmacies = [p for p in pharmacies if p["is_open"]]
    elif avail == "24h":
        pharmacies = [p for p in pharmacies if p["is_24_hours"]]
    elif avail == "closed":
        pharmacies = [p for p in pharmacies if not p["is_open"]]

    results = []
    for med in matched_meds[:6]:
        carrying = []
        not_carrying = 0
        for p in pharmacies:
            fac_stock = snapshot["stocked_by_fac"].get(p["id"], {})
            info = fac_stock.get(med["id"])
            if info and info["units"] > 0:
                carrying.append({
                    "id": p["id"],
                    "code": p["code"],
                    "name": p["name"],
                    "town": p["town"],
                    "district": p["district"],
                    "address": p["address"],
                    "phone": p["phone"],
                    "email": p["email"],
                    "is_open": p["is_open"],
                    "is_24_hours": p["is_24_hours"],
                    "open_status": p["open_status"],
                    "open_status_label": p["open_status_label"],
                    "hours_display": p["hours_display"],
                    "next_open_label": p["next_open_label"],
                    "image_url": p.get("image_url") or "",
                    "stock_status": "Low stock" if info["units"] < info["threshold"] else "In stock",
                    "available_units": info["units"],
                })
            else:
                not_carrying += 1
        carrying.sort(
            key=lambda r: (
                0 if r["is_open"] else 1,
                0 if r["is_24_hours"] else 1,
                0 if r["stock_status"] == "In stock" else 1,
                r["town"],
                r["name"],
            )
        )
        results.append({
            "medicine_id": med["id"],
            "code": med["code"],
            "name": med["name"],
            "generic_name": med["generic_name"],
            "strength": med.get("strength") or "",
            "dosage_form": med.get("dosage_form") or "",
            "category": med["category"],
            "carrying_count": len(carrying),
            "not_carrying_count": not_carrying,
            "pharmacies": carrying[:24],
        })

    return {
        "query": query,
        "matched_medicines": results,
        "effective_time": snapshot["effective_time"],
    }


def _pick_featured_pharmacies(markers, limit=6):
    """Select representative open/24h pharmacies across distinct Goa towns & distinct real photos."""
    pharmacies = [m for m in markers if m.get("is_pharmacy")]
    pharmacies.sort(
        key=lambda p: (
            0 if p.get("is_24_hours") else (1 if p.get("is_open") else 2),
            0 if p.get("image_url") else 1,
            -int(p.get("medicines_stocked") or 0),
            p.get("town") or "",
            p.get("name") or "",
        )
    )
    selected = []
    seen_towns = set()
    seen_imgs = set()
    for p in pharmacies:
        town_key = (p.get("town") or "").strip().lower()
        img_key = (p.get("image_url") or "").strip()
        if (town_key and town_key in seen_towns) or (img_key and img_key in seen_imgs):
            continue
        selected.append({k: v for k, v in p.items() if k != "stocked_med_ids"})
        if town_key:
            seen_towns.add(town_key)
        if img_key:
            seen_imgs.add(img_key)
        if len(selected) >= limit:
            return selected

    picked_ids = {p["id"] for p in selected}
    for p in pharmacies:
        img_key = (p.get("image_url") or "").strip()
        if p["id"] in picked_ids or (img_key and img_key in seen_imgs):
            continue
        selected.append({k: v for k, v in p.items() if k != "stocked_med_ids"})
        picked_ids.add(p["id"])
        if img_key:
            seen_imgs.add(img_key)
        if len(selected) >= limit:
            return selected

    for p in pharmacies:
        if p["id"] not in picked_ids:
            selected.append({k: v for k, v in p.items() if k != "stocked_med_ids"})
            if len(selected) >= limit:
                break
    return selected


@bp.route("/")
def home():
    """Public introductory Goa portal for visitors; redirects signed-in staff to workspace."""
    if g.user is not None:
        db = get_db()
        prefs = preferences_model.get_user_preferences(db, g.user["id"])
        landing_endpoint = preferences_model.VALID_LANDINGS.get(
            prefs["default_landing"], ("Overview", "dashboard.index")
        )[1]
        return redirect(url_for(landing_endpoint))

    db = get_db()
    effective_now = _parse_at_hour()
    snapshot = _public_network_snapshot(db, now=effective_now)

    med_query = request.args.get("q", "").strip()
    town = request.args.get("town", "").strip()
    med_results = _search_public_medicines(snapshot, query=med_query, town=town) if med_query else None

    public_markers = [
        {k: v for k, v in m.items() if k != "stocked_med_ids"}
        for m in snapshot["markers"]
    ]
    return render_template(
        "landing.html",
        kpis=snapshot["kpis"],
        markers=public_markers,
        featured_pharmacies=_pick_featured_pharmacies(snapshot["markers"]),
        medicines=snapshot["medicines"],
        towns=snapshot["towns"],
        effective_time=snapshot["effective_time"],
        med_query=med_query,
        selected_town=town,
        med_results=med_results,
        admin_email=public_requests_model.admin_contact_email(),
        errors={},
        contact_form={},
    )


@bp.route("/api/public/map")
def api_public_map():
    """Public Goa facilities & pharmacies map JSON respecting operating hours filters."""
    db = get_db()
    district = request.args.get("district", "").strip()
    fac_type = request.args.get("facility_type", "").strip()
    availability = request.args.get("availability", "").strip()
    search = request.args.get("q", "").strip().lower()
    raw_med = request.args.get("medicine_id", "").strip()

    if district and district not in VALID_DISTRICTS:
        abort(400, description="Unknown Goa district filter.")
    if fac_type not in VALID_TYPE_FILTERS:
        abort(400, description="Unknown facility type filter.")
    if availability not in VALID_AVAILABILITY:
        abort(400, description="Unknown availability filter.")
    med_id = int(raw_med) if raw_med.isdigit() else None

    effective_now = _parse_at_hour()
    snapshot = _public_network_snapshot(db, now=effective_now)

    filtered = []
    for m in snapshot["markers"]:
        if district and m["district"] != district:
            continue
        if fac_type == "pharmacy" and not m["is_pharmacy"]:
            continue
        if fac_type == "health_centre" and m["is_pharmacy"]:
            continue
        if fac_type and fac_type not in ("pharmacy", "health_centre") and m["facility_type_key"] != fac_type:
            continue
        if availability == "open" and not m["is_open"]:
            continue
        if availability == "24h" and not m["is_24_hours"]:
            continue
        if availability == "closed" and m["is_open"]:
            continue
        if med_id is not None and med_id not in m["stocked_med_ids"]:
            continue
        if search:
            haystack = " ".join([m["name"], m["code"], m["town"], m["address"], m["facility_type"]]).lower()
            if search not in haystack:
                continue
        clean_marker = {k: v for k, v in m.items() if k != "stocked_med_ids"}
        filtered.append(clean_marker)

    return jsonify(
        markers=filtered,
        kpis=snapshot["kpis"],
        effective_time=snapshot["effective_time"],
        effective_hour=snapshot["effective_hour"],
    )


@bp.route("/api/public/medicine-search")
def api_public_medicine_search():
    """Public medicine availability lookup across all listed Goa pharmacies."""
    db = get_db()
    query = request.args.get("q", "").strip()
    town = request.args.get("town", "").strip()
    availability = request.args.get("availability", "").strip()
    if availability not in VALID_AVAILABILITY:
        abort(400, description="Unknown availability filter.")

    effective_now = _parse_at_hour()
    snapshot = _public_network_snapshot(db, now=effective_now)
    payload = _search_public_medicines(
        snapshot, query=query, town=town, availability=availability
    )
    return jsonify(payload)


@bp.route("/contact-admin", methods=["POST"])
def contact_admin():
    """Receive a public contact form message and email the Administrator."""
    db = get_db()
    is_json_req = (
        request.is_json
        or request.headers.get("X-Requested-With") == "fetch"
    )
    data = request.get_json(silent=True) if request.is_json else request.form.to_dict()
    if not isinstance(data, dict):
        data = {}

    msg_row, errors = public_requests_model.create_admin_message(
        db,
        sender_name=data.get("sender_name"),
        sender_email=data.get("sender_email"),
        subject=data.get("subject"),
        message=data.get("message"),
        sender_phone=data.get("sender_phone"),
    )
    if errors:
        if is_json_req:
            first_err = next(iter(errors.values()))
            return jsonify(error=first_err, errors=errors), 400
        snapshot = _public_network_snapshot(db)
        public_markers = [{k: v for k, v in m.items() if k != "stocked_med_ids"} for m in snapshot["markers"]]
        return render_template(
            "landing.html",
            kpis=snapshot["kpis"],
            markers=public_markers,
            featured_pharmacies=_pick_featured_pharmacies(snapshot["markers"]),
            medicines=snapshot["medicines"],
            towns=snapshot["towns"],
            effective_time=snapshot["effective_time"],
            med_query="",
            selected_town="",
            med_results=None,
            admin_email=public_requests_model.admin_contact_email(),
            errors=errors,
            contact_form=data,
        ), 400

    success_msg = (
        f"Your message was sent to the BHESAJ Administrator ({msg_row['recipient_email']})."
    )
    if is_json_req:
        return jsonify(message=success_msg, inquiry=msg_row), 201
    flash(success_msg, "success")
    return redirect(url_for("public.home") + "#contact-admin")


@bp.route("/apply-manager", methods=["GET", "POST"])
def apply_manager():
    """Public manager onboarding request form for listed or newly submitted Goa pharmacies."""
    db = get_db()
    facilities = [dict(r) for r in facility_model.list_facilities(db, active_only=True)]
    pharmacies = [f for f in facilities if f["facility_type"] == "pharmacy"]
    centres = [f for f in facilities if f["facility_type"] != "pharmacy"]
    valid_ids = {f["id"] for f in facilities}

    errors = {}
    form = {}
    preselect_id = request.args.get("facility_id", "").strip()
    if request.method == "GET" and preselect_id.isdigit() and int(preselect_id) in valid_ids:
        form = {"request_type": "existing_location", "facility_id": preselect_id}
    submitted_request = None

    if request.method == "POST":
        form = request.form.to_dict()
        submitted_request, errors = public_requests_model.create_manager_request(
            db, form, valid_ids
        )
        if not errors:
            flash(
                "Your detailed manager application has been submitted to the Administrator for review.",
                "success",
            )
            return render_template(
                "apply_manager.html",
                pharmacies=pharmacies,
                centres=centres,
                facility_types=FACILITY_TYPES,
                errors={},
                form={},
                submitted_request=submitted_request,
            ), 201

    status_code = 400 if request.method == "POST" and errors else 200
    return render_template(
        "apply_manager.html",
        pharmacies=pharmacies,
        centres=centres,
        facility_types=FACILITY_TYPES,
        errors=errors,
        form=form,
        submitted_request=submitted_request,
    ), status_code
