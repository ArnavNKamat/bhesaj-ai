"""Module C: Medicine Expiry Intelligence.

Analyzes batch-level expiry risk and potential wastage for a facility/medicine
pair by simulating FEFO consumption across all active batches together using
the demand forecast from Module A.

All calculations are read-only; no physical inventory is transferred or discarded.
"""

from datetime import date

DEFAULT_EXPIRY_THRESHOLDS = {
    "critical": 7,
    "high": 15,
    "warning": 30,
    "upcoming": 60,
}

EXPIRY_RISK_LABELS = {
    "EXPIRED": "Expired",
    "CRITICAL": "Critical",
    "HIGH": "High",
    "WARNING": "Warning",
    "UPCOMING": "Upcoming",
    "SAFE": "Safe",
    "INSUFFICIENT_DATA": "Insufficient data",
}

EXPIRY_RISK_ORDER = {
    "EXPIRED": 0,
    "CRITICAL": 1,
    "HIGH": 2,
    "WARNING": 3,
    "UPCOMING": 4,
    "INSUFFICIENT_DATA": 5,
    "SAFE": 6,
}


def classify_expiry_days(days_until_expiry, thresholds=None):
    """Base date-only expiry tier before checking demand sufficiency."""
    thresholds = thresholds or DEFAULT_EXPIRY_THRESHOLDS
    if days_until_expiry < 0:
        return "EXPIRED"
    if days_until_expiry <= thresholds["critical"]:
        return "CRITICAL"
    if days_until_expiry <= thresholds["high"]:
        return "HIGH"
    if days_until_expiry <= thresholds["warning"]:
        return "WARNING"
    if days_until_expiry <= thresholds["upcoming"]:
        return "UPCOMING"
    return "SAFE"


def _build_recommendations(risk, wastage, daily_demand, has_data):
    """Generate practical, non-destructive recommendations from computed results."""
    recs = []
    if risk == "EXPIRED":
        recs.append("Quarantine expired stock immediately and follow disposal protocol.")
        recs.append("Exclude from dispensing and verify physical removal via stock adjustment.")
        return recs
    if not has_data:
        recs.append("Record at least 1 complete 7-day period of consumption to estimate wastage.")
        if risk in ("CRITICAL", "HIGH", "WARNING"):
            recs.append("Review batch expiry date manually and prioritize FEFO usage.")
        return recs

    if risk in ("CRITICAL", "HIGH"):
        recs.append("Prioritize FEFO usage immediately for this batch.")
    elif risk in ("WARNING", "UPCOMING"):
        recs.append("Monitor stock rotation and maintain strict FEFO dispensing.")

    if wastage is not None and wastage >= 1:
        recs.append("Investigate excess inventory relative to demand.")
        recs.append("Avoid additional procurement while usable stock exceeds near-term demand.")
        recs.append("Consider authorized redistribution in a future workflow.")
    elif daily_demand == 0:
        recs.append("Forecast demand is 0; review whether stock is still needed at this facility.")
    else:
        recs.append("Maintain standard FEFO rotation; projected demand covers remaining units.")
    return recs


