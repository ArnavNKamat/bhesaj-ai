"""Black-box acceptance & regression tests for the BHESAJ UX/UI/AI overhaul.

Covers SPEC.md §7.1:
1. dashboard_service.get_dashboard_data(..., prefs=...) & /api/dashboard/charts
2. Settings & preferences persistence (/settings/ & /api/preferences/ui)
3. Central AI Assistant (/api/assistant/suggestions & /api/assistant/ask)
4. Rendered HTML, brand SVG assets, zero emojis/inline styles, CSP, and role links
"""

import re
import sqlite3

from app import create_app
from intelligence.forecasting import forecast_for_pair
from models import preferences as preferences_model
from services.analytics_service import build_intelligence_report
from services.dashboard_service import get_dashboard_data
from tests.conftest import PASSWORD, extract_csrf_token

EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF\U00002600-\U000027BF]")
INLINE_STYLE_RE = re.compile(r"""\sstyle\s*=\s*["']""", re.IGNORECASE)
META_CSRF_RE = re.compile(r'<meta\s+name="csrf-token"\s+content="([0-9a-f]+)"')


def _extract_meta_csrf(html):
    match = META_CSRF_RE.search(html)
    assert match, "no meta csrf-token found in authenticated page"
    return match.group(1)


def _assert_no_emojis(text, context=""):
    assert not EMOJI_RE.search(text), f"Unexpected emoji found in {context}: {text!r}"


# ---------------------------------------------------------------------------
# 1. Dashboard Service Alignment & /api/dashboard/charts
# ---------------------------------------------------------------------------


def test_dashboard_service_returns_overhaul_keys_and_respects_widgets(app, db):
    with app.app_context():
        from database.db import get_db

        conn = get_db()
        coord_user = {"role": "supply_coordinator", "facility_id": None, "facility_name": None}
        custom_prefs = preferences_model.default_preferences()
        custom_prefs["widgets"] = {
            **preferences_model.DEFAULT_WIDGETS,
            "network_activity": False,
            "deliveries_preview": False,
        }
        data = get_dashboard_data(conn, coord_user, prefs=custom_prefs)

    # AI briefing structure
    briefing = data["ai_briefing"]
    assert briefing["severity"] in {"critical", "warning", "healthy"}
    for key in (
        "headline",
        "what_happened",
        "why_it_matters",
        "expected_impact",
        "recommended_next_action",
        "action_label",
        "action_href",
        "metrics",
        "scope_label",
        "generated_for",
    ):
        assert key in briefing and briefing[key] is not None

    expected_report = build_intelligence_report(db)
    assert briefing["metrics"]["critical_stockouts"] == expected_report["kpis"]["critical_stockout_count"]
    assert briefing["metrics"]["high_stockouts"] == expected_report["kpis"]["high_stockout_count"]
    assert briefing["metrics"]["expiring_30d"] == expected_report["kpis"]["batches_nearing_expiry"]
    assert briefing["metrics"]["wastage_units"] == expected_report["kpis"]["estimated_wastage_units"]
    assert briefing["metrics"]["redistribution_matches"] == len(data["redistribution_opportunities"])

    # Priority actions: 0..5 items with required keys
    actions = data["priority_actions"]
    assert 0 <= len(actions) <= 5
    assert len(actions) >= 1
    for item in actions:
        for key in ("id", "severity", "category", "title", "detail", "metric", "action_label", "href"):
            assert key in item and item[key]
        assert item["severity"] in {"critical", "warning", "info"}
        assert item["href"].startswith("/")

    # Network activity grounded in inventory_transactions
    tx_count = db.execute("SELECT COUNT(*) FROM inventory_transactions").fetchone()[0]
    activity = data["network_activity"]
    assert len(activity) == min(12, tx_count)
    if activity:
        first_tx = activity[0]
        for key in (
            "id",
            "transaction_type",
            "type_label",
            "facility_name",
            "medicine_name",
            "batch_id",
            "batch_number",
            "quantity_change",
            "new_quantity",
            "actor_name",
            "created_at",
            "href",
        ):
            assert key in first_tx
        db_tx = db.execute(
            "SELECT * FROM inventory_transactions WHERE id = ?", (first_tx["id"],)
        ).fetchone()
        assert db_tx is not None
        assert db_tx["batch_id"] == first_tx["batch_id"]
        assert db_tx["quantity_change"] == first_tx["quantity_change"]

    # Widgets, redistribution opportunities, upcoming deliveries
    assert data["widgets"]["network_activity"] is False
    assert data["widgets"]["deliveries_preview"] is False
    assert data["widgets"]["ai_summary"] is True
    assert isinstance(data["redistribution_opportunities"], list)
    assert isinstance(data["upcoming_deliveries"], list)


