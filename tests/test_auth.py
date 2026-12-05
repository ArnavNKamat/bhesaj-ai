"""Login, logout, sessions and CSRF."""

from app import create_app
from tests.conftest import PASSWORD, extract_csrf_token


def test_login_page_renders(client):
    response = client.get("/login")
    assert response.status_code == 200
    assert b"Predict. Prevent. Protect." in response.data


def test_valid_login_redirects_to_dashboard(client):
    response = client.post("/login", data={"username": "admin", "password": PASSWORD})
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/dashboard")
    assert client.get("/dashboard").status_code == 200


def test_username_is_case_insensitive(client):
    response = client.post("/login", data={"username": "  ADMIN ", "password": PASSWORD})
    assert response.status_code == 302


def test_wrong_password_is_rejected_with_generic_message(client):
    response = client.post("/login", data={"username": "admin", "password": "wrong-password"})
    assert response.status_code == 401
    assert b"Incorrect username or password." in response.data
    assert client.get("/dashboard").status_code == 302  # still logged out


def test_unknown_user_gets_same_message(client):
    response = client.post("/login", data={"username": "nobody", "password": "whatever1"})
    assert response.status_code == 401
    assert b"Incorrect username or password." in response.data


def test_empty_login_fields_fail_validation(client):
    response = client.post("/login", data={"username": "", "password": ""})
    assert response.status_code == 400


def test_inactive_user_cannot_log_in(client, db):
    db.execute("UPDATE users SET is_active = 0 WHERE username = 'admin'")
    db.commit()
    response = client.post("/login", data={"username": "admin", "password": PASSWORD})
    assert response.status_code == 401


def test_deactivated_user_is_logged_out_on_next_request(login, db):
    client = login("admin")
    assert client.get("/dashboard").status_code == 200
    db.execute("UPDATE users SET is_active = 0 WHERE username = 'admin'")
    db.commit()
    assert client.get("/dashboard").status_code == 302


def test_protected_pages_redirect_anonymous_users(client):
    for path in ("/dashboard", "/inventory/", "/inventory/new", "/admin/users",
                 "/admin/facilities", "/admin/medicines"):
        response = client.get(path)
        assert response.status_code == 302, path
        assert "/login" in response.headers["Location"]


def test_logout_requires_post_and_clears_session(login):
    client = login("admin")
    assert client.get("/logout").status_code == 405
    response = client.post("/logout")
    assert response.status_code == 302
    assert client.get("/dashboard").status_code == 302


def test_login_redirects_back_to_safe_next_url(client):
    response = client.post("/login", data={"username": "admin", "password": PASSWORD,
                                           "next": "/inventory/"})
    assert response.headers["Location"].endswith("/inventory/")


def test_login_ignores_external_next_url(client):
    for evil in ("https://evil.example/", "//evil.example/", "/\\evil.example"):
        response = client.post("/login", data={"username": "admin", "password": PASSWORD,
                                               "next": evil})
        assert response.headers["Location"].endswith("/dashboard"), evil
        client.post("/logout")


def test_stored_passwords_are_hashed(db):
    row = db.execute("SELECT password_hash FROM users WHERE username = 'admin'").fetchone()
    assert PASSWORD not in row[0]
    assert row[0].startswith(("scrypt:", "pbkdf2:"))


def test_session_cookie_flags(client):
    response = client.post("/login", data={"username": "admin", "password": PASSWORD})
    cookie = response.headers["Set-Cookie"]
    assert "HttpOnly" in cookie
    assert "SameSite=Lax" in cookie


def test_csrf_blocks_posts_without_token(db_path):
    app = create_app({"TESTING": True, "DATABASE": str(db_path), "SECRET_KEY": "k",
                      "CSRF_ENABLED": True})
    client = app.test_client()
    response = client.post("/login", data={"username": "admin", "password": PASSWORD})
    assert response.status_code == 400


def test_csrf_allows_posts_with_valid_token(db_path):
    app = create_app({"TESTING": True, "DATABASE": str(db_path), "SECRET_KEY": "k",
                      "CSRF_ENABLED": True})
    client = app.test_client()
    token = extract_csrf_token(client.get("/login").get_data(as_text=True))
    response = client.post("/login", data={"username": "admin", "password": PASSWORD,
                                           "csrf_token": token})
    assert response.status_code == 302
