"""Central AI Assistant service: deterministic Python intelligence + optional LLM phrasing."""

import json
import os
import re
import urllib.error
import urllib.request
from datetime import date

from flask import current_app, has_app_context

from models import delivery as delivery_model
from models import facility as facility_model
from models import inventory as inventory_model
from models import medicine as medicine_model
from models import medicine_request as medicine_request_model
from models import transaction as transaction_model
from models.user import ROLE_ADMIN, ROLE_FACILITY_MANAGER
from services.analytics_service import build_intelligence_report
from services.dashboard_service import (
    _user_field,
    find_redistribution_opportunities,
    scope_facility_id,
    stock_level,
)
from services.operating_hours import evaluate_facility_hours, resolve_effective_time

MAX_QUESTION_LENGTH = 500
LLM_TIMEOUT_SECONDS = 6

_GENERIC_FACILITY_WORDS = {
    "goa",
    "north",
    "south",
    "central",
    "district",
    "health",
    "centre",
    "center",
    "clinic",
    "primary",
    "community",
    "medical",
    "institute",
    "store",
    "stores",
    "hospital",
    "facility",
    "facilities",
    "regional",
    "rural",
    "sub",
    "pharmacy",
    "pharmacies",
    "chemist",
    "chemists",
    "druggist",
    "druggists",
    "wellness",
    "forever",
    "apollo",
    "town",
}

_MUTATION_RE = re.compile(
    r"\b("
    r"execute|transfer\s+now|run\s+transfer|approve\s+transfer|dispatch\s+now|"
    r"delete|remove|drop|truncate|update\s+stock|adjust\s+stock|modify\s+stock|"
    r"create\s+batch|add\s+batch|record\s+consumption|mark\s+received|"
    r"cancel\s+delivery|change\s+password|create\s+user"
    r")\b",
    re.IGNORECASE,
)


class AssistantScopeError(PermissionError):
    """Raised when a user requests a facility outside their authorized scope."""


class AssistantBadRequestError(ValueError):
    """Raised when an invalid facility_id or malformed request parameter is given."""


def _strip_emojis(text):
    """Ensure zero emojis ever appear in assistant output."""
    return re.sub(
        r"[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0000FE00-\U0000FE0F]",
        "",
        text or "",
    ).strip()


def resolve_assistant_scope(db, user, requested_facility_id=None):
    """Resolve permitted facility scope, raising 403/400 semantic errors on violations."""
    forced_id = scope_facility_id(user)
    active_facilities = [dict(r) for r in facility_model.list_facilities(db, active_only=True)]

    req_raw = "" if requested_facility_id is None else str(requested_facility_id).strip()

    if forced_id is not None:
        if req_raw and req_raw != str(forced_id):
            raise AssistantScopeError(
                "Access denied: Facility Managers can only query their assigned facility."
            )
        own = next((f for f in active_facilities if f["id"] == forced_id), None)
        own_name = (
            own["name"]
            if own
            else (_user_field(user, "facility_name") or f"Facility #{forced_id}")
        )
        return forced_id, own_name, active_facilities

    if req_raw:
        if not req_raw.isdigit():
            raise AssistantBadRequestError("Unknown facility.")
        req_int = int(req_raw)
        match = next((f for f in active_facilities if f["id"] == req_int), None)
        if match is None:
            raise AssistantBadRequestError("Unknown facility.")
        return req_int, match["name"], active_facilities

    return None, "All Goa facilities", active_facilities


def _detect_cross_facility_mention(question, active_facilities, own_facility_id):
    """Return another health centre's name if a Facility Manager asks about another health centre.

    Pharmacies across Goa are intentionally visible to all roles for night-time sourcing
    and request queuing, so pharmacy names/codes are not treated as restricted health centres.
    """
    own_fac = next((f for f in active_facilities if f["id"] == own_facility_id), None)
    own_name = (own_fac["name"] if own_fac else "").lower()
    own_town = (own_fac.get("town") or "").lower() if own_fac else ""
    q_lower = question.lower()

    for fac in active_facilities:
        if fac["id"] == own_facility_id or fac.get("facility_type") == "pharmacy":
            continue
        code = (fac.get("code") or "").lower()
        name = (fac.get("name") or "").lower()
        town = (fac.get("town") or "").lower()

        if code and re.search(rf"\b{re.escape(code)}\b", q_lower):
            return fac["name"]
        if name and name in q_lower:
            return fac["name"]
        # Only enforce town block when user did not explicitly specify pharmacies
        wants_pharmacy = any(tok in q_lower for tok in ("pharmacy", "pharmacies", "chemist"))
        if town and town != own_town and not wants_pharmacy and re.search(rf"\b{re.escape(town)}\b", q_lower):
            return fac["name"]

        for token in re.findall(r"[a-z]{4,}", name):
            if token in _GENERIC_FACILITY_WORDS:
                continue
            if token in own_name:
                continue
            if re.search(rf"\b{re.escape(token)}\b", q_lower):
                return fac["name"]

    return None


def get_suggested_questions(user, scope_label=None):
    """Return 4-5 concise, role-appropriate suggested questions (zero emojis)."""
    forced_id = scope_facility_id(user)
    if forced_id is not None:
        fac_name = _user_field(user, "facility_name") or scope_label or "my facility"
        return [
            f"Which medicines are at critical stockout risk at {fac_name}?",
            "Which Goa pharmacies are open right now or 24x7 at night?",
            "Which batches are expiring soon or have FEFO wastage risk?",
            "What incoming or delayed deliveries are expected?",
        ]
    return [
        "Which Goa pharmacies are open at night?",
        "Which pharmacies do not have Insulin right now?",
        "Which medicines face critical stockout risk across Goa?",
        "What are the top surplus-to-shortage redistribution matches?",
        "Which batches have the highest FEFO expiry wastage risk?",
    ]


