"""Tests for Goa pharmacies, real-time operating hours, and closed-facility request queuing."""

from datetime import datetime, timedelta
import re

from app import create_app
from models import medicine_request as medicine_request_model
from tests.conftest import PASSWORD, extract_csrf_token

EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF\U00002600-\U000027BF]")
INLINE_STYLE_RE = re.compile(r"""\sstyle\s*=\s*["']""", re.IGNORECASE)
META_CSRF_RE = re.compile(r'<meta\s+name="csrf-token"\s+content="([0-9a-f]+)"')


def test_all_12_synthetic_goa_pharmacies_seeded_with_hours_illustrations_contact_and_stock(db):
    pharmacies = db.execute(
        "SELECT * FROM facilities WHERE facility_type = 'pharmacy' ORDER BY id"
    ).fetchall()
    assert len(pharmacies) == 12
    assert sum(1 for p in pharmacies if p["is_24_hours"] == 1) == 4

    for p in pharmacies:
        assert 14.9 <= p["latitude"] <= 15.8
        assert 73.6 <= p["longitude"] <= 74.3
        assert p["address"], p["code"]
        assert p["phone"] and "555-" in p["phone"], p["code"]
        assert p["email"] and p["email"].endswith("@bhesaj.example"), p["code"]
        assert p["image_url"] and p["image_url"].startswith("/static/img/illustrations/")
        stocked_count = db.execute(
            "SELECT COUNT(DISTINCT medicine_id) FROM inventory_batches WHERE facility_id = ? AND quantity_remaining > 0",
            (p["id"],),
        ).fetchone()[0]
        assert 9 <= stocked_count <= 13


def test_realtime_operating_hours_filtering_day_vs_night(login):
    coord = login("coordinator")

    # Daytime (11:00): all 22 synthetic locations & 12 demo pharmacies are open
    day = coord.get("/facilities/api/markers?at_hour=11").get_json()
    assert day["kpis"]["total_facilities"] == 22
    assert day["kpis"]["pharmacies_count"] == 12
    assert day["kpis"]["open_now_count"] == 22
    assert day["kpis"]["open_pharmacies_count"] == 12
    assert day["kpis"]["closed_now_count"] == 0
    assert day["effective_hour"] == 11

    # Night (23:00): only 2 24h hospitals + 4 simulated 24h pharmacies stay open (6 open, 16 closed)
    night_all = coord.get("/facilities/api/markers?at_hour=23").get_json()
    assert night_all["kpis"]["open_now_count"] == 6
    assert night_all["kpis"]["open_pharmacies_count"] == 4
    assert night_all["kpis"]["closed_now_count"] == 16
    open_codes_23 = {m["code"] for m in night_all["markers"] if m["is_open"]}
    assert {"FAC-BMB", "FAC-MRG", "PHM-PNJ", "PHM-BMB", "PHM-MRG", "PHM-PRV"} == open_codes_23

    # Filter specifically to pharmacies open at 02:00 AM
    open_night_phm = coord.get(
        "/facilities/api/markers?at_hour=2&facility_type=pharmacy&availability=open"
    ).get_json()
    assert len(open_night_phm["markers"]) == 4
    assert all(m["is_pharmacy"] and m["is_24_hours"] for m in open_night_phm["markers"])

    # Filter to closed locations at 23:00
    closed_night = coord.get(
        "/facilities/api/markers?at_hour=23&availability=closed"
    ).get_json()
    assert len(closed_night["markers"]) == 16
    assert all(not m["is_open"] for m in closed_night["markers"])

    # Dashboard chart API respects at_hour and exposes pharmacy/open KPIs
    dash_night = coord.get("/api/dashboard/charts?at_hour=23").get_json()
    assert dash_night["kpis"]["pharmacies_count"] == 12
    assert dash_night["kpis"]["open_facilities_count"] == 6
    assert dash_night["kpis"]["open_pharmacies_count"] == 4

    # Invalid filter values rejected cleanly
    assert coord.get("/facilities/api/markers?at_hour=25").status_code == 400
    assert coord.get("/facilities/api/markers?facility_type=bogus").status_code == 400
    assert coord.get("/facilities/api/markers?availability=bogus").status_code == 400
    assert coord.get("/api/dashboard/charts?at_hour=99").status_code == 400


