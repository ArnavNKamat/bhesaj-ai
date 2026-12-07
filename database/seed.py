"""Seed the BHESAJ database with a SYNTHETIC Goa healthcare demonstration dataset.

All facilities, people, pharmacies, suppliers, batches, and consumption figures
here are fictional/synthetic for demonstration purposes only. No real patient or
live government/hospital inventory data is used.

Usage (from the project root, after `python -m database.init_db`):
    python -m database.seed            # seed an empty database
    python -m database.seed --reset    # explicitly wipe and reseed the demo database

Consistency rules enforced by the generator:
    * For every batch: quantity_received = quantity_remaining + sum(consumption of that batch)
    * Every stocked facility/medicine pair has 30 consecutive days of consumption ending yesterday.
    * Past deliveries match the batches they created; upcoming deliveries link to no batch yet.
    * Dates are computed relative to the day the script runs.
"""

import argparse
import os
import random
from datetime import date, timedelta

from werkzeug.security import generate_password_hash

from config import Config
from database.db import connect
from database.goa_pharmacies_data import GOA_PHARMACIES, populate_pharmacy_stock_plan
from database.history import backfill_transaction_history
from database.init_db import init_database

DEFAULT_DEMO_PASSWORD = "BhesajDemo@2026"
HISTORY_DAYS = 30
RANDOM_SEED = 2026

# Fictional Goa-inspired demonstration healthcare network (10 health facilities + 12 demo pharmacies)
_IMG_HOSPITAL = "/static/img/illustrations/facility-hospital.svg"
_IMG_HEALTH_CENTRE = "/static/img/illustrations/facility-health-centre.svg"
_IMG_CLINIC = "/static/img/illustrations/facility-clinic.svg"

HEALTH_CENTRES = [
    # code, name, facility_type, district, town, lat, lon, is_24h, open_hr, close_hr, address, phone, email, image_url
    ("FAC-PNJ", "Panaji Central Health Centre", "community_health_centre", "North Goa", "Panaji", 15.4989, 73.8278, 0, 8, 20, "Health Wing 1, Panaji, North Goa", "+91 000 555-0101", "chc.panaji@bhesaj.example", _IMG_HEALTH_CENTRE),
    ("FAC-BMB", "Bambolim Medical Institute Store", "district_hospital", "North Goa", "Bambolim", 15.4638, 73.8584, 1, 0, 24, "Medical Campus, Bambolim, North Goa", "+91 000 555-0102", "store.bambolim@bhesaj.example", _IMG_HOSPITAL),
    ("FAC-MRG", "Margao District Health Centre", "district_hospital", "South Goa", "Margao", 15.2891, 73.9642, 1, 0, 24, "District Wing, Margao, South Goa", "+91 000 555-0103", "dhc.margao@bhesaj.example", _IMG_HOSPITAL),
    ("FAC-MAP", "Mapusa Regional Health Centre", "community_health_centre", "North Goa", "Mapusa", 15.6025, 73.8188, 0, 8, 20, "Regional Hub, Mapusa, North Goa", "+91 000 555-0104", "rhc.mapusa@bhesaj.example", _IMG_HEALTH_CENTRE),
    ("FAC-PND", "Ponda Primary Health Centre", "primary_health_centre", "North Goa", "Ponda", 15.3930, 74.0057, 0, 8, 18, "Primary Block, Ponda, North Goa", "+91 000 555-0105", "phc.ponda@bhesaj.example", _IMG_HEALTH_CENTRE),
    ("FAC-VSC", "Vasco Community Health Centre", "community_health_centre", "South Goa", "Vasco da Gama", 15.3994, 73.8408, 0, 8, 20, "Urban Health Wing, Vasco da Gama, South Goa", "+91 000 555-0106", "chc.vasco@bhesaj.example", _IMG_HEALTH_CENTRE),
    ("FAC-CNC", "Canacona Primary Health Centre", "primary_health_centre", "South Goa", "Canacona", 15.0200, 74.0200, 0, 8, 18, "South Health Block, Canacona, South Goa", "+91 000 555-0107", "phc.canacona@bhesaj.example", _IMG_HEALTH_CENTRE),
    ("FAC-BCH", "Bicholim Community Health Centre", "community_health_centre", "North Goa", "Bicholim", 15.6000, 73.9500, 0, 8, 20, "Valley Health Block, Bicholim, North Goa", "+91 000 555-0108", "chc.bicholim@bhesaj.example", _IMG_HEALTH_CENTRE),
    ("FAC-CRC", "Curchorem Primary Health Centre", "primary_health_centre", "South Goa", "Curchorem", 15.2603, 74.1083, 0, 8, 18, "East Health Wing, Curchorem, South Goa", "+91 000 555-0109", "phc.curchorem@bhesaj.example", _IMG_HEALTH_CENTRE),
    ("FAC-PRN", "Pernem Rural Clinic", "clinic", "North Goa", "Pernem", 15.6896, 73.7926, 0, 9, 17, "Rural Clinic Block, Pernem, North Goa", "+91 000 555-0110", "clinic.pernem@bhesaj.example", _IMG_CLINIC),
]

