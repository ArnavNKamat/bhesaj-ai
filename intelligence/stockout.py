"""Module B: Predictive Stockout Intelligence.

Projects day-by-day usable inventory using:
    * current non-expired batch quantities,
    * forecasted daily demand (Module A),
    * FEFO consumption order and batch expiry dates during the projection window,
    * incoming deliveries on their expected arrival dates (excluding cancelled/delivered/overdue),
    * safety stock (Z * daily_demand_stdev * sqrt(lead_time_days)) as a planning metric.

All calculations are read-only; no database state is modified.
"""

import math
from datetime import date, timedelta

from models.delivery import INCOMING_STATUSES

# Planning assumptions (explicitly documented as decision-support parameters, not guarantees).
SAFETY_STOCK_Z = 1.65  # assumed 95% one-sided service-level planning factor
DEFAULT_LEAD_TIME_DAYS = 7
DEFAULT_HORIZON_DAYS = 60

DEFAULT_RISK_THRESHOLDS = {
    "critical": 3,
    "high": 7,
    "medium": 14,
}

RISK_LABELS = {
    "CRITICAL": "Critical",
    "HIGH": "High",
    "MEDIUM": "Medium",
    "LOW": "Low",
    "SAFE": "Safe",
    "INSUFFICIENT_DATA": "Insufficient data",
}


def calculate_safety_stock(daily_stdev, lead_time_days=DEFAULT_LEAD_TIME_DAYS,
                           z_score=SAFETY_STOCK_Z):
    """Safety Stock = Z * Daily Demand Standard Deviation * sqrt(Lead Time).

    Returns None when historical data is insufficient to compute standard deviation.
    """
    if daily_stdev is None or lead_time_days <= 0:
        return None
    return round(z_score * daily_stdev * math.sqrt(lead_time_days), 2)


