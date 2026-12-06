"""Persistent per-user workspace, notification, and dashboard widget preferences."""

import json

VALID_THEMES = ("light", "dark", "system")
VALID_DENSITIES = ("comfortable", "compact")
VALID_LANDINGS = {
    "dashboard": ("Overview Dashboard", "dashboard.index"),
    "inventory": ("Medicine Inventory", "inventory.index"),
    "forecasting": ("Demand Forecasting", "analytics.forecasting"),
    "stockout": ("Stockout Intelligence", "analytics.stockout"),
    "expiry": ("Expiry Intelligence", "analytics.expiry"),
    "facilities": ("Facilities & Goa Map", "facilities.index"),
    "redistribution": ("Smart Redistribution", "workspace.redistribution"),
}
VALID_PREFERRED_DAYS = (7, 14, 21, 30)

NOTIFICATION_FIELDS = (
    "notify_critical_stockout",
    "notify_high_stockout",
    "notify_expiry_warning",
    "notify_delayed_delivery",
    "notify_redistribution",
    "notify_procurement",
    "notify_in_app_toasts",
)

DEFAULT_WIDGETS = {
    "ai_summary": True,
    "priority_actions": True,
    "analytics": True,
    "network_activity": True,
    "redistribution_preview": True,
    "deliveries_preview": True,
}

WIDGET_LABELS = {
    "ai_summary": "AI Intelligence Summary briefing",
    "priority_actions": "Priority Action List (top shortages & expiries)",
    "analytics": "Compact Dashboard Charts",
    "network_activity": "Network Activity & Audit Timeline",
    "redistribution_preview": "Redistribution Opportunities Preview",
    "deliveries_preview": "Upcoming Deliveries Snapshot",
}


def default_preferences():
    """Return a clean default preferences dict matching schema defaults."""
    return {
        "theme": "light",
        "density": "comfortable",
        "default_landing": "dashboard",
        "preferred_days": 21,
        "sidebar_collapsed": False,
        "notify_critical_stockout": True,
        "notify_high_stockout": True,
        "notify_expiry_warning": True,
        "notify_delayed_delivery": True,
        "notify_redistribution": True,
        "notify_procurement": True,
        "notify_in_app_toasts": True,
        "widgets": dict(DEFAULT_WIDGETS),
    }


def _parse_widgets(raw_json):
    widgets = dict(DEFAULT_WIDGETS)
    if not raw_json:
        return widgets
    try:
        parsed = json.loads(raw_json)
    except (TypeError, ValueError):
        return widgets
    if isinstance(parsed, dict):
        for key in DEFAULT_WIDGETS:
            if key in parsed:
                widgets[key] = bool(parsed[key])
    return widgets


def get_user_preferences(db, user_id):
    """Fetch persisted preferences for user_id, falling back safely to defaults."""
    if user_id is None:
        return default_preferences()
    row = db.execute(
        "SELECT * FROM user_preferences WHERE user_id = ?",
        (user_id,),
    ).fetchone()
    if row is None:
        return default_preferences()

    return {
        "theme": row["theme"] if row["theme"] in VALID_THEMES else "light",
        "density": row["density"] if row["density"] in VALID_DENSITIES else "comfortable",
        "default_landing": (
            row["default_landing"] if row["default_landing"] in VALID_LANDINGS else "dashboard"
        ),
        "preferred_days": (
            row["preferred_days"] if row["preferred_days"] in VALID_PREFERRED_DAYS else 21
        ),
        "sidebar_collapsed": bool(row["sidebar_collapsed"]),
        "notify_critical_stockout": bool(row["notify_critical_stockout"]),
        "notify_high_stockout": bool(row["notify_high_stockout"]),
        "notify_expiry_warning": bool(row["notify_expiry_warning"]),
        "notify_delayed_delivery": bool(row["notify_delayed_delivery"]),
        "notify_redistribution": bool(row["notify_redistribution"]),
        "notify_procurement": bool(row["notify_procurement"]),
        "notify_in_app_toasts": bool(row["notify_in_app_toasts"]),
        "widgets": _parse_widgets(row["widgets_json"]),
        "updated_at": row["updated_at"],
    }


def upsert_user_preferences(db, user_id, updates):
    """Merge validated updates into user_preferences and return the saved state."""
    current = get_user_preferences(db, user_id)
    merged = {
        "theme": updates.get("theme", current["theme"]),
        "density": updates.get("density", current["density"]),
        "default_landing": updates.get("default_landing", current["default_landing"]),
        "preferred_days": updates.get("preferred_days", current["preferred_days"]),
        "sidebar_collapsed": bool(updates.get("sidebar_collapsed", current["sidebar_collapsed"])),
        "widgets": {
            key: bool(updates["widgets"].get(key, current["widgets"][key]))
            if "widgets" in updates else current["widgets"][key]
            for key in DEFAULT_WIDGETS
        },
    }
    for field in NOTIFICATION_FIELDS:
        merged[field] = bool(updates.get(field, current[field]))

    db.execute(
        """
        INSERT INTO user_preferences (
            user_id, theme, density, default_landing, preferred_days, sidebar_collapsed,
            notify_critical_stockout, notify_high_stockout, notify_expiry_warning,
            notify_delayed_delivery, notify_redistribution, notify_procurement,
            notify_in_app_toasts, widgets_json, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
        ON CONFLICT(user_id) DO UPDATE SET
            theme = excluded.theme,
            density = excluded.density,
            default_landing = excluded.default_landing,
            preferred_days = excluded.preferred_days,
            sidebar_collapsed = excluded.sidebar_collapsed,
            notify_critical_stockout = excluded.notify_critical_stockout,
            notify_high_stockout = excluded.notify_high_stockout,
            notify_expiry_warning = excluded.notify_expiry_warning,
            notify_delayed_delivery = excluded.notify_delayed_delivery,
            notify_redistribution = excluded.notify_redistribution,
            notify_procurement = excluded.notify_procurement,
            notify_in_app_toasts = excluded.notify_in_app_toasts,
            widgets_json = excluded.widgets_json,
            updated_at = datetime('now')
        """,
        (
            user_id,
            merged["theme"],
            merged["density"],
            merged["default_landing"],
            int(merged["preferred_days"]),
            1 if merged["sidebar_collapsed"] else 0,
            1 if merged["notify_critical_stockout"] else 0,
            1 if merged["notify_high_stockout"] else 0,
            1 if merged["notify_expiry_warning"] else 0,
            1 if merged["notify_delayed_delivery"] else 0,
            1 if merged["notify_redistribution"] else 0,
            1 if merged["notify_procurement"] else 0,
            1 if merged["notify_in_app_toasts"] else 0,
            json.dumps(merged["widgets"], sort_keys=True),
        ),
    )
    db.commit()
    return get_user_preferences(db, user_id)
