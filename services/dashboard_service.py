"""Builds the KPIs, chart datasets, facility comparisons, and alerts for the dashboard."""

from datetime import date, timedelta

from intelligence.forecasting import (
    compute_forecast_from_daily_map,
    load_daily_consumption_map,
)
from intelligence.stockout import calculate_safety_stock, predict_stockout
from models import delivery as delivery_model
from models import facility as facility_model
from models import inventory as inventory_model
from models import medicine as medicine_model
from models import medicine_request as medicine_request_model
from models import preferences as preferences_model
from models import transaction as transaction_model
from models.user import ROLE_FACILITY_MANAGER
from services.analytics_service import build_intelligence_report
from services.operating_hours import evaluate_facility_hours, resolve_effective_time
from services.validation import FACILITY_TYPES

CRITICAL_RATIO = 0.5


def _user_field(user, key, default=None):
    """Safely read a field from either a dict or sqlite3.Row."""
    if user is None:
        return default
    if hasattr(user, "keys"):
        try:
            if key in user.keys():
                return user[key]
            return default
        except TypeError:
            pass
    if isinstance(user, dict):
        return user.get(key, default)
    try:
        return user[key]
    except (KeyError, IndexError, TypeError):
        return default


def scope_facility_id(user):
    """Facility managers only see their own facility; other roles see the network."""
    return (
        _user_field(user, "facility_id")
        if _user_field(user, "role") == ROLE_FACILITY_MANAGER
        else None
    )


def stock_level(units, threshold):
    """Classify stock as 'ok', 'low' or 'critical' (threshold 0 never alerts)."""
    if threshold <= 0 or units >= threshold:
        return "ok"
    return "critical" if units < threshold * CRITICAL_RATIO else "low"


def find_redistribution_opportunities(report, stock_rows):
    """Identify read-only surplus vs shortage matching opportunities across facilities.

    Never creates transfers automatically; purely surfaces candidate matches for review.
    """
    stock_by_pair = {(r["facility_id"], r["medicine_id"]): dict(r) for r in stock_rows}
    demand_by_pair = {
        (f["facility_id"], f["medicine_id"]): f
        for f in report["forecasts"]
    }

    shortages_by_med = {}
    surpluses_by_med = {}

    for so in report["stockouts"]:
        med_id = so["medicine_id"]
        fac_id = so["facility_id"]
        pair_stock = stock_by_pair.get((fac_id, med_id), {})
        threshold = pair_stock.get("low_stock_threshold", 0)
        units = so["usable_stock"]

        if so["risk_level"] in ("CRITICAL", "HIGH", "MEDIUM"):
            shortages_by_med.setdefault(med_id, []).append({
                "facility_id": fac_id,
                "facility_name": so["facility_name"],
                "medicine_name": so["medicine_name"],
                "unit": so["unit"],
                "units": units,
                "days_remaining": so["days_remaining"],
                "risk_level": so["risk_level"],
                "needed_units": max(threshold - units, round(so["daily_demand"] * 14)),
            })
        elif so["risk_level"] == "SAFE" and not so["safety_stock_breach"]:
            fc = demand_by_pair.get((fac_id, med_id), {})
            monthly = fc.get("monthly_demand", 0.0)
            reserve = max(threshold * 1.5, monthly * 1.2)
            excess = int(units - reserve)
            if excess >= 20:
                surpluses_by_med.setdefault(med_id, []).append({
                    "facility_id": fac_id,
                    "facility_name": so["facility_name"],
                    "units": units,
                    "excess_units": excess,
                })

    opportunities = []
    for med_id, shortages in shortages_by_med.items():
        surpluses = sorted(
            surpluses_by_med.get(med_id, []),
            key=lambda item: item["excess_units"],
            reverse=True,
        )
        if not surpluses:
            continue
        top_surplus = surpluses[0]
        for shortage in shortages:
            if shortage["facility_id"] == top_surplus["facility_id"]:
                continue
            suggested = min(shortage["needed_units"], top_surplus["excess_units"])
            if suggested <= 0:
                continue
            opportunities.append({
                "medicine_id": med_id,
                "medicine_name": shortage["medicine_name"],
                "unit": shortage["unit"],
                "shortage_facility_id": shortage["facility_id"],
                "shortage_facility": shortage["facility_name"],
                "shortage_units": shortage["units"],
                "shortage_days": shortage["days_remaining"],
                "risk_level": shortage["risk_level"],
                "surplus_facility_id": top_surplus["facility_id"],
                "surplus_facility": top_surplus["facility_name"],
                "surplus_units": top_surplus["units"],
                "surplus_excess": top_surplus["excess_units"],
                "suggested_quantity": suggested,
            })

    risk_rank = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2}
    opportunities.sort(key=lambda o: (risk_rank.get(o["risk_level"], 9), o["shortage_days"] or 0))
    return opportunities