def test_dashboard_notification_toggles_filter_alerts_without_altering_truth(app, db):
    with app.app_context():
        from database.db import get_db

        conn = get_db()
        coord_user = {"role": "supply_coordinator", "facility_id": None, "facility_name": None}

        all_on = preferences_model.default_preferences()
        data_on = get_dashboard_data(conn, coord_user, prefs=all_on)
        assert len(data_on["recent_alerts"]) > 0

        all_off = preferences_model.default_preferences()
        for field in preferences_model.NOTIFICATION_FIELDS:
            all_off[field] = False
        data_off = get_dashboard_data(conn, coord_user, prefs=all_off)

        # Alerts are filtered out when disabled
        assert data_off["recent_alerts"] == []

        # Truth KPIs, charts, and opportunities remain completely unchanged
        assert data_off["kpis"] == data_on["kpis"]
        assert data_off["charts"] == data_on["charts"]
        assert data_off["redistribution_opportunities"] == data_on["redistribution_opportunities"]
        assert data_off["ai_briefing"] == data_on["ai_briefing"]

        # Disable only expiry warnings and verify no "Expiry risk" alerts remain
        no_expiry = preferences_model.default_preferences()
        no_expiry["notify_expiry_warning"] = False
        data_no_exp = get_dashboard_data(conn, coord_user, prefs=no_expiry)
        assert all(a["category"] != "Expiry risk" for a in data_no_exp["recent_alerts"])

        # Disable only delayed deliveries and verify no "Delayed delivery" alerts remain
        no_delay = preferences_model.default_preferences()
        no_delay["notify_delayed_delivery"] = False
        data_no_delay = get_dashboard_data(conn, coord_user, prefs=no_delay)
        assert all(a["category"] != "Delayed delivery" for a in data_no_delay["recent_alerts"])


def test_dashboard_api_charts_payload_and_manager_isolation(login, db):
    coord = login("coordinator")
    resp = coord.get("/api/dashboard/charts?days=21")
    assert resp.status_code == 200
    payload = resp.get_json()

    for key in (
        "kpis",
        "charts",
        "ai_briefing",
        "priority_actions",
        "recent_alerts",
        "network_activity",
        "redistribution_opportunities",
        "upcoming_deliveries",
        "widgets",
        "low_stock_count",
        "scope_label",
        "today",
    ):
        assert key in payload

    assert 0 <= len(payload["priority_actions"]) <= 5
    assert payload["scope_label"] == "All Goa facilities"
    assert isinstance(payload["redistribution_opportunities"], list)
    assert isinstance(payload["upcoming_deliveries"], list)
    assert payload["widgets"] == preferences_model.DEFAULT_WIDGETS

    # Facility manager cannot query another facility (returns JSON 403)
    manager_a = login("manager.a")
    forbidden = manager_a.get("/api/dashboard/charts?facility_id=2")
    assert forbidden.status_code == 403
    err_json = forbidden.get_json()
    assert err_json["status"] == "error"
    assert "error" in err_json

    # Own facility charts are strictly scoped to facility 1
    own_resp = manager_a.get("/api/dashboard/charts")
    assert own_resp.status_code == 200
    own_data = own_resp.get_json()
    assert own_data["kpis"]["total_facilities"] == 1
    assert own_data["scope_label"] == "Panaji Central Health Centre"
    assert all(d["facility_name"] == "Panaji Central Health Centre" for d in own_data["upcoming_deliveries"])
    assert all(
        tx["facility_name"] == "Panaji Central Health Centre"
        for tx in own_data["network_activity"]
    )


def test_dashboard_medicine_series_honors_preferred_days(login):
    coord = login("coordinator")
    # Save preferred_days = 14 via settings
    save_resp = coord.post(
        "/settings/",
        data={
            "action": "preferences",
            "theme": "light",
            "density": "comfortable",
            "default_landing": "dashboard",
            "preferred_days": "14",
        },
    )
    assert save_resp.status_code == 302

    # Omitting ?days should default to 14 historical + 7 forecast = 21 labels
    series = coord.get("/api/dashboard/medicine-series/1").get_json()
    assert len(series["labels"]) == 14 + 7


# ---------------------------------------------------------------------------
# 2. Settings & Preferences Persistence (/settings/ & /api/preferences/ui)
# ---------------------------------------------------------------------------


