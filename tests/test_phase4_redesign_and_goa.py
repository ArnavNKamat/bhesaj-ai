"""Tests for the SaaS frontend redesign, chart APIs, facilities, reports,
workspace views, Goa realistic demonstration dataset, and safe migrations.
"""

import sqlite3

from database.db import connect, create_tables
from intelligence.forecasting import forecast_for_pair
from services.analytics_service import build_intelligence_report
from services.reports_service import REPORT_META, _csv_safe


def test_goa_dataset_structure_and_coherence(db):
    facilities = db.execute("SELECT * FROM facilities").fetchall()
    medicines = db.execute("SELECT * FROM medicines").fetchall()
    assert len(facilities) == 131
    assert len(medicines) == 15
    assert {"North Goa", "South Goa"} == {f["district"] for f in facilities}
    assert all(f["town"] for f in facilities)
    assert all(m["strength"] and m["dosage_form"] for m in medicines)

    # Every seeded batch includes manufacturing_date and a Goa demo supplier.
    missing_meta = db.execute(
        "SELECT COUNT(*) FROM inventory_batches"
        " WHERE manufacturing_date IS NULL OR supplier_name IS NULL"
    ).fetchone()[0]
    assert missing_meta == 0

    # Coherence: Panaji has critical Paracetamol shortage, Bambolim has surplus,
    # Ponda has Azithromycin wastage exposure, Margao has a delayed Amoxicillin delivery.
    rep = build_intelligence_report(db)
    assert rep["kpis"]["critical_stockout_count"] >= 2
    assert rep["kpis"]["high_stockout_count"] >= 1
    assert rep["kpis"]["batches_nearing_expiry"] >= 4
    assert rep["kpis"]["estimated_wastage_units"] > 0


def test_dashboard_chart_apis_match_backend_and_enforce_scope(client, login, db):
    # Anonymous rejected
    assert client.get("/api/dashboard/charts").status_code == 302
    assert client.get("/api/dashboard/medicine-series/1").status_code == 302

    coord = login("coordinator")
    charts_resp = coord.get("/api/dashboard/charts?days=21")
    assert charts_resp.status_code == 200
    payload = charts_resp.get_json()

    expected_report = build_intelligence_report(db)
    assert payload["kpis"]["total_facilities"] == 131
    assert payload["kpis"]["total_medicines"] == 15
    assert payload["kpis"]["critical_stockout_alerts"] == expected_report["kpis"]["critical_stockout_count"]
    assert payload["kpis"]["high_risk_medicines"] == expected_report["kpis"]["high_stockout_count"]
    assert payload["kpis"]["batches_nearing_expiry"] == expected_report["kpis"]["batches_nearing_expiry"]
    assert payload["kpis"]["estimated_expiry_wastage"] == expected_report["kpis"]["estimated_wastage_units"]

    health = payload["charts"]["inventory_health"]
    assert sum(health.values()) == 131 * 15  # every facility x medicine slot accounted for
    assert health["healthy"] > 0 and health["critical"] > 0 and health["no_stock"] > 0

    # Medicine consumption + forecast series endpoint matches Module A forecast
    series_resp = coord.get("/api/dashboard/medicine-series/1?facility_id=1&days=21")
    assert series_resp.status_code == 200
    series = series_resp.get_json()
    fc = forecast_for_pair(db, 1, 1)
    assert series["forecast_daily"] == fc["daily_demand"]
    assert len(series["labels"]) == 21 + 7
    assert coord.get("/api/dashboard/medicine-series/9999").status_code == 404

    # Facility Manager A cannot query Facility 2 via chart APIs
    manager_a = login("manager.a")
    assert manager_a.get("/api/dashboard/charts?facility_id=2").status_code == 403
    assert manager_a.get("/api/dashboard/medicine-series/1?facility_id=2").status_code == 403
    own_charts = manager_a.get("/api/dashboard/charts").get_json()
    assert own_charts["kpis"]["total_facilities"] == 1


def test_inventory_sorting_pagination_and_expiry_windows(login):
    coord = login("coordinator")
    # Default page 1 shows pagination controls (353 batches > 25 per page)
    p1 = coord.get("/inventory/?sort=remaining&dir=desc&page=1")
    assert p1.status_code == 200
    assert b"Page 1 of" in p1.data

    p2 = coord.get("/inventory/?sort=remaining&dir=desc&page=2")
    assert p2.status_code == 200
    assert b"Page 2 of" in p2.data

    for window in ("expired", "7", "15", "30", "60", "safe"):
        assert coord.get(f"/inventory/?expiry_window={window}").status_code == 200
    assert coord.get("/inventory/?expiry_window=invalid").status_code == 400


