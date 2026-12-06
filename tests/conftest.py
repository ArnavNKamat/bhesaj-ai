"""Shared test fixtures: every test gets a fresh, seeded temporary database."""

import re
import shutil

import pytest

from app import create_app
from database.db import connect
from database.init_db import init_database
from database.seed import DEFAULT_DEMO_PASSWORD, seed_database

PASSWORD = DEFAULT_DEMO_PASSWORD


@pytest.fixture(scope="session")
def _seeded_db_template(tmp_path_factory):
    """Build and seed one reference database per test session so tests stay isolated & fast."""
    template_dir = tmp_path_factory.mktemp("db_template")
    template_path = template_dir / "template.db"
    init_database(template_path)
    connection = connect(template_path)
    seed_database(connection)
    connection.close()
    return template_path


@pytest.fixture()
def db_path(tmp_path, _seeded_db_template):
    path = tmp_path / "test.db"
    shutil.copy2(_seeded_db_template, path)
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
