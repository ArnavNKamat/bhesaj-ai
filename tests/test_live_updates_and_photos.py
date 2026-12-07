"""Tests for real-time auto-refresh endpoints, live clock markup, and BHESAJ SVG facility illustrations."""

from pathlib import Path
import re

from database.goa_pharmacies_data import GOA_PHARMACIES

ROOT = Path(__file__).resolve().parent.parent
EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")


def test_synthetic_pharmacy_svg_illustrations_exist_and_have_no_text():
    urls = [row[13] for row in GOA_PHARMACIES]
    assert len(urls) == 12
    assert all(u.startswith("/static/img/illustrations/") and u.endswith(".svg") for u in urls)

    for rel in set(urls):
        fp = ROOT / rel.lstrip("/")
        assert fp.is_file(), f"Missing SVG illustration: {fp}"
        svg_text = fp.read_text(encoding="utf-8")
        assert "<svg" in svg_text
        assert "<text" not in svg_text.lower()


def test_public_landing_shows_svg_illustrations_and_live_clock(client):
    resp = client.get("/")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)

    assert "data-live-clock" in body
    assert 'data-live-option-prefix="Live"' in body
    assert "Demonstration Environment" in body
    assert "/static/img/illustrations/hero-network.svg" in body
    assert "/static/img/pharmacies/" not in body
    assert 'style="' not in body
    assert not EMOJI_RE.search(body)


def test_pharmacies_live_api_and_hour_shift(client, login):
    assert client.get("/pharmacies/api/live").status_code == 302

    admin = login("admin")
    day = admin.get("/pharmacies/api/live?at_hour=11")
    night = admin.get("/pharmacies/api/live?at_hour=02")
    assert day.status_code == 200
    assert night.status_code == 200

    day_json = day.get_json()
    night_json = night.get_json()
    assert day_json["effective_time"] == "11:00"
    assert night_json["effective_time"] == "02:00"
    assert day_json["kpis"]["open_now"] > night_json["kpis"]["open_now"]
    assert night_json["kpis"]["open_now"] == night_json["kpis"]["open_24h"] == 4
    assert len(day_json["statuses"]) == day_json["kpis"]["total_pharmacies"] == 12


def test_authenticated_pages_include_live_clock_and_real_data_hooks(login):
    admin = login("admin")

    for path in ("/dashboard", "/facilities/", "/pharmacies/"):
        resp = admin.get(path)
        assert resp.status_code == 200
        html = resp.get_data(as_text=True)
        assert "data-live-clock" in html
        assert 'style="' not in html
        assert not EMOJI_RE.search(html)

    charts_resp = admin.get("/api/dashboard/charts")
    assert charts_resp.status_code == 200
    payload = charts_resp.get_json()
    assert payload["effective_time"]
    assert payload["kpis"]["total_facilities"] == 22