def build_facility_comparison(
    db, active_facilities, stock_rows, report, upcoming_deliveries, now=None
):
    """Aggregate health, stockout alerts, expiry alerts, deliveries, and real-time hours."""
    effective_now = resolve_effective_time(now=now)
    all_meds = medicine_model.list_medicines(db, active_only=True)
    stocked_med_ids = {f["id"]: set() for f in active_facilities}
    by_fac = {}
    for f in active_facilities:
        hours = evaluate_facility_hours(f, effective_now)
        by_fac[f["id"]] = {
            "facility_id": f["id"],
            "code": f["code"],
            "name": f["name"],
            "town": f["town"] or f["district"],
            "district": f["district"],
            "address": f.get("address") or "",
            "phone": f.get("phone") or "",
            "email": f.get("email") or "",
            "image_url": f.get("image_url") or "",
            "facility_type": f["facility_type"],
            "facility_type_label": FACILITY_TYPES.get(f["facility_type"], f["facility_type"]),
            "is_pharmacy": f["facility_type"] == "pharmacy",
            "is_24_hours": hours["is_24_hours"],
            "open_hour": hours["open_hour"],
            "close_hour": hours["close_hour"],
            "is_open": hours["is_open"],
            "open_status": hours["open_status"],
            "open_status_label": hours["open_status_label"],
            "hours_display": hours["hours_display"],
            "next_open_at": hours["next_open_at"],
            "next_open_label": hours["next_open_label"],
            "latitude": f.get("latitude"),
            "longitude": f.get("longitude"),
            "medicines_stocked": 0,
            "stocked_medicines": [],
            "low_stock_medicines": [],
            "missing_medicines": [],
            "healthy_items": 0,
            "total_units": 0,
            "low_stock_items": 0,
            "critical_alerts": 0,
            "high_alerts": 0,
            "expiry_alerts": 0,
            "incoming_deliveries": 0,
        }

    for r in stock_rows:
        entry = by_fac.get(r["facility_id"])
        if not entry:
            continue
        lvl = stock_level(r["units"], r["low_stock_threshold"])
        if r["units"] > 0:
            entry["medicines_stocked"] += 1
            stocked_med_ids[r["facility_id"]].add(r["medicine_id"])
            entry["stocked_medicines"].append({
                "medicine_id": r["medicine_id"],
                "medicine_code": r["medicine_code"],
                "medicine_name": r["medicine_name"],
                "unit": r["unit"],
                "units": int(r["units"]),
                "threshold": int(r["low_stock_threshold"]),
                "level": lvl,
                "next_expiry": r["next_expiry"],
            })
        entry["total_units"] += r["units"]
        if lvl == "ok" and r["units"] > 0:
            entry["healthy_items"] += 1
        elif lvl != "ok":
            entry["low_stock_items"] += 1
            if r["units"] > 0:
                entry["low_stock_medicines"].append({
                    "medicine_id": r["medicine_id"],
                    "medicine_name": r["medicine_name"],
                    "unit": r["unit"],
                    "units": int(r["units"]),
                    "threshold": int(r["low_stock_threshold"]),
                })

    for so in report["stockouts"]:
        entry = by_fac.get(so["facility_id"])
        if not entry:
            continue
        if so["risk_level"] == "CRITICAL":
            entry["critical_alerts"] += 1
        elif so["risk_level"] == "HIGH":
            entry["high_alerts"] += 1

    for ex in report["expiries"]:
        entry = by_fac.get(ex["facility_id"])
        if entry and ex["days_until_expiry"] <= 30:
            entry["expiry_alerts"] += 1

    # Count all incoming deliveries per facility directly from DB for accuracy.
    deliv_counts = db.execute(
        "SELECT facility_id, COUNT(*) AS cnt FROM deliveries"
        " WHERE status IN (?, ?, ?) GROUP BY facility_id",
        delivery_model.INCOMING_STATUSES,
    ).fetchall()
    for row in deliv_counts:
        entry = by_fac.get(row["facility_id"])
        if entry:
            entry["incoming_deliveries"] = row["cnt"]

    rows = []
    for entry in by_fac.values():
        present = stocked_med_ids[entry["facility_id"]]
        entry["missing_medicines"] = [m["name"] for m in all_meds if m["id"] not in present]
        if entry["critical_alerts"] > 0:
            entry["health_status"] = "critical"
            entry["health_label"] = "Critical"
        elif entry["high_alerts"] > 0 or entry["expiry_alerts"] > 0 or entry["low_stock_items"] > 0:
            entry["health_status"] = "warning"
            entry["health_label"] = "Attention"
        else:
            entry["health_status"] = "healthy"
            entry["health_label"] = "Healthy"
        rows.append(entry)

    rows.sort(key=lambda r: (-r["critical_alerts"], -r["high_alerts"], -r["expiry_alerts"], r["name"]))
    return rows


