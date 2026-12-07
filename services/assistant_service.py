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
from models import pharmacy_inquiry as pharmacy_inquiry_model
from models import public_requests as public_requests_model
from models import transaction as transaction_model
from models import user as user_model
from models.user import ROLE_ADMIN, ROLE_FACILITY_MANAGER, ROLE_SUPPLY_COORDINATOR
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

_HOW_TO_PREFIX_RE = re.compile(
    r"^\s*(how\s+(do|can|to)\s+(i|we|you)|where\s+(do|can)\s+(i|we)|explain\s+how|steps?\s+to|guide\s+to|can\s+(i|a\s+user)\s+)",
    re.IGNORECASE,
)


def _is_instructional_how_to(question):
    """True when the user is asking *how* to perform an action in the UI rather than commanding the AI."""
    return bool(_HOW_TO_PREFIX_RE.search(question or ""))


_SITE_GUIDE_TOPICS = [
    {
        "id": "overview",
        "patterns": (
            "what is bhesaj",
            "about bhesaj",
            "what does this site do",
            "what can this site do",
            "what can you do",
            "what can you answer",
            "site features",
            "platform overview",
        ),
        "title": "About BHESAJ Goa Platform",
        "answer": (
            "BHESAJ (Predict. Prevent. Protect.) is a Goa-inspired simulated medicine supply intelligence platform built on 100% synthetic data. "
            "No real pharmacies, storefront photos, or verified real-world stock availability are used; visitors explore Goa health centres and pharmacies, "
            "while signed-in staff manage FEFO batch inventory, 7-day weighted demand forecasts, expiry alerts, night-queued requests, and inter-facility redistribution."
        ),
        "links": [
            {"label": "Overview Dashboard", "href": "/dashboard"},
            {"label": "Goa Network Map", "href": "/facilities/"},
            {"label": "Goa Pharmacies", "href": "/pharmacies/"},
        ],
    },
    {
        "id": "night_queue",
        "patterns": (
            "night queue",
            "closed-facility queue",
            "closed facility queue",
            "queued until open",
            "how does queuing work",
            "after hours",
            "after-hours",
            "when a pharmacy is closed",
        ),
        "title": "Closed-Pharmacy Night Queue",
        "answer": (
            "When a pharmacy or health centre is closed (for example overnight), medicine requests submitted from the Goa Network Map are saved with status "
            "'queued_until_open' and scheduled for its next opening hour. Only 24-hour pharmacies and 24-hour health centres dispatch immediately at night; "
            "queued requests automatically flip to ready/dispatched when the store reopens or during daytime hours."
        ),
        "links": [{"label": "Goa Map & Request Queue", "href": "/facilities/"}],
    },
    {
        "id": "onboarding",
        "patterns": (
            "become a manager",
            "apply for manager",
            "request manager access",
            "unlisted pharmacy",
            "add a pharmacy",
            "add my pharmacy",
            "register a pharmacy",
            "register pharmacy",
            "apply-manager",
        ),
        "title": "Manager Onboarding & Unlisted Pharmacies",
        "answer": (
            "To request manager access, submit an application at /apply-manager for an existing facility or propose a new dispensary node. "
            "The Administrator reviews applications in Requests & Inbox (/admin/requests); upon approval, BHESAJ adds the manager account (and creates the facility on the illustrative Goa map if new) and logs login details in the notification outbox."
        ),
        "links": [
            {"label": "Admin Requests Inbox", "href": "/admin/requests", "roles": (ROLE_ADMIN,)},
            {"label": "Location Managers", "href": "/managers/", "roles": (ROLE_ADMIN, ROLE_SUPPLY_COORDINATOR)},
        ],
    },
    {
        "id": "contact_admin",
        "patterns": (
            "contact admin",
            "message admin",
            "admin email",
            "email notification",
            "email outbox",
            "support message",
        ),
        "title": "Contacting Admin & Notifications",
        "answer": (
            "Visitors can message the BHESAJ Administrator directly using the Contact Admin form on the public starting portal (/), which logs the inquiry and dispatches an email notification. "
            "Administrators can read and resolve incoming messages and inspect all outgoing email notifications in Requests & Inbox (/admin/requests)."
        ),
        "links": [{"label": "Requests & Inbox", "href": "/admin/requests", "roles": (ROLE_ADMIN,)}],
    },
    {
        "id": "manage_managers",
        "patterns": (
            "add manager",
            "manage manager",
            "reset manager password",
            "revoke access",
            "coordinator add",
        ),
        "title": "Managing Facility & Pharmacy Managers",
        "answer": (
            "Both Administrators and Supply Coordinators can create new pharmacy or health centre manager accounts, reassign locations, reset passwords, or toggle sign-in access on Location Managers (/managers/). "
            "Administrators can also manage all system user roles in Users (/admin/users)."
        ),
        "links": [
            {"label": "Location Managers", "href": "/managers/", "roles": (ROLE_ADMIN, ROLE_SUPPLY_COORDINATOR)},
            {"label": "Users Administration", "href": "/admin/users", "roles": (ROLE_ADMIN,)},
        ],
    },
    {
        "id": "roles",
        "patterns": (
            "user roles",
            "what roles",
            "permissions",
            "who can",
            "coordinator vs admin",
            "facility manager isolation",
            "rbac",
        ),
        "title": "Workspace Roles & Access Control",
        "answer": (
            "BHESAJ has three roles: Administrator (full system management, users, facilities, medicine catalog, and manager approval inbox), "
            "Supply Coordinator (network-wide Goa analytics, deliveries, procurement, redistribution transfers, and manager access management), "
            "and Facility Manager (strictly scoped to their assigned health centre or pharmacy for inventory, consumption, and deliveries, while able to view Goa pharmacy availability on the map)."
        ),
        "links": [
            {"label": "Settings & Role Info", "href": "/settings/"},
            {"label": "Overview Dashboard", "href": "/dashboard"},
        ],
    },
    {
        "id": "fefo_expiry",
        "patterns": (
            "what is fefo",
            "explain fefo",
            "how does fefo",
            "first expired",
            "how is expiry",
            "how is wastage",
        ),
        "title": "FEFO & Expiry Wastage Intelligence",
        "answer": (
            "FEFO stands for First-Expired, First-Out. BHESAJ issues stock from active non-expired batches in ascending expiry_date order, projects daily consumption against remaining batch shelf life, "
            "and flags any units likely to remain unused after a batch expires as projected FEFO wastage across CRITICAL (<=7d), HIGH (<=15d), WARNING (<=30d), and UPCOMING (<=60d) windows."
        ),
        "links": [
            {"label": "Expiry Intelligence", "href": "/analytics/expiry"},
            {"label": "Medicine Inventory", "href": "/inventory/"},
        ],
    },
    {
        "id": "wma_forecast",
        "patterns": (
            "what is wma",
            "explain wma",
            "weighted moving average",
            "how does forecasting",
            "how is forecast",
            "what is safety stock",
            "1:2:3",
            "z=1.65",
        ),
        "title": "Demand Forecasting & Safety Stock",
        "answer": (
            "BHESAJ forecasts medicine demand using a Weighted Moving Average (WMA) over 3 complete 7-day periods weighted 1:2:3 (oldest:middle:most recent week), requiring 21 full days of usage history. "
            "Safety stock uses a 95% service-level Z-score of 1.65 over weekly demand variability, flagging pairs whose projected usable stock crosses below safety stock or runs out within 60 days."
        ),
        "links": [
            {"label": "Demand Forecasting", "href": "/analytics/forecasting"},
            {"label": "Stockout Intelligence", "href": "/analytics/stockout"},
        ],
    },
    {
        "id": "inventory_howto",
        "patterns": (
            "how do i add a batch",
            "how to add a batch",
            "how do i record consumption",
            "how to record consumption",
            "log usage",
            "how do i update stock",
            "how to update stock",
            "how do i add stock",
        ),
        "title": "Managing Batches & Recording Consumption",
        "answer": (
            "Open Medicine Inventory (/inventory/) to inspect batch-level stock, add new received batches, or open Record Consumption (/inventory/consume) to log daily dispensed units—BHESAJ automatically deducts from the earliest-expiring active batch (FEFO)."
        ),
        "links": [
            {"label": "Medicine Inventory", "href": "/inventory/"},
            {"label": "Record Consumption", "href": "/inventory/consume"},
        ],
    },
    {
        "id": "deliveries_howto",
        "patterns": (
            "how do i mark received",
            "how to receive a delivery",
            "how do i schedule a delivery",
            "how to schedule delivery",
            "how to use procurement",
        ),
        "title": "Deliveries & Procurement Workflow",
        "answer": (
            "Use Incoming Deliveries (/deliveries/) to schedule shipments, track in-transit or delayed orders, and confirm receipts (which automatically adds a traceable batch to inventory). "
            "Procurement Planning (/procurement/) prioritizes items needing replenishment based on lead times and safety stock."
        ),
        "links": [
            {"label": "Incoming Deliveries", "href": "/deliveries/"},
            {"label": "Procurement Planning", "href": "/procurement/"},
        ],
    },
    {
        "id": "redistribution_howto",
        "patterns": (
            "how does redistribution work",
            "how do i transfer",
            "how to transfer stock",
            "how to redistribute",
        ),
        "title": "Smart Redistribution Transfers",
        "answer": (
            "Smart Redistribution (/redistribution/) pairs Goa facilities holding surplus stock (>90 days cover or excess above safety stock) with facilities facing shortages for the same medicine. "
            "Transfers never run automatically—a Supply Coordinator or Administrator explicitly reviews and confirms each transfer, moving FEFO batches atomically."
        ),
        "links": [{"label": "Smart Redistribution", "href": "/redistribution/", "roles": (ROLE_ADMIN, ROLE_SUPPLY_COORDINATOR)}],
    },
    {
        "id": "settings_ui",
        "patterns": (
            "dark mode",
            "light mode",
            "change theme",
            "compact density",
            "comfortable density",
            "collapse sidebar",
            "dashboard widgets",
            "change password",
            "how do i change my password",
            "settings",
        ),
        "title": "Workspace Settings & Preferences",
        "answer": (
            "Visit Settings (/settings/) to switch theme (Light, Dark, or System), toggle Comfortable vs. Compact density, show or hide dashboard widgets, customize operational alert filters, or change your account password."
        ),
        "links": [{"label": "Settings", "href": "/settings/"}],
    },
    {
        "id": "live_updates",
        "patterns": (
            "live clock",
            "auto refresh",
            "auto-refresh",
            "real time",
            "real-time",
            "does it refresh",
            "without refreshing",
        ),
        "title": "Real-Time Clock & Auto-Sync",
        "answer": (
            "BHESAJ runs a live ticking Goa network clock and silently polls backend endpoints every 15 seconds on logged-in workspaces (Dashboard, Goa Map, Pharmacies Directory) and every 20 seconds on the public portal, updating open/closed statuses, queued requests, KPIs, and markers automatically without page reloads."
        ),
        "links": [
            {"label": "Overview Dashboard", "href": "/dashboard"},
            {"label": "Goa Network Map", "href": "/facilities/"},
        ],
    },
]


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

    health_centres = []
    for fac in permitted_facilities:
        if fac.get("facility_type") == "pharmacy":
            continue
        hours = evaluate_facility_hours(fac, effective_now)
        health_centres.append({**fac, **hours})

    district_summary = {}
    for dist in ("North Goa", "South Goa"):
        dist_phms = [p for p in pharmacy_directory if p.get("district") == dist]
        dist_centres = [c for c in health_centres if c.get("district") == dist]
        district_summary[dist] = {
            "pharmacies_total": len(dist_phms),
            "pharmacies_open": sum(1 for p in dist_phms if p["is_open"]),
            "pharmacies_24h": sum(1 for p in dist_phms if p["is_24_hours"]),
            "centres_total": len(dist_centres),
        }

    role = _user_field(user, "role")
    managers_summary = None
    if forced_id is None and role in (ROLE_ADMIN, ROLE_SUPPLY_COORDINATOR):
        mgr_rows = [dict(r) for r in user_model.list_users(db, role_filter=ROLE_FACILITY_MANAGER)]
        active_mgrs = [m for m in mgr_rows if m.get("is_active")]
        managers_summary = {
            "total": len(mgr_rows),
            "active": len(active_mgrs),
            "pharmacy_managers": sum(1 for m in mgr_rows if m.get("facility_type") == "pharmacy"),
            "centre_managers": sum(1 for m in mgr_rows if m.get("facility_type") != "pharmacy"),
            "sample": mgr_rows[:6],
        }

    admin_inbox = None
    if role == ROLE_ADMIN:
        pending_reqs = public_requests_model.list_manager_requests(db, status_filter="pending", limit=20)
        msgs = public_requests_model.list_admin_messages(db, limit=50)
        outbox = public_requests_model.list_email_outbox(db, limit=30)
        admin_inbox = {
            "pending_requests": public_requests_model.count_pending_requests(db),
            "pending_items": pending_reqs[:5],
            "total_messages": len(msgs),
            "unresolved_messages": sum(1 for m in msgs if not m.get("is_resolved")),
            "message_items": msgs[:4],
            "outbox_count": len(outbox),
        }

    inquiries_list = pharmacy_inquiry_model.list_inquiries(
        db,
        facility_id=scoped_fac_id,
        user_id=user.get("id") if (isinstance(user, dict) and forced_id is not None) else (_user_field(user, "id") if forced_id is not None else None),
        limit=25,
    )

    return {
        "today": report["today"],
        "effective_now": effective_now,
        "scope_facility_id": scoped_fac_id,
        "forced_facility_id": forced_id,
        "scope_label": scope_label,
        "active_facilities": active_facilities,
        "permitted_facilities": permitted_facilities,
        "health_centres": health_centres,
        "pharmacy_directory": pharmacy_directory,
        "district_summary": district_summary,
        "managers_summary": managers_summary,
        "admin_inbox": admin_inbox,
        "inquiries_list": inquiries_list,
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


def _filter_links_for_role(links, role):
    """Filter candidate links to routes the user's role is permitted to visit."""
    out = []
    for item in links or []:
        allowed = item.get("roles")
        if allowed and role not in allowed:
            continue
        out.append({"label": item["label"], "href": item["href"]})
    return out or [{"label": "Overview Dashboard", "href": "/dashboard"}]


def _match_site_guide(question, user, ctx):
    """Match platform how-to, concept, role, or navigation questions directly."""
    q = (question or "").strip().lower()
    if not q:
        return None
    for topic in _SITE_GUIDE_TOPICS:
        if any(pat in q for pat in topic["patterns"]):
            return {
                "answer": topic["answer"],
                "facts": [
                    f"Topic: {topic['title']} · Active scope: {ctx['scope_label']}.",
                    f"Goa network indexed: {len(ctx['pharmacy_directory'])} pharmacies, {len(ctx['health_centres'])} health centre(s), {len(ctx['medicines'])} essential medicines.",
                ],
                "links": _filter_links_for_role(topic.get("links"), _user_field(user, "role")),
                "mode": "rule_based",
                "scope_label": ctx["scope_label"],
                "data_as_of": ctx["today"],
                "suggested_questions": get_suggested_questions(user, scope_label=ctx["scope_label"]),
            }
    return None


def _resolve_followup_entities(question, history, ctx):
    """Recover pharmacy, facility, or medicine from recent history turns for pronoun follow-ups."""
    if not history:
        return None, None, None
    q_lower = (question or "").strip().lower()
    has_followup_cue = bool(
        re.search(
            r"\b(they|them|their|theirs|there|it|its|that\s+pharmacy|that\s+store|that\s+facility|that\s+medicine|same)\b",
            q_lower,
        )
        or re.match(r"^(and\s|what\s+about\s|how\s+about\s)", q_lower)
        or (len(re.findall(r"[a-z]+", q_lower)) <= 7 and any(
            k in q_lower for k in ("phone", "email", "address", "contact", "hours", "open", "night", "missing", "stock", "detail")
        ))
    )
    if not has_followup_cue:
        return None, None, None

    med_hit = None
    phm_hit = None
    fac_hit = None
    for turn in reversed(history[-6:]):
        text = str((turn or {}).get("content") or "")
        if not text:
            continue
        if med_hit is None:
            med_hit = _match_medicine(text, ctx["medicines"])
        if phm_hit is None:
            phm_hit = _match_pharmacy(text, ctx["pharmacy_directory"])
        if fac_hit is None and phm_hit is None:
            fac_hit = _match_permitted_facility(text, ctx["permitted_facilities"])
        if med_hit and (phm_hit or fac_hit):
            break
    return med_hit, phm_hit, fac_hit


def _classify_intent(question):
    q = question.lower()
    if _MUTATION_RE.search(q) and not _is_instructional_how_to(question):
        return "mutation_refusal"
    if re.fullmatch(r"(hi|hello|hey|good morning|good afternoon|good evening|help|menu)[?!., ]*", q.strip()):
        return "greeting"
    if any(k in q for k in ("pending request", "manager request", "onboarding request", "public message", "contact message", "email outbox", "admin inbox")):
        return "admin_inbox"
    if (
        re.search(r"\b(how\s+many|which|list|all|who\s+are|show)\b.*\bmanagers?\b|\bwho\s+manages\b", q)
        or any(k in q for k in ("pharmacy manager", "facility manager"))
    ) and not _is_instructional_how_to(question):
        return "managers_directory"
    if (
        "transaction" in q
        or any(k in q for k in ("recent activity", "latest activity", "recent stock", "audit log", "history of stock"))
    ):
        return "recent_activity"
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
    if any(k in q for k in ("summary", "briefing", "overview", "report", "status", "network summary")):
        return "summary"
    return "direct_or_summary"


def _build_rule_based_answer(question, user, ctx, history=None):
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
                f"Hello! I can answer questions across {scope_label} using BHESAJ's simulated Goa dataset—"
                "including pharmacies open in the current or 24h night shift, medicine stock, "
                "health centres, night-queued requests, FEFO expiry projections, or how any feature works."
            ),
            "facts": [
                f"Active scope: {scope_label}.",
                f"Goa network tracks {len(ctx['pharmacy_directory'])} pharmacies, {len(ctx['health_centres'])} health centre(s), and {len(ctx['medicines'])} essential medicines.",
            ],
            "links": [
                {"label": "Goa Network Map", "href": "/facilities/"},
                {"label": "Goa Pharmacies", "href": "/pharmacies/"},
                {"label": "Overview Dashboard", "href": "/dashboard"},
            ],
            "mode": "rule_based",
            "scope_label": scope_label,
            "data_as_of": ctx["today"],
            "suggested_questions": suggestions,
        }

    # Check conceptual / how-to / site navigation questions early (unless mutation refusal already fired)
    guide_hit = _match_site_guide(question, user, ctx)
    if guide_hit is not None:
        return guide_hit

    if intent == "admin_inbox":
        inbox = ctx.get("admin_inbox")
        if inbox is None:
            return {
                "answer": (
                    "Only Administrator accounts can inspect manager onboarding requests, public contact messages, "
                    "and the outgoing email log on /admin/requests."
                ),
                "facts": [f"Active role scope: {scope_label} (non-admin accounts cannot view /admin/requests)."],
                "links": [{"label": "Overview Dashboard", "href": "/dashboard"}],
                "mode": "rule_based",
                "scope_label": scope_label,
                "data_as_of": ctx["today"],
                "suggested_questions": suggestions,
            }
        facts = [
            f"Pending manager / unlisted pharmacy applications: {inbox['pending_requests']}.",
            f"Public contact-admin messages: {inbox['unresolved_messages']} open of {inbox['total_messages']} total.",
            f"Outgoing notification emails logged in outbox: {inbox['outbox_count']}.",
        ]
        for r in inbox["pending_items"][:3]:
            loc = r.get("proposed_name") or r.get("facility_name") or "Location"
            facts.append(f"Pending #{r['id']}: {r['applicant_name']} ({r['request_type']}) for {loc}.")
        for m in inbox["message_items"][:2]:
            if not m.get("is_resolved"):
                facts.append(f"Open message from {m['sender_name']}: {m['subject']}.")
        answer = (
            f"In Requests & Inbox, there are {inbox['pending_requests']} pending manager onboarding request(s) "
            f"and {inbox['unresolved_messages']} unresolved public contact message(s) ({inbox['outbox_count']} email notifications logged)."
        )
        return {
            "answer": answer,
            "facts": facts,
            "links": [{"label": "Requests & Inbox", "href": "/admin/requests"}],
            "mode": "rule_based",
            "scope_label": scope_label,
            "data_as_of": ctx["today"],
            "suggested_questions": suggestions,
        }

    if intent == "managers_directory":
        mgrs = ctx.get("managers_summary")
        if mgrs is None:
            return {
                "answer": (
                    f"Manager directory details across other Goa locations are restricted to Administrators and Supply Coordinators. "
                    f"Your active scope is {scope_label}."
                ),
                "facts": [f"Assigned facility scope: {scope_label}."],
                "links": [{"label": "Overview Dashboard", "href": "/dashboard"}],
                "mode": "rule_based",
                "scope_label": scope_label,
                "data_as_of": ctx["today"],
                "suggested_questions": suggestions,
            }
        facts = [
            f"Total Facility/Pharmacy Manager accounts: {mgrs['total']} ({mgrs['active']} active).",
            f"Pharmacy managers: {mgrs['pharmacy_managers']} · Health centre managers: {mgrs['centre_managers']}.",
        ]
        for m in mgrs["sample"][:5]:
            state = "active" if m.get("is_active") else "disabled"
            facts.append(f"{m['full_name']} ({m['username']}) -> {m.get('facility_name') or 'Unassigned'} [{state}].")
        answer = (
            f"BHESAJ currently has {mgrs['total']} manager account(s) ({mgrs['active']} active): "
            f"{mgrs['pharmacy_managers']} pharmacy manager(s) and {mgrs['centre_managers']} health centre manager(s). "
            "Administrators and Supply Coordinators can add, reassign, or revoke managers on /managers/."
        )
        return {
            "answer": answer,
            "facts": facts,
            "links": _filter_links_for_role(
                [
                    {"label": "Location Managers", "href": "/managers/"},
                    {"label": "Admin Requests Inbox", "href": "/admin/requests", "roles": (ROLE_ADMIN,)},
                ],
                role,
            ),
            "mode": "rule_based",
            "scope_label": scope_label,
            "data_as_of": ctx["today"],
            "suggested_questions": suggestions,
        }

    if intent == "recent_activity":
        txs = ctx["recent_tx"]
        if not txs:
            return {
                "answer": f"No recent inventory transactions are recorded for {scope_label}.",
                "facts": [f"Active scope: {scope_label}."],
                "links": [{"label": "Transaction History", "href": "/inventory/history"}],
                "mode": "rule_based",
                "scope_label": scope_label,
                "data_as_of": ctx["today"],
                "suggested_questions": suggestions,
            }
        facts = [
            f"{t['created_at']}: {t['transaction_type']} ({t['quantity_change']:+d}) {t['medicine_name']} at {t['facility_name']} by {t['actor_name']}."
            for t in txs[:5]
        ]
        top = txs[0]
        answer = (
            f"There are {len(txs)} recent transaction(s) loaded for {scope_label}. "
            f"Latest: {top['transaction_type']} of {top['medicine_name']} ({top['quantity_change']:+d} units) at {top['facility_name']} ({top['created_at']})."
        )
        return {
            "answer": answer,
            "facts": facts,
            "links": [
                {"label": "Transaction History", "href": "/inventory/history"},
                {"label": "Medicine Inventory", "href": "/inventory/"},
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
    if history and not (med or phm_match or fac or town_filter):
        prev_med, prev_phm, prev_fac = _resolve_followup_entities(question, history, ctx)
        med = med or prev_med
        phm_match = phm_match or prev_phm
        if phm_match is None:
            fac = fac or prev_fac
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
            email_val = phm_match.get("email") or "N/A"
            answer = (
                f"{phm_match['name']} ({phm_match['town']}) is {availability_word} {time_desc} "
                f"(hours: {h['hours_display']}). Address: {phm_match.get('address') or phm_match['town']}, "
                f"Phone: {phm_match.get('phone') or 'N/A'}, Email: {email_val}.{miss_text} (Simulated data.)"
            )
            facts = [
                f"Operating hours: {h['hours_display']} ({h['open_status_label']}).",
                f"Address: {phm_match.get('address') or phm_match['town']} · Tel: {phm_match.get('phone') or 'N/A'} · Email: {email_val}.",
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

        district_filter = (
            "North Goa"
            if "north goa" in q_lower
            else ("South Goa" if "south goa" in q_lower else None)
        )
        if any(k in q_lower for k in ("need restock", "needs restock", "need medicine", "restock")):
            needing = [
                p for p in ctx["pharmacy_directory"]
                if (not district_filter or p.get("district") == district_filter)
                and (not town_filter or (p.get("town") or "").lower() == town_filter.lower())
                and p["missing_medicines"]
            ]
            names = ", ".join(
                f"{p['name']} ({p['town']}, missing {len(p['missing_medicines'])})"
                for p in needing[:6]
            )
            answer = (
                f"{len(needing)} Goa pharmacy/pharmacies currently have out-of-stock essential medicines: {names}."
                if needing
                else "No matching pharmacies currently report out-of-stock items."
            )
            return {
                "answer": answer,
                "facts": [
                    f"{p['name']} ({p['town']}): missing {', '.join(p['missing_medicines'][:4])}."
                    for p in needing[:5]
                ] or ["All queried pharmacies carry full catalog coverage."],
                "links": [
                    {"label": "Goa Pharmacies Directory", "href": "/pharmacies/?stock_state=needs"},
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
            if (not town_filter or (p.get("town") or "").lower() == town_filter.lower())
            and (not district_filter or p.get("district") == district_filter)
        ]
        open_phms = [p for p in pool if p["is_open"]]
        closed_phms = [p for p in pool if not p["is_open"]]
        cnt_24h = sum(1 for p in pool if p["is_24_hours"])
        scope_text = (
            f" in {town_filter}"
            if town_filter
            else (f" in {district_filter}" if district_filter else " across Goa")
        )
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
                f"{len(open_phms)} of {len(pool)} Goa pharmacy/pharmacies{scope_text} are open {time_desc} "
                f"({cnt_24h} on 24h shift): {names}{extra}. (Simulated network data—not real-world availability.)"
            )
            if closed_phms:
                answer += f" The other {len(closed_phms)} daytime pharmacies are closed {time_desc} and accept queued requests for morning release."
        else:
            answer = f"No listed pharmacies{scope_text} are open {time_desc}."

        facts = [
            f"{p['name']} ({p['town']}): {p['open_status_label']} ({p['hours_display']}) · {p.get('address') or p['town']} · Tel: {p.get('phone') or 'N/A'}."
            for p in (closed_phms if asks_closed else open_phms)[:6]
        ] or ["All pharmacies are currently listed on the Goa Network Map."]
        return {
            "answer": answer,
            "facts": facts,
            "links": [
                {"label": "Open Pharmacies Map", "href": "/facilities/?facility_type=pharmacy"},
                {"label": "Goa Pharmacies Directory", "href": "/pharmacies/"},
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
        # 1. Health centres / hospitals listing within permitted scope
        if any(k in q_lower for k in ("health centre", "health center", "hospital", "clinic", "facility", "facilities")) and fac is None:
            centres = [
                {**c, **evaluate_facility_hours(c, now=eval_dt)}
                for c in ctx["health_centres"]
            ]
            open_24 = [c for c in centres if c["is_24_hours"]]
            names = ", ".join(f"{c['name']} ({c['town'] or c['district']}, {c['open_status_label']})" for c in centres[:6])
            extra = f" (+{len(centres) - 6} more)" if len(centres) > 6 else ""
            answer = (
                f"{len(centres)} health centre(s)/hospital(s) are in {scope_label} ({len(open_24)} open 24h): "
                f"{names}{extra}."
                if centres
                else f"No health centres are in {scope_label}."
            )
            return {
                "answer": answer,
                "facts": [
                    f"{c['code']} {c['name']} ({c['town'] or c['district']}): {c['hours_display']} · {c.get('phone') or 'N/A'}."
                    for c in centres[:6]
                ] or [f"Scope: {scope_label}."],
                "links": [{"label": "Goa Network Map", "href": "/facilities/"}],
                "mode": "rule_based",
                "scope_label": scope_label,
                "data_as_of": ctx["today"],
                "suggested_questions": suggestions,
            }

        # 2. Medicine catalog & category queries
        med_categories = sorted({m["category"] for m in ctx["medicines"] if m.get("category")})
        matched_cat = next(
            (cat for cat in med_categories if cat.lower().rstrip("s") in q_lower),
            None,
        )
        if matched_cat or any(k in q_lower for k in ("what medicine", "which medicine", "all medicine", "medicines tracked", "medicine catalog", "medicine catalogue", "essential medicine")):
            subset = (
                [m for m in ctx["medicines"] if m["category"] == matched_cat]
                if matched_cat
                else ctx["medicines"]
            )
            names = ", ".join(f"{m['name']} ({m['code']})" for m in subset[:8])
            more = f", plus {len(subset) - 8} more" if len(subset) > 8 else ""
            cat_label = f"{matched_cat} " if matched_cat else "essential "
            return {
                "answer": f"BHESAJ tracks {len(subset)} {cat_label}medicine(s): {names}{more}.",
                "facts": [
                    f"{m['code']} · {m['name']} ({m['category']}, low-stock threshold {m['low_stock_threshold']} {m['unit']}s)."
                    for m in subset[:6]
                ] + [f"Categories tracked: {', '.join(med_categories)}."],
                "links": [
                    {"label": "Medicine Inventory", "href": "/inventory/"},
                    {"label": "Demand Forecasting", "href": "/analytics/forecasting"},
                ],
                "mode": "rule_based",
                "scope_label": scope_label,
                "data_as_of": ctx["today"],
                "suggested_questions": suggestions,
            }

        # 3. District counts (e.g., "North Goa vs South Goa")
        if "north goa" in q_lower or "south goa" in q_lower or "district" in q_lower:
            ng = ctx["district_summary"]["North Goa"]
            sg = ctx["district_summary"]["South Goa"]
            return {
                "answer": (
                    f"Goa network breakdown: North Goa lists {ng['pharmacies_total']} pharmacies ({ng['pharmacies_24h']} open 24h) "
                    f"and {ng['centres_total']} health centre(s) in scope; South Goa lists {sg['pharmacies_total']} pharmacies "
                    f"({sg['pharmacies_24h']} open 24h) and {sg['centres_total']} health centre(s)."
                ),
                "facts": [
                    f"North Goa: {ng['pharmacies_total']} pharmacies ({ng['pharmacies_open']} open now, {ng['pharmacies_24h']} 24h).",
                    f"South Goa: {sg['pharmacies_total']} pharmacies ({sg['pharmacies_open']} open now, {sg['pharmacies_24h']} 24h).",
                ],
                "links": [
                    {"label": "Goa Network Map", "href": "/facilities/"},
                    {"label": "Goa Pharmacies Directory", "href": "/pharmacies/"},
                ],
                "mode": "rule_based",
                "scope_label": scope_label,
                "data_as_of": ctx["today"],
                "suggested_questions": suggestions,
            }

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

        is_broad_summary_request = any(
            k in q_lower for k in ("supply", "inventory", "stock", "metric", "kpi", "overview", "status", "summary")
        )
        if not is_broad_summary_request:
            return {
                "answer": (
                    f"I can answer questions across {scope_label} using BHESAJ's simulated Goa data—try asking about "
                    "daytime or 24h pharmacies, a facility's stock (e.g. 'Is Panaji Central Pharmacy open at night?'), "
                    "medicine categories, critical stockouts, FEFO expiry wastage, night-queued requests, onboarding (/apply-manager), or settings."
                ),
                "facts": [
                    f"Active scope: {scope_label} ({len(ctx['pharmacy_directory'])} Goa pharmacies, {len(ctx['health_centres'])} health centre(s), {len(ctx['medicines'])} medicines).",
                ],
                "links": _filter_links_for_role(
                    [
                        {"label": "Overview Dashboard", "href": "/dashboard"},
                        {"label": "Goa Network Map", "href": "/facilities/"},
                        {"label": "Goa Pharmacies Directory", "href": "/pharmacies/"},
                        {"label": "Requests & Inbox", "href": "/admin/requests", "roles": (ROLE_ADMIN,)},
                    ],
                    role,
                ),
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


def _call_openai_compatible(endpoint, api_key, model, messages):
    payload = {"model": model, "temperature": 0.15, "messages": messages}
    req = urllib.request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=LLM_TIMEOUT_SECONDS) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    choices = body.get("choices") or []
    if choices and isinstance(choices[0], dict):
        msg = choices[0].get("message") or {}
        return (msg.get("content") or "").strip()
    return ""


def _call_gemini(api_key, model, system_prompt, user_payload):
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        f"?key={api_key}"
    )
    payload = {
        "systemInstruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"role": "user", "parts": [{"text": json.dumps(user_payload)}]}],
        "generationConfig": {"temperature": 0.15, "maxOutputTokens": 320},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=LLM_TIMEOUT_SECONDS) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    candidates = body.get("candidates") or []
    if candidates and isinstance(candidates[0], dict):
        parts = ((candidates[0].get("content") or {}).get("parts")) or []
        return " ".join(str(p.get("text") or "") for p in parts).strip()
    return ""


def _maybe_rephrase_with_llm(question, result, ctx=None, history=None, bypass_test_guard=False):
    """Optionally synthesize a direct answer via OpenAI-compatible or Gemini API; fail-safe fallback."""
    if not bypass_test_guard and has_app_context() and current_app.config.get("TESTING"):
        return result["answer"], "rule_based"

    custom_key = os.environ.get("BHESAJ_LLM_API_KEY", "").strip()
    custom_endpoint = os.environ.get("BHESAJ_LLM_ENDPOINT", "").strip()
    openai_key = os.environ.get("OPENAI_API_KEY", "").strip()
    gemini_key = (
        (current_app.config.get("GEMINI_API_KEY", "") if has_app_context() else "")
        or os.environ.get("GEMINI_API_KEY", "")
    ).strip()

    if not ((custom_key and custom_endpoint) or openai_key or gemini_key):
        return result["answer"], "rule_based"

    system_prompt = (
        "You are BHESAJ AI, the read-only assistant for the BHESAJ Goa-inspired simulated healthcare & supply intelligence demo. "
        "All facilities, pharmacies, operating shifts, and inventory counts are 100% synthetic demonstration data—NEVER claim "
        "real-world pharmacy availability or invent external facility details. "
        "Answer the user's exact question directly, naturally, and accurately in 1-4 concise sentences "
        "using ONLY the provided verified_facts, baseline_answer, site_context, and recent conversation history. "
        "Clearly distinguish internal simulated database calculations from real-world availability. "
        "Do NOT dump a generic executive KPI report unless the user asked for an overview or summary. "
        "Use plain text only with ZERO emojis."
    )
    site_context = {}
    if ctx:
        site_context = {
            "pharmacies_count": len(ctx.get("pharmacy_directory") or []),
            "health_centres_count": len(ctx.get("health_centres") or []),
            "medicines_tracked": len(ctx.get("medicines") or []),
            "open_pharmacies_now": sum(1 for p in (ctx.get("pharmacy_directory") or []) if p.get("is_open")),
            "open_24h_pharmacies": sum(1 for p in (ctx.get("pharmacy_directory") or []) if p.get("is_24_hours")),
            "total_usable_units": ctx.get("total_units"),
        }
    clean_history = [
        {
            "role": "assistant" if str(h.get("role")) == "assistant" else "user",
            "content": str(h.get("content") or "")[:300],
        }
        for h in (history or [])[-6:]
        if isinstance(h, dict) and str(h.get("content") or "").strip()
    ]
    user_payload = {
        "question": question,
        "scope_label": result["scope_label"],
        "data_as_of": result["data_as_of"],
        "verified_facts": result["facts"],
        "baseline_answer": result["answer"],
        "site_context": site_context,
        "recent_history": clean_history,
    }

    try:
        content = ""
        if custom_key and custom_endpoint:
            model = os.environ.get("BHESAJ_LLM_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini"
            messages = [{"role": "system", "content": system_prompt}]
            if clean_history:
                messages.extend(clean_history)
            messages.append({"role": "user", "content": json.dumps(user_payload)})
            content = _call_openai_compatible(custom_endpoint, custom_key, model, messages)
        elif openai_key:
            model = os.environ.get("BHESAJ_LLM_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini"
            messages = [{"role": "system", "content": system_prompt}]
            if clean_history:
                messages.extend(clean_history)
            messages.append({"role": "user", "content": json.dumps(user_payload)})
            content = _call_openai_compatible(
                "https://api.openai.com/v1/chat/completions", openai_key, model, messages
            )
        elif gemini_key:
            gmodel = (
                (current_app.config.get("BHESAJ_GEMINI_MODEL", "") if has_app_context() else "")
                or os.environ.get("BHESAJ_GEMINI_MODEL", "gemini-2.5-flash")
            ).strip() or "gemini-2.5-flash"
            content = _call_gemini(gemini_key, gmodel, system_prompt, user_payload)

        cleaned = _strip_emojis(content)
        if cleaned:
            return cleaned, "llm_phrased"
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError, OSError):
        pass
    return result["answer"], "rule_based"


def answer_question(db, user, question, facility_id=None, today=None, history=None):
    """Answer a natural-language site/supply-chain question grounded strictly in Python intelligence."""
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

    result = _build_rule_based_answer(question, user, ctx, history=history)
    answer_text, mode = _maybe_rephrase_with_llm(question, result, ctx=ctx, history=history)
    result["answer"] = _strip_emojis(answer_text)
    result["facts"] = [_strip_emojis(f) for f in result["facts"]]
    result["suggested_questions"] = [_strip_emojis(s) for s in result["suggested_questions"]]
    result["mode"] = mode
    return result
