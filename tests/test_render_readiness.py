"""Tests verifying Render Free Python Web Service deployment readiness."""

from pathlib import Path

from app import create_app
import database.db as database

ROOT = Path(__file__).resolve().parent.parent


def test_render_config_gunicorn_and_gitignore():
    requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8").lower()
    assert "gunicorn" in requirements

    render_yaml = (ROOT / "render.yaml").read_text(encoding="utf-8")
    assert "runtime: python" in render_yaml
    assert "plan: free" in render_yaml
    assert "gunicorn --bind 0.0.0.0:$PORT" in render_yaml
    assert 'app:create_app()' in render_yaml
    assert "healthCheckPath: /health" in render_yaml
    assert "SESSION_COOKIE_SECURE" in render_yaml

    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    for pattern in (".env", ".venv/", "instance/", "*.db", "__pycache__/", ".pytest_cache/"):
        assert pattern in gitignore, f"Missing {pattern} in .gitignore"


def test_no_hardcoded_localhost_urls_in_production_code():
    for folder in ("routes", "templates", "static/js", "services"):
        for path in (ROOT / folder).rglob("*"):
            if path.is_file() and path.suffix in {".py", ".html", ".js"}:
                text = path.read_text(encoding="utf-8", errors="ignore")
                assert "http://localhost" not in text, f"Hardcoded localhost URL in {path}"
                assert "http://127.0.0.1" not in text, f"Hardcoded 127.0.0.1 URL in {path}"


def test_auto_init_seeds_empty_database_once_without_resetting_existing_data(tmp_path):
    db_file = tmp_path / "render_cold_start.db"
    assert not db_file.exists()

    # First cold start initializes schema and seeds 22 synthetic facilities + 5 accounts
    app1 = create_app({
        "TESTING": True,
        "DATABASE": str(db_file),
        "SECRET_KEY": "render-test-secret",
        "AUTO_INIT_DB": True,
    })
    assert db_file.exists()

    client1 = app1.test_client()
    health = client1.get("/health")
    assert health.status_code == 200
    assert health.get_json()["database"] == "ok"

    conn = database.connect(db_file)
    try:
        assert conn.execute("SELECT COUNT(*) FROM facilities").fetchone()[0] == 22
        assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 5
        conn.execute(
            "INSERT INTO admin_messages (sender_name, sender_email, recipient_email, subject, message) VALUES (?, ?, ?, ?, ?)",
            ("Render Check", "test@bhesaj.example", "admin@bhesaj.example", "Cold start persistence", "Must not be wiped"),
        )
        conn.commit()
    finally:
        conn.close()

    # Second startup against the same DB must NOT reset or overwrite existing records
    app2 = create_app({
        "TESTING": True,
        "DATABASE": str(db_file),
        "SECRET_KEY": "render-test-secret",
        "AUTO_INIT_DB": True,
    })
    assert app2.test_client().get("/health").status_code == 200

    conn = database.connect(db_file)
    try:
        msg_count = conn.execute(
            "SELECT COUNT(*) FROM admin_messages WHERE subject = 'Cold start persistence'"
        ).fetchone()[0]
        assert msg_count == 1
    finally:
        conn.close()
