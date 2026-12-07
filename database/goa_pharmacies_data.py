"""Synthetic Goa-inspired demonstration pharmacy network and simulated stock profiles.

All 12 demonstration pharmacies/dispensaries in this module are 100% fictional.
No real-world pharmacies, storefront photos, addresses, phone numbers, or verified
medicine availability records are used.
"""

_IMG_PHARMACY_24H = "/static/img/illustrations/facility-pharmacy-24h.svg"
_IMG_PHARMACY_DAY = "/static/img/illustrations/facility-pharmacy-day.svg"


def _synthetic_email(code):
    return f"{code.lower().replace('-', '')}@bhesaj.example"


# 12 fictional Goa pharmacies (8 North Goa, 4 South Goa; 4 simulated 24h shift, 8 daytime shift)
# Format: (code, name, district, town, lat, lon, is_24h, open_hr, close_hr, address, phone, email, image_url)
_RAW_SYNTHETIC_PHARMACIES = [
    # --- 6 core synthetic network pharmacies (preserved codes for Phase 4 & night-queue tests) ---
    (
        "PHM-PNJ",
        "Panaji Central Pharmacy",
        "North Goa",
        "Panaji",
        15.4818,
        73.8125,
        1,
        0,
        24,
        "Sector 1, Panaji, North Goa",
        "+91 000 555-0111",
        "panaji.central@bhesaj.example",
        _IMG_PHARMACY_24H,
    ),
    (
        "PHM-BMB",
        "Bambolim Care Pharmacy",
        "North Goa",
        "Bambolim",
        15.4485,
        73.8730,
        1,
        0,
        24,
        "Health Corridor, Bambolim, North Goa",
        "+91 000 555-0112",
        "bambolim.care@bhesaj.example",
        _IMG_PHARMACY_24H,
    ),
    (
        "PHM-MRG",
        "Margao Lifeline Pharmacy",
        "South Goa",
        "Margao",
        15.2660,
        73.9445,
        1,
        0,
        24,
        "Civic Square, Margao, South Goa",
        "+91 000 555-0113",
        "margao.lifeline@bhesaj.example",
        _IMG_PHARMACY_24H,
    ),
    (
        "PHM-MAP",
        "Mapusa Market Pharmacy",
        "North Goa",
        "Mapusa",
        15.5860,
        73.7975,
        0,
        8,
        21,
        "Market Block, Mapusa, North Goa",
        "+91 000 555-0114",
        "mapusa.market@bhesaj.example",
        _IMG_PHARMACY_DAY,
    ),
    (
        "PHM-PND",
        "Ponda Town Pharmacy",
        "North Goa",
        "Ponda",
        15.4095,
        74.0240,
        0,
        8,
        21,
        "Town Hub, Ponda, North Goa",
        "+91 000 555-0115",
        "ponda.town@bhesaj.example",
        _IMG_PHARMACY_DAY,
    ),
    (
        "PHM-VSC",
        "Vasco Harbour Pharmacy",
        "South Goa",
        "Vasco da Gama",
        15.3945,
        73.8085,
        0,
        8,
        22,
        "Harbour Avenue, Vasco da Gama, South Goa",
        "+91 000 555-0116",
        "vasco.harbour@bhesaj.example",
        _IMG_PHARMACY_DAY,
    ),

    # --- 6 regional synthetic pharmacies across North & South Goa ---
    (
        "PHM-PRV",
        "Porvorim Crest Pharmacy",
        "North Goa",
        "Porvorim",
        15.5335,
        73.8285,
        1,
        0,
        24,
        "Ridge Plaza, Porvorim, North Goa",
        "+91 000 555-0117",
        "porvorim.crest@bhesaj.example",
        _IMG_PHARMACY_24H,
    ),
    (
        "PHM-CLG",
        "Calangute Coast Pharmacy",
        "North Goa",
        "Calangute",
        15.5442,
        73.7625,
        0,
        8,
        22,
        "Coastal Road, Calangute, North Goa",
        "+91 000 555-0118",
        "calangute.coast@bhesaj.example",
        _IMG_PHARMACY_DAY,
    ),
    (
        "PHM-BCH",
        "Bicholim Valley Pharmacy",
        "North Goa",
        "Bicholim",
        15.5955,
        73.9460,
        0,
        8,
        20,
        "Valley Arcade, Bicholim, North Goa",
        "+91 000 555-0119",
        "bicholim.valley@bhesaj.example",
        _IMG_PHARMACY_DAY,
    ),
    (
        "PHM-CRC",
        "Curchorem East Pharmacy",
        "South Goa",
        "Curchorem",
        15.2635,
        74.1135,
        0,
        8,
        21,
        "East Junction, Curchorem, South Goa",
        "+91 000 555-0120",
        "curchorem.east@bhesaj.example",
        _IMG_PHARMACY_DAY,
    ),
    (
        "PHM-CNC",
        "Canacona South Pharmacy",
        "South Goa",
        "Canacona",
        15.0135,
        74.0275,
        0,
        8,
        20,
        "South Bazaar, Canacona, South Goa",
        "+91 000 555-0121",
        "canacona.south@bhesaj.example",
        _IMG_PHARMACY_DAY,
    ),
    (
        "PHM-PRN",
        "Pernem North Pharmacy",
        "North Goa",
        "Pernem",
        15.7215,
        73.7975,
        0,
        8,
        20,
        "North Market, Pernem, North Goa",
        "+91 000 555-0122",
        "pernem.north@bhesaj.example",
        _IMG_PHARMACY_DAY,
    ),
]


