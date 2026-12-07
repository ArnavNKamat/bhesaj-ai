"""Synthetic-data integrity tests ensuring BHESAJ contains zero real pharmacy records or real photos."""

from pathlib import Path
import re

from config import Config

ROOT = Path(__file__).resolve().parent.parent

FORBIDDEN_REAL_BRANDS = (
    "apollo pharmacy",
    "wellness forever",
    "medplus",
    "hindu pharmacy",
    "farmacia universal",
    "drogaria popular",
    "camilo menezes",
    "manipal hospital",
    "salgaocar",
    "akbar medical",
    "shantdurga",
    "jeevan rekha",
    "pharmax",
    "glomax",
)

REAL_GOA_PHONE_RE = re.compile(r"\+91\s*(832|98\d|91\d|96\d|80\d|85\d|86\d|73\d|77\d|78\d)")


def test_no_real_pharmacy_assets_fetcher_or_google_places_config():
    assert not (ROOT / "static" / "img" / "pharmacies").exists()
    assert not (ROOT / "scripts" / "fetch_pharmacy_photos.py").exists()
    assert not hasattr(Config, "GOOGLE_PLACES_API_KEY")

    illustrations = sorted((ROOT / "static" / "img" / "illustrations").glob("*.svg"))
    assert len(illustrations) >= 6
    for svg in illustrations:
        txt = svg.read_text(encoding="utf-8")
        assert "<svg" in txt
        assert "<text" not in txt.lower(), f"Text element not allowed in illustration: {svg.name}"


def test_seeded_facilities_are_100_percent_synthetic(db):
    facilities = db.execute("SELECT * FROM facilities ORDER BY id").fetchall()
    assert len(facilities) == 22
    pharmacies = [f for f in facilities if f["facility_type"] == "pharmacy"]
    centres = [f for f in facilities if f["facility_type"] != "pharmacy"]
    assert len(centres) == 10
    assert len(pharmacies) == 12

    for f in facilities:
        lname = f["name"].lower()
        for brand in FORBIDDEN_REAL_BRANDS:
            assert brand not in lname, f"Real pharmacy brand leaked: {f['name']}"
        assert not REAL_GOA_PHONE_RE.search(f["phone"] or ""), f"Real phone leaked: {f['phone']}"
        assert "555-" in (f["phone"] or ""), f"Expected synthetic 555 phone: {f['phone']}"
        assert (f["email"] or "").endswith("@bhesaj.example"), f"Expected .example email: {f['email']}"
        assert (f["image_url"] or "").startswith("/static/img/illustrations/"), f"Expected SVG illustration: {f['image_url']}"
        assert (ROOT / f["image_url"].lstrip("/")).is_file(), f"Broken illustration link: {f['image_url']}"

    # Seeded accounts use generic role labels (no personal names)
    users = db.execute("SELECT username, full_name FROM users").fetchall()
    forbidden_people = ("farid", "desai", "asha", "naik", "bina", "kamat", "chandra", "sawant", "sana", "fernandes")
    for u in users:
        for word in forbidden_people:
            assert word not in u["full_name"].lower(), f"Personal name leaked in user: {u['full_name']}"


def test_public_portal_and_apis_use_synthetic_inventory_and_demo_labels(client):
    home_html = client.get("/").get_data(as_text=True)
    lower_home = home_html.lower()
    assert "demonstration environment" in lower_home
    assert "simulated data" in lower_home
    assert "illustrative" in lower_home
    for brand in FORBIDDEN_REAL_BRANDS:
        assert brand not in lower_home

    map_data = client.get("/api/public/map").get_json()
    assert map_data["kpis"]["total_locations"] == 22
    assert map_data["kpis"]["total_pharmacies"] == 12
    assert all(m["image_url"].startswith("/static/img/illustrations/") for m in map_data["markers"])

    med_data = client.get("/api/public/medicine-search?q=Paracetamol").get_json()
    assert med_data["matched_medicines"]
    for p in med_data["matched_medicines"][0]["pharmacies"]:
        assert p["email"].endswith("@bhesaj.example")
        assert "555-" in p["phone"]


def test_ai_assistant_acknowledges_simulated_data_and_never_claims_real_availability(login):
    coord = login("coordinator")

    overview = coord.post("/api/assistant/ask", json={"question": "What is BHESAJ?"}).get_json()
    assert "synthetic" in overview["answer"].lower() or "simulated" in overview["answer"].lower()

    night = coord.post("/api/assistant/ask", json={"question": "Which pharmacies are open at night?"}).get_json()
    assert "simulated" in night["answer"].lower() or "demonstration" in night["answer"].lower()
    for brand in FORBIDDEN_REAL_BRANDS:
        assert brand not in night["answer"].lower()


def test_repository_working_tree_stays_under_10mb():
    total_bytes = 0
    excluded = {".venv", ".git", "__pycache__", ".pytest_cache"}
    for path in ROOT.rglob("*"):
        if path.is_file() and not any(part in excluded for part in path.parts):
            total_bytes += path.stat().st_size
    assert total_bytes < 10 * 1024 * 1024, f"Working tree too large: {total_bytes / (1024*1024):.2f} MB"