FACILITIES = HEALTH_CENTRES + GOA_PHARMACIES

# 15 generic essential medicines
MEDICINES = [
    # code, name, generic_name, strength, dosage_form, category, unit, low_stock_threshold
    ("MED-001", "Paracetamol 500 mg", "Paracetamol", "500 mg", "Tablet", "Analgesic", "tablet", 300),
    ("MED-002", "Amoxicillin 500 mg", "Amoxicillin", "500 mg", "Capsule", "Antibiotic", "capsule", 150),
    ("MED-003", "Azithromycin 500 mg", "Azithromycin", "500 mg", "Tablet", "Antibiotic", "tablet", 90),
    ("MED-004", "Cetirizine 10 mg", "Cetirizine", "10 mg", "Tablet", "Antihistamine", "tablet", 120),
    ("MED-005", "Metformin 500 mg", "Metformin", "500 mg", "Tablet", "Antidiabetic", "tablet", 200),
    ("MED-006", "Amlodipine 5 mg", "Amlodipine", "5 mg", "Tablet", "Cardiovascular", "tablet", 150),
    ("MED-007", "Pantoprazole 40 mg", "Pantoprazole", "40 mg", "Tablet", "Gastrointestinal", "tablet", 140),
    ("MED-008", "Oral Rehydration Salts", "ORS (WHO Formula)", "20.5 g", "Oral Powder", "Rehydration", "sachet", 120),
    ("MED-009", "Insulin Regular 10 mL", "Human Insulin", "100 IU/mL (10 mL)", "Vial", "Antidiabetic", "vial", 25),
    ("MED-010", "Salbutamol Inhaler", "Salbutamol", "100 mcg/puff", "Inhaler", "Respiratory", "inhaler", 25),
    ("MED-011", "Iron and Folic Acid", "Ferrous Sulphate + Folic Acid", "100 mg / 0.5 mg", "Tablet", "Nutrition", "tablet", 250),
    ("MED-012", "Ibuprofen 400 mg", "Ibuprofen", "400 mg", "Tablet", "Analgesic", "tablet", 180),
    ("MED-013", "Calcium 500 mg", "Calcium Carbonate", "500 mg", "Tablet", "Nutrition", "tablet", 200),
    ("MED-014", "Normal Saline 500 mL", "Sodium Chloride 0.9%", "500 mL", "IV Bottle", "IV Fluids", "bottle", 80),
    ("MED-015", "Atorvastatin 10 mg", "Atorvastatin", "10 mg", "Tablet", "Cardiovascular", "tablet", 120),
]

# Fictional Goa regional suppliers (synthetic entities)
SUPPLIERS = [
    "Panaji Central Supplies",
    "Margao Health Supplies",
    "Mapusa Medico Supplies",
    "Vasco Medical Distributors",
    "Ponda Pharma Supplies",
    "Konkan Healthcare Distributors",
]