def build_assistant_context(db, user, facility_id=None, today=None):
    """Gather deterministic, read-only Python facts within the user's permitted scope."""
    today = today or date.today()
    scoped_fac_id, scope_label, active_facilities = resolve_assistant_scope(
        db, user, requested_facility_id=facility_id
    )
    forced_id = scope_facility_id(user)

    report = build_intelligence_report(db, facility_id=scoped_fac_id, today=today)
    stock_rows = [
        dict(r) for r in inventory_model.stock_summary(db, report["today"], scoped_fac_id)
    ]
    all_incoming = [
        dict(r)
        for r in delivery_model.list_deliveries(
            db, facility_id=scoped_fac_id, status_filter="incoming", limit=200
        )
    ]

    if forced_id is not None:
        # Strict Facility Manager isolation: never compute or expose other-facility data.
        opportunities = []
    elif scoped_fac_id is None:
        opportunities = find_redistribution_opportunities(report, stock_rows)
    else:
        net_report = build_intelligence_report(db, facility_id=None, today=today)
        net_stock = [dict(r) for r in inventory_model.stock_summary(db, report["today"], None)]
        opportunities = [
            o
            for o in find_redistribution_opportunities(net_report, net_stock)
            if o["shortage_facility_id"] == scoped_fac_id or o["surplus_facility_id"] == scoped_fac_id
        ]

    recent_tx = [
        dict(r) for r in transaction_model.list_transactions(db, facility_id=scoped_fac_id, limit=10)
    ]
    medicines = [dict(r) for r in medicine_model.list_medicines(db, active_only=True)]
    permitted_facilities = [
        f for f in active_facilities if scoped_fac_id is None or f["id"] == scoped_fac_id
    ]
    total_units = inventory_model.total_usable_units(db, report["today"], scoped_fac_id)

    effective_now = resolve_effective_time()
    all_stock_rows = (
        stock_rows
        if scoped_fac_id is None
        else [dict(r) for r in inventory_model.stock_summary(db, report["today"], None)]
    )
    med_by_id = {m["id"]: m for m in medicines}
    stock_by_fac_med = {}
    for row in all_stock_rows:
        if int(row["units"] or 0) > 0:
            stock_by_fac_med[(row["facility_id"], row["medicine_id"])] = int(row["units"])

    pharmacy_directory = []
    for fac in active_facilities:
        if fac.get("facility_type") != "pharmacy":
            continue
        hours = evaluate_facility_hours(fac, effective_now)
        stocked_map = {
            m["id"]: stock_by_fac_med[(fac["id"], m["id"])]
            for m in medicines
            if (fac["id"], m["id"]) in stock_by_fac_med
        }
        missing_meds = [m["name"] for m in medicines if m["id"] not in stocked_map]
        pharmacy_directory.append({
            **fac,
            **hours,
            "stocked_by_med": stocked_map,
            "missing_medicines": missing_meds,
        })

    requests_list = medicine_request_model.list_requests(
        db, facility_id=scoped_fac_id, limit=25, now=effective_now
    )

    low_stock = []
    for row in stock_rows:
        lvl = stock_level(row["units"], row["low_stock_threshold"])
        if lvl != "ok":
            low_stock.append({**row, "level": lvl})
    low_stock.sort(key=lambda item: item["units"] / item["low_stock_threshold"])

    return {
        "today": report["today"],
        "effective_now": effective_now,
        "scope_facility_id": scoped_fac_id,
        "forced_facility_id": forced_id,
        "scope_label": scope_label,
        "active_facilities": active_facilities,
        "permitted_facilities": permitted_facilities,
        "pharmacy_directory": pharmacy_directory,
        "medicines": medicines,
        "med_by_id": med_by_id,
        "stock_by_fac_med": stock_by_fac_med,
        "requests_list": requests_list,
        "total_units": total_units,
        "low_stock": low_stock,
        "report": report,
        "stock_rows": stock_rows,
        "all_incoming": all_incoming,
        "opportunities": opportunities,
        "recent_tx": recent_tx,
    }


def _match_medicine(question, medicines):
    q_lower = question.lower()
    for med in medicines:
        if med["code"].lower() in q_lower or med["name"].lower() in q_lower:
            return med
        if med["generic_name"].lower() in q_lower:
            return med
    for med in medicines:
        first_word = med["name"].split()[0].lower()
        if len(first_word) >= 4 and re.search(rf"\b{re.escape(first_word)}\b", q_lower):
            return med
    return None


def _match_permitted_facility(question, permitted_facilities):
    q_lower = question.lower()
    for fac in permitted_facilities:
        if fac["code"].lower() in q_lower or fac["name"].lower() in q_lower:
            return fac

    town_matches = []
    for fac in permitted_facilities:
        town = (fac.get("town") or "").lower()
        if town and re.search(rf"\b{re.escape(town)}\b", q_lower):
            town_matches.append(fac)

    if not town_matches:
        return None

    wants_pharmacy = any(tok in q_lower for tok in ("pharmacy", "chemist", "medical store"))
    town_matches.sort(
        key=lambda f: (
            0 if ((f.get("facility_type") == "pharmacy") == wants_pharmacy) else 1,
            f["id"],
        )
    )
    return town_matches[0]


def _extract_query_hour(question, default_now):
    """Parse explicit time references ('at night', '23:00', '11 pm', etc.) from the question."""
    q = question.lower()
    m_colon = re.search(r"\b(\d{1,2})\s*:\s*00\b", q)
    if m_colon:
        h = int(m_colon.group(1))
        if 0 <= h <= 23:
            return h, f"at {h:02d}:00"
    m_ampm = re.search(r"\b(\d{1,2})\s*(am|pm)\b", q)
    if m_ampm:
        h = int(m_ampm.group(1))
        mer = m_ampm.group(2)
        if 1 <= h <= 12:
            if mer == "pm" and h != 12:
                h += 12
            elif mer == "am" and h == 12:
                h = 0
            return h, f"at {h:02d}:00"
    if any(k in q for k in ("midnight", "late night", "2 am", "overnight", "at night", "tonight", "after hours", "24h", "24x7", "24 hour", "24 hours")):
        return 23, "at night (23:00)"
    if any(k in q for k in ("daytime", "morning", "noon", "afternoon")):
        return 11, "during the day (11:00)"
    if "evening" in q:
        return 19, "in the evening (19:00)"
    return default_now.hour, f"right now ({default_now.strftime('%H:%M')})"


def _match_pharmacy(question, pharmacy_directory):
    """Match an explicitly named Goa pharmacy if the user asked about one."""
    q_lower = question.lower()
    for phm in pharmacy_directory:
        if phm["code"].lower() in q_lower or phm["name"].lower() in q_lower:
            return phm
    for phm in pharmacy_directory:
        for token in re.findall(r"[a-z0-9]{4,}", phm["name"].lower()):
            if token in _GENERIC_FACILITY_WORDS or token in {"panaji", "margao", "mapusa", "ponda", "vasco", "bambolim", "porvorim", "calangute", "candolim", "siolim", "bicholim", "pernem", "curchorem", "canacona", "24x7"}:
                continue
            if re.search(rf"\b{re.escape(token)}\b", q_lower):
                return phm
    return None