def _parse_iso_date(value):
    """Parse YYYY-MM-DD safely, returning None on invalid input."""
    if not value or not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def predict_stockout(batches, deliveries, forecast, today=None,
                     facility_name=None, medicine_name=None,
                     horizon_days=DEFAULT_HORIZON_DAYS,
                     lead_time_days=DEFAULT_LEAD_TIME_DAYS,
                     thresholds=None):
    """Run a day-by-day FEFO projection for a single (facility, medicine) pair.

    Args:
        batches: iterable of dicts/Rows with quantity_remaining, expiry_date, batch_number.
        deliveries: iterable of dicts/Rows with quantity, expected_date, status, supplier_name.
        forecast: result dict from intelligence.forecasting.compute_forecast_from_daily_map.
    """
    today = today or date.today()
    thresholds = thresholds or DEFAULT_RISK_THRESHOLDS
    daily_demand = float(forecast.get("daily_demand_exact") or 0.0)
    has_data = bool(forecast.get("has_sufficient_data"))

    # Step 1: Usable inventory (exclude expired, empty, or invalid batches).
    sim_batches = []
    for b in batches:
        qty = b["quantity_remaining"]
        exp = _parse_iso_date(b["expiry_date"])
        if qty is None or qty <= 0 or exp is None or exp < today:
            continue
        sim_batches.append({
            "batch_number": b["batch_number"],
            "remaining": float(qty),
            "expiry": exp,
        })
    sim_batches.sort(key=lambda item: item["expiry"])
    usable_stock = int(sum(item["remaining"] for item in sim_batches))

    # Step 2: Basic days of supply (guard against zero demand).
    basic_days_of_supply = (
        round(usable_stock / daily_demand, 1) if (has_data and daily_demand > 0) else None
    )

    # Step 3: Classify incoming deliveries (scheduled, in_transit, delayed only).
    future_deliveries = []
    overdue_deliveries = []
    for d in deliveries:
        if d["status"] not in INCOMING_STATUSES or (d["quantity"] or 0) <= 0:
            continue
        exp_date = _parse_iso_date(d["expected_date"])
        if exp_date is None:
            continue
        entry = {
            "id": d["id"] if "id" in d.keys() else d.get("id"),
            "quantity": int(d["quantity"]),
            "expected_date": exp_date,
            "expected_date_str": exp_date.isoformat(),
            "status": d["status"],
            "supplier_name": d["supplier_name"],
        }
        if exp_date >= today:
            future_deliveries.append(entry)
        else:
            overdue_deliveries.append(entry)

    future_deliveries.sort(key=lambda item: item["expected_date"])
    overdue_deliveries.sort(key=lambda item: item["expected_date"])

    # Step 4: Safety stock (planning assumption).
    safety_stock = (
        calculate_safety_stock(forecast.get("daily_stdev_exact"), lead_time_days=lead_time_days)
        if has_data
        else None
    )

    # Handle insufficient history or zero demand cleanly before simulation.
    subject = (
        f"{medicine_name} at {facility_name}"
        if medicine_name and facility_name
        else "This item"
    )

    if not has_data:
        return {
            "usable_stock": usable_stock,
            "daily_demand": round(daily_demand, 2),
            "basic_days_of_supply": None,
            "safety_stock": None,
            "safety_stock_available": False,
            "safety_stock_breach": False,
            "safety_stock_breach_date": None,
            "predicted_stockout_date": None,
            "days_remaining": None,
            "projected_end_stock": usable_stock,
            "min_projected_stock": usable_stock,
            "incoming_deliveries": future_deliveries,
            "overdue_deliveries": overdue_deliveries,
            "expired_units_in_horizon": 0,
            "risk_level": "INSUFFICIENT_DATA",
            "risk_label": RISK_LABELS["INSUFFICIENT_DATA"],
            "needs_replenishment": False,
            "explanation": (
                f"{subject} has {usable_stock} usable units, but historical consumption data "
                "is insufficient to project a reliable stockout date or safety stock."
            ),
        }

    if daily_demand <= 0:
        return {
            "usable_stock": usable_stock,
            "daily_demand": 0.0,
            "basic_days_of_supply": None,
            "safety_stock": safety_stock,
            "safety_stock_available": safety_stock is not None,
            "safety_stock_breach": False,
            "safety_stock_breach_date": None,
            "predicted_stockout_date": None,
            "days_remaining": None,
            "projected_end_stock": usable_stock,
            "min_projected_stock": usable_stock,
            "incoming_deliveries": future_deliveries,
            "overdue_deliveries": overdue_deliveries,
            "expired_units_in_horizon": 0,
            "risk_level": "SAFE",
            "risk_label": RISK_LABELS["SAFE"],
            "needs_replenishment": False,
            "explanation": (
                f"{subject} holds {usable_stock} usable units with 0.00 forecast daily demand; "
                "no stockout is projected within the planning horizon."
            ),
        }

    # Step 5: Day-by-day FEFO projection over horizon_days.
    deliveries_by_date = {}
    for d in future_deliveries:
        deliveries_by_date.setdefault(d["expected_date"], []).append(d)

    predicted_stockout_date = None
    days_remaining = None
    safety_breach = False
    safety_breach_date = None
    min_projected = float(usable_stock)
    expired_units_in_horizon = 0.0
    projected_end_stock = float(usable_stock)
    deliveries_used = []

    for offset in range(horizon_days):
        sim_date = today + timedelta(days=offset)

        # Drop batches that expired before sim_date.
        active_batches = []
        for b in sim_batches:
            if b["expiry"] < sim_date:
                expired_units_in_horizon += b["remaining"]
            elif b["remaining"] > 1e-9:
                active_batches.append(b)
        sim_batches = active_batches

        # Add incoming deliveries arriving on sim_date.
        for incoming in deliveries_by_date.get(sim_date, []):
            sim_batches.append({
                "batch_number": f"DELIV-{incoming['id']}",
                "remaining": float(incoming["quantity"]),
                "expiry": sim_date + timedelta(days=365),
            })
            deliveries_used.append(incoming)
        sim_batches.sort(key=lambda item: item["expiry"])

        usable_before = sum(b["remaining"] for b in sim_batches)
        if usable_before + 1e-9 < daily_demand:
            predicted_stockout_date = sim_date.isoformat()
            days_remaining = offset
            projected_end_stock = usable_before
            min_projected = min(min_projected, usable_before)
            if safety_stock is not None and usable_before < safety_stock and not safety_breach:
                safety_breach = True
                safety_breach_date = sim_date.isoformat()
            break

        # Consume daily_demand using FEFO (earliest expiry first).
        to_consume = daily_demand
        for b in sim_batches:
            if to_consume <= 1e-9:
                break
            take = min(b["remaining"], to_consume)
            b["remaining"] -= take
            to_consume -= take

        usable_after = sum(b["remaining"] for b in sim_batches if b["remaining"] > 1e-9)
        projected_end_stock = usable_after
        min_projected = min(min_projected, usable_after)
        if safety_stock is not None and usable_after < safety_stock and not safety_breach:
            safety_breach = True
            safety_breach_date = sim_date.isoformat()

    # Step 6: Risk classification.
    if predicted_stockout_date is None:
        risk_level = "SAFE"
    elif days_remaining <= thresholds["critical"]:
        risk_level = "CRITICAL"
    elif days_remaining <= thresholds["high"]:
        risk_level = "HIGH"
    elif days_remaining <= thresholds["medium"]:
        risk_level = "MEDIUM"
    else:
        risk_level = "LOW"

    needs_replenishment = risk_level in ("CRITICAL", "HIGH") or safety_breach

    # Build grounded human-readable explanation.
    next_future = future_deliveries[0] if future_deliveries else None
    if predicted_stockout_date is not None:
        parts = [
            f"{subject} is at {RISK_LABELS[risk_level].lower()} stockout risk: "
            f"{usable_stock} usable units at {daily_demand:.2f} units/day are projected to run out "
            f"in {days_remaining} day(s) ({predicted_stockout_date})."
        ]
        if next_future and next_future["expected_date_str"] > predicted_stockout_date:
            parts.append(
                f"The next scheduled delivery ({next_future['quantity']} units on "
                f"{next_future['expected_date_str']}) arrives after the projected stockout date."
            )
        elif next_future:
            parts.append(
                f"Incoming delivery of {next_future['quantity']} units on "
                f"{next_future['expected_date_str']} was included in the projection."
            )
        else:
            parts.append("No future incoming deliveries are scheduled.")
    else:
        parts = [
            f"{subject} holds {usable_stock} usable units ({daily_demand:.2f} units/day) with no "
            f"stockout projected within the {horizon_days}-day planning horizon."
        ]
        if deliveries_used:
            parts.append(
                f"{len(deliveries_used)} incoming delivery/deliveries arriving during the horizon "
                "were included."
            )

    if overdue_deliveries:
        parts.append(
            f"{len(overdue_deliveries)} delayed/overdue delivery/deliveries "
            f"(earliest expected {overdue_deliveries[0]['expected_date_str']}) were excluded "
            "from projected stock until received."
        )
    if expired_units_in_horizon >= 1:
        parts.append(
            f"Approximately {round(expired_units_in_horizon)} unit(s) expire before being "
            "consumed during the projection window."
        )
    if safety_breach and risk_level in ("LOW", "SAFE"):
        parts.append(
            f"Replenishment warning: projected stock drops below safety stock "
            f"({safety_stock:.1f} units) on {safety_breach_date}."
        )

    return {
        "usable_stock": usable_stock,
        "daily_demand": round(daily_demand, 2),
        "basic_days_of_supply": basic_days_of_supply,
        "safety_stock": safety_stock,
        "safety_stock_available": safety_stock is not None,
        "safety_stock_breach": safety_breach,
        "safety_stock_breach_date": safety_breach_date,
        "predicted_stockout_date": predicted_stockout_date,
        "days_remaining": days_remaining,
        "projected_end_stock": round(projected_end_stock, 2),
        "min_projected_stock": round(min_projected, 2),
        "incoming_deliveries": future_deliveries,
        "overdue_deliveries": overdue_deliveries,
        "expired_units_in_horizon": round(expired_units_in_horizon, 2),
        "risk_level": risk_level,
        "risk_label": RISK_LABELS[risk_level],
        "needs_replenishment": needs_replenishment,
        "explanation": " ".join(parts),
    }