def build_recent_alerts(report, all_deliveries, opportunities, prefs=None):
    """Synthesize prioritized operational alerts from real intelligence and delivery data."""
    prefs = prefs if prefs is not None else preferences_model.default_preferences()
    allow_critical_so = bool(prefs.get("notify_critical_stockout", True))
    allow_high_so = bool(prefs.get("notify_high_stockout", True))
    allow_expiry = bool(prefs.get("notify_expiry_warning", True))
    allow_delayed = bool(prefs.get("notify_delayed_delivery", True))
    allow_redist = bool(prefs.get("notify_redistribution", True))
    allow_procurement = bool(prefs.get("notify_procurement", True))

    alerts = []

    for so in report["stockouts"]:
        if so["risk_level"] == "CRITICAL":
            if allow_critical_so:
                alerts.append({
                    "severity": "critical",
                    "category": "Stockout risk",
                    "title": f"{so['medicine_name']} · {so['facility_name']}",
                    "detail": so["explanation"],
                    "href": "/analytics/stockout",
                })
        elif so["risk_level"] == "HIGH":
            if allow_high_so:
                alerts.append({
                    "severity": "warning",
                    "category": "Stockout risk",
                    "title": f"{so['medicine_name']} · {so['facility_name']}",
                    "detail": so["explanation"],
                    "href": "/analytics/stockout",
                })
        elif so["safety_stock_breach"]:
            if allow_high_so:
                alerts.append({
                    "severity": "warning",
                    "category": "Safety stock breach",
                    "title": f"{so['medicine_name']} · {so['facility_name']}",
                    "detail": f"Projected stock drops below safety stock ({so['safety_stock']:.1f} units).",
                    "href": "/analytics/stockout",
                })

    if allow_expiry:
        for ex in report["expiries"]:
            if ex["expiry_risk"] in ("EXPIRED", "CRITICAL", "HIGH"):
                alerts.append({
                    "severity": "critical" if ex["expiry_risk"] in ("EXPIRED", "CRITICAL") else "warning",
                    "category": "Expiry risk",
                    "title": f"{ex['medicine_name']} ({ex['batch_number']}) · {ex['facility_name']}",
                    "detail": ex["explanation"],
                    "href": f"/inventory/batches/{ex['batch_id']}",
                })

    if allow_delayed:
        for d in all_deliveries:
            if d["status"] == "delayed":
                alerts.append({
                    "severity": "warning",
                    "category": "Delayed delivery",
                    "title": f"{d['medicine_name']} · {d['facility_name']}",
                    "detail": f"{d['quantity']} {d['unit']}s from {d['supplier_name']} (expected {d['expected_date']}).",
                    "href": f"/inventory/deliveries/{d['id']}",
                })

    if allow_redist:
        for opp in opportunities[:3]:
            alerts.append({
                "severity": "info",
                "category": "Redistribution match",
                "title": f"{opp['medicine_name']}: {opp['surplus_facility']} -> {opp['shortage_facility']}",
                "detail": f"Up to {opp['suggested_quantity']} {opp['unit']}s available from surplus.",
                "href": "/redistribution/",
            })

    if allow_procurement:
        replenish_items = [so for so in report["stockouts"] if so.get("needs_replenishment")]
        if replenish_items:
            alerts.append({
                "severity": "info",
                "category": "Procurement update",
                "title": f"{len(replenish_items)} item(s) require replenishment planning",
                "detail": "Projected inventory drops below critical/high stockout or safety-stock thresholds.",
                "href": "/procurement/",
            })

    sev_rank = {"critical": 0, "warning": 1, "info": 2}
    alerts.sort(key=lambda a: sev_rank.get(a["severity"], 9))
    return alerts[:12]


