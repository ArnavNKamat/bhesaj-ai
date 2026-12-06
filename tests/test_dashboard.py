"""Dashboard numbers, health check and error pages."""

import re
from datetime import date

from services.dashboard_service import get_dashboard_data, stock_level


def stat(html, stat_id):
    """Read the number shown in a dashboard stat card."""
    match = re.search(rf'id="{stat_id}">([\d,]+)<', html)
    assert match, stat_id
    return int(match.group(1).replace(",", ""))


def test_stock_level_classification():
    assert stock_level(5, 30) == "critical"
    assert stock_level(20, 30) == "low"
    assert stock_level(30, 30) == "ok"
    assert stock_level(0, 0) == "ok"


def test_coordinator_dashboard_totals_match_database(login, db):
    html = login("coordinator").get("/dashboard").get_data(as_text=True)
    expected_units = db.execute(
        "SELECT SUM(quantity_remaining) FROM inventory_batches WHERE expiry_date >= ?",
        (date.today().isoformat(),)).fetchone()[0]
    assert stat(html, "stat-facilities") == 131
    assert stat(html, "stat-medicines") == 15
    assert stat(html, "stat-units") == expected_units
    assert stat(html, "stat-low") > 0
    assert "Upcoming deliveries" in html
    assert "Panaji Central Pharmacy (Demo)" in html


def test_low_stock_contains_example_shortages(app, db):
    with app.app_context():
        from database.db import get_db
        user = {"role": "supply_coordinator", "facility_id": None, "facility_name": None}
        data = get_dashboard_data(get_db(), user)
    low = {(i["medicine_name"], i["facility_name"]): i for i in data["low_stock"]}
    # Paracetamol 500 mg at Panaji holds 8 units against a threshold of 300.
    assert low[("Paracetamol 500 mg", "Panaji Central Health Centre")]["level"] == "critical"
    assert ("Paracetamol 500 mg", "Bambolim Medical Institute Store") not in low  # 2100 units is fine
    # The most urgent item comes first.
    ratios = [i["units"] / i["low_stock_threshold"] for i in data["low_stock"]]
    assert ratios == sorted(ratios)


def test_manager_dashboard_is_scoped_to_own_facility(login, db):
    html = login("manager.a").get("/dashboard").get_data(as_text=True)
    own_units = db.execute(
        "SELECT SUM(quantity_remaining) FROM inventory_batches WHERE facility_id = 1"
    ).fetchone()[0]
    assert stat(html, "stat-facilities") == 1
    assert stat(html, "stat-units") == own_units
    assert "Margao District Health Centre" not in html
    assert "Panaji Central Health Centre" in html


def test_upcoming_deliveries_exclude_delivered_and_cancelled(app, db):
    db.execute("UPDATE deliveries SET status = 'cancelled' WHERE status = 'scheduled'")
    db.commit()
    with app.app_context():
        from database.db import get_db
        user = {"role": "admin", "facility_id": None, "facility_name": None}
        data = get_dashboard_data(get_db(), user)
    statuses = {d["status"] for d in data["upcoming_deliveries"]}
    assert statuses <= {"in_transit", "delayed"}
    assert statuses


def test_expired_batches_are_not_counted_as_usable(app, db):
    db.execute("UPDATE inventory_batches SET expiry_date = '2000-01-01',"
               " received_date = '1999-01-01'")
    db.commit()
    with app.app_context():
        from database.db import get_db
        user = {"role": "admin", "facility_id": None, "facility_name": None}
        data = get_dashboard_data(get_db(), user)
    assert data["total_units"] == 0


def test_health_endpoint(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.get_json()["status"] == "ok"


def test_health_reports_database_failure(tmp_path):
    from app import create_app
    # A directory in place of the database file makes SQLite unable to open it.
    app = create_app({"TESTING": True, "DATABASE": str(tmp_path), "SECRET_KEY": "k"})
    response = app.test_client().get("/health")
    assert response.status_code == 503
    assert response.get_json()["status"] == "error"


def test_404_page(client, login):
    anonymous = client.get("/no-such-page")
    assert anonymous.status_code == 404
    assert b"Page not found" in anonymous.data
    assert login("admin").get("/no-such-page").status_code == 404


def test_403_page_is_friendly(login):
    response = login("coordinator").get("/admin/users")
    assert response.status_code == 403
    assert b"Access denied" in response.data


def test_security_headers_present(client):
    response = client.get("/login")
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert "default-src 'self'" in response.headers["Content-Security-Policy"]


def test_static_assets_served(client):
    assert client.get("/static/css/style.css").status_code == 200
    assert client.get("/static/js/app.js").status_code == 200