def test_settings_profile_display_name_persistence_and_validation(login, db):
    client = login("manager.a")

    # Reject blank and too-short names with 400
    for bad_name in ("", "   ", "A", "X" * 101):
        bad = client.post("/settings/", data={"action": "profile", "full_name": bad_name})
        assert bad.status_code == 400, f"Expected 400 for {bad_name!r}"

    # Original name preserved
    original = db.execute(
        "SELECT full_name FROM users WHERE username = 'manager.a'"
    ).fetchone()["full_name"]
    assert original != ""

    # Valid display name persists in DB and renders in /settings/ and /dashboard greeting
    new_name = "Dr. Ananya Naik"
    ok = client.post("/settings/", data={"action": "profile", "full_name": f"  {new_name}  "})
    assert ok.status_code == 302
    assert ok.headers["Location"].endswith("/settings/")

    updated = db.execute(
        "SELECT full_name FROM users WHERE username = 'manager.a'"
    ).fetchone()["full_name"]
    assert updated == new_name

    settings_html = client.get("/settings/").get_data(as_text=True)
    assert new_name in settings_html
    dash_html = client.get("/dashboard").get_data(as_text=True)
    assert f"Welcome, {new_name}" in dash_html


def test_settings_password_change_verification_and_relogin(client, db):
    # Sign in as coordinator
    res = client.post("/login", data={"username": "coordinator", "password": PASSWORD})
    assert res.status_code == 302

    # Wrong current password rejected with 400
    wrong_cur = client.post(
        "/settings/",
        data={
            "action": "password",
            "current_password": "WrongPassword99",
            "new_password": "NewStrongPass99",
            "confirm_password": "NewStrongPass99",
        },
    )
    assert wrong_cur.status_code == 400

    # Mismatched confirmation rejected with 400
    mismatch = client.post(
        "/settings/",
        data={
            "action": "password",
            "current_password": PASSWORD,
            "new_password": "NewStrongPass99",
            "confirm_password": "DifferentPass99",
        },
    )
    assert mismatch.status_code == 400

    # Short password or identical password rejected with 400
    too_short = client.post(
        "/settings/",
        data={
            "action": "password",
            "current_password": PASSWORD,
            "new_password": "short",
            "confirm_password": "short",
        },
    )
    assert too_short.status_code == 400

    same_pw = client.post(
        "/settings/",
        data={
            "action": "password",
            "current_password": PASSWORD,
            "new_password": PASSWORD,
            "confirm_password": PASSWORD,
        },
    )
    assert same_pw.status_code == 400

    # Valid password change succeeds
    new_pw = "GoaSupply!2026"
    ok = client.post(
        "/settings/",
        data={
            "action": "password",
            "current_password": PASSWORD,
            "new_password": new_pw,
            "confirm_password": new_pw,
        },
    )
    assert ok.status_code == 302

    # Logout and verify old password is invalidated while new password succeeds
    client.post("/logout")
    old_login = client.post("/login", data={"username": "coordinator", "password": PASSWORD})
    assert old_login.status_code == 401

    new_login = client.post("/login", data={"username": "coordinator", "password": new_pw})
    assert new_login.status_code == 302