def build_ai_briefing(report, low_stock, all_incoming, opportunities, scope_label, today_text):
    """Build a deterministic, Python-grounded executive briefing for the decision workspace."""
    kpis = report["kpis"]
    critical_stockouts = kpis["critical_stockout_count"]
    high_stockouts = kpis["high_stockout_count"]
    expiring_30d = kpis["batches_nearing_expiry"]
    wastage_units = kpis["estimated_wastage_units"]
    delayed_list = [d for d in all_incoming if d["status"] == "delayed"]
    delayed_deliveries = len(delayed_list)
    redistribution_matches = len(opportunities)

    expired_or_crit_exp = [
        ex for ex in report["expiries"] if ex["expiry_risk"] in ("EXPIRED", "CRITICAL")
    ]

    if critical_stockouts > 0 or expired_or_crit_exp:
        severity = "critical"
    elif high_stockouts > 0 or expiring_30d > 0 or wastage_units > 0 or delayed_deliveries > 0 or low_stock:
        severity = "warning"
    else:
        severity = "healthy"

    top_crit = next((so for so in report["stockouts"] if so["risk_level"] == "CRITICAL"), None)
    top_high = next((so for so in report["stockouts"] if so["risk_level"] == "HIGH"), None)
    top_exp = next(
        (ex for ex in report["expiries"] if (ex.get("estimated_wastage") or 0) > 0),
        report["expiries"][0] if report["expiries"] else None,
    )
    top_opp = opportunities[0] if opportunities else None

    if critical_stockouts > 0:
        headline = f"Immediate stockout risk on {critical_stockouts} critical item(s) in {scope_label}"
    elif expired_or_crit_exp:
        headline = f"Urgent expiry exposure across {len(expired_or_crit_exp)} batch(es) in {scope_label}"
    elif high_stockouts > 0 or delayed_deliveries > 0:
        headline = f"Elevated supply pressure: {high_stockouts} high-risk item(s) and {delayed_deliveries} delayed shipment(s)"
    elif expiring_30d > 0 or wastage_units > 0:
        headline = f"FEFO expiry review needed for {expiring_30d} batch(es) within 30 days"
    else:
        headline = f"Supply operations are stable across {scope_label}"

    happened_parts = []
    if critical_stockouts or high_stockouts:
        happened_parts.append(
            f"{critical_stockouts} critical and {high_stockouts} high-risk stockout projection(s) detected"
        )
    else:
        happened_parts.append("No critical or high-risk stockouts projected in the current horizon")

    if top_crit is not None:
        days_txt = f"{top_crit['days_remaining']} day(s)" if top_crit["days_remaining"] is not None else "immediate"
        happened_parts.append(
            f"(most urgent: {top_crit['medicine_name']} at {top_crit['facility_name']} with {days_txt} left)"
        )
    if expiring_30d > 0 or wastage_units > 0:
        happened_parts.append(
            f"{expiring_30d} batch(es) expire within 30 days with {wastage_units:,} projected wastage unit(s)"
        )
    if delayed_deliveries > 0:
        happened_parts.append(
            f"{delayed_deliveries} incoming delivery/deliveries are marked delayed"
        )
    what_happened = "; ".join(happened_parts) + "."

    if severity == "critical":
        why_parts = []
        if critical_stockouts > 0:
            why_parts.append(
                f"Essential medicine availability may run out within <=3 days on {critical_stockouts} item(s)"
            )
        if wastage_units > 0:
            why_parts.append(
                f"{wastage_units:,} unit(s) face unconsumed expiry under current FEFO consumption rates"
            )
        elif expired_or_crit_exp:
            why_parts.append(
                f"{len(expired_or_crit_exp)} batch(es) are expired or within the critical expiry threshold"
            )
        if delayed_deliveries > 0:
            why_parts.append("delayed shipments are excluded from projected stock until physically received")
        if not why_parts:
            why_parts.append("immediate stockout or expiry attention is required to protect clinical supply")
        why_it_matters = ", and ".join(why_parts).capitalize() + "."
    elif severity == "warning":
        why_it_matters = (
            f"{len(low_stock)} low-stock pair(s) and {expiring_30d} near-expiry batch(es) narrow buffer stock "
            f"against the 7-day replenishment lead time."
        )
    else:
        why_it_matters = (
            "Usable inventory comfortably covers forecasted Weighted Moving Average (1:2:3) demand "
            "above safety-stock buffers."
        )

    impact_parts = []
    if top_opp is not None:
        total_match_units = sum(o["suggested_quantity"] for o in opportunities[:3])
        impact_parts.append(
            f"Reviewing {redistribution_matches} surplus-to-shortage match(es) (starting with "
            f"{top_opp['suggested_quantity']} {top_opp['unit']}s of {top_opp['medicine_name']} from "
            f"{top_opp['surplus_facility']} to {top_opp['shortage_facility']}; up to {total_match_units:,} units across top 3) "
            "can bridge immediate shortages"
        )
    if wastage_units > 0 and top_exp is not None:
        impact_parts.append(
            f"enforcing strict FEFO on {top_exp['medicine_name']} ({top_exp['batch_number']}) "
            f"can mitigate up to {wastage_units:,} unit(s) of expiry wastage"
        )
    if delayed_deliveries > 0:
        delayed_units = sum(d["quantity"] for d in delayed_list)
        impact_parts.append(
            f"expediting {delayed_deliveries} delayed shipment(s) restores {delayed_units:,} expected unit(s) to usable stock"
        )
    if impact_parts:
        expected_impact = "; ".join(impact_parts).capitalize() + "."
    else:
        expected_impact = "Maintaining routine FEFO rotation keeps stockout and wastage exposure minimal."

    if critical_stockouts > 0:
        if top_opp is not None:
            recommended_next_action = (
                f"Review {top_crit['medicine_name']} at {top_crit['facility_name']} in Stockout Intelligence "
                f"and evaluate redistribution from {top_opp['surplus_facility']}."
            )
        else:
            recommended_next_action = (
                f"Prioritize emergency replenishment for {top_crit['medicine_name']} at "
                f"{top_crit['facility_name']} and verify incoming shipments."
            )
        action_label = "Review Stockout Intelligence"
        action_href = "/analytics/stockout"
    elif delayed_deliveries > 0:
        first_deliv = delayed_list[0]
        recommended_next_action = (
            f"Follow up on delayed {first_deliv['medicine_name']} delivery ({first_deliv['quantity']} "
            f"{first_deliv['unit']}s) from {first_deliv['supplier_name']}."
        )
        action_label = "Inspect Delayed Deliveries"
        action_href = f"/inventory/deliveries/{first_deliv['id']}"
    elif wastage_units > 0 and top_exp is not None:
        recommended_next_action = (
            f"Inspect batch {top_exp['batch_number']} ({top_exp['medicine_name']}) in Expiry Intelligence "
            "to prioritize FEFO dispensing or authorized transfer."
        )
        action_label = "Open Expiry Intelligence"
        action_href = "/analytics/expiry"
    elif high_stockouts > 0 and top_high is not None:
        recommended_next_action = (
            f"Plan replenishment for {top_high['medicine_name']} at {top_high['facility_name']} "
            f"({top_high['days_remaining']}d remaining)."
        )
        action_label = "Open Procurement Planning"
        action_href = "/procurement/"
    else:
        recommended_next_action = "Continue monitoring daily consumption and FEFO batch rotation."
        action_label = "Explore Analytics Overview"
        action_href = "/analytics/"

    return {
        "severity": severity,
        "headline": headline,
        "what_happened": what_happened,
        "why_it_matters": why_it_matters,
        "expected_impact": expected_impact,
        "recommended_next_action": recommended_next_action,
        "action_label": action_label,
        "action_href": action_href,
        "metrics": {
            "critical_stockouts": critical_stockouts,
            "high_stockouts": high_stockouts,
            "expiring_30d": expiring_30d,
            "wastage_units": wastage_units,
            "delayed_deliveries": delayed_deliveries,
            "redistribution_matches": redistribution_matches,
        },
        "scope_label": scope_label,
        "generated_for": today_text,
    }


