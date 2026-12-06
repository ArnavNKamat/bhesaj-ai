"""Server-side role enforcement and the forms behind it."""

from datetime import date, timedelta

FUTURE = (date.today() + timedelta(days=200)).isoformat()


def batch_form(**overrides):
    data = {"medicine_id": "1", "batch_number": "NEW-001", "quantity": "40",
            "expiry_date": FUTURE}
    data.update(overrides)
    return data


# -- Administrator -------------------------------------------------------------

def test_admin_can_view_admin_pages(login):
    client = login("admin")
    for path in ("/admin/users", "/admin/facilities", "/admin/medicines"):
        assert client.get(path).status_code == 200, path


def test_non_admins_get_403_on_admin_pages(login):
    for username in ("manager.a", "coordinator"):
        client = login(username)
        for path in ("/admin/users", "/admin/facilities", "/admin/medicines"):
            assert client.get(path).status_code == 403, (username, path)


def test_non_admins_cannot_post_to_admin_pages(login, db):
    before = db.execute("SELECT COUNT(*) FROM facilities").fetchone()[0]
    client = login("coordinator")
    response = client.post("/admin/facilities", data={
        "code": "FAC-X", "name": "Sneaky Clinic", "facility_type": "clinic", "district": "Nowhere"})
    assert response.status_code == 403
    assert db.execute("SELECT COUNT(*) FROM facilities").fetchone()[0] == before


def test_admin_creates_facility(login, db):
    client = login("admin")
    response = client.post("/admin/facilities", data={
        "code": "fac-d", "name": "Northgate Clinic", "facility_type": "clinic",
        "district": "Northgate"})
    assert response.status_code == 302
    assert db.execute("SELECT name FROM facilities WHERE code = 'FAC-D'").fetchone()


def test_admin_facility_validation_and_duplicates(login):
    client = login("admin")
    bad = client.post("/admin/facilities", data={
        "code": "!!", "name": "", "facility_type": "castle", "district": ""})
    assert bad.status_code == 400
    duplicate = client.post("/admin/facilities", data={
        "code": "FAC-PNJ", "name": "Copy Clinic", "facility_type": "clinic", "district": "North Goa"})
    assert duplicate.status_code == 400
    assert b"already exists" in duplicate.data


def test_admin_creates_medicine_and_validates(login, db):
    client = login("admin")
    ok = client.post("/admin/medicines", data={
        "code": "MED-100", "name": "Test Tonic", "generic_name": "Tonic", "category": "Other",
        "unit": "bottle", "low_stock_threshold": "10"})
    assert ok.status_code == 302
    assert db.execute("SELECT 1 FROM medicines WHERE code = 'MED-100'").fetchone()
    bad = client.post("/admin/medicines", data={
        "code": "MED-101", "name": "Bad", "generic_name": "Bad", "category": "Other",
        "unit": "bottle", "low_stock_threshold": "-5"})
    assert bad.status_code == 400


def test_admin_creates_users_with_hashed_password(login, db):
    client = login("admin")
    response = client.post("/admin/users", data={
        "username": "New.Manager", "full_name": "New Manager", "password": "StrongPass1",
        "role": "facility_manager", "facility_id": "1"})
    assert response.status_code == 302
    row = db.execute("SELECT * FROM users WHERE username = 'new.manager'").fetchone()
    assert row["facility_id"] == 1
    assert row["password_hash"] != "StrongPass1"


def test_admin_user_validation(login):
    client = login("admin")
    base = {"username": "valid.user", "full_name": "Valid User", "password": "StrongPass1",
            "role": "supply_coordinator", "facility_id": ""}
    assert client.post("/admin/users", data={**base, "password": "short"}).status_code == 400
    assert client.post("/admin/users", data={**base, "role": "root"}).status_code == 400
    assert client.post("/admin/users", data={**base, "username": "Bad Name!"}).status_code == 400
    # A facility manager needs a real facility.
    assert client.post("/admin/users", data={**base, "role": "facility_manager",
                                              "facility_id": "999"}).status_code == 400
    assert client.post("/admin/users", data={**base, "username": "admin"}).status_code == 400


