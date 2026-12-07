"""Tests for the public Goa portal, medicine search, contact-admin email flow, and manager onboarding."""

import re

from app import create_app
from database.db import connect
from tests.conftest import extract_csrf_token

EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")


def test_anonymous_home_renders_public_portal_not_login_redirect(client):
    resp = client.get("/")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)

    assert "Demonstration Environment" in body
    assert "Goa Medicine Supply" in body
    assert 'id="pub-stat-pharmacies">12<' in body
    assert 'id="public-goa-map"' in body
    assert 'id="public-medicine-search-form"' in body
    assert 'id="public-contact-admin-form"' in body
    assert 'href="/login"' in body
    assert 'href="/apply-manager"' in body
    assert 'style="' not in body
    assert not EMOJI_RE.search(body)
    assert "default-src 'self'" in resp.headers.get("Content-Security-Policy", "")


def test_signed_in_user_visiting_root_still_redirects_to_workspace(login):
    admin = login("admin")
    resp = admin.get("/")
    assert resp.status_code == 302
    assert resp.headers["Location"].endswith("/dashboard")


def test_public_map_and_medicine_search_apis_require_no_login_and_filter_night_hours(client):
    map_resp = client.get("/api/public/map")
    assert map_resp.status_code == 200
    data = map_resp.get_json()
    assert data["kpis"]["total_locations"] == 22
    assert data["kpis"]["total_pharmacies"] == 12
    assert len(data["markers"]) == 22
    first = data["markers"][0]
    assert "stocked_med_ids" not in first
    assert "phone" in first and "email" in first and "address" in first

    night_resp = client.get("/api/public/map?at_hour=02&availability=open")
    assert night_resp.status_code == 200
    night_markers = night_resp.get_json()["markers"]
    assert len(night_markers) > 0
    assert all(m["is_open"] for m in night_markers)

    med_resp = client.get("/api/public/medicine-search?q=Paracetamol")
    assert med_resp.status_code == 200
    med_payload = med_resp.get_json()
    assert med_payload["matched_medicines"]
    top = med_payload["matched_medicines"][0]
    assert "Paracetamol" in top["name"]
    assert top["carrying_count"] > 0
    assert top["pharmacies"][0]["phone"]
    assert top["pharmacies"][0]["email"]