def build_priority_actions(report, all_deliveries, opportunities, limit=5):
    """Build top 3-5 prioritized operational actions ranked by urgency."""
    candidates = []

    for so in report["stockouts"]:
        if so["risk_level"] in ("CRITICAL", "HIGH"):
            is_crit = so["risk_level"] == "CRITICAL"
            days_txt = f"{so['days_remaining']}d left" if so["days_remaining"] is not None else "Immediate"
            candidates.append({
                "_sev_rank": 0 if is_crit else 1,
                "_type_rank": 0,
                "_tie": so["days_remaining"] if so["days_remaining"] is not None else 0,
                "id": f"stockout-{so['facility_id']}-{so['medicine_id']}",
                "severity": "critical" if is_crit else "warning",
                "category": "Stockout Risk",
                "title": f"{so['medicine_name']} at {so['facility_name']}",
                "detail": (
                    f"{so['usable_stock']} usable {so['unit']}s remaining at "
                    f"{so['daily_demand']:.1f} {so['unit']}s/day (stockout {so['predicted_stockout_date']})."
                ),
                "metric": days_txt,
                "action_label": "Review stockout",
                "href": "/analytics/stockout",
            })

    for d in all_deliveries:
        if d["status"] == "delayed":
            candidates.append({
                "_sev_rank": 1,
                "_type_rank": 1,
                "_tie": 0,
                "id": f"delivery-{d['id']}",
                "severity": "warning",
                "category": "Delayed Shipment",
                "title": f"{d['medicine_name']} to {d['facility_name']}",
                "detail": f"Expected {d['expected_date']} from {d['supplier_name']}.",
                "metric": f"{d['quantity']} {d['unit']}s",
                "action_label": "Inspect delivery",
                "href": f"/inventory/deliveries/{d['id']}",
            })

    for ex in report["expiries"]:
        wastage = ex.get("estimated_wastage") or 0
        if wastage > 0 or ex["days_until_expiry"] <= 15:
            is_crit = ex["expiry_risk"] in ("EXPIRED", "CRITICAL")
            metric = (
                f"{wastage} units at risk"
                if wastage > 0
                else f"{ex['days_until_expiry']}d to expiry"
            )
            candidates.append({
                "_sev_rank": 0 if is_crit else 2,
                "_type_rank": 2,
                "_tie": ex["days_until_expiry"],
                "id": f"expiry-{ex['batch_id']}",
                "severity": "critical" if is_crit else "warning",
                "category": "Expiry Wastage",
                "title": f"{ex['medicine_name']} ({ex['batch_number']}) · {ex['facility_name']}",
                "detail": ex["explanation"],
                "metric": metric,
                "action_label": "View batch",
                "href": f"/inventory/batches/{ex['batch_id']}",
            })

    for opp in opportunities:
        candidates.append({
            "_sev_rank": 3,
            "_type_rank": 3,
            "_tie": opp["shortage_days"] if opp["shortage_days"] is not None else 0,
            "id": f"redist-{opp['medicine_id']}-{opp['surplus_facility_id']}-{opp['shortage_facility_id']}",
            "severity": "info",
            "category": "Redistribution",
            "title": f"{opp['medicine_name']}: {opp['surplus_facility']} -> {opp['shortage_facility']}",
            "detail": (
                f"Surplus {opp['surplus_units']} {opp['unit']}s can help cover "
                f"shortage ({opp['shortage_units']} {opp['unit']}s left)."
            ),
            "metric": f"Move {opp['suggested_quantity']} {opp['unit']}s",
            "action_label": "View matches",
            "href": "/redistribution/",
        })

    candidates.sort(key=lambda item: (item["_sev_rank"], item["_type_rank"], item["_tie"]))
    result = []
    for item in candidates[:limit]:
        item.pop("_sev_rank", None)
        item.pop("_type_rank", None)
        item.pop("_tie", None)
        result.append(item)
    return result