def test_open_pharmacy_dispatches_and_closed_pharmacy_queues_until_open(login, db):
    coord = login("coordinator")

    phm_pnj_id = db.execute("SELECT id FROM facilities WHERE code = 'PHM-PNJ'").fetchone()[0]
    phm_map_id = db.execute("SELECT id FROM facilities WHERE code = 'PHM-MAP'").fetchone()[0]
    med_id = db.execute("SELECT id FROM medicines WHERE code = 'MED-001'").fetchone()[0]

    # 1. Request at 23:00 from 24x7 Panaji Pharmacy -> immediate dispatch
    open_resp = coord.post(
        "/facilities/api/requests",
        json={
            "source_facility_id": phm_pnj_id,
            "medicine_id": med_id,
            "quantity": 15,
            "notes": "Urgent night replenishment",
            "at_hour": 23,
        },
    )
    assert open_resp.status_code == 201
    open_data = open_resp.get_json()
    assert open_data["queued"] is False
    assert open_data["alternatives"] == []
    assert open_data["request"]["status"] == "dispatched"
    open_req_id = open_data["request"]["id"]

    # Immediate receipt succeeds
    recv_open = coord.post(f"/facilities/api/requests/{open_req_id}/receive", json={"at_hour": 23})
    assert recv_open.status_code == 200
    assert recv_open.get_json()["request"]["status"] == "received"

    # 2. Request at 23:00 from daytime Mapusa Medico Pharmacy (08:00-21:00) -> queued until 08:00 tomorrow
    closed_resp = coord.post(
        "/facilities/api/requests",
        json={
            "source_facility_id": phm_map_id,
            "medicine_id": med_id,
            "quantity": 25,
            "notes": "Overnight queue test",
            "at_hour": 23,
        },
    )
    assert closed_resp.status_code == 201
    closed_data = closed_resp.get_json()
    assert closed_data["queued"] is True
    assert closed_data["request"]["status"] == "queued_until_open"
    assert closed_data["request"]["scheduled_release_at"].endswith("T08:00:00")
    assert len(closed_data["alternatives"]) >= 1
    assert all(alt["open_status"] in ("open", "open_24h") for alt in closed_data["alternatives"])
    assert any(alt["is_pharmacy"] and alt["is_24_hours"] for alt in closed_data["alternatives"])
    queued_req_id = closed_data["request"]["id"]

    # 3. Attempting to mark a closed queued request received at 23:00 returns 409 Conflict
    premature = coord.post(
        f"/facilities/api/requests/{queued_req_id}/receive",
        json={"at_hour": 23},
    )
    assert premature.status_code == 409

    # 4. Once next morning 09:00 arrives, queued request promotes automatically to ready_for_pickup
    tomorrow_morning = (datetime.now() + timedelta(days=1)).replace(
        hour=9, minute=0, second=0, microsecond=0
    )
    morning_list = medicine_request_model.list_requests(db, now=tomorrow_morning)
    promoted = next(r for r in morning_list if r["id"] == queued_req_id)
    assert promoted["status"] == "ready_for_pickup"

    completed = medicine_request_model.mark_received(db, queued_req_id, now=tomorrow_morning)
    assert completed["status"] == "received"
    assert completed["received_at"] is not None

    # 5. Another queued request can be cancelled cleanly
    cancel_create = coord.post(
        "/facilities/api/requests",
        json={
            "source_facility_id": phm_map_id,
            "medicine_id": med_id,
            "quantity": 10,
            "at_hour": 23,
        },
    )
    assert cancel_create.status_code == 201
    cancel_id = cancel_create.get_json()["request"]["id"]
    cancelled = coord.post(f"/facilities/api/requests/{cancel_id}/cancel", json={"at_hour": 23})
    assert cancelled.status_code == 200
    assert cancelled.get_json()["request"]["status"] == "cancelled"