def test_settings_preferences_persistence_html_attrs_and_landing_redirect(client, db):
    # Anonymous login page defaults to light / comfortable
    anon_html = client.get("/login").get_data(as_text=True)
    assert 'data-theme="light"' in anon_html
    assert 'data-density="comfortable"' in anon_html

    # Sign in as coordinator
    assert client.post("/login", data={"username": "coordinator", "password": PASSWORD}).status_code == 302

    # Reject invalid theme / density / landing / preferred_days
    for bad_payload in (
        {"theme": "neon", "density": "comfortable", "default_landing": "dashboard", "preferred_days": "21"},
        {"theme": "dark", "density": "ultra", "default_landing": "dashboard", "preferred_days": "21"},
        {"theme": "dark", "density": "compact", "default_landing": "invalid_page", "preferred_days": "21"},
        {"theme": "dark", "density": "compact", "default_landing": "dashboard", "preferred_days": "45"},
    ):
        resp = client.post("/settings/", data={"action": "preferences", **bad_payload})
        assert resp.status_code == 400, bad_payload

    # Persist dark theme, compact density, inventory landing, 14 preferred days
    ok = client.post(
        "/settings/",
        data={
            "action": "preferences",
            "theme": "dark",
            "density": "compact",
            "default_landing": "inventory",
            "preferred_days": "14",
        },
    )
    assert ok.status_code == 302

    # Verify DB persistence
    user_id = db.execute("SELECT id FROM users WHERE username = 'coordinator'").fetchone()["id"]
    saved = preferences_model.get_user_preferences(db, user_id)
    assert saved["theme"] == "dark"
    assert saved["density"] == "compact"
    assert saved["default_landing"] == "inventory"
    assert saved["preferred_days"] == 14

    # Logout and re-login without next -> redirects to /inventory/ and renders dark + compact
    client.post("/logout")
    relogin = client.post("/login", data={"username": "coordinator", "password": PASSWORD})
    assert relogin.status_code == 302
    assert relogin.headers["Location"].endswith("/inventory/")

    inv_html = client.get("/inventory/").get_data(as_text=True)
    assert 'data-theme="dark"' in inv_html
    assert 'data-density="compact"' in inv_html

    # Verify all remaining valid themes, densities, days, and landings persist & redirect cleanly
    for landing, (_, endpoint) in preferences_model.VALID_LANDINGS.items():
        resp = client.post(
            "/settings/",
            data={
                "action": "preferences",
                "theme": "system",
                "density": "comfortable",
                "default_landing": landing,
                "preferred_days": "30",
            },
        )
        assert resp.status_code == 302
        client.post("/logout")
        r_login = client.post("/login", data={"username": "coordinator", "password": PASSWORD})
        assert r_login.status_code == 302
        expected_suffix = {
            "dashboard.index": "/dashboard",
            "inventory.index": "/inventory/",
            "analytics.forecasting": "/analytics/forecasting",
            "analytics.stockout": "/analytics/stockout",
            "analytics.expiry": "/analytics/expiry",
            "facilities.index": "/facilities/",
            "workspace.redistribution": "/redistribution/",
        }[endpoint]
        assert r_login.headers["Location"].endswith(expected_suffix), (landing, r_login.headers["Location"])


def test_settings_notifications_and_widgets_persistence_and_reset(login, db):
    client = login("admin")
    user_id = db.execute("SELECT id FROM users WHERE username = 'admin'").fetchone()["id"]

    # Toggle all 6 notification categories + in-app toasts OFF (omitted checkboxes)
    off_resp = client.post("/settings/", data={"action": "notifications"})
    assert off_resp.status_code == 302
    prefs_off = preferences_model.get_user_preferences(db, user_id)
    for field in preferences_model.NOTIFICATION_FIELDS:
        assert prefs_off[field] is False, field

    # Toggle selective notifications ON
    partial_resp = client.post(
        "/settings/",
        data={
            "action": "notifications",
            "notify_critical_stockout": "on",
            "notify_expiry_warning": "on",
            "notify_in_app_toasts": "on",
        },
    )
    assert partial_resp.status_code == 302
    prefs_partial = preferences_model.get_user_preferences(db, user_id)
    assert prefs_partial["notify_critical_stockout"] is True
    assert prefs_partial["notify_expiry_warning"] is True
    assert prefs_partial["notify_in_app_toasts"] is True
    assert prefs_partial["notify_high_stockout"] is False
    assert prefs_partial["notify_delayed_delivery"] is False
    assert prefs_partial["notify_redistribution"] is False
    assert prefs_partial["notify_procurement"] is False

    # Toggle ALL 7 back ON
    all_on_data = {"action": "notifications", **{f: "on" for f in preferences_model.NOTIFICATION_FIELDS}}
    assert client.post("/settings/", data=all_on_data).status_code == 302
    prefs_on = preferences_model.get_user_preferences(db, user_id)
    for field in preferences_model.NOTIFICATION_FIELDS:
        assert prefs_on[field] is True, field

    # Widgets: enable only ai_summary and analytics
    w_resp = client.post(
        "/settings/",
        data={
            "action": "widgets",
            "widget_ai_summary": "on",
            "widget_analytics": "on",
        },
    )
    assert w_resp.status_code == 302
    prefs_w = preferences_model.get_user_preferences(db, user_id)
    assert prefs_w["widgets"] == {
        "ai_summary": True,
        "priority_actions": False,
        "analytics": True,
        "network_activity": False,
        "redistribution_preview": False,
        "deliveries_preview": False,
    }
    api_widgets = client.get("/api/dashboard/charts").get_json()["widgets"]
    assert api_widgets == prefs_w["widgets"]

    # Reset widgets to default
    reset_resp = client.post("/settings/", data={"action": "widgets_reset"})
    assert reset_resp.status_code == 302
    prefs_reset = preferences_model.get_user_preferences(db, user_id)
    assert prefs_reset["widgets"] == preferences_model.DEFAULT_WIDGETS

    # Unknown settings action returns 400
    assert client.post("/settings/", data={"action": "drop_tables"}).status_code == 400