# Stock & daily demand plan: medicine code -> {facility code: (current_stock, avg_daily_demand)}
# Designed to show a realistic mix of healthy facilities, critical shortages, surplus, and safety breaches.
STOCK_PLAN = {
    "MED-001": {  # Paracetamol 500 mg (threshold 300)
        "FAC-PNJ": (8, 18),      # CRITICAL: <1 day (delivery arrives in 5 days, after stockout)
        "FAC-BMB": (2100, 22),   # SAFE surplus (>90d) for redistribution
        "FAC-MRG": (1750, 24),   # SAFE
        "FAC-MAP": (1150, 15),   # SAFE
        "FAC-PND": (900, 12),    # SAFE
        "FAC-VSC": (140, 14),    # Delivery on day 3 saves it -> check / LOW
        "FAC-CNC": (640, 8),     # SAFE
        "FAC-BCH": (780, 10),    # SAFE
        "FAC-CRC": (680, 9),     # SAFE
        "FAC-PRN": (480, 6),     # SAFE
        "PHM-PNJ": (680, 8),
        "PHM-BMB": (720, 8),
        "PHM-MRG": (660, 7),
        "PHM-MAP": (540, 6),
        "PHM-PND": (520, 6),
        "PHM-VSC": (560, 6),
    },
    "MED-002": {  # Amoxicillin 500 mg (threshold 150)
        "FAC-PNJ": (680, 9),     # SAFE
        "FAC-BMB": (1050, 12),   # SAFE surplus
        "FAC-MRG": (36, 11),     # CRITICAL (3 days) + delayed delivery (-2d) + near-expiry batch
        "FAC-MAP": (640, 8),     # SAFE
        "FAC-PND": (460, 6),     # SAFE
        "FAC-VSC": (540, 7),     # SAFE
        "FAC-CNC": (390, 5),     # SAFE
        "FAC-BCH": (470, 6),     # SAFE
        "FAC-CRC": (75, 7),      # MEDIUM / delivery on day 7
        "FAC-PRN": (320, 4),     # SAFE
        "PHM-PNJ": (380, 4),
        "PHM-BMB": (400, 4),
        "PHM-MRG": (390, 4),
        "PHM-MAP": (330, 4),
        "PHM-PND": (310, 3),
        "PHM-VSC": (340, 4),
    },
    "MED-003": {  # Azithromycin 500 mg (threshold 90)
        "FAC-PNJ": (320, 4),     # SAFE
        "FAC-BMB": (620, 7),     # SAFE
        "FAC-MRG": (480, 6),     # SAFE
        "FAC-MAP": (380, 5),     # SAFE
        "FAC-PND": (280, 3),     # WARNING expiry wastage (240 units expiring in 22 days)
        "FAC-VSC": (310, 4),     # SAFE
        "FAC-CNC": (240, 3),     # SAFE
        "FAC-BCH": (310, 4),     # SAFE
        "FAC-CRC": (240, 3),     # SAFE
    },
    "MED-004": {  # Cetirizine 10 mg (threshold 120)
        "FAC-PNJ": (460, 6),
        "FAC-BMB": (780, 9),
        "FAC-MRG": (640, 8),
        "FAC-MAP": (450, 6),
        "FAC-PND": (380, 5),
        "FAC-VSC": (390, 5),
        "FAC-CNC": (310, 4),
        "FAC-BCH": (310, 4),
        "FAC-CRC": (300, 4),
        "FAC-PRN": (240, 3),
        "PHM-PNJ": (320, 4),
        "PHM-BMB": (340, 4),
        "PHM-MRG": (310, 4),
        "PHM-MAP": (290, 3),
        "PHM-PND": (280, 3),
        "PHM-VSC": (290, 3),
    },
    "MED-005": {  # Metformin 500 mg (threshold 200)
        "FAC-PNJ": (840, 11),
        "FAC-BMB": (1450, 18),
        "FAC-MRG": (1180, 15),
        "FAC-MAP": (780, 10),
        "FAC-PND": (620, 8),
        "FAC-VSC": (540, 7),
        "FAC-CNC": (390, 5),
        "FAC-BCH": (470, 6),
        "FAC-CRC": (390, 5),
        "PHM-PNJ": (460, 5),
        "PHM-BMB": (480, 5),
        "PHM-MRG": (450, 5),
        "PHM-MAP": (410, 4),
        "PHM-PND": (400, 4),
        "PHM-VSC": (420, 5),
    },
    "MED-006": {  # Amlodipine 5 mg (threshold 150)
        "FAC-PNJ": (540, 7),
        "FAC-BMB": (880, 10),
        "FAC-MRG": (720, 9),
        "FAC-MAP": (550, 7),
        "FAC-PND": (390, 5),
        "FAC-VSC": (460, 6),
        "FAC-CNC": (55, 5),      # MEDIUM (~11d, delivery arrives day 8? let's make delivery day 14)
        "FAC-BCH": (390, 5),
        "FAC-CRC": (310, 4),
        "PHM-PNJ": (360, 4),
        "PHM-BMB": (380, 4),
        "PHM-MRG": (350, 4),
        "PHM-MAP": (330, 4),
        "PHM-PND": (320, 3),
        "PHM-VSC": (340, 4),
    },
    "MED-007": {  # Pantoprazole 40 mg (threshold 140)
        "FAC-PNJ": (540, 7),
        "FAC-BMB": (860, 11),
        "FAC-MRG": (690, 9),
        "FAC-MAP": (470, 6),
        "FAC-PND": (390, 5),
        "FAC-VSC": (390, 5),
        "FAC-CNC": (310, 4),
        "FAC-BCH": (310, 4),
        "FAC-CRC": (310, 4),
        "PHM-PNJ": (340, 4),
        "PHM-BMB": (350, 4),
        "PHM-MRG": (330, 4),
        "PHM-MAP": (300, 3),
        "PHM-PND": (290, 3),
        "PHM-VSC": (310, 4),
    },
    "MED-008": {  # Oral Rehydration Salts (threshold 120)
        "FAC-PNJ": (610, 8),
        "FAC-BMB": (860, 10),
        "FAC-MRG": (690, 9),
        "FAC-MAP": (540, 7),
        "FAC-PND": (460, 6),
        "FAC-VSC": (460, 6),
        "FAC-CNC": (150, 4),     # Batch expires in 6d -> CRITICAL expiry + MEDIUM stockout (day 8)
        "FAC-BCH": (390, 5),
        "FAC-CRC": (310, 4),
        "FAC-PRN": (310, 4),
        "PHM-PNJ": (300, 3),
        "PHM-BMB": (320, 3),
        "PHM-MRG": (290, 3),
        "PHM-MAP": (270, 3),
        "PHM-PND": (260, 3),
        "PHM-VSC": (280, 3),
    },
    "MED-009": {  # Insulin Regular 10 mL (threshold 25)
        "FAC-PNJ": (150, 2),
        "FAC-BMB": (260, 3),
        "FAC-MRG": (240, 3),
        "FAC-MAP": (155, 2),
        "FAC-PND": (85, 1),
        "FAC-VSC": (11, 2),      # HIGH stockout risk (~5 days; delivery on day 8 after stockout)
        "FAC-CNC": (80, 1),
        "FAC-BCH": (85, 1),
        "PHM-PNJ": (95, 1),
        "PHM-BMB": (105, 1),
        "PHM-MRG": (90, 1),
        "PHM-PND": (80, 1),
        "PHM-VSC": (80, 1),
    },
    "MED-010": {  # Salbutamol Inhaler (threshold 25)
        "FAC-PNJ": (85, 1),
        "FAC-BMB": (175, 2),
        "FAC-MRG": (160, 2),
        "FAC-MAP": (85, 1),
        "FAC-PND": (80, 1),
        "FAC-VSC": (82, 1),
        "FAC-CNC": (6, 1),       # HIGH stockout risk (6 days; delivery day 10 after stockout)
        "FAC-BCH": (80, 1),
        "PHM-PNJ": (90, 1),
        "PHM-BMB": (95, 1),
        "PHM-MRG": (90, 1),
        "PHM-MAP": (80, 1),
    },
    "MED-011": {  # Iron and Folic Acid (threshold 250)
        "FAC-PNJ": (920, 12),
        "FAC-BMB": (1580, 20),
        "FAC-MRG": (1240, 16),
        "FAC-MAP": (850, 11),
        "FAC-PND": (700, 9),
        "FAC-VSC": (620, 8),
        "FAC-CNC": (470, 6),
        "FAC-BCH": (540, 7),
        "FAC-CRC": (470, 6),
        "FAC-PRN": (390, 5),
    },
    "MED-012": {  # Ibuprofen 400 mg (threshold 180)
        "FAC-PNJ": (690, 9),
        "FAC-BMB": (1120, 14),
        "FAC-MRG": (920, 12),
        "FAC-MAP": (620, 8),
        "FAC-PND": (540, 7),
        "FAC-VSC": (470, 6),
        "FAC-BCH": (390, 5),
        "FAC-CRC": (390, 5),
        "PHM-PNJ": (410, 5),
        "PHM-BMB": (430, 5),
        "PHM-MRG": (400, 5),
        "PHM-MAP": (370, 4),
        "PHM-PND": (360, 4),
        "PHM-VSC": (380, 5),
    },
    "MED-013": {  # Calcium 500 mg (threshold 200)
        "FAC-PNJ": (690, 9),
        "FAC-BMB": (1150, 14),
        "FAC-MRG": (940, 12),
        "FAC-MAP": (630, 8),
        "FAC-PND": (550, 7),
        "FAC-VSC": (470, 6),
        "FAC-CNC": (390, 5),
        "FAC-BCH": (390, 5),
    },
    "MED-014": {  # Normal Saline 500 mL (threshold 80)
        "FAC-PNJ": (390, 5),
        "FAC-BMB": (710, 9),
        "FAC-MRG": (550, 7),
        "FAC-MAP": (390, 5),
        "FAC-PND": (310, 4),
        "FAC-VSC": (310, 4),
        "FAC-BCH": (42, 4),      # MEDIUM (~10d; delivery on day 14)
    },
    "MED-015": {  # Atorvastatin 10 mg (threshold 120)
        "FAC-PNJ": (460, 6),
        "FAC-BMB": (790, 10),
        "FAC-MRG": (620, 8),
        "FAC-MAP": (470, 6),
        "FAC-PND": (310, 4),
        "FAC-VSC": (390, 5),
    },
}

