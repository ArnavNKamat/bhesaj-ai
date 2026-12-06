"""Module A: Transparent Medicine Demand Forecasting (Weighted Moving Average).

Uses the three most recent complete 7-day periods ending yesterday (today - 1 day)
with weights 1 (oldest), 2 (middle), and 3 (most recent):

    Weighted Weekly Demand = (1 * D1 + 2 * D2 + 3 * D3) / (1 + 2 + 3)
    Daily Demand           = Weighted Weekly Demand / 7
    Monthly Demand (30d)   = Daily Demand * 30

Missing consumption dates are never silently filled with 0 unless explicit 0-unit
observations were supplied in the input mapping.
"""

import math
from datetime import date, timedelta

WEIGHTS_THREE_WEEKS = (1, 2, 3)
DAYS_PER_WEEK = 7
DAYS_PER_MONTH = 30
METHOD_NAME = "Weighted Moving Average (1:2:3 over 3 complete 7-day periods)"

CONFIDENCE_LABELS = {
    "high": "High (3 complete weeks)",
    "medium": "Medium (2 complete weeks)",
    "low": "Low (1 complete week)",
    "insufficient": "Insufficient data",
}


def load_daily_consumption_map(db, today, facility_id=None, lookback_days=35):
    """Fetch aggregated daily consumption keyed by (facility_id, medicine_id) -> {date: qty}.

    Runs a single query across the requested scope to avoid repeated per-item DB calls.
    """
    since = (today - timedelta(days=lookback_days)).isoformat()
    rows = db.execute(
        """
        SELECT facility_id, medicine_id, consumption_date, SUM(quantity) AS total_qty
        FROM consumption
        WHERE consumption_date >= ?
          AND consumption_date <= ?
          AND (? IS NULL OR facility_id = ?)
        GROUP BY facility_id, medicine_id, consumption_date
        ORDER BY consumption_date ASC
        """,
        (since, today.isoformat(), facility_id, facility_id),
    ).fetchall()

    grouped = {}
    for row in rows:
        key = (row["facility_id"], row["medicine_id"])
        day_date = date.fromisoformat(row["consumption_date"])
        grouped.setdefault(key, {})[day_date] = row["total_qty"]
    return grouped


def _sample_stdev(values):
    """Sample standard deviation of daily values (returns 0.0 when constant)."""
    n = len(values)
    if n < 2:
        return None
    mean = sum(values) / n
    variance = sum((x - mean) ** 2 for x in values) / (n - 1)
    return math.sqrt(variance)


def _build_windows(records_to_anchor, anchor_end):
    """Build 3 consecutive 7-day windows ending on anchor_end."""
    windows = []
    for idx, label in enumerate(("Week 1 (oldest)", "Week 2 (middle)", "Week 3 (recent)")):
        days_back_end = (2 - idx) * DAYS_PER_WEEK
        end_day = anchor_end - timedelta(days=days_back_end)
        start_day = end_day - timedelta(days=DAYS_PER_WEEK - 1)
        recorded_days = [
            records_to_anchor[start_day + timedelta(days=offset)]
            for offset in range(DAYS_PER_WEEK)
            if (start_day + timedelta(days=offset)) in records_to_anchor
        ]
        is_complete = len(recorded_days) == DAYS_PER_WEEK
        windows.append({
            "label": label,
            "start": start_day.isoformat(),
            "end": end_day.isoformat(),
            "days_recorded": len(recorded_days),
            "is_complete": is_complete,
            "total": sum(recorded_days) if is_complete else None,
            "observed_partial_total": sum(recorded_days),
        })
    return windows


def _trailing_complete(windows):
    complete = []
    for w in reversed(windows):
        if w["is_complete"]:
            complete.insert(0, w)
        else:
            break
    return complete