def test_public_contact_admin_dispatches_email_and_enforces_csrf(db_path):
    csrf_app = create_app(
        {"TESTING": True, "DATABASE": str(db_path), "SECRET_KEY": "csrf-secret", "CSRF_ENABLED": True}
    )
    c = csrf_app.test_client()

    no_csrf = c.post(
        "/contact-admin",
        data={
            "sender_name": "Meera Naik",
            "sender_email": "meera@example.com",
            "subject": "Night availability question",
            "message": "Which Margao stores stay open past midnight?",
        },
    )
    assert no_csrf.status_code == 400

    landing_html = c.get("/").get_data(as_text=True)
    token = extract_csrf_token(landing_html)

    ok_resp = c.post(
        "/contact-admin",
        json={
            "sender_name": "Meera Naik",
            "sender_email": "meera@example.com",
            "sender_phone": "+91 98220 11223",
            "subject": "Night availability question",
            "message": "Which Margao stores stay open past midnight?",
        },
        headers={"X-CSRFToken": token},
    )
    assert ok_resp.status_code == 201
    payload = ok_resp.get_json()
    assert payload["inquiry"]["recipient_email"] == "admin@bhesaj.goa.in"

    conn = connect(db_path)
    try:
        msg_row = conn.execute("SELECT * FROM admin_messages ORDER BY id DESC LIMIT 1").fetchone()
        assert msg_row["sender_email"] == "meera@example.com"
        assert msg_row["email_status"] == "logged_local"

        outbox_row = conn.execute(
            "SELECT * FROM email_outbox WHERE related_type = 'admin_message' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        assert outbox_row["recipient_email"] == "admin@bhesaj.goa.in"
        assert "Night availability question" in outbox_row["subject"]
        assert "Meera Naik" in outbox_row["body"]
    finally:
        conn.close()


def test_manager_request_existing_location_approval_creates_user_and_logs_email(client, login, db):
    page = client.get("/apply-manager")
    assert page.status_code == 200
    assert 'style="' not in page.get_data(as_text=True)

    pharmacy = db.execute(
        "SELECT id, name FROM facilities WHERE facility_type = 'pharmacy' ORDER BY id LIMIT 1"
    ).fetchone()

    submit_resp = client.post(
        "/apply-manager",
        data={
            "request_type": "existing_location",
            "facility_id": str(pharmacy["id"]),
            "applicant_name": "Siddharth Kamat",
            "desired_username": "mgr.kamat",
            "applicant_email": "siddharth.kamat@goapharm.in",
            "applicant_phone": "+91 832 2245500",
            "license_number": "GA-FDA-4421",
            "notes": "Managing daily FEFO batch updates.",
        },
    )
    assert submit_resp.status_code == 201
    assert "Manager Access Request Received" in submit_resp.get_data(as_text=True)

    req_row = db.execute("SELECT * FROM manager_requests ORDER BY id DESC LIMIT 1").fetchone()
    assert req_row["status"] == "pending"
    assert req_row["desired_username"] == "mgr.kamat"

    # Non-admin cannot open or approve requests inbox
    coordinator = login("coordinator")
    assert coordinator.get("/admin/requests").status_code == 403
    assert coordinator.post(f"/admin/requests/{req_row['id']}/approve").status_code == 403

    admin = login("admin")
    inbox = admin.get("/admin/requests")
    assert inbox.status_code == 200
    inbox_html = inbox.get_data(as_text=True)
    assert "Siddharth Kamat" in inbox_html
    assert 'style="' not in inbox_html

    approve_resp = admin.post(
        f"/admin/requests/{req_row['id']}/approve",
        data={
            "final_username": "mgr.kamat",
            "initial_password": "GoaManager#2026",
            "admin_notes": "Verified license and pharmacy desk.",
        },
    )
    assert approve_resp.status_code == 302

    user_row = db.execute("SELECT * FROM users WHERE username = 'mgr.kamat'").fetchone()
    assert user_row is not None
    assert user_row["role"] == "facility_manager"
    assert user_row["facility_id"] == pharmacy["id"]

    email_row = db.execute(
        "SELECT * FROM email_outbox WHERE recipient_email = 'siddharth.kamat@goapharm.in' ORDER BY id DESC LIMIT 1"
    ).fetchone()
    assert email_row is not None
    assert "GoaManager#2026" in email_row["body"]
    assert "mgr.kamat" in email_row["body"]

    # Newly added manager can sign in and access their dashboard
    new_mgr_login = client.post(
        "/login",
        data={"username": "mgr.kamat", "password": "GoaManager#2026"},
    )
    assert new_mgr_login.status_code == 302
    assert "/dashboard" in new_mgr_login.headers["Location"]


def test_unlisted_pharmacy_request_approval_adds_pharmacy_to_db_and_map(client, login, db):
    submit_resp = client.post(
        "/apply-manager",
        data={
            "request_type": "new_pharmacy",
            "proposed_name": "Benaulim Sea Breeze Chemist",
            "proposed_facility_type": "pharmacy",
            "proposed_district": "South Goa",
            "proposed_town": "Margao",
            "proposed_address": "Beach Road, Benaulim, South Goa 403716",
            "proposed_phone": "+91 832 2779900",
            "proposed_email": "seabreeze@goachemist.in",
            "proposed_is_24_hours": "1",
            "applicant_name": "Neha Fernandes",
            "desired_username": "mgr.seabreeze",
            "applicant_email": "neha.fernandes@goachemist.in",
            "license_number": "GA-FDA-9910",
        },
    )
    assert submit_resp.status_code == 201
    req_row = db.execute("SELECT * FROM manager_requests ORDER BY id DESC LIMIT 1").fetchone()

    admin = login("admin")
    approve_resp = admin.post(
        f"/admin/requests/{req_row['id']}/approve",
        data={
            "final_username": "mgr.seabreeze",
            "pharmacy_code": "PHM-BEN01",
            "admin_notes": "Added unlisted 24h pharmacy to Goa map.",
        },
    )
    assert approve_resp.status_code == 302

    fac = db.execute("SELECT * FROM facilities WHERE code = 'PHM-BEN01'").fetchone()
    assert fac is not None
    assert fac["name"] == "Benaulim Sea Breeze Chemist"
    assert fac["is_24_hours"] == 1
    assert fac["latitude"] is not None and fac["longitude"] is not None

    pub_map = client.get("/api/public/map?q=Sea Breeze").get_json()
    assert pub_map["kpis"]["total_locations"] == 23
    assert pub_map["kpis"]["total_pharmacies"] == 13
    assert len(pub_map["markers"]) == 1
    assert pub_map["markers"][0]["code"] == "PHM-BEN01"

    email_row = db.execute(
        "SELECT * FROM email_outbox WHERE recipient_email = 'neha.fernandes@goachemist.in' ORDER BY id DESC LIMIT 1"
    ).fetchone()
    assert email_row is not None
    assert "mgr.seabreeze" in email_row["body"]
    assert "Benaulim Sea Breeze Chemist" in email_row["body"]


def test_reject_request_and_resolve_contact_message(client, login, db):
    client.post(
        "/contact-admin",
        data={
            "sender_name": "Ravi Dessai",
            "sender_email": "ravi@example.com",
            "subject": "Listing update",
            "message": "Please verify store hours in Ponda.",
        },
    )
    msg_row = db.execute("SELECT id, is_resolved FROM admin_messages ORDER BY id DESC LIMIT 1").fetchone()
    assert msg_row["is_resolved"] == 0

    facility_id = db.execute("SELECT id FROM facilities LIMIT 1").fetchone()["id"]
    client.post(
        "/apply-manager",
        data={
            "request_type": "existing_location",
            "facility_id": str(facility_id),
            "applicant_name": "Test Applicant",
            "desired_username": "mgr.rejected",
            "applicant_email": "reject@example.com",
        },
    )
    req_id = db.execute("SELECT id FROM manager_requests ORDER BY id DESC LIMIT 1").fetchone()["id"]

    admin = login("admin")
    rej = admin.post(
        f"/admin/requests/{req_id}/reject",
        data={"admin_notes": "Incomplete registration proof."},
    )
    assert rej.status_code == 302
    assert db.execute("SELECT status FROM manager_requests WHERE id = ?", (req_id,)).fetchone()["status"] == "rejected"
    assert db.execute("SELECT id FROM users WHERE username = 'mgr.rejected'").fetchone() is None

    res = admin.post(f"/admin/messages/{msg_row['id']}/resolve")
    assert res.status_code == 302
    assert db.execute("SELECT is_resolved FROM admin_messages WHERE id = ?", (msg_row["id"],)).fetchone()["is_resolved"] == 1