# -- Facility manager ---------------------------------------------------------------

def test_manager_sees_only_own_facility_inventory(login):
    client = login("manager.a")
    page = client.get("/inventory/").get_data(as_text=True)
    assert "Panaji Central Health Centre" in page
    assert "Bambolim Medical Institute Store" not in page
    assert "Margao District Health Centre" not in page


def test_manager_cannot_view_other_facility_by_url(login):
    client = login("manager.a")
    assert client.get("/inventory/?facility_id=2").status_code == 403
    assert client.get("/inventory/?facility_id=1").status_code == 200


def test_manager_adds_batch_to_own_facility_only(login, db):
    client = login("manager.a")
    # Even if the form tries to name another facility, the server uses the manager's own.
    response = client.post("/inventory/new", data=batch_form(facility_id="2"))
    assert response.status_code == 302
    row = db.execute("SELECT * FROM inventory_batches WHERE batch_number = 'NEW-001'").fetchone()
    assert row["facility_id"] == 1
    assert row["quantity_remaining"] == row["quantity_received"] == 40


def test_batch_form_validation(login, db):
    client = login("manager.a")
    cases = [
        batch_form(medicine_id="9999"),
        batch_form(batch_number="!"),
        batch_form(quantity="0"),
        batch_form(quantity="abc"),
        batch_form(quantity="99999999999"),
        batch_form(expiry_date="2020-01-01"),
        batch_form(expiry_date="not-a-date"),
        batch_form(expiry_date="2030-02-31"),
    ]
    for data in cases:
        assert client.post("/inventory/new", data=data).status_code == 400, data
    assert db.execute("SELECT COUNT(*) FROM inventory_batches WHERE batch_number = 'NEW-001'"
                      ).fetchone()[0] == 0


def test_duplicate_batch_number_is_rejected(login):
    client = login("manager.a")
    assert client.post("/inventory/new", data=batch_form()).status_code == 302
    again = client.post("/inventory/new", data=batch_form())
    assert again.status_code == 400
    assert b"already exists" in again.data


def test_sql_injection_text_is_treated_as_data(login, db):
    client = login("manager.a")
    client.post("/inventory/new", data=batch_form(batch_number="x'; DROP TABLE users;--"))
    assert db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 5


def test_only_managers_can_add_batches(login):
    for username in ("admin", "coordinator"):
        client = login(username)
        assert client.get("/inventory/new").status_code == 403, username
        assert client.post("/inventory/new", data=batch_form()).status_code == 403, username


# -- Supply coordinator ------------------------------------------------------------------

def test_coordinator_sees_network_inventory_and_can_filter(login):
    client = login("coordinator")
    page = client.get("/inventory/").get_data(as_text=True)
    for name in ("Panaji Central Health Centre", "Bambolim Medical Institute Store",
                 "Margao District Health Centre"):
        assert name in page
    filtered = client.get("/inventory/?facility_id=2").get_data(as_text=True)
    assert "Bambolim Medical Institute Store" in filtered
    assert client.get("/inventory/?facility_id=999").status_code == 400
    assert client.get("/inventory/?facility_id=abc").status_code == 400


def test_navigation_matches_role(login):
    admin_page = login("admin").get("/dashboard").get_data(as_text=True)
    assert "/admin/users" in admin_page
    manager_page = login("manager.a").get("/dashboard").get_data(as_text=True)
    assert "/admin/users" not in manager_page
    assert "/inventory/new" in manager_page
    coordinator_page = login("coordinator").get("/dashboard").get_data(as_text=True)
    assert "/admin/users" not in coordinator_page
    assert "/inventory/new" not in coordinator_page