def analyze_expiry_for_pair(batches, forecast, today=None, facility_name=None,
                            medicine_name=None, thresholds=None):
    """Simulate FEFO consumption across all batches of one facility and medicine.

    Args:
        batches: iterable of batch dicts/Rows with id, batch_number, quantity_remaining,
                 expiry_date, facility_id, medicine_id (and optional names/unit).
        forecast: forecast dict from intelligence.forecasting.
    Returns:
        list of batch expiry analysis dicts (expired first, then earliest expiry).
    """
    today = today or date.today()
    thresholds = thresholds or DEFAULT_EXPIRY_THRESHOLDS
    has_data = bool(forecast.get("has_sufficient_data"))
    daily_demand = float(forecast.get("daily_demand_exact") or 0.0)

    active = []
    expired = []
    for b in batches:
        qty = b["quantity_remaining"]
        if qty is None or qty <= 0:
            continue
        exp_date = date.fromisoformat(b["expiry_date"])
        days_left = (exp_date - today).days
        item = {
            "batch_id": b["id"],
            "batch_number": b["batch_number"],
            "facility_id": b["facility_id"],
            "medicine_id": b["medicine_id"],
            "facility_name": facility_name or b.get("facility_name", ""),
            "medicine_name": medicine_name or b.get("medicine_name", ""),
            "quantity_remaining": int(qty),
            "expiry_date": b["expiry_date"],
            "days_until_expiry": days_left,
        }
        if days_left < 0:
            expired.append(item)
        else:
            active.append((exp_date, b["id"], item))

    expired.sort(key=lambda item: (item["days_until_expiry"], item["batch_id"]))
    active.sort(key=lambda tup: (tup[0], tup[1]))

    results = []

    for item in expired:
        qty = item["quantity_remaining"]
        days_ago = -item["days_until_expiry"]
        recs = _build_recommendations("EXPIRED", qty, daily_demand, has_data)
        results.append({
            **item,
            "expiry_risk": "EXPIRED",
            "expiry_risk_label": EXPIRY_RISK_LABELS["EXPIRED"],
            "estimated_consumable": 0,
            "estimated_wastage": qty,
            "recommendations": recs,
            "explanation": (
                f"Batch {item['batch_number']} expired {days_ago} day(s) ago "
                f"({item['expiry_date']}) with {qty} remaining units."
            ),
        })

    # FEFO cursor tracks days of forecast demand already consumed by earlier batches.
    cursor_days = 0.0
    for exp_date, _, item in active:
        qty = item["quantity_remaining"]
        days_left = item["days_until_expiry"]
        date_tier = classify_expiry_days(days_left, thresholds=thresholds)

        if not has_data:
            risk = date_tier if days_left <= thresholds["upcoming"] else "INSUFFICIENT_DATA"
            recs = _build_recommendations(risk, None, daily_demand, has_data=False)
            results.append({
                **item,
                "expiry_risk": risk,
                "expiry_risk_label": EXPIRY_RISK_LABELS[risk],
                "estimated_consumable": None,
                "estimated_wastage": None,
                "recommendations": recs,
                "explanation": (
                    f"Batch {item['batch_number']} expires in {days_left} day(s) "
                    f"({item['expiry_date']}) with {qty} units remaining, but historical "
                    "consumption data is insufficient to estimate wastage."
                ),
            })
            continue

        if daily_demand <= 0:
            wastage = float(qty)
            consumable = 0.0
            # Never mark as SAFE when forecast demand is zero.
            risk = date_tier if days_left <= thresholds["warning"] else "WARNING"
            recs = _build_recommendations(risk, wastage, daily_demand, has_data=True)
            results.append({
                **item,
                "expiry_risk": risk,
                "expiry_risk_label": EXPIRY_RISK_LABELS[risk],
                "estimated_consumable": 0,
                "estimated_wastage": int(round(wastage)),
                "recommendations": recs,
                "explanation": (
                    f"Batch {item['batch_number']} ({qty} units, expires {item['expiry_date']}) "
                    "has 0.00 forecast daily demand, so all remaining units are at risk of "
                    "expiring unused."
                ),
            })
            continue

        usable_days = max(0.0, float(days_left) - cursor_days)
        consumable = min(float(qty), usable_days * daily_demand)
        wastage = max(0.0, float(qty) - consumable)
        cursor_days += consumable / daily_demand

        wastage_rounded = int(round(wastage))
        consumable_rounded = int(round(consumable))

        # Do not classify >60d batches as SAFE if demand is insufficient to consume them.
        if date_tier == "SAFE" and wastage_rounded >= 1:
            risk = "WARNING"
        else:
            risk = date_tier

        recs = _build_recommendations(risk, wastage_rounded, daily_demand, has_data=True)
        if wastage_rounded >= 1:
            explanation = (
                f"Batch {item['batch_number']} ({qty} units, expires {item['expiry_date']} in "
                f"{days_left} day(s)) may expire with approximately {wastage_rounded} units "
                f"remaining under FEFO at {daily_demand:.2f} units/day."
            )
        else:
            explanation = (
                f"Batch {item['batch_number']} ({qty} units, expires {item['expiry_date']} in "
                f"{days_left} day(s)) is projected to be fully consumed under FEFO at "
                f"{daily_demand:.2f} units/day."
            )

        results.append({
            **item,
            "expiry_risk": risk,
            "expiry_risk_label": EXPIRY_RISK_LABELS[risk],
            "estimated_consumable": consumable_rounded,
            "estimated_wastage": wastage_rounded,
            "recommendations": recs,
            "explanation": explanation,
        })

    return results