def test_facilities_routes_and_role_isolation(client, login):
    assert client.get("/facilities/").status_code == 302

    coord = login("coordinator")
    net_html = coord.get("/facilities/").get_data(as_text=True)
    assert "Panaji Central Health Centre" in net_html
    assert "Margao District Health Centre" in net_html
    assert coord.get("/facilities/2").status_code == 200
    assert coord.get("/facilities/9999").status_code == 404

    manager_a = login("manager.a")
    own_html = manager_a.get("/facilities/").get_data(as_text=True)
    assert "Panaji Central Health Centre" in own_html
    assert "Bambolim Medical Institute Store" not in own_html
    assert manager_a.get("/facilities/1").status_code == 200
    assert manager_a.get("/facilities/2").status_code == 403


def test_reports_and_csv_exports_across_roles(client, login):
    assert client.get("/reports/").status_code == 302
    assert _csv_safe("=CMD()") == "'=CMD()"
    assert _csv_safe("+10") == "'+10"

    coord = login("coordinator")
    for rtype in REPORT_META:
        assert coord.get(f"/reports/?type={rtype}").status_code == 200
        csv_resp = coord.get(f"/reports/export/{rtype}.csv")
        assert csv_resp.status_code == 200
        assert "text/csv" in csv_resp.content_type
        assert f"bhesaj-{rtype}.csv" in csv_resp.headers["Content-Disposition"]

    assert coord.get("/reports/?type=unknown").status_code == 400
    assert coord.get("/reports/export/unknown.csv").status_code == 404

    # Facility manager scoped to own facility on reports & CSV
    manager_a = login("manager.a")
    assert manager_a.get("/reports/?facility_id=2").status_code == 403
    assert manager_a.get("/reports/export/inventory_summary.csv?facility_id=2").status_code == 403
    csv_body = manager_a.get("/reports/export/inventory_summary.csv").get_data(as_text=True)
    assert "Panaji Central Health Centre" in csv_body
    assert "Bambolim Medical Institute Store" not in csv_body


def test_redistribution_procurement_and_settings_roles(login):
    admin_html = login("admin").get("/settings/").get_data(as_text=True)
    assert "/admin/users" in admin_html

    for username in ("manager.a", "coordinator"):
        cli = login(username)
        assert cli.get("/redistribution/").status_code == 200
        assert cli.get("/procurement/").status_code == 200
        settings_html = cli.get("/settings/").get_data(as_text=True)
        assert "/admin/users" not in settings_html

    # Manager cannot filter redistribution/procurement to another facility
    assert login("manager.a").get("/redistribution/?facility_id=2").status_code == 403
    assert login("manager.a").get("/procurement/?facility_id=2").status_code == 403

    # Coordinator sees Panaji <-> Bambolim Paracetamol match on redistribution preview
    redist_html = login("coordinator").get("/redistribution/").get_data(as_text=True)
    assert "Paracetamol 500 mg" in redist_html
    assert "Bambolim Medical Institute Store" in redist_html