GOA_PHARMACIES = [
    (
        code,
        name,
        "pharmacy",
        district,
        town,
        lat,
        lon,
        is_24h,
        open_hr,
        close_hr,
        address,
        phone,
        email or _synthetic_email(code),
        img,
    )
    for (
        code,
        name,
        district,
        town,
        lat,
        lon,
        is_24h,
        open_hr,
        close_hr,
        address,
        phone,
        email,
        img,
    ) in _RAW_SYNTHETIC_PHARMACIES
]


_MISSING_PROFILES_24H = [
    {"MED-011", "MED-014"},
    {"MED-013", "MED-015"},
]

_MISSING_PROFILES_DAYTIME = [
    {"MED-009", "MED-014", "MED-015"},
    {"MED-003", "MED-009", "MED-011", "MED-014"},
    {"MED-009", "MED-010", "MED-014", "MED-015"},
    {"MED-002", "MED-009", "MED-013", "MED-014", "MED-015"},
]

_LOW_STOCK_TARGETS = [
    ("MED-004", 82, 3),   # Cetirizine (threshold 120) -> low stock needing restock
    ("MED-007", 95, 3),   # Pantoprazole (threshold 140)
    ("MED-012", 125, 4),  # Ibuprofen (threshold 180)
    ("MED-006", 105, 4),  # Amlodipine (threshold 150)
    ("MED-008", 85, 3),   # ORS (threshold 120)
]

PHARMACY_DEFAULT_STOCK = {
    "MED-001": (580, 6),
    "MED-002": (340, 4),
    "MED-003": (240, 3),
    "MED-004": (290, 3),
    "MED-005": (430, 5),
    "MED-006": (340, 4),
    "MED-007": (310, 4),
    "MED-008": (280, 3),
    "MED-009": (90, 1),
    "MED-010": (85, 1),
    "MED-011": (480, 5),
    "MED-012": (390, 4),
    "MED-013": (410, 5),
    "MED-014": (210, 2),
    "MED-015": (290, 3),
}

_PRESERVED_CORE_CODES = {"PHM-PNJ", "PHM-BMB", "PHM-MRG", "PHM-MAP", "PHM-PND", "PHM-VSC"}


def populate_pharmacy_stock_plan(stock_plan):
    """Populate simulated available, low-stock, and out-of-stock medicines for regional demo pharmacies."""
    for idx, fac in enumerate(GOA_PHARMACIES):
        code = fac[0]
        if code in _PRESERVED_CORE_CODES:
            continue
        is_24h = fac[7]
        if is_24h:
            missing = _MISSING_PROFILES_24H[idx % len(_MISSING_PROFILES_24H)]
        else:
            missing = _MISSING_PROFILES_DAYTIME[idx % len(_MISSING_PROFILES_DAYTIME)]

        low_med_code, low_units, low_daily = _LOW_STOCK_TARGETS[idx % len(_LOW_STOCK_TARGETS)]
        scale = 1.15 if is_24h else 0.95
        for med_code, (base_stock, base_daily) in PHARMACY_DEFAULT_STOCK.items():
            if med_code in missing:
                continue
            if med_code == low_med_code:
                stock_plan[med_code][code] = (low_units, low_daily)
            else:
                stock_plan[med_code][code] = (max(60, round(base_stock * scale)), base_daily)