def _extract_town_filter(question, pharmacy_directory):
    q_lower = question.lower()
    towns = sorted({(p.get("town") or "").strip() for p in pharmacy_directory if p.get("town")}, key=len, reverse=True)
    for town in towns:
        if re.search(rf"\b{re.escape(town.lower())}\b", q_lower):
            return town
    return None


def _is_missing_query(q_lower):
    return bool(
        re.search(
            r"\b(missing|not have|don'?t have|doesn'?t have|do not have|does not have|no stock|out of stock|unavailable|without|lack|short of)\b",
            q_lower,
        )
    )


def _is_where_to_get_query(q_lower):
    return any(
        k in q_lower
        for k in (
            "where can i",
            "where to get",
            "which pharmac",
            "what pharmac",
            "any pharmac",
            "which chemist",
            "who has",
            "who stocks",
            "available at",
            "which store",
            "where is",
            "buy ",
            "get ",
        )
    )


def _classify_intent(question):
    q = question.lower()
    if _MUTATION_RE.search(q):
        return "mutation_refusal"
    if re.fullmatch(r"(hi|hello|hey|good morning|good afternoon|good evening|help|what can you do|menu)[?!., ]*", q.strip()):
        return "greeting"
    if any(k in q for k in ("queue", "queued", "night queue", "medicine request", "ready_for_pickup", "scheduled release")):
        return "requests_queue"
    if any(k in q for k in ("redistribut", "surplus", "transfer", "move stock", "excess")):
        return "redistribution"
    if any(k in q for k in ("deliver", "shipment", "delayed", "procurement", "replenish", "supplier")):
        return "deliveries_procurement"
    if any(k in q for k in ("expir", "wastage", "waste", "shelf life", "fefo", "batch")):
        return "expiry"
    if any(k in q for k in ("stockout", "shortage", "run out", "days left", "critical", "low stock")):
        return "stockout"
    if any(k in q for k in ("forecast", "demand", "consumption", "safety stock", "wma", "trend")):
        return "forecast"
    if any(k in q for k in ("summary", "briefing", "overview", "report", "status", "network")):
        return "summary"
    return "direct_or_summary"