def test_schema_migration_preserves_legacy_records_with_new_columns(tmp_path):
    legacy_db = tmp_path / "legacy_p3.db"
    conn = connect(legacy_db)
    conn.executescript("""
        CREATE TABLE facilities (
            id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL, facility_type TEXT NOT NULL, district TEXT NOT NULL,
            is_active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE,
            full_name TEXT NOT NULL, password_hash TEXT NOT NULL, role TEXT NOT NULL,
            facility_id INTEGER REFERENCES facilities(id) ON DELETE RESTRICT,
            is_active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE medicines (
            id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL, generic_name TEXT NOT NULL, category TEXT NOT NULL,
            unit TEXT NOT NULL, low_stock_threshold INTEGER NOT NULL DEFAULT 0,
            is_active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE inventory_batches (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            facility_id INTEGER NOT NULL REFERENCES facilities(id) ON DELETE RESTRICT,
            medicine_id INTEGER NOT NULL REFERENCES medicines(id) ON DELETE RESTRICT,
            batch_number TEXT NOT NULL, quantity_received INTEGER NOT NULL,
            quantity_remaining INTEGER NOT NULL, received_date TEXT NOT NULL,
            expiry_date TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE consumption (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            facility_id INTEGER NOT NULL REFERENCES facilities(id) ON DELETE RESTRICT,
            medicine_id INTEGER NOT NULL REFERENCES medicines(id) ON DELETE RESTRICT,
            batch_id INTEGER REFERENCES inventory_batches(id) ON DELETE RESTRICT,
            quantity INTEGER NOT NULL, consumption_date TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE deliveries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            facility_id INTEGER NOT NULL REFERENCES facilities(id) ON DELETE RESTRICT,
            medicine_id INTEGER NOT NULL REFERENCES medicines(id) ON DELETE RESTRICT,
            batch_id INTEGER REFERENCES inventory_batches(id) ON DELETE RESTRICT,
            supplier_name TEXT NOT NULL, quantity INTEGER NOT NULL,
            expected_date TEXT NOT NULL, delivered_date TEXT,
            status TEXT NOT NULL DEFAULT 'scheduled',
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        INSERT INTO facilities (code, name, facility_type, district)
            VALUES ('FAC-OLD', 'Old Clinic', 'clinic', 'North Goa');
        INSERT INTO medicines (code, name, generic_name, category, unit, low_stock_threshold)
            VALUES ('MED-OLD', 'Old Med', 'Old', 'General', 'tablet', 10);
        INSERT INTO inventory_batches (facility_id, medicine_id, batch_number,
            quantity_received, quantity_remaining, received_date, expiry_date)
            VALUES (1, 1, 'OLD-B1', 50, 50, '2026-01-01', '2027-01-01');
    """)
    conn.commit()

    create_tables(conn)

    fac_cols = {r["name"] for r in conn.execute("PRAGMA table_info(facilities)")}
    med_cols = {r["name"] for r in conn.execute("PRAGMA table_info(medicines)")}
    batch_cols = {r["name"] for r in conn.execute("PRAGMA table_info(inventory_batches)")}
    assert {"town", "latitude", "longitude"} <= fac_cols
    assert {"strength", "dosage_form"} <= med_cols
    assert {"manufacturing_date", "supplier_name"} <= batch_cols
    assert conn.execute("SELECT name FROM facilities WHERE code = 'FAC-OLD'").fetchone()[0] == "Old Clinic"
    assert conn.execute("SELECT quantity_remaining FROM inventory_batches WHERE batch_number = 'OLD-B1'").fetchone()[0] == 50
    conn.close()


def test_facility_markers_api_goa_coordinates_and_filters(client, login, db):
    assert client.get("/facilities/api/markers").status_code == 302

    coord = login("coordinator")
    res = coord.get("/facilities/api/markers")
    assert res.status_code == 200
    data = res.get_json()
    markers = data["markers"]
    assert len(markers) == 131
    for m in markers:
        assert 14.9 <= m["latitude"] <= 15.8
        assert 73.6 <= m["longitude"] <= 74.3
        assert m["detail_url"].startswith("/facilities/")

    # North Goa & South Goa filtering + search + invalid district
    north = coord.get("/facilities/api/markers?district=North+Goa").get_json()["markers"]
    south = coord.get("/facilities/api/markers?district=South+Goa").get_json()["markers"]
    assert len(north) == 85 and len(south) == 46
    assert all(m["district"] == "North Goa" for m in north)
    assert all(m["district"] == "South Goa" for m in south)

    margao = coord.get("/facilities/api/markers?q=Margao").get_json()["markers"]
    assert {m["code"] for m in margao} == {
        "FAC-MRG", "PHM-MRG", "PHM-GAPL", "PHM-APM", "PHM-SLV",
        "PHM-DVN", "PHM-MGM", "PHM-RBL", "PHM-MOL",
    }
    assert coord.get("/facilities/api/markers?district=Unknown").status_code == 400
    assert coord.get("/facilities/?district=Unknown").status_code == 400

    # Facility manager sees own facility + all 121 pharmacies on the map (no other health centres)
    manager_a = login("manager.a")
    own_markers = manager_a.get("/facilities/api/markers").get_json()["markers"]
    assert len(own_markers) == 122
    own_codes = {m["code"] for m in own_markers}
    assert "FAC-PNJ" in own_codes
    assert {"PHM-PNJ", "PHM-BMB", "PHM-MRG", "PHM-UNV", "PHM-WFP", "PHM-HND", "PHM-WFV"}.issubset(own_codes)
    assert "FAC-BMB" not in own_codes and "FAC-MRG" not in own_codes