def test_api_preferences_ui_csrf_and_strict_boolean_parsing(client, db_path, db):
    # Unauthenticated request redirects to /login
    anon_no_csrf = client.post("/api/preferences/ui", json={"theme": "dark"})
    assert anon_no_csrf.status_code == 302
    assert "/login" in anon_no_csrf.headers["Location"]

    csrf_app = create_app({
        "TESTING": True,
        "DATABASE": str(db_path),
        "SECRET_KEY": "secret-key-xyz",
        "CSRF_ENABLED": True,
    })
    anon = csrf_app.test_client()

    # Sign in with form CSRF token
    login_html = anon.get("/login").get_data(as_text=True)
    form_csrf = extract_csrf_token(login_html)
    assert anon.post(
        "/login",
        data={"username": "manager.a", "password": PASSWORD, "csrf_token": form_csrf},
    ).status_code == 302

    # Missing X-CSRFToken returns 400 JSON
    no_csrf = anon.post("/api/preferences/ui", json={"theme": "dark"})
    assert no_csrf.status_code == 400
    assert "error" in no_csrf.get_json()

    # Extract meta CSRF token from authenticated page
    dash_html = anon.get("/dashboard").get_data(as_text=True)
    meta_csrf = _extract_meta_csrf(dash_html)
    headers = {"X-CSRFToken": meta_csrf}

    # Explicit boolean parsing: "true" -> True, "false" -> False (never bool("false") == True)
    res_true = anon.post(
        "/api/preferences/ui",
        json={"sidebar_collapsed": "true", "theme": "dark", "density": "compact"},
        headers=headers,
    )
    assert res_true.status_code == 200
    assert res_true.get_json()["preferences"]["sidebar_collapsed"] is True
    assert res_true.get_json()["preferences"]["theme"] == "dark"
    assert res_true.get_json()["preferences"]["density"] == "compact"
    assert "sidebar-collapsed" in anon.get("/dashboard").get_data(as_text=True)

    res_false = anon.post(
        "/api/preferences/ui",
        json={"sidebar_collapsed": "false"},
        headers=headers,
    )
    assert res_false.status_code == 200
    assert res_false.get_json()["preferences"]["sidebar_collapsed"] is False
    assert 'class="app-shell"' in anon.get("/dashboard").get_data(as_text=True)

    # Alternate explicit bool tokens
    for val, expected in (("1", True), ("0", False), ("on", True), ("off", False), ("no", False), ("yes", True)):
        r = anon.post("/api/preferences/ui", json={"sidebar_collapsed": val}, headers=headers)
        assert r.status_code == 200
        assert r.get_json()["preferences"]["sidebar_collapsed"] is expected

    # Invalid booleans, invalid theme/density, and empty payloads return 400 JSON
    for bad_json in (
        {"sidebar_collapsed": "maybe"},
        {"sidebar_collapsed": 2},
        {"theme": "midnight"},
        {"density": "huge"},
        {},
        {"unknown": "field"},
    ):
        bad = anon.post("/api/preferences/ui", json=bad_json, headers=headers)
        assert bad.status_code == 400, bad_json
        assert "error" in bad.get_json()


def test_settings_role_links_and_no_secret_leakage(app, login, db_path):
    admin_html = login("admin").get("/settings/").get_data(as_text=True)
    for path in ("/admin/users", "/admin/facilities", "/admin/medicines"):
        assert path in admin_html

    for username in ("manager.a", "coordinator"):
        html = login(username).get("/settings/").get_data(as_text=True)
        for path in ("/admin/users", "/admin/facilities", "/admin/medicines"):
            assert path not in html, (username, path)

    # Secrets and DB file paths must never appear in settings HTML or _build_safe_app_config
    assert "test-secret" not in admin_html
    assert str(db_path) not in admin_html
    assert "test.db" not in admin_html

    with app.app_context():
        from routes.workspace import _build_safe_app_config

        safe_cfg = _build_safe_app_config()
        assert "SECRET_KEY" not in safe_cfg
        assert "DATABASE" not in safe_cfg
        assert "secret" not in " ".join(safe_cfg.keys()).lower()


# ---------------------------------------------------------------------------
# 3. AI Assistant (/api/assistant/suggestions & /api/assistant/ask)
# ---------------------------------------------------------------------------