def _build_rule_based_answer(question, user, ctx):
    intent = _classify_intent(question)
    report = ctx["report"]
    kpis = report["kpis"]
    scope_label = ctx["scope_label"]
    role = _user_field(user, "role")
    suggestions = get_suggested_questions(user, scope_label=scope_label)

    if intent == "mutation_refusal":
        links = [{"label": "Medicine Inventory", "href": "/inventory/"}]
        if role == ROLE_FACILITY_MANAGER:
            links.append({"label": "Record Consumption", "href": "/inventory/consume"})
            links.append({"label": "Deliveries", "href": "/deliveries/"})
        elif role == ROLE_ADMIN:
            links.append({"label": "Smart Redistribution", "href": "/redistribution/"})
            links.append({"label": "Administration", "href": "/admin/users"})
        else:
            links.append({"label": "Smart Redistribution", "href": "/redistribution/"})
            links.append({"label": "Procurement Planning", "href": "/procurement/"})
        return {
            "answer": (
                "BHESAJ AI Assistant is strictly read-only and cannot execute stock transfers, "
                "adjust batch quantities, delete records, or modify database state. Please use the "
                "authorized workspace pages below to review or perform permitted actions."
            ),
            "facts": [
                f"Current read-only scope: {scope_label} (data as of {ctx['today']}).",
                f"Active intelligence summary: {kpis['critical_stockout_count']} critical stockout(s), "
                f"{kpis['batches_nearing_expiry']} batch(es) expiring within 30 days.",
            ],
            "links": links,
            "mode": "rule_based",
            "scope_label": scope_label,
            "data_as_of": ctx["today"],
            "suggested_questions": suggestions,
        }

    q_lower = question.lower()
    if intent == "greeting":
        return {
            "answer": (
                f"Hello! I can answer specific questions for {scope_label}—for example, "
                "which Goa pharmacies are open at night, which pharmacies carry or are out of stock "
                "of a medicine, queued overnight requests, or stockout/expiry forecasts."
            ),
            "facts": [
                f"Active scope: {scope_label}.",
                f"Goa network tracks {len(ctx['pharmacy_directory'])} pharmacies and {len(ctx['medicines'])} essential medicines.",
            ],
            "links": [
                {"label": "Goa Network Map", "href": "/facilities/"},
                {"label": "Overview Dashboard", "href": "/dashboard"},
            ],
            "mode": "rule_based",
            "scope_label": scope_label,
            "data_as_of": ctx["today"],
            "suggested_questions": suggestions,
        }

    if intent == "requests_queue":
        reqs = ctx["requests_list"]
        queued = [r for r in reqs if r["status"] == "queued_until_open"]
        ready = [r for r in reqs if r["status"] == "ready_for_pickup"]
        dispatched = [r for r in reqs if r["status"] == "dispatched"]
        facts = [
            f"Queued until open: {len(queued)} request(s).",
            f"Ready for pickup (opened): {len(ready)} request(s).",
            f"Dispatched immediately: {len(dispatched)} request(s).",
        ]
        for r in (queued + ready + dispatched)[:4]:
            window = (
                f"scheduled {r['scheduled_release_at'].replace('T', ' ')[:16]}"
                if r.get("scheduled_release_at")
                else r["source_hours_display"]
            )
            facts.append(
                f"Request #{r['id']}: {r['quantity']} {r['medicine_unit']} of {r['medicine_name']} "
                f"at {r['source_facility_name']} — {r['status_label']} ({window})."
            )
        if queued:
            top = queued[0]
            answer = (
                f"There are {len(queued)} request(s) currently queued until opening time and "
                f"{len(ready)} ready for pickup. Next scheduled release: {top['medicine_name']} "
                f"({top['quantity']} {top['medicine_unit']}) at {top['source_facility_name']} "
                f"({top['source_next_open_label']})."
            )
        elif ready or dispatched:
            answer = (
                f"No requests are waiting in the closed-facility queue right now. "
                f"{len(ready)} request(s) are ready for pickup and {len(dispatched)} have been dispatched."
            )
        else:
            answer = (
                "No medicine requests are queued right now. Submitting a request to any closed "
                "pharmacy on the Goa map automatically queues it until the pharmacy opens."
            )
        return {
            "answer": answer,
            "facts": facts,
            "links": [{"label": "Goa Map & Request Queue", "href": "/facilities/"}],
            "mode": "rule_based",
            "scope_label": scope_label,
            "data_as_of": ctx["today"],
            "suggested_questions": suggestions,
        }

    med = _match_medicine(question, ctx["medicines"])
    phm_match = _match_pharmacy(question, ctx["pharmacy_directory"])
    town_filter = _extract_town_filter(question, ctx["pharmacy_directory"])
    fac = None if phm_match is not None else _match_permitted_facility(question, ctx["permitted_facilities"])
    eval_hour, time_desc = _extract_query_hour(question, ctx["effective_now"])
    eval_dt = ctx["effective_now"].replace(hour=eval_hour, minute=0, second=0, microsecond=0)
    mentions_pharmacy = phm_match is not None or any(
        k in q_lower for k in ("pharmac", "chemist", "drugstore", "medical store")
    )

    # Direct question: Which pharmacies or facilities do NOT have / are missing a specific medicine?
    if med is not None and _is_missing_query(q_lower):
        if mentions_pharmacy or ctx["forced_facility_id"] is not None:
            pool = [
                p for p in ctx["pharmacy_directory"]
                if not town_filter or (p.get("town") or "").lower() == town_filter.lower()
            ]
            missing_locs = [p for p in pool if med["id"] not in p["stocked_by_med"]]
            in_stock_locs = [p for p in pool if med["id"] in p["stocked_by_med"]]
            scope_text = f" in {town_filter}" if town_filter else " across Goa"
            if missing_locs:
                names = ", ".join(f"{p['name']} ({p['town']})" for p in missing_locs[:6])
                more = f", plus {len(missing_locs) - 6} more" if len(missing_locs) > 6 else ""
                answer = (
                    f"{len(missing_locs)} of {len(pool)} pharmacy/pharmacies{scope_text} do not currently stock "
                    f"{med['name']}: {names}{more}. {len(in_stock_locs)} pharmacy/pharmacies carry it in stock."
                )
            else:
                answer = f"All {len(pool)} pharmacy/pharmacies{scope_text} currently stock {med['name']}."
            facts = [
                f"{p['name']} ({p['town']}, {p['hours_display']}): out of stock for {med['name']}."
                for p in missing_locs[:5]
            ] or [f"All queried pharmacies stock {med['name']}."]
            return {
                "answer": answer,
                "facts": facts,
                "links": [{"label": "Goa Pharmacy Map", "href": "/facilities/?facility_type=pharmacy"}],
                "mode": "rule_based",
                "scope_label": scope_label,
                "data_as_of": ctx["today"],
                "suggested_questions": suggestions,
            }

        missing_facs = [
            f for f in ctx["permitted_facilities"]
            if (f["id"], med["id"]) not in ctx["stock_by_fac_med"]
        ]
        answer = (
            f"{len(missing_facs)} location(s) in {scope_label} are out of stock for {med['name']}: "
            + (", ".join(f"{f['name']} ({f['town'] or f['district']})" for f in missing_facs[:5]) or "none.")
        )
        return {
            "answer": answer,
            "facts": [f"{f['name']}: 0 usable {med['unit']}s of {med['name']}." for f in missing_facs[:5]]
            or [f"{med['name']} is stocked across all locations in {scope_label}."],
            "links": [{"label": "Goa Map", "href": "/facilities/"}],
            "mode": "rule_based",
            "scope_label": scope_label,
            "data_as_of": ctx["today"],
            "suggested_questions": suggestions,
        }

    # Direct question: Where can I get / which open pharmacies stock <medicine> (including at night)?
    if med is not None and (mentions_pharmacy or _is_where_to_get_query(q_lower)) and fac is None:
        pool = [
            p for p in ctx["pharmacy_directory"]
            if not town_filter or (p.get("town") or "").lower() == town_filter.lower()
        ]
        evaluated = [
            {**p, **evaluate_facility_hours(p, now=eval_dt)}
            for p in pool
            if med["id"] in p["stocked_by_med"]
        ]
        open_matches = [p for p in evaluated if p["is_open"]]
        closed_matches = [p for p in evaluated if not p["is_open"]]
        scope_text = f" in {town_filter}" if town_filter else " in Goa"
        if open_matches:
            top_list = ", ".join(
                f"{p['name']} ({p['town']}, {p['stocked_by_med'][med['id']]:,} {med['unit']}s, {p['open_status_label']})"
                for p in open_matches[:4]
            )
            answer = (
                f"{len(open_matches)} pharmacy/pharmacies{scope_text} are open {time_desc} with {med['name']} in stock: "
                f"{top_list}."
            )
            if closed_matches:
                answer += f" ({len(closed_matches)} additional stocked pharmacies are closed {time_desc} and queue requests until opening.)"
        elif closed_matches:
            answer = (
                f"No stocked pharmacy{scope_text} is open {time_desc} for {med['name']}, "
                f"but {len(closed_matches)} daytime pharmacy/pharmacies carry it and can queue your request until morning "
                f"(led by {closed_matches[0]['name']} — {closed_matches[0]['next_open_label']})."
            )
        else:
            answer = f"No pharmacy{scope_text} currently has usable stock of {med['name']}."
        facts = [
            f"{p['name']} ({p['address'] or p['town']}): {p['stocked_by_med'][med['id']]:,} {med['unit']}s, {p['hours_display']} ({p['open_status_label']})."
            for p in (open_matches + closed_matches)[:5]
        ] or [f"No pharmacy matches found for {med['name']}."]
        return {
            "answer": answer,
            "facts": facts,
            "links": [{"label": "Goa Pharmacy Map", "href": "/facilities/?facility_type=pharmacy"}],
            "mode": "rule_based",
            "scope_label": scope_label,
            "data_as_of": ctx["today"],
            "suggested_questions": suggestions,
        }

    if med is not None:
        target_loc = phm_match or fac
        target_id = target_loc["id"] if target_loc else None
        target_label = target_loc["name"] if target_loc else scope_label
        med_stockouts = [
            s for s in report["stockouts"]
            if s["medicine_id"] == med["id"] and (target_id is None or s["facility_id"] == target_id)
        ]
        med_expiries = [
            e for e in report["expiries"]
            if e["medicine_id"] == med["id"] and (target_id is None or e["facility_id"] == target_id)
        ]
        med_deliveries = [
            d for d in ctx["all_incoming"]
            if d["medicine_id"] == med["id"] and (target_id is None or d["facility_id"] == target_id)
        ]
        if phm_match is not None:
            total_med_units = phm_match["stocked_by_med"].get(med["id"], 0)
        else:
            total_med_units = sum(
                r["units"] for r in ctx["stock_rows"]
                if r["medicine_id"] == med["id"] and (target_id is None or r["facility_id"] == target_id)
            )
        total_daily = round(sum(s["daily_demand"] for s in med_stockouts), 2)
        facts = [
            f"Usable stock for {med['name']} in {target_label}: {total_med_units:,} {med['unit']}(s).",
            f"Combined WMA (1:2:3) daily demand: {total_daily:.2f} {med['unit']}(s)/day.",
        ]
        urgent_so = [s for s in med_stockouts if s["risk_level"] in ("CRITICAL", "HIGH", "MEDIUM")]
        for s in urgent_so[:3]:
            facts.append(
                f"{s['facility_name']}: {s['risk_label']} risk ({s['days_remaining']}d left, "
                f"{s['usable_stock']} {med['unit']}s, stockout {s['predicted_stockout_date']})."
            )
        wastage_ex = [e for e in med_expiries if (e.get("estimated_wastage") or 0) > 0]
        for e in wastage_ex[:2]:
            facts.append(
                f"Expiry risk on batch {e['batch_number']} at {e['facility_name']}: "
                f"{e['estimated_wastage']} {med['unit']}s projected wastage ({e['days_until_expiry']}d to expiry)."
            )
        if med_deliveries:
            facts.append(
                f"Incoming deliveries: {len(med_deliveries)} scheduled/in-transit/delayed "
                f"(earliest {med_deliveries[0]['expected_date']}, {med_deliveries[0]['quantity']} {med['unit']}s)."
            )
        if total_med_units == 0 and target_loc is not None:
            answer = (
                f"{med['name']} ({med['code']}) is currently out of stock (0 {med['unit']}s) at "
                f"{target_label}. Check other open Goa pharmacies on the map to request it."
            )
        else:
            answer = (
                f"For {med['name']} ({med['code']}) in {target_label}, total usable stock is "
                f"{total_med_units:,} {med['unit']}(s) with forecasted demand of {total_daily:.2f} "
                f"{med['unit']}(s)/day. "
                + (
                    f"{len(urgent_so)} location(s) show elevated stockout risk, led by "
                    f"{urgent_so[0]['facility_name']} ({urgent_so[0]['days_remaining']} day(s) remaining)."
                    if urgent_so
                    else "No critical or medium stockouts are projected within the 60-day horizon."
                )
            )
        return {
            "answer": answer,
            "facts": facts,
            "links": [
                {"label": "Demand Forecasting", "href": f"/analytics/forecasting?medicine_id={med['id']}"},
                {"label": "Stockout Intelligence", "href": "/analytics/stockout"},
                {"label": "Goa Map", "href": "/facilities/"},
            ],
            "mode": "rule_based",
            "scope_label": scope_label,
            "data_as_of": ctx["today"],
            "suggested_questions": suggestions,
        }

    # Direct question: What medicines are missing at a specific pharmacy or facility?
    if (phm_match or fac) and _is_missing_query(q_lower):
        target = phm_match or fac
        missing_names = (
            target["missing_medicines"]
            if phm_match is not None
            else [
                m["name"] for m in ctx["medicines"]
                if (target["id"], m["id"]) not in ctx["stock_by_fac_med"]
            ]
        )
        if missing_names:
            answer = (
                f"{target['name']} is currently out of stock / does not carry {len(missing_names)} catalog medicine(s): "
                f"{', '.join(missing_names)}."
            )
        else:
            answer = f"{target['name']} currently stocks all {len(ctx['medicines'])} essential medicines."
        return {
            "answer": answer,
            "facts": [f"Unavailable at {target['name']}: {', '.join(missing_names) or 'None'}."],
            "links": [{"label": target["name"], "href": f"/facilities/{target['id']}"}],
            "mode": "rule_based",
            "scope_label": scope_label,
            "data_as_of": ctx["today"],
            "suggested_questions": suggestions,
        }

    # Direct question: Specific pharmacy details, hours, or which pharmacies are open (day/night/town)
    if mentions_pharmacy or any(k in q_lower for k in ("open at night", "open now", "24 hour", "24x7", "24/7", "closed now")):
        if phm_match is not None:
            h = evaluate_facility_hours(phm_match, now=eval_dt)
            availability_word = "OPEN" if h["is_open"] else "CLOSED"
            miss_text = (
                f" Out of stock here: {', '.join(phm_match['missing_medicines'][:4])}."
                if phm_match["missing_medicines"]
                else " Stocks all 15 tracked medicines."
            )
            answer = (
                f"{phm_match['name']} ({phm_match['town']}) is {availability_word} {time_desc} "
                f"(hours: {h['hours_display']}). Address: {phm_match.get('address') or phm_match['town']}, "
                f"Phone: {phm_match.get('phone') or 'N/A'}.{miss_text}"
            )
            facts = [
                f"Operating hours: {h['hours_display']} ({h['open_status_label']}).",
                f"Address: {phm_match.get('address') or phm_match['town']} · Tel: {phm_match.get('phone') or 'N/A'}.",
                f"Medicines stocked: {len(phm_match['stocked_by_med'])} of {len(ctx['medicines'])}.",
            ]
            if phm_match["missing_medicines"]:
                facts.append(f"Unavailable here: {', '.join(phm_match['missing_medicines'])}.")
            return {
                "answer": answer,
                "facts": facts,
                "links": [
                    {"label": f"Inspect {phm_match['name']}", "href": f"/facilities/{phm_match['id']}"},
                    {"label": "Goa Pharmacy Map", "href": "/facilities/?facility_type=pharmacy"},
                ],
                "mode": "rule_based",
                "scope_label": scope_label,
                "data_as_of": ctx["today"],
                "suggested_questions": suggestions,
            }

        pool = [
            {**p, **evaluate_facility_hours(p, now=eval_dt)}
            for p in ctx["pharmacy_directory"]
            if not town_filter or (p.get("town") or "").lower() == town_filter.lower()
        ]
        open_phms = [p for p in pool if p["is_open"]]
        closed_phms = [p for p in pool if not p["is_open"]]
        scope_text = f" in {town_filter}" if town_filter else " across Goa"
        asks_closed = "closed" in q_lower and "open" not in q_lower
        if asks_closed:
            names = ", ".join(f"{p['name']} ({p['town']}, {p['hours_display']})" for p in closed_phms[:6])
            answer = (
                f"{len(closed_phms)} of {len(pool)} pharmacy/pharmacies{scope_text} are closed {time_desc}: "
                f"{names}. Any medicine request sent to them queues until opening time."
            )
        elif open_phms:
            names = ", ".join(
                f"{p['name']} ({p['town']}, {p['open_status_label']})"
                for p in open_phms[:6]
            )
            extra = f" (+{len(open_phms) - 6} more)" if len(open_phms) > 6 else ""
            answer = (
                f"{len(open_phms)} of {len(pool)} Goa pharmacy/pharmacies{scope_text} are open {time_desc}: "
                f"{names}{extra}."
            )
            if closed_phms:
                answer += f" The other {len(closed_phms)} daytime pharmacies are closed {time_desc} and accept queued requests for morning release."
        else:
            answer = f"No listed pharmacies{scope_text} are open {time_desc}."

        facts = [
            f"{p['name']} ({p['town']}): {p['open_status_label']} ({p['hours_display']}) · {p.get('address') or p['town']}."
            for p in (closed_phms if asks_closed else open_phms)[:6]
        ] or ["All pharmacies are currently listed on the Goa Network Map."]
        return {
            "answer": answer,
            "facts": facts,
            "links": [
                {"label": "Open Pharmacies Map", "href": "/facilities/?facility_type=pharmacy"},
                {"label": "Overview Dashboard", "href": "/dashboard"},
            ],
            "mode": "rule_based",
            "scope_label": scope_label,
            "data_as_of": ctx["today"],
            "suggested_questions": suggestions,
        }

    if intent == "stockout":
        crit = [s for s in report["stockouts"] if s["risk_level"] == "CRITICAL"]
        high = [s for s in report["stockouts"] if s["risk_level"] == "HIGH"]
        breaches = [s for s in report["stockouts"] if s["safety_stock_breach"]]
        facts = [
            f"Critical stockouts (<=3 days): {len(crit)}.",
            f"High-risk stockouts (4-7 days): {len(high)}.",
            f"Safety-stock breaches projected: {len(breaches)}.",
        ]
        for s in (crit + high)[:4]:
            facts.append(
                f"{s['medicine_name']} at {s['facility_name']}: {s['usable_stock']} {s['unit']}s "
                f"at {s['daily_demand']:.2f}/day -> {s['days_remaining']}d left ({s['predicted_stockout_date']})."
            )
        if crit or high:
            top = (crit + high)[0]
            answer = (
                f"In {scope_label}, there are {len(crit)} critical (<=3 days) and {len(high)} high-risk "
                f"(4-7 days) stockout projections. Most urgent: {top['medicine_name']} at "
                f"{top['facility_name']} with {top['usable_stock']} {top['unit']}s remaining "
                f"({top['days_remaining']} day(s) until {top['predicted_stockout_date']})."
            )
        else:
            answer = (
                f"No critical or high-risk stockouts are projected in {scope_label} over the "
                f"{report['horizon_days']}-day FEFO planning horizon."
            )
        return {
            "answer": answer,
            "facts": facts,
            "links": [
                {"label": "Stockout Intelligence", "href": "/analytics/stockout"},
                {"label": "Procurement Planning", "href": "/procurement/"},
            ],
            "mode": "rule_based",
            "scope_label": scope_label,
            "data_as_of": ctx["today"],
            "suggested_questions": suggestions,
        }

    if intent == "expiry":
        expired = [e for e in report["expiries"] if e["expiry_risk"] == "EXPIRED"]
        nearing = [e for e in report["expiries"] if 0 <= e["days_until_expiry"] <= 30]
        wastage_batches = sorted(
            [e for e in report["expiries"] if (e.get("estimated_wastage") or 0) > 0],
            key=lambda e: -(e.get("estimated_wastage") or 0),
        )
        facts = [
            f"Batches expiring within 30 days: {kpis['batches_nearing_expiry']}.",
            f"Total FEFO projected wastage: {kpis['estimated_wastage_units']:,} unit(s).",
            f"Already expired non-empty batches: {len(expired)}.",
        ]
        for e in wastage_batches[:4]:
            facts.append(
                f"{e['medicine_name']} ({e['batch_number']}) at {e['facility_name']}: "
                f"{e['estimated_wastage']} {e['unit']}s wastage risk, expires {e['expiry_date']} "
                f"({e['days_until_expiry']}d)."
            )
        if wastage_batches:
            top = wastage_batches[0]
            answer = (
                f"In {scope_label}, {kpis['batches_nearing_expiry']} batch(es) expire within 30 days and "
                f"{kpis['estimated_wastage_units']:,} total unit(s) are projected at FEFO wastage risk. "
                f"Highest exposure: {top['medicine_name']} batch {top['batch_number']} at "
                f"{top['facility_name']} ({top['estimated_wastage']} {top['unit']}s at risk)."
            )
        else:
            answer = (
                f"In {scope_label}, {len(nearing)} batch(es) expire within 30 days with zero "
                "FEFO wastage currently projected."
            )
        return {
            "answer": answer,
            "facts": facts,
            "links": [
                {"label": "Expiry Intelligence", "href": "/analytics/expiry"},
                {"label": "Medicine Inventory", "href": "/inventory/"},
            ],
            "mode": "rule_based",
            "scope_label": scope_label,
            "data_as_of": ctx["today"],
            "suggested_questions": suggestions,
        }

    if intent == "redistribution":
        if ctx["forced_facility_id"] is not None:
            replenish = [s for s in report["stockouts"] if s["needs_replenishment"]]
            facts = [
                "Read-only advisory: cross-facility redistribution matching is coordinated by Supply Coordinators.",
                f"Items needing replenishment at {scope_label}: {len(replenish)}.",
            ]
            for s in replenish[:3]:
                facts.append(
                    f"{s['medicine_name']}: {s['usable_stock']} {s['unit']}s usable "
                    f"({s['risk_label']} risk)."
                )
            return {
                "answer": (
                    f"Read-only advisory: automated transfers are never executed here. For {scope_label}, "
                    f"{len(replenish)} medicine(s) currently meet replenishment criteria; network-wide "
                    "surplus matching is managed in the Redistribution workspace without exposing other "
                    "facilities' stock details."
                ),
                "facts": facts,
                "links": [
                    {"label": "Smart Redistribution", "href": "/redistribution/"},
                    {"label": "Procurement Planning", "href": "/procurement/"},
                ],
                "mode": "rule_based",
                "scope_label": scope_label,
                "data_as_of": ctx["today"],
                "suggested_questions": suggestions,
            }

        opps = ctx["opportunities"]
        facts = [
            f"Candidate surplus-to-shortage matches in {scope_label}: {len(opps)}.",
            "Read-only advisory: no stock transfer is executed automatically.",
        ]
        for o in opps[:4]:
            facts.append(
                f"{o['medicine_name']}: move up to {o['suggested_quantity']} {o['unit']}s from "
                f"{o['surplus_facility']} ({o['surplus_units']} usable) to {o['shortage_facility']} "
                f"({o['shortage_units']} usable, {o['risk_level']})."
            )
        if opps:
            top = opps[0]
            answer = (
                f"Read-only advisory (no transfer executed): {len(opps)} redistribution match(es) "
                f"were identified in {scope_label}. Top priority: {top['suggested_quantity']} "
                f"{top['unit']}s of {top['medicine_name']} from {top['surplus_facility']} to "
                f"{top['shortage_facility']}."
            )
        else:
            answer = (
                f"Read-only advisory: no surplus-to-shortage redistribution matches currently qualify "
                f"in {scope_label}."
            )
        return {
            "answer": answer,
            "facts": facts,
            "links": [
                {"label": "Smart Redistribution", "href": "/redistribution/"},
                {"label": "Stockout Intelligence", "href": "/analytics/stockout"},
            ],
            "mode": "rule_based",
            "scope_label": scope_label,
            "data_as_of": ctx["today"],
            "suggested_questions": suggestions,
        }

    if intent == "deliveries_procurement":
        delayed = [d for d in ctx["all_incoming"] if d["status"] == "delayed"]
        replenish = [s for s in report["stockouts"] if s["needs_replenishment"]]
        facts = [
            f"Total incoming deliveries (scheduled/in-transit/delayed): {len(ctx['all_incoming'])}.",
            f"Delayed deliveries: {len(delayed)}.",
            f"Items flagged for replenishment planning: {len(replenish)}.",
        ]
        for d in delayed[:3]:
            facts.append(
                f"Delayed: {d['medicine_name']} ({d['quantity']} {d['unit']}s) at {d['facility_name']} "
                f"from {d['supplier_name']}, expected {d['expected_date']}."
            )
        answer = (
            f"In {scope_label}, there are {len(ctx['all_incoming'])} incoming delivery/deliveries, "
            f"including {len(delayed)} delayed shipment(s), and {len(replenish)} item(s) requiring "
            "replenishment planning. Delayed shipments are excluded from stockout coverage until received."
        )
        return {
            "answer": answer,
            "facts": facts,
            "links": [
                {"label": "Incoming Deliveries", "href": "/deliveries/"},
                {"label": "Procurement Planning", "href": "/procurement/"},
            ],
            "mode": "rule_based",
            "scope_label": scope_label,
            "data_as_of": ctx["today"],
            "suggested_questions": suggestions,
        }

    if intent == "forecast":
        sufficient = [f for f in report["forecasts"] if f["has_sufficient_data"]]
        high_conf = sum(1 for f in sufficient if f["confidence"] == "high")
        breaches = [s for s in report["stockouts"] if s["safety_stock_breach"]]
        top_demand = sorted(sufficient, key=lambda f: -f["daily_demand"])[:3]
        facts = [
            "Forecasting method: Weighted Moving Average (1:2:3 over 3 complete 7-day periods).",
            f"Active pairs with sufficient forecast data: {len(sufficient)} ({high_conf} high confidence).",
            f"Items projected to breach 7-day safety stock (Z=1.65): {len(breaches)}.",
        ]
        for f in top_demand:
            facts.append(
                f"Highest demand: {f['medicine_name']} at {f['facility_name']} "
                f"({f['daily_demand']:.2f} {f['unit']}s/day, {f['monthly_demand']:.1f}/30d)."
            )
        answer = (
            f"Demand forecasting for {scope_label} uses Weighted Moving Average (1:2:3) across "
            f"{len(sufficient)} pair(s) with complete weekly history ({high_conf} high-confidence). "
            f"{len(breaches)} pair(s) are projected to fall below safety stock within the 60-day horizon."
        )
        return {
            "answer": answer,
            "facts": facts,
            "links": [
                {"label": "Demand Forecasting", "href": "/analytics/forecasting"},
                {"label": "Intelligence Overview", "href": "/analytics/"},
            ],
            "mode": "rule_based",
            "scope_label": scope_label,
            "data_as_of": ctx["today"],
            "suggested_questions": suggestions,
        }

    if intent == "direct_or_summary":
        words = [w for w in re.findall(r"[a-z0-9]+", q_lower) if len(w) > 1]
        if fac is not None:
            fac_so = [s for s in report["stockouts"] if s["facility_id"] == fac["id"] and s["risk_level"] in ("CRITICAL", "HIGH")]
            fac_units = sum(r["units"] for r in ctx["stock_rows"] if r["facility_id"] == fac["id"])
            return {
                "answer": (
                    f"{fac['name']} ({fac['town'] or fac['district']}) holds {fac_units:,} usable units "
                    f"with {len(fac_so)} critical/high stockout alert(s)."
                ),
                "facts": [f"{s['medicine_name']}: {s['usable_stock']} {s['unit']}s ({s['days_remaining']}d left)." for s in fac_so[:4]]
                or [f"No critical or high stockout alerts currently at {fac['name']}."],
                "links": [{"label": fac["name"], "href": f"/facilities/{fac['id']}"}],
                "mode": "rule_based",
                "scope_label": scope_label,
                "data_as_of": ctx["today"],
                "suggested_questions": suggestions,
            }
        if len(words) <= 5 and not any(k in q_lower for k in ("supply", "inventory", "stock", "goa", "metric", "kpi")):
            return {
                "answer": (
                    f"Please specify a medicine, pharmacy, or Goa town for {scope_label}—"
                    "for example: 'Which pharmacies are open at night?', 'Which pharmacies do not have Insulin?', "
                    "or 'Critical stockouts at Panaji'."
                ),
                "facts": [f"Active scope: {scope_label} ({len(ctx['pharmacy_directory'])} Goa pharmacies indexed)."],
                "links": [
                    {"label": "Goa Network Map", "href": "/facilities/"},
                    {"label": "Overview Dashboard", "href": "/dashboard"},
                ],
                "mode": "rule_based",
                "scope_label": scope_label,
                "data_as_of": ctx["today"],
                "suggested_questions": suggestions,
            }

    # Explicit executive summary (or broad supply-status question)
    delayed_count = sum(1 for d in ctx["all_incoming"] if d["status"] == "delayed")
    facts = [
        f"Scope: {scope_label} ({len(ctx['permitted_facilities'])} facility/facilities, "
        f"{ctx['total_units']:,} usable units).",
        f"Critical stockouts (<=3d): {kpis['critical_stockout_count']}; "
        f"High-risk stockouts (4-7d): {kpis['high_stockout_count']}.",
        f"Batches expiring <=30d: {kpis['batches_nearing_expiry']} "
        f"({kpis['estimated_wastage_units']:,} projected wastage units).",
        f"Incoming deliveries: {len(ctx['all_incoming'])} ({delayed_count} delayed).",
    ]
    if ctx["forced_facility_id"] is None:
        facts.append(f"Candidate redistribution matches: {len(ctx['opportunities'])}.")
    answer = (
        f"Supply summary for {scope_label} as of {ctx['today']}: {ctx['total_units']:,} usable units "
        f"tracked, {kpis['critical_stockout_count']} critical and {kpis['high_stockout_count']} high-risk "
        f"stockout alerts, {kpis['batches_nearing_expiry']} batch(es) expiring within 30 days "
        f"({kpis['estimated_wastage_units']:,} units FEFO wastage risk), and {delayed_count} delayed delivery/deliveries."
    )
    links = [
        {"label": "Overview Dashboard", "href": "/dashboard"},
        {"label": "Stockout Intelligence", "href": "/analytics/stockout"},
        {"label": "Expiry Intelligence", "href": "/analytics/expiry"},
    ]
    return {
        "answer": answer,
        "facts": facts,
        "links": links,
        "mode": "rule_based",
        "scope_label": scope_label,
        "data_as_of": ctx["today"],
        "suggested_questions": suggestions,
    }