populate_pharmacy_stock_plan(STOCK_PLAN)

# Targeted expiry windows on the earliest batch of selected items to showcase
# CRITICAL (<=7d), HIGH (<=15d), WARNING (<=30d), and UPCOMING (<=60d) expiry risks.
SHORT_EXPIRY_OVERRIDES = {
    ("MED-008", "FAC-CNC"): 6,    # CRITICAL: ORS at Canacona expires in 6 days
    ("MED-002", "FAC-MRG"): 12,   # HIGH: Amoxicillin at Margao expires in 12 days
    ("MED-003", "FAC-PND"): 22,   # WARNING: Azithromycin at Ponda expires in 22 days (high wastage)
    ("MED-009", "FAC-VSC"): 26,   # WARNING: Insulin at Vasco expires in 26 days
    ("MED-006", "FAC-BCH"): 48,   # UPCOMING: Amlodipine at Bicholim expires in 48 days
}

# Upcoming incoming deliveries: (med_code, fac_code, supplier, quantity, days_from_today, status)
UPCOMING_DELIVERIES = [
    # Arrives in 5 days — AFTER Panaji's Paracetamol 500 mg 0-day stockout!
    ("MED-001", "FAC-PNJ", "Panaji Central Supplies", 500, 5, "in_transit"),
    # Delayed delivery at Margao (expected 2 days ago)
    ("MED-002", "FAC-MRG", "Margao Health Supplies", 300, -2, "delayed"),
    ("MED-001", "FAC-VSC", "Vasco Medical Distributors", 400, 3, "in_transit"),
    ("MED-009", "FAC-VSC", "Vasco Medical Distributors", 40, 8, "scheduled"),
    ("MED-014", "FAC-BCH", "Mapusa Medico Supplies", 150, 14, "scheduled"),
    ("MED-002", "FAC-CRC", "Konkan Healthcare Distributors", 250, 12, "scheduled"),
    ("MED-006", "FAC-CNC", "Margao Health Supplies", 200, 14, "scheduled"),
    ("MED-010", "FAC-CNC", "Konkan Healthcare Distributors", 30, 10, "scheduled"),
    ("MED-005", "FAC-PND", "Ponda Pharma Supplies", 350, 9, "in_transit"),
    ("MED-015", "FAC-PRN", "Mapusa Medico Supplies", 180, 11, "scheduled"),
]

