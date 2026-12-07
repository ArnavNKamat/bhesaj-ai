"""Tests for the Goa Pharmacies Directory (/pharmacies/), medicine availability/needs, and contact API."""

import re

from app import create_app
from tests.conftest import PASSWORD, extract_csrf_token

EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF\U00002600-\U000027BF]")
INLINE_STYLE_RE = re.compile(r"""\sstyle\s*=\s*["']""", re.IGNORECASE)
META_CSRF_RE = re.compile(r'<meta\s+name="csrf-token"\s+content="([0-9a-f]+)"')


def test_pharmacies_directory_renders_all_roles_and_filters_medicines(login, db):
    for role in ("coordinator", "admin", "manager.a"):
        client = login(role)
        resp = client.get("/pharmacies/")
        assert resp.status_code == 200, role
        html = resp.get_data(as_text=True)
        assert not INLINE_STYLE_RE.search(html), f"Inline style in /pharmacies/ for {role}"
        assert not EMOJI_RE.search(html), f"Emoji in /pharmacies/ for {role}"
        assert 'id="phm-stat-total">12<' in html
        assert "tel:" in html
        assert "mailto:" in html

    coord = login("coordinator")

    # Town filter & search (Panaji Central Pharmacy)
    pnj_html = coord.get("/pharmacies/?q=Panaji+Central").get_data(as_text=True)
    assert "Panaji Central Pharmacy" in pnj_html
    assert "+91000555-0111" in pnj_html
    assert "panaji.central@bhesaj.example" in pnj_html

    # Night availability filter (simulated 24h only = 4 demo pharmacies)
    night_html = coord.get("/pharmacies/?at_hour=23&availability=open").get_data(as_text=True)
    assert "4 matching Goa pharmacies" in night_html

    # Medicine filter: has Insulin vs needs Insulin vs low stock restock
    insulin_id = db.execute("SELECT id FROM medicines WHERE code = 'MED-009'").fetchone()[0]
    has_insulin = coord.get(f"/pharmacies/?medicine_id={insulin_id}&stock_state=has").get_data(as_text=True)
    needs_insulin = coord.get(f"/pharmacies/?medicine_id={insulin_id}&stock_state=needs").get_data(as_text=True)
    assert "Available medicines" in has_insulin
    assert "Needs / Missing" in needs_insulin

    low_need_html = coord.get("/pharmacies/?stock_state=low").get_data(as_text=True)
    assert "Low:" in low_need_html

    # Detail page for a pharmacy renders SVG illustration, contact, Medicines available & needed
    pnj_id = db.execute("SELECT id FROM facilities WHERE code = 'PHM-PNJ'").fetchone()[0]
    detail_html = coord.get(f"/facilities/{pnj_id}").get_data(as_text=True)
    assert "Medicines available at Panaji Central Pharmacy" in detail_html
    assert "Medicines needed here" in detail_html
    assert "tel:+91000555-0111" in detail_html
    assert "mailto:panaji.central@bhesaj.example" in detail_html
    assert not INLINE_STYLE_RE.search(detail_html)
    assert not EMOJI_RE.search(detail_html)


def test_pharmacy_contact_api_with_csrf_and_manager_isolation(db_path, db):
    csrf_app = create_app({
        "TESTING": True,
        "DATABASE": str(db_path),
        "SECRET_KEY": "contact-csrf-secret",
        "CSRF_ENABLED": True,
    })

    # Facility manager can contact any Goa pharmacy, but NOT another health centre (FAC-BMB -> 403)
    mgr = csrf_app.test_client()
    mgr_login = mgr.get("/login").get_data(as_text=True)
    mgr.post("/login", data={"username": "manager.a", "password": PASSWORD, "csrf_token": extract_csrf_token(mgr_login)})

    phm_pnj_id = db.execute("SELECT id FROM facilities WHERE code = 'PHM-PNJ'").fetchone()[0]
    fac_bmb_id = db.execute("SELECT id FROM facilities WHERE code = 'FAC-BMB'").fetchone()[0]
    med_id = db.execute("SELECT id FROM medicines WHERE code = 'MED-009'").fetchone()[0]

    phm_page = mgr.get("/pharmacies/").get_data(as_text=True)
    meta_csrf = META_CSRF_RE.search(phm_page).group(1)

    # Missing CSRF blocked
    assert (
        mgr.post(
            f"/facilities/api/contact/{phm_pnj_id}",
            json={"contact_method": "email", "subject": "Stock check", "message": "Need 20 units"},
        ).status_code
        == 400
    )

    # Valid CSRF succeeds and logs inquiry
    ok_resp = mgr.post(
        f"/facilities/api/contact/{phm_pnj_id}",
        json={
            "contact_method": "email",
            "medicine_id": med_id,
            "subject": "Insulin availability inquiry",
            "message": "Please confirm if Insulin vials can be reserved for pickup.",
        },
        headers={"X-CSRFToken": meta_csrf},
    )
    assert ok_resp.status_code == 201
    inq = ok_resp.get_json()["inquiry"]
    assert inq["facility_id"] == phm_pnj_id
    assert inq["contact_target"] == "panaji.central@bhesaj.example"

    # Cross-health-centre contact rejected (403)
    assert (
        mgr.post(
            f"/facilities/api/contact/{fac_bmb_id}",
            json={"contact_method": "phone", "subject": "Test", "message": "Blocked cross centre"},
            headers={"X-CSRFToken": meta_csrf},
        ).status_code
        == 403
    )

    # Validation checks
    bad_resp = mgr.post(
        f"/facilities/api/contact/{phm_pnj_id}",
        json={"contact_method": "pigeon", "subject": "a", "message": "b"},
        headers={"X-CSRFToken": meta_csrf},
    )
    assert bad_resp.status_code == 400
