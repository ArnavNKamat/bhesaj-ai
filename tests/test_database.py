"""Schema, constraints and seed-data consistency tests."""

import sqlite3
from datetime import date, timedelta

import pytest

EXPECTED_TABLES = {"users", "facilities", "medicines", "inventory_batches", "consumption",
                   "deliveries", "transfers", "procurement", "alerts"}


def stock(db, medicine_name, facility_code):
    """Total remaining units for one medicine at one facility."""
    return db.execute(
        "SELECT SUM(b.quantity_remaining) FROM inventory_batches b"
        " JOIN medicines m ON m.id = b.medicine_id"
        " JOIN facilities f ON f.id = b.facility_id WHERE m.name = ? AND f.code = ?",
        (medicine_name, facility_code)).fetchone()[0]


def test_all_tables_exist(db):
    names = {row[0] for row in db.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert EXPECTED_TABLES <= names


def test_foreign_keys_are_enforced(db):
    assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO inventory_batches (facility_id, medicine_id, batch_number,"
                   " quantity_received, quantity_remaining, received_date, expiry_date)"
                   " VALUES (9999, 1, 'BAD-1', 10, 10, '2026-01-01', '2027-01-01')")


def test_check_constraints_reject_bad_data(db):
    today = date.today()
    base = (1, 1, "CHK-1", 10, 10, today.isoformat(), (today + timedelta(days=90)).isoformat())
    sql = ("INSERT INTO inventory_batches (facility_id, medicine_id, batch_number,"
           " quantity_received, quantity_remaining, received_date, expiry_date)"
           " VALUES (?, ?, ?, ?, ?, ?, ?)")
    with pytest.raises(sqlite3.IntegrityError):  # remaining > received
        db.execute(sql, (1, 1, "CHK-2", 10, 11, base[5], base[6]))
    with pytest.raises(sqlite3.IntegrityError):  # negative stock
        db.execute(sql, (1, 1, "CHK-3", 10, -1, base[5], base[6]))
    with pytest.raises(sqlite3.IntegrityError):  # expiry before received
        db.execute(sql, (1, 1, "CHK-4", 10, 10, base[6], base[5]))
    with pytest.raises(sqlite3.IntegrityError):  # not a date
        db.execute(sql, (1, 1, "CHK-5", 10, 10, base[5], "tomorrow"))
    db.execute(sql, base)  # a valid row is accepted
    with pytest.raises(sqlite3.IntegrityError):  # duplicate batch number
        db.execute(sql, base)


def test_role_and_facility_rule_on_users(db):
    with pytest.raises(sqlite3.IntegrityError):  # manager without facility
        db.execute("INSERT INTO users (username, full_name, password_hash, role)"
                   " VALUES ('nofac', 'No Facility', 'x', 'facility_manager')")
    with pytest.raises(sqlite3.IntegrityError):  # unknown role
        db.execute("INSERT INTO users (username, full_name, password_hash, role)"
                   " VALUES ('badrole', 'Bad Role', 'x', 'superuser')")


def test_transfer_cannot_target_same_facility(db):
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO transfers (medicine_id, from_facility_id, to_facility_id,"
                   " quantity, proposed_by) VALUES (1, 1, 1, 5, 1)")


def test_seed_volume(db):
    count = lambda table: db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    assert count("facilities") >= 3
    assert count("medicines") >= 10
    assert count("inventory_batches") > count("medicines")
    assert db.execute("SELECT COUNT(*) FROM deliveries WHERE status != 'delivered'"
                      ).fetchone()[0] >= 1


def test_required_example_quantities(db):
    expected = {
        "Paracetamol 500 mg": {"FAC-PNJ": 8, "FAC-BMB": 2100, "FAC-MRG": 1750},
        "Amoxicillin 500 mg": {"FAC-PNJ": 680, "FAC-BMB": 1050, "FAC-MRG": 36},
        "Azithromycin 500 mg": {"FAC-PNJ": 320, "FAC-BMB": 620, "FAC-PND": 280},
    }
    for medicine, per_facility in expected.items():
        for facility_code, units in per_facility.items():
            assert stock(db, medicine, facility_code) == units, (medicine, facility_code)


def test_batches_have_different_expiry_dates(db):
    expiry_dates = {row[0] for row in db.execute("SELECT expiry_date FROM inventory_batches")}
    assert len(expiry_dates) > 10
    multi_batch = db.execute(
        "SELECT COUNT(*) FROM (SELECT 1 FROM inventory_batches GROUP BY facility_id,"
        " medicine_id HAVING COUNT(*) > 1)").fetchone()[0]
    assert multi_batch > 0


def test_batch_quantities_match_consumption(db):
    """received = remaining + everything consumed from that batch."""
    mismatches = db.execute(
        "SELECT b.id FROM inventory_batches b"
        " LEFT JOIN consumption c ON c.batch_id = b.id GROUP BY b.id"
        " HAVING b.quantity_received != b.quantity_remaining + COALESCE(SUM(c.quantity), 0)"
    ).fetchall()
    assert mismatches == []


def test_consumption_covers_30_days_for_every_stocked_pair(db):
    pairs = db.execute("SELECT DISTINCT facility_id, medicine_id FROM inventory_batches"
                       ).fetchall()
    assert pairs
    for pair in pairs:
        days = db.execute(
            "SELECT COUNT(DISTINCT consumption_date) FROM consumption"
            " WHERE facility_id = ? AND medicine_id = ?",
            (pair["facility_id"], pair["medicine_id"])).fetchone()[0]
        assert days >= 30


def test_consumption_batch_belongs_to_same_facility_and_medicine(db):
    bad = db.execute(
        "SELECT c.id FROM consumption c JOIN inventory_batches b ON b.id = c.batch_id"
        " WHERE b.facility_id != c.facility_id OR b.medicine_id != c.medicine_id").fetchall()
    assert bad == []


def test_batches_received_before_first_use_and_in_the_past(db):
    today = date.today().isoformat()
    bad = db.execute(
        "SELECT b.id FROM inventory_batches b JOIN consumption c ON c.batch_id = b.id"
        " GROUP BY b.id HAVING MIN(c.consumption_date) < b.received_date").fetchall()
    assert bad == []
    assert db.execute("SELECT COUNT(*) FROM inventory_batches WHERE received_date > ?",
                      (today,)).fetchone()[0] == 0


def test_seeded_stock_is_not_expired(db):
    assert db.execute("SELECT COUNT(*) FROM inventory_batches WHERE expiry_date < ?",
                      (date.today().isoformat(),)).fetchone()[0] == 0


def test_delivered_deliveries_match_their_batches(db):
    rows = db.execute(
        "SELECT d.quantity, b.quantity_received, d.delivered_date, b.received_date"
        " FROM deliveries d JOIN inventory_batches b ON b.id = d.batch_id").fetchall()
    assert rows
    for row in rows:
        assert row["quantity"] == row["quantity_received"]
        assert row["delivered_date"] == row["received_date"]


def test_seed_stores_only_hashed_passwords(db):
    hashes = [row[0] for row in db.execute("SELECT password_hash FROM users")]
    assert hashes
    assert all(h.startswith(("scrypt:", "pbkdf2:")) for h in hashes)