# Partial recent consumption (3 days only) for Atorvastatin at Pernem Clinic (no batch yet)
# so forecasting also demonstrates an "insufficient data" clinic edge case cleanly.
INSUFFICIENT_HISTORY_SAMPLE = ("MED-015", "FAC-PRN", [4, 5, 4])

USERS = [
    ("admin", "Administrator", "admin", None),
    ("manager.a", "Manager (Panaji)", "facility_manager", "FAC-PNJ"),
    ("manager.b", "Manager (Margao)", "facility_manager", "FAC-MRG"),
    ("manager.c", "Manager (Ponda)", "facility_manager", "FAC-PND"),
    ("coordinator", "Supply Coordinator", "supply_coordinator", None),
]

TABLES_IN_DELETE_ORDER = [
    "email_outbox", "manager_requests", "admin_messages",
    "pharmacy_inquiries", "medicine_requests", "user_preferences", "inventory_transactions",
    "alerts", "procurement", "transfers", "deliveries", "consumption", "inventory_batches",
    "users", "medicines", "facilities",
]


def database_has_data(connection):
    """True if any seedable table already contains rows."""
    for table in TABLES_IN_DELETE_ORDER:
        if connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] > 0:
            return True
    return False


def split_quantity(total, parts, rng):
    """Split total into `parts` positive integers that add up to total."""
    if parts == 1:
        return [total]
    cuts = sorted(rng.sample(range(1, total), parts - 1))
    edges = [0] + cuts + [total]
    return [edges[i + 1] - edges[i] for i in range(parts)]