def compute_forecast_from_daily_map(daily_map, today=None, facility_name=None,
                                    medicine_name=None):
    """Calculate a demand forecast from {date: quantity} observations.

    Uses complete 7-day periods ending yesterday (today - 1). If yesterday has
    not been logged yet (latest observation within 2 days of yesterday) and
    anchoring at that latest observation yields complete 7-day periods, uses
    those complete periods without treating unlogged days as zero.
    """
    today = today or date.today()
    yesterday = today - timedelta(days=1)

    all_records = {d: q for d, q in daily_map.items() if d <= today}
    records_to_yesterday = {d: q for d, q in daily_map.items() if d <= yesterday}

    windows = _build_windows(records_to_yesterday, yesterday)
    complete_weeks = _trailing_complete(windows)

    if not complete_weeks and records_to_yesterday:
        latest_obs = max(records_to_yesterday)
        if 0 < (yesterday - latest_obs).days <= 2:
            alt_windows = _build_windows(records_to_yesterday, latest_obs)
            alt_complete = _trailing_complete(alt_windows)
            if alt_complete:
                windows = alt_windows
                complete_weeks = alt_complete

    total_recorded_days = len(all_records)
    total_recorded_units = sum(all_records.values()) if all_records else 0
    window_observations = [
        records_to_yesterday[d]
        for w in complete_weeks
        for d in (
            date.fromisoformat(w["start"]) + timedelta(days=off)
            for off in range(DAYS_PER_WEEK)
        )
    ]

    if len(complete_weeks) == 3:
        weights = WEIGHTS_THREE_WEEKS
        confidence = "high"
    elif len(complete_weeks) == 2:
        weights = (1, 2)
        confidence = "medium"
    elif len(complete_weeks) == 1:
        weights = (1,)
        confidence = "low"
    else:
        weights = ()
        confidence = "insufficient"

    has_sufficient_data = len(complete_weeks) >= 1

    if has_sufficient_data:
        weighted_weekly = sum(w["total"] * wt for w, wt in zip(complete_weeks, weights)) / sum(
            weights
        )
        daily_demand = weighted_weekly / DAYS_PER_WEEK
        monthly_demand = daily_demand * DAYS_PER_MONTH
        daily_stdev = _sample_stdev(window_observations)
        period_start = complete_weeks[0]["start"]
        period_end = complete_weeks[-1]["end"]
    else:
        weighted_weekly = 0.0
        daily_demand = 0.0
        monthly_demand = 0.0
        daily_stdev = None
        period_start = min(all_records).isoformat() if all_records else None
        period_end = max(all_records).isoformat() if all_records else None

    subject = (
        f"{medicine_name} at {facility_name}"
        if medicine_name and facility_name
        else "This facility and medicine"
    )
    if confidence == "high":
        w_totals = ", ".join(f"{w['total']}" for w in complete_weeks)
        explanation = (
            f"{subject} has 3 complete 7-day periods ({period_start} to {period_end}) "
            f"with weekly totals [{w_totals}], giving a weighted weekly demand of "
            f"{weighted_weekly:.2f} units ({daily_demand:.2f} units/day)."
        )
    elif confidence in ("medium", "low"):
        explanation = (
            f"{subject} has {len(complete_weeks)} complete 7-day period(s) "
            f"({period_start} to {period_end}), yielding {weighted_weekly:.2f} units/week "
            f"({daily_demand:.2f} units/day). Confidence is {confidence} because fewer than "
            "3 complete weeks were available."
        )
    elif total_recorded_days > 0:
        explanation = (
            f"{subject} has {total_recorded_days} recorded consumption day(s) "
            f"({total_recorded_units} total units), which is insufficient because there is no "
            "complete 7-day period. Missing days are not assumed to be zero."
        )
    else:
        explanation = (
            f"{subject} has no recorded consumption history, so demand cannot be forecasted."
        )

    return {
        "method": METHOD_NAME,
        "confidence": confidence,
        "confidence_label": CONFIDENCE_LABELS[confidence],
        "has_sufficient_data": has_sufficient_data,
        "complete_weeks_used": len(complete_weeks),
        "weights_used": list(weights),
        "weeks": windows,
        "daily_demand": round(daily_demand, 2),
        "daily_demand_exact": daily_demand,
        "weekly_demand": round(weighted_weekly, 2),
        "monthly_demand": round(monthly_demand, 2),
        "daily_stdev": round(daily_stdev, 2) if daily_stdev is not None else None,
        "daily_stdev_exact": daily_stdev,
        "period_start": period_start,
        "period_end": period_end,
        "recorded_days": total_recorded_days,
        "recorded_units": total_recorded_units,
        "explanation": explanation,
    }


def forecast_for_pair(db, facility_id, medicine_id, today=None):
    """Convenience helper to compute forecast for a single (facility, medicine) pair."""
    today = today or date.today()
    daily_map = load_daily_consumption_map(db, today, facility_id=facility_id)
    return compute_forecast_from_daily_map(
        daily_map.get((facility_id, medicine_id), {}), today=today
    )