def _maybe_rephrase_with_llm(question, result):
    """Optionally rephrase verified facts via configured LLM endpoint; fail-safe fallback."""
    if has_app_context() and current_app.config.get("TESTING"):
        return result["answer"], "rule_based"

    api_key = os.environ.get("BHESAJ_LLM_API_KEY", "").strip()
    endpoint = os.environ.get("BHESAJ_LLM_ENDPOINT", "").strip()
    if not api_key or not endpoint:
        return result["answer"], "rule_based"

    model = os.environ.get("BHESAJ_LLM_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini"
    payload = {
        "model": model,
        "temperature": 0.1,
        "messages": [
            {
                "role": "system",
                "content": (
                    "Answer the user's exact question directly and conversationally in 1-4 concise sentences "
                    "using ONLY the provided verified_facts and baseline_answer. Focus strictly on what was asked "
                    "(specific pharmacy, night hours, missing medicine, or stock count)—do NOT expand into a "
                    "generic executive summary report unless the user explicitly asked for a summary or overview. "
                    "Do not invent numbers, pharmacies, facilities, or actions. Use plain text with zero emojis."
                ),
            },
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "question": question,
                        "scope_label": result["scope_label"],
                        "data_as_of": result["data_as_of"],
                        "verified_facts": result["facts"],
                        "baseline_answer": result["answer"],
                    }
                ),
            },
        ],
    }
    req = urllib.request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=LLM_TIMEOUT_SECONDS) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        choices = body.get("choices") or []
        content = ""
        if choices and isinstance(choices[0], dict):
            msg = choices[0].get("message") or {}
            content = (msg.get("content") or "").strip()
        cleaned = _strip_emojis(content)
        if cleaned:
            return cleaned, "llm_phrased"
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError, OSError):
        pass
    return result["answer"], "rule_based"