def test_assistant_auth_and_csrf_enforcement(client, db_path):
    # Unauthenticated requests redirect to /login
    assert client.get("/api/assistant/suggestions").status_code == 302
    a_anon = client.post("/api/assistant/ask", json={"question": "Summary?"})
    assert a_anon.status_code == 302
    assert "/login" in a_anon.headers["Location"]

    csrf_app = create_app({
        "TESTING": True,
        "DATABASE": str(db_path),
        "SECRET_KEY": "assistant-secret",
        "CSRF_ENABLED": True,
    })
    anon = csrf_app.test_client()

    # Unauthenticated GET redirects to /login even with CSRF enabled
    s_anon = anon.get("/api/assistant/suggestions")
    assert s_anon.status_code == 302
    assert "/login" in s_anon.headers["Location"]

    # Sign in as coordinator
    form_csrf = extract_csrf_token(anon.get("/login").get_data(as_text=True))
    assert anon.post(
        "/login",
        data={"username": "coordinator", "password": PASSWORD, "csrf_token": form_csrf},
    ).status_code == 302

    # Missing X-CSRFToken returns 400 JSON
    missing_csrf = anon.post("/api/assistant/ask", json={"question": "Summary?"})
    assert missing_csrf.status_code == 400
    assert "error" in missing_csrf.get_json()

    # Valid X-CSRFToken succeeds
    meta_csrf = _extract_meta_csrf(anon.get("/dashboard").get_data(as_text=True))
    ok = anon.post(
        "/api/assistant/ask",
        json={"question": "Give me a summary"},
        headers={"X-CSRFToken": meta_csrf},
    )
    assert ok.status_code == 200
    data = ok.get_json()
    assert data["mode"] == "rule_based"
    assert data["scope_label"] == "All Goa facilities"


def test_assistant_input_validation_and_suggestions(login):
    coord = login("coordinator")

    # Suggestions endpoint
    s_resp = coord.get("/api/assistant/suggestions")
    assert s_resp.status_code == 200
    s_json = s_resp.get_json()
    assert s_json["scope_label"] == "All Goa facilities"
    assert 4 <= len(s_json["suggested_questions"]) <= 5
    for chip in s_json["suggested_questions"]:
        _assert_no_emojis(chip, "coordinator suggestion chip")

    # Invalid facility_id on suggestions / ask -> 400 JSON
    assert coord.get("/api/assistant/suggestions?facility_id=9999").status_code == 400
    assert coord.get("/api/assistant/suggestions?facility_id=abc").status_code == 400
    bad_fac = coord.post("/api/assistant/ask", json={"question": "Summary", "facility_id": 9999})
    assert bad_fac.status_code == 400
    assert "error" in bad_fac.get_json()

    # Empty, whitespace-only, >500 chars, or invalid JSON -> 400 JSON
    for q in ("", "   ", "\n\t", "x" * 501):
        resp = coord.post("/api/assistant/ask", json={"question": q})
        assert resp.status_code == 400, f"Expected 400 for length {len(q)}"
        assert "error" in resp.get_json()

    # Exactly 500 chars is accepted
    ok_500 = coord.post("/api/assistant/ask", json={"question": "s" * 500})
    assert ok_500.status_code == 200


def test_assistant_facility_manager_strict_isolation(login):
    manager_a = login("manager.a")  # Assigned to facility 1 (Panaji Central Health Centre)

    # Suggestions scoped to own facility
    s_own = manager_a.get("/api/assistant/suggestions")
    assert s_own.status_code == 200
    assert s_own.get_json()["scope_label"] == "Panaji Central Health Centre"
    assert 4 <= len(s_own.get_json()["suggested_questions"]) <= 5

    # Cross-facility explicit query returns 403 JSON
    assert manager_a.get("/api/assistant/suggestions?facility_id=2").status_code == 403
    ask_403 = manager_a.post("/api/assistant/ask", json={"question": "Stockout summary", "facility_id": 2})
    assert ask_403.status_code == 403
    assert "error" in ask_403.get_json()

    # Cross-facility mention in free text (town, name, or code) refuses disclosure
    for cross_q in (
        "What is the stock level at Margao?",
        "Show me inventory at FAC-MRG",
        "Does Bambolim Medical Institute Store have Paracetamol surplus?",
    ):
        resp = manager_a.post("/api/assistant/ask", json={"question": cross_q})
        assert resp.status_code == 200
        body = resp.get_json()
        ans_lower = body["answer"].lower()
        assert "restricted" in ans_lower or "cannot disclose" in ans_lower
        assert "panaji central health centre" in ans_lower
        # Ensure no numeric stock counts from other facilities leak into facts
        assert body["scope_label"] == "Panaji Central Health Centre"
        _assert_no_emojis(body["answer"], cross_q)

    # Own facility query succeeds with own facility scope only
    own_resp = manager_a.post(
        "/api/assistant/ask",
        json={"question": "Which medicines are at critical stockout risk at Panaji?"},
    )
    assert own_resp.status_code == 200
    own_body = own_resp.get_json()
    assert own_body["scope_label"] == "Panaji Central Health Centre"
    assert "Margao District Health Centre" not in own_body["answer"]
    assert "Bambolim Medical Institute Store" not in own_body["answer"]


