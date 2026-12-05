"""Seed the BHESAJ database with SYNTHETIC demonstration data.

Everything here is fictional: facilities, people, suppliers, batches and
consumption. No real healthcare or patient data is used.

Usage (from the project root, after `python -m database.init_db`):
    python -m database.seed            # seed an empty database
    python -m database.seed --reset    # wipe the database and seed again

Consistency rules the generated data follows (and the tests verify):
    * For every batch:  quantity_received = quantity_remaining + sum(consumption of that batch)
    * Current stock per facility/medicine equals the figures in STOCK_PLAN below.
    * Each facility/medicine pair has consumption on 30 consecutive days ending yesterday.
    * Past deliveries link to the batch they created; upcoming ones link to nothing yet.
    * All dates are relative to the day the script runs, so the demo never looks stale.
"""

import argparse
import os
import random
from datetime import date, timedelta

from werkzeug.security import generate_password_hash

from config import Config
from database.db import connect
from database.history import backfill_transaction_history
from database.init_db import init_database

# Demo accounts share one documented password. Override it with BHESAJ_DEMO_PASSWORD.
DEFAULT_DEMO_PASSWORD = "BhesajDemo@2026"

HISTORY_DAYS = 30
RANDOM_SEED = 2026  # fixed so every run produces the same demo data

FACILITIES = [
    # code, name, type, district
    ("FAC-A", "Riverside Community Health Centre", "community_health_centre", "Riverside"),
    ("FAC-B", "Hillview District Hospital", "district_hospital", "Hillview"),
    ("FAC-C", "Lakeshore Primary Health Centre", "primary_health_centre", "Lakeshore"),
]

MEDICINES = [
    # code, name, generic name, category, unit, low-stock threshold
    ("MED-001", "Medicine X", "Synthetic sample medicine X", "General", "tablet", 30),
    ("MED-002", "Medicine Y", "Synthetic sample medicine Y", "General", "tablet", 30),
    ("MED-003", "Medicine Z", "Synthetic sample medicine Z", "General", "tablet", 30),
    ("MED-004", "Paracetamol 500mg", "Paracetamol", "Analgesic", "tablet", 300),
    ("MED-005", "Amoxicillin 500mg", "Amoxicillin", "Antibiotic", "capsule", 150),
    ("MED-006", "Oral Rehydration Salts", "ORS", "Rehydration", "sachet", 100),
    ("MED-007", "Metformin 500mg", "Metformin", "Antidiabetic", "tablet", 200),
    ("MED-008", "Amlodipine 5mg", "Amlodipine", "Cardiovascular", "tablet", 150),
    ("MED-009", "Salbutamol Inhaler", "Salbutamol", "Respiratory", "inhaler", 20),
    ("MED-010", "Insulin Regular 10mL", "Human insulin", "Antidiabetic", "vial", 25),
    ("MED-011", "Cetirizine 10mg", "Cetirizine", "Antihistamine", "tablet", 100),
]

# medicine code -> {facility code: (units in stock today, average units used per day)}
# The first three rows are the example quantities required by the project brief.
STOCK_PLAN = {
    "MED-001": {"FAC-A": (5, 3), "FAC-B": (100, 2), "FAC-C": (20, 2)},
    "MED-002": {"FAC-A": (80, 2), "FAC-B": (10, 3), "FAC-C": (15, 2)},
    "MED-003": {"FAC-A": (20, 2), "FAC-B": (15, 2), "FAC-C": (120, 1)},
    "MED-004": {"FAC-A": (520, 18), "FAC-B": (900, 30), "FAC-C": (260, 14)},
    "MED-005": {"FAC-A": (210, 6), "FAC-B": (90, 9), "FAC-C": (300, 5)},
    "MED-006": {"FAC-A": (160, 8), "FAC-B": (400, 12), "FAC-C": (70, 6)},
    "MED-007": {"FAC-A": (350, 10), "FAC-B": (500, 14), "FAC-C": (420, 9)},
    "MED-008": {"FAC-A": (180, 5), "FAC-B": (60, 7), "FAC-C": (240, 6)},
    "MED-009": {"FAC-A": (30, 1), "FAC-B": (45, 2), "FAC-C": (12, 1)},
    "MED-010": {"FAC-A": (40, 2), "FAC-B": (18, 3), "FAC-C": (35, 1)},
    "MED-011": {"FAC-A": (250, 5), "FAC-B": (300, 6), "FAC-C": (140, 4)},
}

