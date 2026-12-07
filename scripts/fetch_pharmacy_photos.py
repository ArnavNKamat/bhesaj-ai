"""Download and validate real pharmacy photographs from Wikimedia Commons or Google Places.

Usage:
    python scripts/fetch_pharmacy_photos.py                 # fetch curated & searched real pharmacy photos from Wikimedia Commons
    python scripts/fetch_pharmacy_photos.py --google        # fetch per-store Google Maps photos when GOOGLE_PLACES_API_KEY is set
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import struct
import sys
import urllib.error
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import Config

REAL_DIR = ROOT / "static" / "img" / "pharmacies" / "real"
MANIFEST_PATH = REAL_DIR / "manifest.json"
USER_AGENT = "BhesajGoaHealthcareDemo/1.0 (https://bhesaj.goa.in; educational healthcare directory)"

# Verified exact Wikimedia Commons titles plus broad search queries per Goa pharmacy category
CURATED_FILES = {
    "apollo": [
        "File:Apollo Pharmacy, Udaynagar, Nagpur.jpg",
    ],
    "goa": [
        "File:Medical store in Goa, India, with signboard in Russian.jpg",
        "File:Medical store in Paliem, North Goa, March, 2018.jpg",
    ],
    "chain": [
        "File:MedPlus, Bengaluru (2026).jpg",
        "File:Medplus store.JPG",
        "File:Pharmizen Pharmacy 03.jpg",
    ],
    "hospital": [
        "File:Apollo Hospital New Delhi India.jpg",
        "File:Pharmacy Products on Shelves in Chandigarh, India.jpg",
    ],
    "street": [
        "File:Medical Store.jpg",
        "File:Pharmacy multilingual sign in Bangalore, India.jpg",
        "File:Pharmacy, Gangtok, India (8083933798).jpg",
        "File:India - Varanasi pharmacy - 0830.jpg",
    ],
}

SEARCH_QUERIES = {
    "apollo": [
        '"Apollo Pharmacy"',
        "Apollo Pharmacy India",
    ],
    "goa": [
        "Medical store Goa",
        "Farmacia",
        "Medical store India",
    ],
    "chain": [
        "MedPlus",
        "Pharmizen Pharmacy",
        "Jan Aushadhi",
        "Wellness Pharmacy",
    ],
    "hospital": [
        "Hospital Pharmacy",
        "Pharmacy shelves interior",
        "Dispensary pharmacy",
    ],
    "street": [
        "Chemist shop",
        "Pharmacy India",
        "Drugstore storefront",
        "Apotheke",
    ],
}

REQUIRE_TITLE_WORDS = {
    "pharmacy",
    "pharmac",
    "farmacia",
    "medical",
    "chemist",
    "medplus",
    "pharmizen",
    "aushadhi",
    "dispensary",
    "drugstore",
    "apothe",
}

REJECT_WORDS = {
    "logo",
    "icon",
    "svg",
    "map",
    "diagram",
    "chart",
    "flag",
    "seal",
    "coat_of_arms",
    "portrait",
    "statue",
    "coin",
    "stamp",
    "bottle",
    "pill",
    "tablet",
    "wood",
    "engraving",
    "railway",
    "bread",
    "bundesarchiv",
    "wellcome",
    "1903",
    "189",
    "plaque",
    "beaune",
    "holloway",
    "demilt",
    "closed-medicine-shop",
    "temple",
    "canal",
    "factory",
    "museum",
}


def _http_get_json(url, headers=None, timeout=20):
    req = urllib.request.Request(url, headers=headers or {"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _http_get_bytes(url, headers=None, timeout=25):
    req = urllib.request.Request(url, headers=headers or {"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        status = getattr(resp, "status", 200)
        if status != 200:
            raise ValueError(f"HTTP {status}")
        return resp.read()


def _jpeg_dimensions(data):
    """Parse JPEG SOF marker to extract (width, height); returns None if invalid."""
    if len(data) < 24 or data[:3] != b"\xff\xd8\xff":
        return None
    idx = 2
    n = len(data)
    while idx + 4 < n:
        if data[idx] != 0xFF:
            idx += 1
            continue
        while idx < n and data[idx] == 0xFF:
            idx += 1
        if idx >= n:
            break
        marker = data[idx]
        idx += 1
        if marker in (0xD8, 0xD9, 0x01) or (0xD0 <= marker <= 0xD7):
            continue
        if idx + 2 > n:
            break
        seg_len = struct.unpack(">H", data[idx : idx + 2])[0]
        if seg_len < 2 or idx + seg_len > n:
            break
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            if seg_len >= 7:
                height, width = struct.unpack(">HH", data[idx + 3 : idx + 7])
                return int(width), int(height)
            break
        idx += seg_len
    return None


def _is_valid_landscape_jpeg(data):
    if len(data) < 45_000:
        return False
    dims = _jpeg_dimensions(data)
    if not dims:
        return False
    width, height = dims
    return width >= 600 and width >= height


def _safe_slug(text):
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    if len(slug) > 54:
        digest = hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]
        slug = f"{slug[:44].rstrip('-')}-{digest}"
    return slug or "pharmacy"


def _commons_search_titles(query, limit=12):
    params = urllib.parse.urlencode(
        {
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrnamespace": 6,
            "gsrlimit": limit,
            "gsrsearch": f"{query} filetype:bitmap",
            "prop": "imageinfo",
            "iiprop": "url|size|mime",
            "iiurlwidth": 800,
        }
    )
    url = f"https://commons.wikimedia.org/w/api.php?{params}"
    data = _http_get_json(url)
    pages = (data.get("query") or {}).get("pages") or {}
    return list(pages.values())


def _commons_fetch_titles(titles):
    params = urllib.parse.urlencode(
        {
            "action": "query",
            "format": "json",
            "titles": "|".join(titles),
            "prop": "imageinfo",
            "iiprop": "url|size|mime",
            "iiurlwidth": 800,
        }
    )
    url = f"https://commons.wikimedia.org/w/api.php?{params}"
    data = _http_get_json(url)
    pages = (data.get("query") or {}).get("pages") or {}
    return list(pages.values())


def _title_allowed(title):
    lower = title.lower()
    if not (lower.endswith(".jpg") or lower.endswith(".jpeg")):
        return False
    if not any(word in lower for word in REQUIRE_TITLE_WORDS):
        return False
    return not any(word in lower for word in REJECT_WORDS)


def _download_commons_page(page, seen_hashes):
    title = page.get("title") or ""
    if not _title_allowed(title):
        return None
    infos = page.get("imageinfo") or []
    if not infos:
        return None
    info = infos[0]
    if info.get("mime") not in ("image/jpeg", "image/jpg"):
        return None
    thumb_url = info.get("thumburl") or info.get("url")
    if not thumb_url:
        return None

    try:
        raw = _http_get_bytes(thumb_url)
    except Exception:
        return None

    if not _is_valid_landscape_jpeg(raw):
        return None

    digest = hashlib.sha256(raw).hexdigest()
    if digest in seen_hashes:
        return None
    seen_hashes.add(digest)

    filename = f"{_safe_slug(title.removeprefix('File:'))}.jpg"
    dest = REAL_DIR / filename
    dest.write_bytes(raw)
    dims = _jpeg_dimensions(raw)
    return {
        "path": f"/static/img/pharmacies/real/{filename}",
        "title": title,
        "width": dims[0],
        "height": dims[1],
        "bytes": len(raw),
    }


def fetch_wikimedia_catalog(target_total=36):
    REAL_DIR.mkdir(parents=True, exist_ok=True)
    # Remove stale files so manifest strictly matches clean validated photos
    for p in REAL_DIR.glob("*"):
        if p.is_file():
            p.unlink(missing_ok=True)

    categories = {k: [] for k in CURATED_FILES}
    seen_hashes = set()
    seen_titles = set()
    total_count = 0

    # 1. Fetch curated real Indian/Goa pharmacy photos first
    for category, titles in CURATED_FILES.items():
        if not titles:
            continue
        try:
            pages = _commons_fetch_titles(titles)
        except Exception as exc:
            print(f"[warn] Curated batch failed for {category}: {exc}")
            continue
        for page in pages:
            t = page.get("title") or ""
            if t in seen_titles:
                continue
            item = _download_commons_page(page, seen_hashes)
            if item:
                seen_titles.add(t)
                categories[category].append(item)
                total_count += 1
                print(f"[ok] [{category}] {item['path']} ({item['width']}x{item['height']})")

    # 2. Expand with Commons search queries until we have 32-40 distinct real pharmacy photos
    per_category_cap = 10
    for category, queries in SEARCH_QUERIES.items():
        for q in queries:
            if total_count >= target_total or len(categories[category]) >= per_category_cap:
                break
            try:
                pages = _commons_search_titles(q, limit=12)
            except Exception as exc:
                print(f"[warn] Search failed ({q}): {exc}")
                continue
            for page in pages:
                if total_count >= target_total or len(categories[category]) >= per_category_cap:
                    break
                t = page.get("title") or ""
                if t in seen_titles:
                    continue
                item = _download_commons_page(page, seen_hashes)
                if item:
                    seen_titles.add(t)
                    categories[category].append(item)
                    total_count += 1
                    print(f"[ok] [{category}] {item['path']} ({item['width']}x{item['height']})")

    manifest = {
        "source": "wikimedia_commons",
        "total_images": total_count,
        "categories": {k: [x["path"] for x in v] for k, v in categories.items()},
        "items": categories,
    }
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Saved {total_count} real pharmacy photos and manifest at {MANIFEST_PATH}")
    return manifest


def fetch_google_places_photos(api_key, limit=121):
    """Fetch per-pharmacy Google Maps storefront photos using Places API (New) and store locally."""
    if not api_key:
        raise RuntimeError("GOOGLE_PLACES_API_KEY is not configured.")

    REAL_DIR.mkdir(parents=True, exist_ok=True)
    db_path = Path(Config.DATABASE)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT id, code, name, town, district, address FROM facilities "
            "WHERE facility_type = 'pharmacy' AND is_active = 1 ORDER BY id LIMIT ?",
            (limit,),
        ).fetchall()

        updated = 0
        for row in rows:
            query = f"{row['name']}, {row['town'] or row['district']}, Goa, India"
            search_req = urllib.request.Request(
                "https://places.googleapis.com/v1/places:searchText",
                data=json.dumps({"textQuery": query, "maxResultCount": 1}).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "X-Goog-Api-Key": api_key,
                    "X-Goog-FieldMask": "places.id,places.displayName,places.photos",
                },
                method="POST",
            )
            try:
                with urllib.request.urlopen(search_req, timeout=15) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
                places = payload.get("places") or []
                photos = (places[0].get("photos") or []) if places else []
                if not photos:
                    continue
                photo_name = photos[0]["name"]
                media_url = (
                    f"https://places.googleapis.com/v1/{photo_name}/media"
                    f"?maxWidthPx=800&key={urllib.parse.quote(api_key)}"
                )
                img_bytes = _http_get_bytes(media_url, headers={"User-Agent": USER_AGENT})
                if not _is_valid_landscape_jpeg(img_bytes):
                    continue
                filename = f"google_{_safe_slug(row['code'])}.jpg"
                (REAL_DIR / filename).write_bytes(img_bytes)
                rel_url = f"/static/img/pharmacies/real/{filename}"
                conn.execute(
                    "UPDATE facilities SET image_url = ? WHERE id = ?",
                    (rel_url, row["id"]),
                )
                updated += 1
            except Exception as exc:
                print(f"[skip] {row['code']} ({row['name']}): {exc}")
        conn.commit()
        print(f"Updated {updated} Goa pharmacies with Google Places storefront photos.")
    finally:
        conn.close()


def main():
    parser = argparse.ArgumentParser(description="Fetch real pharmacy storefront photos.")
    parser.add_argument(
        "--google",
        action="store_true",
        help="Use Google Places API (requires GOOGLE_PLACES_API_KEY env var).",
    )
    parser.add_argument("--limit", type=int, default=36, help="Target photo count for Wikimedia mode.")
    args = parser.parse_args()

    if args.google:
        fetch_google_places_photos(Config.GOOGLE_PLACES_API_KEY)
    else:
        fetch_wikimedia_catalog(target_total=max(25, args.limit))


if __name__ == "__main__":
    main()