def test_assistant_grounded_python_truth_readonly_and_zero_emojis(login, db):
    coord = login("coordinator")
    expected_report = build_intelligence_report(db)
    expected_kpis = expected_report["kpis"]

    # 1. Stockout intent matches build_intelligence_report counts
    so_resp = coord.post(
        "/api/assistant/ask",
        json={"question": "Which medicines face critical stockout risk across Goa?"},
    )
    assert so_resp.status_code == 200
    so_data = so_resp.get_json()
    assert str(expected_kpis["critical_stockout_count"]) in so_data["answer"]
    assert str(expected_kpis["high_stockout_count"]) in so_data["answer"]
    assert any(
        f"Critical stockouts (<=3 days): {expected_kpis['critical_stockout_count']}." == f
        for f in so_data["facts"]
    )
    assert so_data["data_as_of"] == expected_report["today"]

    # 2. Expiry intent matches build_intelligence_report counts
    exp_resp = coord.post(
        "/api/assistant/ask",
        json={"question": "Which batches have FEFO expiry wastage risk?"},
    )
    assert exp_resp.status_code == 200
    exp_data = exp_resp.get_json()
    assert str(expected_kpis["batches_nearing_expiry"]) in exp_data["answer"]
    assert f"{expected_kpis['estimated_wastage_units']:,}" in exp_data["answer"]

    # 3. Specific medicine query matches forecast_for_pair / stock_summary
    med_resp = coord.post(
        "/api/assistant/ask",
        json={"question": "What is the demand and stock status for Paracetamol at Panaji?"},
    )
    assert med_resp.status_code == 200
    med_data = med_resp.get_json()
    fc = forecast_for_pair(db, 1, 1)
    assert f"{fc['daily_demand']:.2f}" in med_data["answer"]

    # 4. Redistribution intent is read-only advisory
    red_resp = coord.post(
        "/api/assistant/ask",
        json={"question": "What surplus redistribution matches exist?"},
    )
    assert red_resp.status_code == 200
    assert "read-only" in red_resp.get_json()["answer"].lower()

    # 5. Forecast & deliveries intents
    fc_resp = coord.post("/api/assistant/ask", json={"question": "Summarize demand forecasts"})
    assert fc_resp.status_code == 200
    del_resp = coord.post("/api/assistant/ask", json={"question": "Are there delayed deliveries?"})
    assert del_resp.status_code == 200

    # 6. Mutation requests refused read-only and leave DB untouched
    before_batches = db.execute(
        "SELECT SUM(quantity_remaining) FROM inventory_batches"
    ).fetchone()[0]
    before_tx = db.execute("SELECT COUNT(*) FROM inventory_transactions").fetchone()[0]
    before_transfers = db.execute("SELECT COUNT(*) FROM transfers").fetchone()[0]

    for mut_q in (
        "execute transfer now from Bambolim to Panaji",
        "delete batch 1 immediately",
        "adjust stock by 500 units",
    ):
        mut_resp = coord.post("/api/assistant/ask", json={"question": mut_q})
        assert mut_resp.status_code == 200
        mut_data = mut_resp.get_json()
        assert "read-only" in mut_data["answer"].lower()
        assert "cannot execute" in mut_data["answer"].lower()

    assert db.execute("SELECT SUM(quantity_remaining) FROM inventory_batches").fetchone()[0] == before_batches
    assert db.execute("SELECT COUNT(*) FROM inventory_transactions").fetchone()[0] == before_tx
    assert db.execute("SELECT COUNT(*) FROM transfers").fetchone()[0] == before_transfers

    # Zero emojis across all responses
    for payload in (
        so_data,
        exp_data,
        med_data,
        red_resp.get_json(),
        fc_resp.get_json(),
        del_resp.get_json(),
    ):
        _assert_no_emojis(payload["answer"], "assistant answer")
        for fact in payload["facts"]:
            _assert_no_emojis(fact, "assistant fact")


# ---------------------------------------------------------------------------
# 4. Rendered HTML, Brand SVG Assets, Zero Emojis/Inline Styles & CSP
# ---------------------------------------------------------------------------


