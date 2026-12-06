"""Real-time operating hours evaluation and nearest open facility lookup."""

from datetime import datetime, timedelta
import math

from models import inventory as inventory_model
from services.validation import FACILITY_TYPES


def _field(record, key, default=None):
    """Read a field safely from a dict or sqlite3.Row."""
    if isinstance(record, dict):
        return record.get(key, default)
    try:
        return record[key]
    except (KeyError, IndexError):
        return default


def resolve_effective_time(at_hour=None, now=None):
    """Return effective local datetime, optionally overridden by an hour preview (0..23)."""
    if now is None:
        base_dt = datetime.now()
    else:
        base_dt = now.replace(tzinfo=None) if getattr(now, "tzinfo", None) else now

    if at_hour is not None and str(at_hour).strip() != "":
        try:
            hour_int = int(str(at_hour).strip())
        except (TypeError, ValueError) as exc:
            raise ValueError("Hour preview must be an integer between 0 and 23.") from exc
        if hour_int < 0 or hour_int > 23:
            raise ValueError("Hour preview must be between 0 and 23.")
        return base_dt.replace(hour=hour_int, minute=0, second=0, microsecond=0)

    return base_dt.replace(second=0, microsecond=0)


def evaluate_facility_hours(facility, now=None):
    """Evaluate real-time open/closed status and next opening window for a facility."""
    effective_now = resolve_effective_time(now=now)
    raw_is_24 = _field(facility, "is_24_hours", 0)
    open_hour = int(_field(facility, "open_hour", 8) if _field(facility, "open_hour", 8) is not None else 8)
    close_hour = int(_field(facility, "close_hour", 20) if _field(facility, "close_hour", 20) is not None else 20)
    is_24_hours = bool(raw_is_24) or (open_hour == 0 and close_hour == 24)

    if is_24_hours:
        return {
            "is_24_hours": True,
            "open_hour": 0,
            "close_hour": 24,
            "is_open": True,
            "open_status": "open_24h",
            "open_status_label": "Open 24h",
            "hours_display": "Open 24 hours",
            "next_open_at": None,
            "next_open_label": "Open 24 hours",
        }

    current_hour = effective_now.hour
    hours_display = f"{open_hour:02d}:00 - {close_hour:02d}:00"

    if open_hour <= close_hour:
        is_open = open_hour <= current_hour < close_hour
    else:
        is_open = current_hour >= open_hour or current_hour < close_hour

    if is_open:
        return {
            "is_24_hours": False,
            "open_hour": open_hour,
            "close_hour": close_hour,
            "is_open": True,
            "open_status": "open",
            "open_status_label": "Open now",
            "hours_display": hours_display,
            "next_open_at": None,
            "next_open_label": f"Open until {close_hour:02d}:00",
        }

    if open_hour <= close_hour and current_hour < open_hour:
        next_open_dt = effective_now.replace(hour=open_hour, minute=0, second=0, microsecond=0)
        day_label = "Today"
    elif open_hour > close_hour and close_hour <= current_hour < open_hour:
        next_open_dt = effective_now.replace(hour=open_hour, minute=0, second=0, microsecond=0)
        day_label = "Today"
    else:
        next_day = effective_now.date() + timedelta(days=1)
        next_open_dt = datetime(next_day.year, next_day.month, next_day.day, open_hour, 0, 0)
        day_label = "Tomorrow"

    return {
        "is_24_hours": False,
        "open_hour": open_hour,
        "close_hour": close_hour,
        "is_open": False,
        "open_status": "closed",
        "open_status_label": "Closed",
        "hours_display": hours_display,
        "next_open_at": next_open_dt.strftime("%Y-%m-%dT%H:%M:%S"),
        "next_open_label": f"Opens {day_label.lower()} at {open_hour:02d}:00",
    }


def haversine_km(lat1, lon1, lat2, lon2):
    """Return great-circle distance in kilometers between two GPS points."""
    if None in (lat1, lon1, lat2, lon2):
        return None
    r_km = 6371.0
    phi1 = math.radians(float(lat1))
    phi2 = math.radians(float(lat2))
    d_phi = math.radians(float(lat2) - float(lat1))
    d_lambda = math.radians(float(lon2) - float(lon1))
    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * (math.sin(d_lambda / 2.0) ** 2)
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return round(r_km * c, 1)


def find_nearest_open_alternatives(
    db,
    medicine_id,
    exclude_facility_id=None,
    ref_lat=None,
    ref_lon=None,
    now=None,
    limit=3,
):
    """Return nearest currently open facilities (prioritizing open pharmacies) stocking medicine_id."""
    effective_now = resolve_effective_time(now=now)
    today_text = effective_now.date().isoformat()

    facilities = db.execute(
        """
        SELECT id, code, name, facility_type, district, town,
               latitude, longitude, is_24_hours, open_hour, close_hour
        FROM facilities
        WHERE is_active = 1
        ORDER BY id
        """
    ).fetchall()

    stock_rows = inventory_model.stock_summary(db, today_text)
    stock_by_facility = {
        row["facility_id"]: int(row["units"] or 0)
        for row in stock_rows
        if row["medicine_id"] == medicine_id and int(row["units"] or 0) > 0
    }

    candidates = []
    for fac in facilities:
        if exclude_facility_id is not None and fac["id"] == exclude_facility_id:
            continue
        available_units = stock_by_facility.get(fac["id"], 0)
        if available_units <= 0:
            continue
        hours = evaluate_facility_hours(fac, effective_now)
        if not hours["is_open"]:
            continue

        dist = haversine_km(ref_lat, ref_lon, fac["latitude"], fac["longitude"])
        is_pharmacy = fac["facility_type"] == "pharmacy"
        candidates.append(
            {
                "facility_id": fac["id"],
                "code": fac["code"],
                "name": fac["name"],
                "town": fac["town"] or fac["district"],
                "district": fac["district"],
                "facility_type": fac["facility_type"],
                "facility_type_label": FACILITY_TYPES.get(fac["facility_type"], fac["facility_type"]),
                "is_pharmacy": is_pharmacy,
                "is_24_hours": hours["is_24_hours"],
                "open_status": hours["open_status"],
                "open_status_label": hours["open_status_label"],
                "hours_display": hours["hours_display"],
                "available_units": available_units,
                "distance_km": dist,
            }
        )

    candidates.sort(
        key=lambda item: (
            item["distance_km"] if item["distance_km"] is not None else 9999.0,
            0 if item["is_pharmacy"] else 1,
            -item["available_units"],
            item["name"],
        )
    )
    return candidates[:limit]
