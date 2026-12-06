"""Tests for pharmacy photos/missing stock, coordinator manager access workflows, and direct AI Q&A."""

import re

from tests.conftest import PASSWORD

EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF\U00002600-\U000027BF]")
INLINE_STYLE_RE = re.compile(r"""\sstyle\s*=\s*["']""", re.IGNORECASE)


def test_pharmacy_photos_static_assets_and_missing_medicines(login, db):
    coord = login("coordinator")
    markers = coord.get("/facilities/api/markers?facility_type=pharmacy").get_json()["markers"]
    assert len(markers) == 121

    seen_images = set()
    for m in markers:
        assert m["address"], m["code"]
        assert m["phone"], m["code"]
        assert m["image_url"].startswith("/static/img/pharmacies/"), m["code"]
        seen_images.add(m["image_url"])
        assert len(m["missing_medicines"]) >= 2, m["code"]

    for img_url in seen_images:
        img_resp = coord.get(img_url)
        assert img_resp.status_code == 200, img_url
        assert len(img_resp.data) > 5000, img_url

    # Specific pharmacy stock endpoint lists missing_medicines (e.g. PHM-UNV lacks Insulin)
    phm_unv_id = db.execute("SELECT id FROM facilities WHERE code = 'PHM-UNV'").fetchone()[0]
    stock_payload = coord.get(f"/facilities/api/stock/{phm_unv_id}").get_json()
    assert "Insulin Regular 10 mL" in stock_payload["missing_medicines"]


def test_coordinator_and_admin_can_add_and_manage_pharmacy_and_centre_managers(app, client, login, db):
    # Facility manager cannot open /managers/
    assert login("manager.a").get("/managers/").status_code == 403

    coord = login("coordinator")
    mgr_page = coord.get("/managers/")
    assert mgr_page.status_code == 200
    mgr_html = mgr_page.get_data(as_text=True)
    assert not INLINE_STYLE_RE.search(mgr_html)
    assert not EMOJI_RE.search(mgr_html)
    assert "Goa Pharmacies (121)" in mgr_html

    # 1. Supply Coordinator adds a Pharmacy Manager for Farmacia Universal (PHM-UNV)
    phm_unv_id = db.execute("SELECT id FROM facilities WHERE code = 'PHM-UNV'").fetchone()[0]
    create_phm_mgr = coord.post(
        "/managers/",
        data={
            "username": "mgr.universal",
            "full_name": "Rohan Prabhudesai",
            "password": "PharmacyPass@1",
            "facility_id": str(phm_unv_id),
        },
    )
    assert create_phm_mgr.status_code == 302
    new_user = db.execute("SELECT * FROM users WHERE username = 'mgr.universal'").fetchone()
    assert new_user is not None
    assert new_user["role"] == "facility_manager"
    assert new_user["facility_id"] == phm_unv_id

    # Newly created pharmacy manager can sign in and inspect their assigned pharmacy dashboard
    phm_client = app.test_client()
    login_resp = phm_client.post(
        "/login",
        data={"username": "mgr.universal", "password": "PharmacyPass@1"},
    )
    assert login_resp.status_code == 302
    dash_html = phm_client.get("/dashboard").get_data(as_text=True)
    assert "Farmacia Universal" in dash_html

    # 2. Coordinator reassigns manager to another health centre and resets password
    fac_map_id = db.execute("SELECT id FROM facilities WHERE code = 'FAC-MAP'").fetchone()[0]
    upd_resp = coord.post(
        f"/managers/{new_user['id']}/update",
        data={"full_name": "Rohan Mapusa Lead", "facility_id": str(fac_map_id)},
    )
    assert upd_resp.status_code == 302
    assert (
        db.execute("SELECT facility_id FROM users WHERE id = ?", (new_user["id"],)).fetchone()[0]
        == fac_map_id
    )

    reset_resp = coord.post(
        f"/managers/{new_user['id']}/reset-password",
        data={"password": "UpdatedPass@2"},
    )
    assert reset_resp.status_code == 302
    relogin = app.test_client().post(
        "/login",
        data={"username": "mgr.universal", "password": "UpdatedPass@2"},
    )
    assert relogin.status_code == 302

    # 3. Coordinator revokes sign-in access -> blocked on /login; re-enabling restores login
    toggle_off = coord.post(f"/managers/{new_user['id']}/toggle")
    assert toggle_off.status_code == 302
    blocked_login = app.test_client().post(
        "/login",
        data={"username": "mgr.universal", "password": "UpdatedPass@2"},
    )
    assert blocked_login.status_code == 401

    toggle_on = coord.post(f"/managers/{new_user['id']}/toggle")
    assert toggle_on.status_code == 302
    restored_login = app.test_client().post(
        "/login",
        data={"username": "mgr.universal", "password": "UpdatedPass@2"},
    )
    assert restored_login.status_code == 302

    # 4. Coordinator cannot modify admin or supply_coordinator accounts via /managers/ (403)
    admin_id = db.execute("SELECT id FROM users WHERE username = 'admin'").fetchone()[0]
    assert coord.post(f"/managers/{admin_id}/toggle").status_code == 403
    assert (
        coord.post(
            f"/managers/{admin_id}/reset-password",
            data={"password": "HackPass@9"},
        ).status_code
        == 403
    )

    # 5. Admin also can create a pharmacy manager via /admin/users or /managers/
    admin_client = login("admin")
    assert admin_client.get("/managers/").status_code == 200
    assert "Goa Pharmacies (121)" in admin_client.get("/admin/users").get_data(as_text=True)


def test_assistant_answers_direct_questions_concisely(login):
    coord = login("coordinator")

    # 1. Night pharmacy query answers directly with 24h pharmacies, not a stockout KPI report
    night_q = coord.post(
        "/api/assistant/ask",
        json={"question": "Which pharmacies are open at night?"},
    )
    assert night_q.status_code == 200
    night_ans = night_q.get_json()["answer"]
    assert "34 of 121" in night_ans
    assert "23:00" in night_ans
    assert "FEFO wastage" not in night_ans

    # 2. Missing medicine across pharmacies answers with actual unstocked pharmacies
    missing_q = coord.post(
        "/api/assistant/ask",
        json={"question": "Which pharmacies do not have Insulin?"},
    )
    assert missing_q.status_code == 200
    missing_ans = missing_q.get_json()["answer"]
    assert "Insulin Regular 10 mL" in missing_ans
    assert "do not currently stock" in missing_ans

    # 3. Specific pharmacy lookup answers hours, address, phone directly
    unv_q = coord.post(
        "/api/assistant/ask",
        json={"question": "Is Farmacia Universal open at night?"},
    )
    assert unv_q.status_code == 200
    unv_ans = unv_q.get_json()["answer"]
    assert "Farmacia Universal" in unv_ans
    assert "OPEN" in unv_ans
    assert "+91 832 2223740" in unv_ans

    # 4. Greeting does not dump executive supply KPI report
    greet_q = coord.post("/api/assistant/ask", json={"question": "Hello"})
    assert greet_q.status_code == 200
    greet_ans = greet_q.get_json()["answer"]
    assert "critical" not in greet_ans.lower()
    assert "pharmacies" in greet_ans.lower()

    # 5. Dashboard links in manager page and facility page remain emoji/inline-style free
    coord_mgr_html = coord.get("/facilities/").get_data(as_text=True)
    assert not INLINE_STYLE_RE.search(coord_mgr_html)
    assert not EMOJI_RE.search(coord_mgr_html)