def plan_batches(stock, consumed_total, med_code, fac_code, today, rng):
    """Plan FEFO batches for one facility/medicine pair."""
    if fac_code.startswith("PHM-"):
        batch_count = min(stock, 2)
    else:
        batch_count = min(stock, 3 if stock >= 180 else 2)
    # Give Azithromycin at Ponda most of its stock in the earliest expiring batch
    # so the expiry simulation shows clear wastage exposure.
    if (med_code, fac_code) == ("MED-003", "FAC-PND") and batch_count >= 2:
        remaining_parts = [240] + split_quantity(stock - 240, batch_count - 1, rng)
    else:
        remaining_parts = split_quantity(stock, batch_count, rng)

    weights = [3, 2, 1][:batch_count]
    budgets = [consumed_total * w // sum(weights) for w in weights]
    budgets[-1] += consumed_total - sum(budgets)

    expiry_offset = rng.randint(65, 140)
    batches = []
    for index in range(batch_count):
        if index == 0 and (med_code, fac_code) in SHORT_EXPIRY_OVERRIDES:
            expiry_offset = SHORT_EXPIRY_OVERRIDES[(med_code, fac_code)]
        batches.append({
            "remaining": remaining_parts[index],
            "consume_budget": budgets[index],
            "expiry": today + timedelta(days=expiry_offset),
        })
        expiry_offset += rng.randint(75, 200)
    return batches


def generate_daily_usage(avg_per_day, today, rng):
    """Return [(date, units)] for the HISTORY_DAYS days ending yesterday."""
    usage = []
    for days_ago in range(HISTORY_DAYS, 0, -1):
        units = max(1, round(avg_per_day * rng.uniform(0.65, 1.35)))
        usage.append((today - timedelta(days=days_ago), units))
    return usage


def allocate_usage_to_batches(daily_usage, batches):
    """Spread daily usage across batches in FEFO order."""
    rows = []
    batch_index = 0
    left_in_budget = batches[0]["consume_budget"]
    for usage_date, units in daily_usage:
        while units > 0:
            while left_in_budget == 0 and batch_index < len(batches) - 1:
                batch_index += 1
                left_in_budget = batches[batch_index]["consume_budget"]
            taken = min(units, left_in_budget)
            if taken == 0:
                raise RuntimeError("Usage exceeds planned batch budgets")
            rows.append((batch_index, usage_date, taken))
            batches[batch_index].setdefault("first_used", usage_date)
            left_in_budget -= taken
            units -= taken
    return rows


def _seed_facility_medicine_pair(connection, facility_id, fac_code, medicine_id, med_number,
                                 stock, avg_per_day, today, rng):
    """Create FEFO batches, delivery receipt records, and 30-day consumption for one pair."""
    daily_usage = generate_daily_usage(avg_per_day, today, rng)
    consumed_total = sum(units for _, units in daily_usage)
    batches = plan_batches(stock, consumed_total, f"MED-{med_number:03d}", fac_code, today, rng)
    usage_rows = allocate_usage_to_batches(daily_usage, batches)

    fac_short = fac_code.split("-")[1]
    batch_prefix = "PHM" if fac_code.startswith("PHM-") else "GOA"
    batch_db_ids = []
    for batch_number, batch in enumerate(batches, start=1):
        first_used = batch.get("first_used", today - timedelta(days=rng.randint(5, 25)))
        received_date = first_used - timedelta(days=rng.randint(2, 12))
        mfg_date = received_date - timedelta(days=rng.randint(30, 120))
        supplier = SUPPLIERS[(med_number + batch_number) % len(SUPPLIERS)]
        batch["received"] = received_date
        batch["quantity_received"] = batch["remaining"] + batch["consume_budget"]
        cursor = connection.execute(
            "INSERT INTO inventory_batches (facility_id, medicine_id, batch_number,"
            " quantity_received, quantity_remaining, received_date, expiry_date,"
            " manufacturing_date, supplier_name)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (facility_id, medicine_id,
             f"{batch_prefix}-{fac_short}-{med_number:02d}{batch_number:02d}",
             batch["quantity_received"], batch["remaining"],
             received_date.isoformat(), batch["expiry"].isoformat(),
             mfg_date.isoformat(), supplier),
        )
        batch_db_ids.append(cursor.lastrowid)

        connection.execute(
            "INSERT INTO deliveries (facility_id, medicine_id, batch_id, supplier_name,"
            " quantity, received_quantity, expected_date, delivered_date, status)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'delivered')",
            (facility_id, medicine_id, cursor.lastrowid,
             supplier, batch["quantity_received"], batch["quantity_received"],
             received_date.isoformat(), received_date.isoformat()),
        )

    connection.executemany(
        "INSERT INTO consumption (facility_id, medicine_id, batch_id, quantity,"
        " consumption_date) VALUES (?, ?, ?, ?, ?)",
        [(facility_id, medicine_id, batch_db_ids[index],
          units, usage_date.isoformat())
         for index, usage_date, units in usage_rows],
    )