def test_facility_manager_isolation_on_pharmacy_stock_and_requests(login, db):
    manager_a = login("manager.a")
    other_centre_id = db.execute("SELECT id FROM facilities WHERE code = 'FAC-BMB'").fetchone()[0]
    phm_pnj_id = db.execute("SELECT id FROM facilities WHERE code = 'PHM-PNJ'").fetchone()[0]
    phm_map_id = db.execute("SELECT id FROM facilities WHERE code = 'PHM-MAP'").fetchone()[0]
    med_id = db.execute("SELECT id FROM medicines WHERE code = 'MED-001'").fetchone()[0]

    # Strict isolation: other health centres (e.g. FAC-BMB) remain 403
    assert manager_a.get(f"/facilities/api/stock/{other_centre_id}").status_code == 403
    assert (
        manager_a.post(
            "/facilities/api/requests",
            json={"source_facility_id": other_centre_id, "medicine_id": med_id, "quantity": 5},
        ).status_code
        == 403
    )

    # Manager A can see own facility + all 12 demo pharmacies (13 map markers)
    mgr_markers = manager_a.get("/facilities/api/markers").get_json()["markers"]
    assert len(mgr_markers) == 13
    assert "FAC-BMB" not in {m["code"] for m in mgr_markers}

    # Manager A can view pharmacy stock and queue/request medicine from pharmacies
    phm_stock = manager_a.get(f"/facilities/api/stock/{phm_pnj_id}")
    assert phm_stock.status_code == 200
    assert len(phm_stock.get_json()["items"]) > 0

    queued_resp = manager_a.post(
        "/facilities/api/requests",
        json={
            "source_facility_id": phm_map_id,
            "medicine_id": med_id,
            "quantity": 10,
            "at_hour": 23,
        },
    )
    assert queued_resp.status_code == 201
    q_data = queued_resp.get_json()
    assert q_data["queued"] is True
    assert q_data["request"]["target_facility_id"] == 1

    # Own facility (id=1, FAC-PNJ) works normally
    own_stock = manager_a.get("/facilities/api/stock/1")
    assert own_stock.status_code == 200
    assert len(own_stock.get_json()["items"]) > 0


def test_csrf_and_zero_inline_styles_and_emojis_across_pharmacy_pages(db_path, db):
    csrf_app = create_app(
        {
            "TESTING": True,
            "DATABASE": str(db_path),
            "SECRET_KEY": "csrf-test-secret",
            "CSRF_ENABLED": True,
        }
    )
    client = csrf_app.test_client()
    login_page = client.get("/login").get_data(as_text=True)
    form_csrf = extract_csrf_token(login_page)
    resp = client.post(
        "/login",
        data={
            "username": "coordinator",
            "password": PASSWORD,
            "csrf_token": form_csrf,
        },
    )
    assert resp.status_code == 302

    phm_pnj_id = db.execute("SELECT id FROM facilities WHERE code = 'PHM-PNJ'").fetchone()[0]
    med_id = db.execute("SELECT id FROM medicines WHERE code = 'MED-001'").fetchone()[0]

    for route in ("/dashboard", "/facilities/", f"/facilities/{phm_pnj_id}"):
        html = client.get(route).get_data(as_text=True)
        assert not INLINE_STYLE_RE.search(html), f"Inline style in {route}"
        assert not EMOJI_RE.search(html), f"Emoji in {route}"

    # Verify /admin/facilities with admin user has zero inline styles or emojis
    admin_client = csrf_app.test_client()
    admin_login_page = admin_client.get("/login").get_data(as_text=True)
    admin_resp = admin_client.post(
        "/login",
        data={
            "username": "admin",
            "password": PASSWORD,
            "csrf_token": extract_csrf_token(admin_login_page),
        },
    )
    assert admin_resp.status_code == 302
    admin_fac_html = admin_client.get("/admin/facilities").get_data(as_text=True)
    assert not INLINE_STYLE_RE.search(admin_fac_html), "Inline style in /admin/facilities"
    assert not EMOJI_RE.search(admin_fac_html), "Emoji in /admin/facilities"

    fac_html = client.get("/facilities/").get_data(as_text=True)
    meta_csrf = META_CSRF_RE.search(fac_html).group(1)

    # Missing CSRF rejected, valid X-CSRFToken accepted
    assert (
        client.post(
            "/facilities/api/requests",
            json={"source_facility_id": phm_pnj_id, "medicine_id": med_id, "quantity": 5},
        ).status_code
        == 400
    )
    ok = client.post(
        "/facilities/api/requests",
        json={"source_facility_id": phm_pnj_id, "medicine_id": med_id, "quantity": 5},
        headers={"X-CSRFToken": meta_csrf},
    )
    assert ok.status_code == 201