def test_chart_apis_handle_empty_data_safety_stock_and_invalid_filters(login, db):
    coord = login("coordinator")
    charts = coord.get("/api/dashboard/charts").get_json()["charts"]
    assert len(charts["facility_comparison_bars"]) == 131
    assert "safety_stock" in charts["consumption_series"]

    # Single-facility series includes non-null safety_stock
    fac_series = coord.get("/api/dashboard/medicine-series/1?facility_id=1&days=21").get_json()
    assert fac_series["safety_stock"] is not None

    # Invalid date range rejected with 400
    assert coord.get("/api/dashboard/charts?days=999").status_code == 400
    assert coord.get("/api/dashboard/medicine-series/1?days=999").status_code == 400
    assert coord.get("/dashboard?days=999").status_code == 400

    # New medicine with zero consumption history returns safe empty chart series
    admin = login("admin")
    admin.post("/admin/medicines", data={
        "code": "MED-EMPTY",
        "name": "Empty Chart Med",
        "generic_name": "Empty",
        "category": "General",
        "unit": "tablet",
        "low_stock_threshold": "10",
    })
    new_med_id = db.execute("SELECT id FROM medicines WHERE code = 'MED-EMPTY'").fetchone()[0]
    empty_series = coord.get(f"/api/dashboard/medicine-series/{new_med_id}").get_json()
    assert empty_series["forecast_daily"] == 0.0
    assert all(v is None for v in empty_series["historical"])

    # Pages embed chart JSON and vendored Leaflet assets cleanly
    assert coord.get("/static/vendor/leaflet/leaflet.js").status_code == 200
    assert coord.get("/static/vendor/leaflet/leaflet.css").status_code == 200
    assert b"chart-facility-comparison" in coord.get("/dashboard").data
    assert b"chart-stockout-page" in coord.get("/analytics/stockout").data
    assert b"chart-expiry-wastage" in coord.get("/analytics/expiry").data
    assert b"goa-map" in coord.get("/facilities/").data


def test_leaflet_images_and_dashboard_map_integration(login):
    coord = login("coordinator")
    for img_name in (
        "marker-icon.png",
        "marker-icon-2x.png",
        "marker-shadow.png",
        "layers.png",
        "layers-2x.png",
    ):
        resp = coord.get(f"/static/vendor/leaflet/images/{img_name}")
        assert resp.status_code == 200, img_name
        assert len(resp.data) > 50, img_name

    # Coordinator dashboard embeds the Goa map + all 10 markers
    dash_resp = coord.get("/dashboard")
    assert dash_resp.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
    csp = dash_resp.headers["Content-Security-Policy"]
    assert "https://tile.openstreetmap.org" in csp
    assert "https://server.arcgisonline.com" in csp
    dash_html = dash_resp.get_data(as_text=True)
    assert 'id="goa-map"' in dash_html
    assert "vendor/leaflet/leaflet.js" in dash_html
    assert 'id="facilities-markers-data"' in dash_html

    dash_json = coord.get("/api/dashboard/charts").get_json()
    assert len(dash_json["map_markers"]) == 131

    # Facility manager sees strictly scoped health centre (own facility) + all 121 pharmacies on dashboard map
    manager_a = login("manager.a")
    mgr_dash_html = manager_a.get("/dashboard").get_data(as_text=True)
    assert 'id="goa-map"' in mgr_dash_html
    assert "Margao District Health Centre" not in mgr_dash_html
    mgr_json = manager_a.get("/api/dashboard/charts").get_json()
    assert len(mgr_json["map_markers"]) == 122
    mgr_codes = {m["code"] for m in mgr_json["map_markers"]}
    assert "FAC-PNJ" in mgr_codes
    assert {"PHM-PNJ", "PHM-BMB", "PHM-MRG", "PHM-UNV", "PHM-WFP", "PHM-HND", "PHM-WFV"}.issubset(mgr_codes)
    assert "FAC-BMB" not in mgr_codes and "FAC-MRG" not in mgr_codes