def build_network_activity(db, facility_id=None, limit=12):
    """Return up to 12 real inventory audit events serialized cleanly for UI & JSON."""
    rows = transaction_model.list_transactions(db, facility_id=facility_id, limit=limit)
    return [
        {
            "id": tx["id"],
            "transaction_type": tx["transaction_type"],
            "type_label": transaction_model.TRANSACTION_LABELS.get(
                tx["transaction_type"], tx["transaction_type"]
            ),
            "facility_name": tx["facility_name"],
            "medicine_name": tx["medicine_name"],
            "unit": tx["unit"],
            "batch_id": tx["batch_id"],
            "batch_number": tx["batch_number"],
            "quantity_change": tx["quantity_change"],
            "new_quantity": tx["new_quantity"],
            "actor_name": tx["actor_name"],
            "notes": tx["notes"] or "",
            "created_at": tx["created_at"],
            "href": f"/inventory/batches/{tx['batch_id']}",
        }
        for tx in rows
    ]


def get_medicine_consumption_series(db, medicine_id, facility_id=None, days_range=21, today=None):
    """Build real historical daily consumption + Module A forecast series for one medicine."""
    today = today or date.today()
    days_range = max(7, min(int(days_range), 60))
    yesterday = today - timedelta(days=1)

    consumption_map = load_daily_consumption_map(db, today, facility_id=facility_id, lookback_days=65)
    active_facilities = [
        r for r in facility_model.list_facilities(db, active_only=True)
        if facility_id is None or r["id"] == facility_id
    ]

    # Sum historical daily usage across facilities in scope, and sum each facility's Module A forecast.
    daily_totals = {}
    total_forecast_daily = 0.0
    single_safety_stock = None
    for fac in active_facilities:
        pair_map = consumption_map.get((fac["id"], medicine_id), {})
        for d, qty in pair_map.items():
            daily_totals[d] = daily_totals.get(d, 0) + qty
        fc = compute_forecast_from_daily_map(pair_map, today=today)
        if fc["has_sufficient_data"]:
            total_forecast_daily += fc["daily_demand_exact"]
            if facility_id is not None:
                single_safety_stock = calculate_safety_stock(fc.get("daily_stdev_exact"))

    hist_labels = []
    hist_values = []
    for offset in range(days_range - 1, -1, -1):
        d = yesterday - timedelta(days=offset)
        hist_labels.append(d.strftime("%d %b"))
        hist_values.append(daily_totals.get(d))

    # Project 7 future forecast days using the exact Module A daily rate.
    forecast_days = 7
    labels = list(hist_labels)
    historical_series = list(hist_values) + [None] * forecast_days
    forecast_series = [None] * (len(hist_labels) - 1)
    # Connect forecast cleanly from the last observed point if present, or start at today.
    last_hist = hist_values[-1] if hist_values[-1] is not None else round(total_forecast_daily, 2)
    forecast_series.append(last_hist)
    for f_off in range(forecast_days):
        fd = today + timedelta(days=f_off)
        labels.append(fd.strftime("%d %b"))
        forecast_series.append(round(total_forecast_daily, 2))

    med = medicine_model.get_medicine(db, medicine_id)
    return {
        "medicine_id": medicine_id,
        "medicine_name": med["name"] if med else "Unknown",
        "unit": med["unit"] if med else "unit",
        "forecast_daily": round(total_forecast_daily, 2),
        "safety_stock": single_safety_stock,
        "labels": labels,
        "historical": historical_series,
        "forecast": forecast_series,
    }