# Force a short expiry on the first (earliest) batch of selected stock so the
# inventory page has some "expiring soon" examples: (medicine, facility) -> days.
SHORT_EXPIRY_OVERRIDES = {
    ("MED-001", "FAC-B"): 21,
    ("MED-003", "FAC-C"): 28,
    ("MED-010", "FAC-B"): 24,
}

# Incoming deliveries: (medicine, facility, supplier, quantity, days from today, status)
UPCOMING_DELIVERIES = [
    ("MED-001", "FAC-A", "Northwind Medical Supplies", 200, 3, "in_transit"),
    ("MED-002", "FAC-B", "Northwind Medical Supplies", 150, 5, "scheduled"),
    ("MED-003", "FAC-A", "Evergreen Pharma Distribution", 100, 7, "scheduled"),
    ("MED-003", "FAC-B", "Evergreen Pharma Distribution", 80, 10, "scheduled"),
    ("MED-004", "FAC-C", "Evergreen Pharma Distribution", 300, 4, "scheduled"),
    ("MED-005", "FAC-B", "Northwind Medical Supplies", 150, 6, "scheduled"),
    ("MED-006", "FAC-C", "Sunrise Health Logistics", 250, 2, "in_transit"),
    ("MED-008", "FAC-B", "Sunrise Health Logistics", 200, -2, "delayed"),
    ("MED-009", "FAC-C", "Evergreen Pharma Distribution", 40, 14, "scheduled"),
    ("MED-010", "FAC-B", "Sunrise Health Logistics", 60, 12, "scheduled"),
]

# username, full name, role, facility code (None for network-wide roles)
USERS = [
    ("admin", "Asha Admin", "admin", None),
    ("manager.a", "Farid Manager (Facility A)", "facility_manager", "FAC-A"),
    ("manager.b", "Bina Manager (Facility B)", "facility_manager", "FAC-B"),
    ("manager.c", "Chandra Manager (Facility C)", "facility_manager", "FAC-C"),
    ("coordinator", "Sana Coordinator", "supply_coordinator", None),
]