def answer_question(db, user, question, facility_id=None, today=None):
    """Answer a natural-language supply chain question grounded strictly in Python intelligence."""
    today = today or date.today()
    ctx = build_assistant_context(db, user, facility_id=facility_id, today=today)

    # Cross-facility mention guard for Facility Managers.
    if ctx["forced_facility_id"] is not None:
        mentioned_other = _detect_cross_facility_mention(
            question, ctx["active_facilities"], ctx["forced_facility_id"]
        )
        if mentioned_other:
            own_label = ctx["scope_label"]
            return {
                "answer": _strip_emojis(
                    f"Access is restricted to your assigned facility ({own_label}). "
                    f"I cannot disclose stock, forecast, or delivery information for {mentioned_other} "
                    "or other facilities in the network."
                ),
                "facts": [
                    f"Active scope: {own_label} only.",
                    "Facility Manager accounts are strictly isolated from other facilities' records.",
                ],
                "links": [
                    {"label": "Overview Dashboard", "href": "/dashboard"},
                    {"label": "Medicine Inventory", "href": "/inventory/"},
                ],
                "mode": "rule_based",
                "scope_label": own_label,
                "data_as_of": ctx["today"],
                "suggested_questions": get_suggested_questions(user, scope_label=own_label),
            }

    result = _build_rule_based_answer(question, user, ctx)
    answer_text, mode = _maybe_rephrase_with_llm(question, result)
    result["answer"] = _strip_emojis(answer_text)
    result["facts"] = [_strip_emojis(f) for f in result["facts"]]
    result["suggested_questions"] = [_strip_emojis(s) for s in result["suggested_questions"]]
    result["mode"] = mode
    return result