def sync_goa_pharmacy_directory(connection, today=None):
    """Non-destructively sync all synthetic Goa demonstration facilities, metadata, and illustrations."""
    if not connection.execute("SELECT 1 FROM facilities WHERE code = 'FAC-PNJ'").fetchone():
        return

    today = today or date.today()
    rng = random.Random(RANDOM_SEED + 7)
    existing_codes = {
        row["code"] for row in connection.execute("SELECT code FROM facilities").fetchall()
    }

    missing_rows = [row for row in GOA_PHARMACIES if row[0] not in existing_codes]
    if missing_rows:
        connection.executemany(
            "INSERT INTO facilities (code, name, facility_type, district, town,"
            " latitude, longitude, is_24_hours, open_hour, close_hour,"
            " address, phone, email, image_url)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            missing_rows,
        )

    # Always synchronize coordinates, operating hours, address, phone, email, and image_url
    metadata_updates = [
        (row[5], row[6], row[7], row[8], row[9], row[10], row[11], row[12], row[13], row[0])
        for row in FACILITIES
    ]
    connection.executemany(
        "UPDATE facilities SET latitude = ?, longitude = ?, is_24_hours = ?,"
        " open_hour = ?, close_hour = ?, address = ?, phone = ?, email = ?, image_url = ?"
        " WHERE code = ?",
        metadata_updates,
    )

    if missing_rows:
        missing_set = {row[0] for row in missing_rows}
        facility_ids = {
            row["code"]: row["id"]
            for row in connection.execute("SELECT id, code FROM facilities")
        }
        medicine_ids = {
            row["code"]: row["id"]
            for row in connection.execute("SELECT id, code FROM medicines")
        }
        for med_number, (med_code, per_facility) in enumerate(STOCK_PLAN.items(), start=1):
            med_id = medicine_ids.get(med_code)
            if not med_id:
                continue
            for fac_code, (stock, avg_per_day) in per_facility.items():
                if fac_code not in missing_set:
                    continue
                fac_id = facility_ids.get(fac_code)
                if not fac_id:
                    continue
                _seed_facility_medicine_pair(
                    connection, fac_id, fac_code, med_id, med_number, stock, avg_per_day, today, rng
                )

    connection.commit()
    backfill_transaction_history(connection)