TABLES_IN_DELETE_ORDER = [
    "inventory_transactions", "alerts", "procurement", "transfers", "deliveries",
    "consumption", "inventory_batches", "users", "medicines", "facilities",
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
    # Choose parts-1 distinct cut points between 1 and total-1.
    cuts = sorted(rng.sample(range(1, total), parts - 1))
    edges = [0] + cuts + [total]
    return [edges[i + 1] - edges[i] for i in range(parts)]


def plan_batches(stock, consumed_total, med_code, fac_code, today, rng):
    """Decide the batches for one facility/medicine pair.

    Returns a list (earliest expiry first) of dicts with the batch's remaining
    quantity, expiry date and the share of past consumption it supplied.
    """
    batch_count = min(stock, 3 if stock >= 100 else 2)
    remaining_parts = split_quantity(stock, batch_count, rng)

    # Earlier-expiring batches are used first (FEFO), so they supplied more.
    weights = [3, 2, 1][:batch_count]
    budgets = [consumed_total * w // sum(weights) for w in weights]
    budgets[-1] += consumed_total - sum(budgets)  # make the shares add up exactly

    expiry_offset = rng.randint(25, 110)
    batches = []
    for index in range(batch_count):
        if index == 0 and (med_code, fac_code) in SHORT_EXPIRY_OVERRIDES:
            expiry_offset = SHORT_EXPIRY_OVERRIDES[(med_code, fac_code)]
        batches.append({
            "remaining": remaining_parts[index],
            "consume_budget": budgets[index],
            "expiry": today + timedelta(days=expiry_offset),
        })
        expiry_offset += rng.randint(60, 200)
    return batches


def generate_daily_usage(avg_per_day, today, rng):
    """Return [(date, units)] for the HISTORY_DAYS days ending yesterday."""
    usage = []
    for days_ago in range(HISTORY_DAYS, 0, -1):
        units = max(1, round(avg_per_day * rng.uniform(0.6, 1.4)))
        usage.append((today - timedelta(days=days_ago), units))
    return usage


def allocate_usage_to_batches(daily_usage, batches):
    """Spread daily usage across batches in FEFO order.

    Returns [(batch_index, date, units)]. A day's usage that crosses from one
    batch into the next is split into two rows. Also records, on each batch,
    the first date it was used (needed to pick a believable received date).
    """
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


def seed_database(connection, demo_password=None):
    """Insert all synthetic demo data. The database must be empty."""
    today = date.today()
    rng = random.Random(RANDOM_SEED)
    password_hash = generate_password_hash(demo_password or DEFAULT_DEMO_PASSWORD)

    # Facilities and medicines ------------------------------------------------
    connection.executemany(
        "INSERT INTO facilities (code, name, facility_type, district) VALUES (?, ?, ?, ?)",
        FACILITIES,
    )
    connection.executemany(
        "INSERT INTO medicines (code, name, generic_name, category, unit, low_stock_threshold)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        MEDICINES,
    )
    facility_ids = {row["code"]: row["id"]
                    for row in connection.execute("SELECT id, code FROM facilities")}
    medicine_ids = {row["code"]: row["id"]
                    for row in connection.execute("SELECT id, code FROM medicines")}

    # Users -------------------------------------------------------------------
    for username, full_name, role, facility_code in USERS:
        connection.execute(
            "INSERT INTO users (username, full_name, password_hash, role, facility_id)"
            " VALUES (?, ?, ?, ?, ?)",
            (username, full_name, password_hash, role,
             facility_ids[facility_code] if facility_code else None),
        )

    # Batches, consumption and the deliveries that brought the batches in ------
    for med_number, (med_code, per_facility) in enumerate(STOCK_PLAN.items(), start=1):
        for fac_code, (stock, avg_per_day) in per_facility.items():
            daily_usage = generate_daily_usage(avg_per_day, today, rng)
            consumed_total = sum(units for _, units in daily_usage)
            batches = plan_batches(stock, consumed_total, med_code, fac_code, today, rng)
            usage_rows = allocate_usage_to_batches(daily_usage, batches)

            batch_db_ids = []
            for batch_number, batch in enumerate(batches, start=1):
                # A batch must have arrived before the first day it was used.
                first_used = batch.get("first_used", today - timedelta(days=rng.randint(5, 25)))
                received_date = first_used - timedelta(days=rng.randint(1, 10))
                batch["received"] = received_date
                batch["quantity_received"] = batch["remaining"] + batch["consume_budget"]
                cursor = connection.execute(
                    "INSERT INTO inventory_batches (facility_id, medicine_id, batch_number,"
                    " quantity_received, quantity_remaining, received_date, expiry_date)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (facility_ids[fac_code], medicine_ids[med_code],
                     f"LOT-{fac_code[-1]}{med_number:03d}-{batch_number:02d}",
                     batch["quantity_received"], batch["remaining"],
                     received_date.isoformat(), batch["expiry"].isoformat()),
                )
                batch_db_ids.append(cursor.lastrowid)

                # Each batch arrived through a (now completed) delivery.
                connection.execute(
                    "INSERT INTO deliveries (facility_id, medicine_id, batch_id, supplier_name,"
                    " quantity, received_quantity, expected_date, delivered_date, status)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'delivered')",
                    (facility_ids[fac_code], medicine_ids[med_code], cursor.lastrowid,
                     "Northwind Medical Supplies", batch["quantity_received"],
                     batch["quantity_received"], received_date.isoformat(),
                     received_date.isoformat()),
                )

            connection.executemany(
                "INSERT INTO consumption (facility_id, medicine_id, batch_id, quantity,"
                " consumption_date) VALUES (?, ?, ?, ?, ?)",
                [(facility_ids[fac_code], medicine_ids[med_code], batch_db_ids[index],
                  units, usage_date.isoformat())
                 for index, usage_date, units in usage_rows],
            )

    # Upcoming deliveries (stock that has not arrived yet) -----------------------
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
    parser = argparse.ArgumentParser(description="Seed the BHESAJ database with synthetic data.")
    parser.add_argument("--reset", action="store_true",
                        help="delete the database file and rebuild it before seeding")
    args = parser.parse_args()

    # init_database is idempotent: it only creates tables that are missing.
    init_database(Config.DATABASE, reset=args.reset)
    connection = connect(Config.DATABASE)
    try:
        if database_has_data(connection):
            print("Database already contains data. Use --reset to wipe and reseed.")
            raise SystemExit(1)
        seed_database(connection, os.environ.get("BHESAJ_DEMO_PASSWORD"))
    finally:
        connection.close()

    print(f"Seeded {len(FACILITIES)} facilities, {len(MEDICINES)} medicines, "
          f"{len(USERS)} users into {Config.DATABASE}")
    print("Demo accounts (username / password):")
    password = os.environ.get("BHESAJ_DEMO_PASSWORD") or DEFAULT_DEMO_PASSWORD
    for username, _, role, _ in USERS:
        print(f"  {username:<12} {role}   password: {password}")


if __name__ == "__main__":
    main()