def get_dashboard_data(
    db, user, today=None, selected_facility_id=None, days_range=30, prefs=None, now=None
):
    """Collect everything the redesigned dashboard and Phase 1 tests expect."""
    prefs = prefs if prefs is not None else preferences_model.default_preferences()
    effective_now = resolve_effective_time(now=now)
    today = today or date.today()
    today_text = today.isoformat()
    forced_facility_id = scope_facility_id(user)
    facility_id = forced_facility_id if forced_facility_id is not None else selected_facility_id

    all_active_facilities = [dict(r) for r in facility_model.list_facilities(db, active_only=True)]
    scoped_facilities = [
        f for f in all_active_facilities if facility_id is None or f["id"] == facility_id
    ]
    all_medicines = [dict(r) for r in medicine_model.list_medicines(db, active_only=True)]

    total_facilities = len(scoped_facilities)
    total_medicines = len(all_medicines)

    stock_rows = [dict(r) for r in inventory_model.stock_summary(db, today_text, facility_id)]
    stock_by_pair = {(r["facility_id"], r["medicine_id"]): r for r in stock_rows}

    low_stock = []
    for row in stock_rows:
        level = stock_level(row["units"], row["low_stock_threshold"])
        if level != "ok":
            low_stock.append({**row, "level": level})
    low_stock.sort(key=lambda item: item["units"] / item["low_stock_threshold"])

    # Inventory health doughnut across all active facility x medicine slots in scope.
    health_counts = {"healthy": 0, "low": 0, "critical": 0, "no_stock": 0}
    for fac in scoped_facilities:
        for med in all_medicines:
            entry = stock_by_pair.get((fac["id"], med["id"]))
            units = entry["units"] if entry else 0
            if units <= 0:
                health_counts["no_stock"] += 1
            else:
                lvl = stock_level(units, med["low_stock_threshold"])
                if lvl == "critical":
                    health_counts["critical"] += 1
                elif lvl == "low":
                    health_counts["low"] += 1
                else:
                    health_counts["healthy"] += 1

    report = build_intelligence_report(db, facility_id=facility_id, today=today)
    upcoming_deliveries = [
        dict(r) for r in delivery_model.list_upcoming(db, facility_id, limit=10)
    ]
    all_incoming = [
        dict(r)
        for r in delivery_model.list_deliveries(
            db, facility_id=facility_id, status_filter="incoming", limit=200
        )
    ]

    if facility_id is None:
        pending_proposals = db.execute(
            "SELECT COUNT(*) FROM transfers WHERE status IN ('proposed', 'approved', 'in_transit')"
        ).fetchone()[0]
    else:
        pending_proposals = db.execute(
            "SELECT COUNT(*) FROM transfers WHERE status IN ('proposed', 'approved', 'in_transit')"
            " AND (from_facility_id = ? OR to_facility_id = ?)",
            (facility_id, facility_id),
        ).fetchone()[0]

    # Expiry chart buckets across active non-empty batches in scope.
    expiry_buckets = {
        "expired": 0,
        "within_7": 0,
        "within_15": 0,
        "within_30": 0,
        "within_60": 0,
        "safe": 0,
    }
    for ex in report["expiries"]:
        d_left = ex["days_until_expiry"]
        if d_left < 0:
            expiry_buckets["expired"] += 1
        elif d_left <= 7:
            expiry_buckets["within_7"] += 1
        elif d_left <= 15:
            expiry_buckets["within_15"] += 1
        elif d_left <= 30:
            expiry_buckets["within_30"] += 1
        elif d_left <= 60:
            expiry_buckets["within_60"] += 1
        else:
            expiry_buckets["safe"] += 1

    # Top stockout risks for horizontal bar chart (only items with finite days_remaining).
    stockout_bars = [
        {
            "label": f"{so['medicine_name']} ({so['facility_code']})",
            "facility_name": so["facility_name"],
            "medicine_name": so["medicine_name"],
            "days_remaining": so["days_remaining"],
            "risk_level": so["risk_level"],
        }
        for so in report["stockouts"]
        if so["days_remaining"] is not None
    ][:8]

    if forced_facility_id is not None:
        # Strict Facility Manager isolation: never compute or expose other-facility figures.
        opportunities = []
    elif facility_id is None:
        opportunities = find_redistribution_opportunities(report, stock_rows)
    else:
        net_report = build_intelligence_report(db, facility_id=None, today=today)
        net_stock = [dict(r) for r in inventory_model.stock_summary(db, today_text, None)]
        opportunities = [
            opp
            for opp in find_redistribution_opportunities(net_report, net_stock)
            if opp["shortage_facility_id"] == facility_id or opp["surplus_facility_id"] == facility_id
        ]
    facility_comparison = build_facility_comparison(
        db, scoped_facilities, stock_rows, report, all_incoming, now=effective_now
    )
    if forced_facility_id is not None:
        map_facilities = [
            f
            for f in all_active_facilities
            if f["id"] == forced_facility_id or f["facility_type"] == "pharmacy"
        ]
        map_stock_rows = [dict(r) for r in inventory_model.stock_summary(db, today_text, None)]
        map_report = build_intelligence_report(db, facility_id=None, today=today)
        map_incoming = [
            dict(r)
            for r in delivery_model.list_deliveries(
                db, facility_id=None, status_filter="incoming", limit=200
            )
        ]
        map_comparison = build_facility_comparison(
            db, map_facilities, map_stock_rows, map_report, map_incoming, now=effective_now
        )
    else:
        map_comparison = facility_comparison

    queued_requests_count = medicine_request_model.count_queued_requests(
        db, facility_id=facility_id, now=effective_now
    )
    pharmacies_count = sum(1 for fc in map_comparison if fc["is_pharmacy"])
    open_facilities_count = sum(1 for fc in map_comparison if fc["is_open"])
    open_pharmacies_count = sum(
        1 for fc in map_comparison if fc["is_pharmacy"] and fc["is_open"]
    )
    closed_facilities_count = sum(1 for fc in map_comparison if not fc["is_open"])
    map_markers = [
        {
            "id": fc["facility_id"],
            "code": fc["code"],
            "name": fc["name"],
            "town": fc["town"],
            "district": fc["district"],
            "address": fc["address"],
            "phone": fc["phone"],
            "email": fc["email"],
            "image_url": fc["image_url"],
            "facility_type": FACILITY_TYPES.get(fc["facility_type"], fc["facility_type"]),
            "facility_type_key": fc["facility_type"],
            "is_pharmacy": fc["is_pharmacy"],
            "is_24_hours": fc["is_24_hours"],
            "is_open": fc["is_open"],
            "open_status": fc["open_status"],
            "open_status_label": fc["open_status_label"],
            "hours_display": fc["hours_display"],
            "next_open_at": fc["next_open_at"],
            "next_open_label": fc["next_open_label"],
            "latitude": fc["latitude"],
            "longitude": fc["longitude"],
            "health_status": fc["health_status"],
            "health_label": fc["health_label"],
            "medicines_stocked": fc["medicines_stocked"],
            "missing_medicines": fc["missing_medicines"],
            "total_units": fc["total_units"],
            "critical_alerts": fc["critical_alerts"],
            "expiry_alerts": fc["expiry_alerts"],
            "incoming_deliveries": fc["incoming_deliveries"],
            "detail_url": f"/facilities/{fc['facility_id']}",
        }
        for fc in map_comparison
        if fc.get("latitude") is not None and fc.get("longitude") is not None
    ]
    recent_alerts = build_recent_alerts(report, all_incoming, opportunities, prefs=prefs)

    total_units = inventory_model.total_usable_units(db, today_text, facility_id)
    user_facility_name = _user_field(user, "facility_name")
    scope_name = (
        user_facility_name or (scoped_facilities[0]["name"] if scoped_facilities else "Assigned facility")
        if forced_facility_id is not None
        else (scoped_facilities[0]["name"] if facility_id and scoped_facilities else "All Goa facilities")
    )

    ai_briefing = build_ai_briefing(
        report, low_stock, all_incoming, opportunities, scope_name, today_text
    )
    priority_actions = build_priority_actions(report, all_incoming, opportunities, limit=5)
    network_activity = build_network_activity(db, facility_id=facility_id, limit=12)

    raw_widgets = prefs.get("widgets") if isinstance(prefs, dict) else None
    widgets = dict(preferences_model.DEFAULT_WIDGETS)
    if isinstance(raw_widgets, dict):
        for key in preferences_model.DEFAULT_WIDGETS:
            if key in raw_widgets:
                widgets[key] = bool(raw_widgets[key])

    default_med_id = all_medicines[0]["id"] if all_medicines else None
    default_series = (
        get_medicine_consumption_series(
            db, default_med_id, facility_id=facility_id, days_range=days_range, today=today
        )
        if default_med_id
        else None
    )

    return {
        "scope_label": scope_name,
        "selected_facility_id": facility_id,
        "facilities_filter": [] if forced_facility_id is not None else all_active_facilities,
        "medicines_list": all_medicines,
        "days_range": days_range,
        "total_facilities": total_facilities,
        "total_medicines": total_medicines,
        "total_units": total_units,
        "low_stock": low_stock,
        "upcoming_deliveries": upcoming_deliveries,
        "today": today_text,
        "effective_time": effective_now.strftime("%H:%M"),
        "effective_hour": effective_now.hour,
        "kpis": {
            "total_facilities": total_facilities,
            "pharmacies_count": pharmacies_count,
            "open_facilities_count": open_facilities_count,
            "open_pharmacies_count": open_pharmacies_count,
            "closed_facilities_count": closed_facilities_count,
            "queued_requests_count": queued_requests_count,
            "total_medicines": total_medicines,
            "total_units": total_units,
            "critical_stockout_alerts": report["kpis"]["critical_stockout_count"],
            "high_risk_medicines": report["kpis"]["high_stockout_count"],
            "batches_nearing_expiry": report["kpis"]["batches_nearing_expiry"],
            "estimated_expiry_wastage": report["kpis"]["estimated_wastage_units"],
            "pending_redistribution_proposals": pending_proposals,
        },
        "charts": {
            "inventory_health": health_counts,
            "stockout_bars": stockout_bars,
            "expiry_buckets": expiry_buckets,
            "facility_comparison_bars": [
                {
                    "label": fc["code"],
                    "name": fc["name"],
                    "healthy": fc["healthy_items"],
                    "critical": fc["critical_alerts"],
                    "low": fc["low_stock_items"],
                }
                for fc in facility_comparison
            ],
            "consumption_series": default_series,
        },
        "facility_comparison": facility_comparison,
        "map_markers": map_markers,
        "redistribution_opportunities": opportunities,
        "recent_alerts": recent_alerts,
        "ai_briefing": ai_briefing,
        "priority_actions": priority_actions,
        "network_activity": network_activity,
        "widgets": widgets,
    }