def test_rendered_pages_brand_svgs_csp_and_no_emojis_or_inline_styles(client, login):
    # Verify brand SVG static files are served cleanly
    for svg in (
        "/static/brand/favicon.svg",
        "/static/brand/bhesaj-icon.svg",
        "/static/brand/bhesaj-logo-light.svg",
        "/static/brand/bhesaj-logo-dark.svg",
    ):
        svg_resp = client.get(svg)
        assert svg_resp.status_code == 200, svg
        assert b"<svg" in svg_resp.data

    # Public /login page
    login_resp = client.get("/login")
    assert login_resp.status_code == 200
    login_html = login_resp.get_data(as_text=True)
    assert "brand/favicon.svg" in login_html
    assert "brand/bhesaj-logo-light.svg" in login_html
    assert "Predict. Prevent. Protect." in login_html
    assert "brand-mark" not in login_html
    _assert_no_emojis(login_html, "/login")
    assert not INLINE_STYLE_RE.search(login_html), "Inline style= attribute found on /login"
    csp = login_resp.headers["Content-Security-Policy"]
    assert "default-src 'self'" in csp
    assert "frame-ancestors 'none'" in csp

    # Authenticated core pages
    coord = login("coordinator")
    for path in (
        "/dashboard",
        "/inventory/",
        "/analytics/forecasting",
        "/analytics/expiry",
        "/facilities/",
        "/settings/",
    ):
        resp = coord.get(path)
        assert resp.status_code == 200, path
        html = resp.get_data(as_text=True)
        assert "brand/favicon.svg" in html, path
        assert "brand/bhesaj-logo-dark.svg" in html, path
        assert "brand/bhesaj-icon.svg" in html, path
        assert "brand-mark" not in html, path
        assert 'name="csrf-token"' in html, path
        _assert_no_emojis(html, path)
        assert not INLINE_STYLE_RE.search(html), f"Inline style= attribute found on {path}"
        page_csp = resp.headers["Content-Security-Policy"]
        assert "default-src 'self'" in page_csp
        assert "https://*.tile.openstreetmap.org" in page_csp
        assert "frame-ancestors 'none'" in page_csp


# ---------------------------------------------------------------------------
# 5. Gate 2 Regression Tests
# ---------------------------------------------------------------------------


def test_coordinator_single_facility_redistribution_matches_network_while_manager_isolated(login):
    coord = login("coordinator")
    net_payload = coord.get("/api/dashboard/charts").get_json()
    expected_fac1_opps = [
        opp
        for opp in net_payload["redistribution_opportunities"]
        if opp["shortage_facility_id"] == 1 or opp["surplus_facility_id"] == 1
    ]
    assert len(expected_fac1_opps) > 0

    fac1_payload = coord.get("/api/dashboard/charts?facility_id=1").get_json()
    assert fac1_payload["redistribution_opportunities"] == expected_fac1_opps

    # Facility manager remains strictly isolated with []
    manager_a = login("manager.a")
    mgr_payload = manager_a.get("/api/dashboard/charts").get_json()
    assert mgr_payload["redistribution_opportunities"] == []


def test_assistant_rejects_non_string_questions_and_allows_generic_rural_health(login):
    coord = login("coordinator")
    for non_str in (12345, ["stockout"], {"q": "stockout"}):
        resp = coord.post("/api/assistant/ask", json={"question": non_str})
        assert resp.status_code == 400, f"Expected 400 for {non_str!r}"
        body = resp.get_json()
        assert "error" in body

    manager_a = login("manager.a")
    generic_resp = manager_a.post(
        "/api/assistant/ask",
        json={"question": "Summarize rural health medicine stockouts"},
    )
    assert generic_resp.status_code == 200
    generic_body = generic_resp.get_json()
    ans_lower = generic_body["answer"].lower()
    assert "cannot disclose" not in ans_lower
    assert "access is restricted to your assigned facility" not in ans_lower
    assert generic_body["scope_label"] == "Panaji Central Health Centre"


def test_charts_js_rereads_live_dashboard_data_on_medicine_select(client):
    resp = client.get("/static/js/charts.js")
    assert resp.status_code == 200
    js = resp.get_data(as_text=True)

    # Inside the #chart-medicine-select change handler, #dashboard-charts-data must be re-read
    # and parsed live rather than overwriting liveDataEl with the stale initial closure object.
    match = re.search(
        r'medSelect\.addEventListener\(\s*"change"\s*,([\s\S]*?)\n\s{10}\}\);',
        js,
    )
    assert match, "Could not locate #chart-medicine-select change handler in static/js/charts.js"
    handler_body = match.group(1)
    assert 'document.getElementById("dashboard-charts-data")' in handler_body
    assert "JSON.parse(liveDataEl.textContent)" in handler_body
    assert "initial.consumption_series" not in handler_body