def seed_goa_pharmacies_if_missing(connection, today=None):
    """Backward-compatible alias to sync Goa pharmacies non-destructively."""
    sync_goa_pharmacy_directory(connection, today=today)


def seed_database(connection, demo_password=None):
    """Insert all synthetic Goa demonstration data. The database must be empty."""
    today = date.today()
    rng = random.Random(RANDOM_SEED)
    password_hash = generate_password_hash(demo_password or DEFAULT_DEMO_PASSWORD)

    connection.executemany(
        "INSERT INTO facilities (code, name, facility_type, district, town,"
        " latitude, longitude, is_24_hours, open_hour, close_hour,"
        " address, phone, email, image_url)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        FACILITIES,
    )
    connection.executemany(
        "INSERT INTO medicines (code, name, generic_name, strength, dosage_form,"
        " category, unit, low_stock_threshold) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        MEDICINES,
    )
    facility_ids = {row["code"]: row["id"]
                    for row in connection.execute("SELECT id, code FROM facilities")}
    medicine_ids = {row["code"]: row["id"]
                    for row in connection.execute("SELECT id, code FROM medicines")}

    for username, full_name, role, facility_code in USERS:
        connection.execute(
            "INSERT INTO users (username, full_name, password_hash, role, facility_id)"
            " VALUES (?, ?, ?, ?, ?)",
            (username, full_name, password_hash, role,
             facility_ids[facility_code] if facility_code else None),
        )

    for med_number, (med_code, per_facility) in enumerate(STOCK_PLAN.items(), start=1):
        for fac_code, (stock, avg_per_day) in per_facility.items():
            _seed_facility_medicine_pair(
                connection,
                facility_ids[fac_code],
                fac_code,
                medicine_ids[med_code],
                med_number,
                stock,
                avg_per_day,
                today,
                rng,
            )

    # Partial recent history without batches (demonstrates insufficient data + zero stock)
    ins_med, ins_fac, ins_qtys = INSUFFICIENT_HISTORY_SAMPLE
    for days_ago, qty in enumerate(ins_qtys, start=1):
        connection.execute(
            "INSERT INTO consumption (facility_id, medicine_id, batch_id, quantity,"
            " consumption_date) VALUES (?, ?, NULL, ?, ?)",
            (facility_ids[ins_fac], medicine_ids[ins_med], qty,
             (today - timedelta(days=days_ago)).isoformat()),
        )

    for med_code, fac_code, supplier, quantity, days_from_today, status in UPCOMING_DELIVERIES:
        connection.execute(
            "INSERT INTO deliveries (facility_id, medicine_id, supplier_name, quantity,"
            " expected_date, status) VALUES (?, ?, ?, ?, ?, ?)",
            (facility_ids[fac_code], medicine_ids[med_code], supplier, quantity,
             (today + timedelta(days=days_from_today)).isoformat(), status),
        )

    connection.commit()
    backfill_transaction_history(connection)


def main():
    parser = argparse.ArgumentParser(
        description="Seed the BHESAJ database with synthetic Goa demonstration data."
    )
    parser.add_argument("--reset", action="store_true",
                        help="explicitly delete the existing database file before seeding")
    args = parser.parse_args()

    init_database(Config.DATABASE, reset=args.reset)
    connection = connect(Config.DATABASE)
    try:
        if database_has_data(connection):
            print("Database already contains data. Existing records were preserved.")
            print("Pass --reset explicitly if you intend to replace it with fresh demo data.")
            raise SystemExit(1)
        seed_database(connection, os.environ.get("BHESAJ_DEMO_PASSWORD"))
    finally:
        connection.close()

    print(f"Seeded {len(FACILITIES)} Goa facilities, {len(MEDICINES)} medicines, "
          f"{len(USERS)} users into {Config.DATABASE}")
    print("Demo accounts (username / password):")
    password = os.environ.get("BHESAJ_DEMO_PASSWORD") or DEFAULT_DEMO_PASSWORD
    for username, _, role, _ in USERS:
        print(f"  {username:<12} {role}   password: {password}")


if __name__ == "__main__":
    main()
