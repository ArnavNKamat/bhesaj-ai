"""Shared test fixtures: every test gets a fresh, seeded temporary database."""

import re

import pytest

from app import create_app
from database.db import connect
from database.init_db import init_database
from database.seed import DEFAULT_DEMO_PASSWORD, seed_database

PASSWORD = DEFAULT_DEMO_PASSWORD


@pytest.fixture()
def db_path(tmp_path):
    path = tmp_path / "test.db"
    init_database(path)
    connection = connect(path)
    seed_database(connection)
    connection.close()
    return path


@pytest.fixture()
def app(db_path):
    return create_app({"TESTING": True, "DATABASE": str(db_path),
                       "SECRET_KEY": "test-secret", "CSRF_ENABLED": False})


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def db(db_path):
    """A direct connection for assertions against the database."""
    connection = connect(db_path)
    yield connection
    connection.close()


@pytest.fixture()
def login(app):
    """Return a function that logs in as a user and gives back a signed-in client."""

    def _login(username, password=PASSWORD):
        test_client = app.test_client()
        response = test_client.post("/login", data={"username": username,
                                                    "password": password})
        assert response.status_code == 302, f"login failed for {username}"
        return test_client

    return _login


def extract_csrf_token(html):
    """Pull the CSRF token out of a rendered form."""
    match = re.search(r'name="csrf_token" value="([0-9a-f]+)"', html)
    assert match, "no CSRF token found in page"
    return match.group(1)
