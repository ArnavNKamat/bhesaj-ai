"""Phase 2 tests: inventory dashboard, filtering, batch management, FEFO consumption,
incoming deliveries, audit history, role permissions, facility isolation, and migration.
"""

import re
import sqlite3
from datetime import date, timedelta

import pytest

from database.db import connect, create_tables

TODAY = date.today().isoformat()
YESTERDAY = (date.today() - timedelta(days=1)).isoformat()
TOMORROW = (date.today() + timedelta(days=1)).isoformat()
FUTURE_SOON = (date.today() + timedelta(days=10)).isoformat()
FUTURE_MID = (date.today() + timedelta(days=60)).isoformat()
FUTURE_LATE = (date.today() + timedelta(days=180)).isoformat()


def inv_stat(html, stat_id):
    match = re.search(rf'id="{stat_id}">([\d,]+)<', html)
    assert match, stat_id
    return int(match.group(1).replace(",", ""))


# -- 1. Inventory dashboard, KPIs, search & filtering --------------------------

def test_inventory_dashboard_kpis_and_expired_exclusion(login, db):
    html = login("coordinator").get("/inventory/").get_data(as_text=True)
    assert inv_stat(html, "inv-stat-medicines") == 15
    assert inv_stat(html, "inv-stat-expiring") >= 4
    assert inv_stat(html, "inv-stat-expired") == 0

    # Mark one seeded batch expired; usable units drop and expired KPI increments.
    before_units = inv_stat(html, "inv-stat-units")
    batch = db.execute(
        "SELECT id, quantity_remaining FROM inventory_batches WHERE quantity_remaining > 0 LIMIT 1"
    ).fetchone()
    db.execute(
        "UPDATE inventory_batches SET received_date = '2020-01-01', expiry_date = '2021-01-01'"
        " WHERE id = ?",
        (batch["id"],),
    )
    db.commit()

    after_html = login("coordinator").get("/inventory/").get_data(as_text=True)
    assert inv_stat(after_html, "inv-stat-expired") == 1
    assert inv_stat(after_html, "inv-stat-units") == before_units - batch["quantity_remaining"]


def test_inventory_search_and_multi_filters(login, db):
    client = login("coordinator")

    # Search by medicine name / batch number
    by_batch = client.get("/inventory/?q=GOA-PNJ-0101").get_data(as_text=True)
    assert "GOA-PNJ-0101" in by_batch
    assert "GOA-MRG-0201" not in by_batch

    # Filter by category
    by_cat = client.get("/inventory/?category=Antibiotic").get_data(as_text=True)
    assert "Amoxicillin 500 mg" in by_cat
    assert "Paracetamol 500 mg" not in by_cat

    # Filter by expiry status = expiring
    by_exp = client.get("/inventory/?expiry_status=expiring").get_data(as_text=True)
    assert "Expiring soon" in by_exp

    # Filter by stock status = critical (Paracetamol 500 mg at Panaji: 8 vs threshold 300)
    by_stock = client.get("/inventory/?stock_status=critical").get_data(as_text=True)
    assert "Paracetamol 500 mg" in by_stock

    # Invalid filters rejected with 400
    assert client.get("/inventory/?category=NoSuchCategory").status_code == 400
    assert client.get("/inventory/?expiry_status=bogus").status_code == 400
    assert client.get("/inventory/?stock_status=bogus").status_code == 400


# -- 2. Batch management: create, detail, edit, adjust -------------------------

def test_batch_creation_writes_audit_log(login, db):
    client = login("manager.a")
    res = client.post("/inventory/new", data={
        "medicine_id": "1",
        "batch_number": "P2-BATCH-1",
        "quantity": "45",
        "expiry_date": FUTURE_LATE,
        "notes": "Initial stock count",
    })
    assert res.status_code == 302
    batch = db.execute(
        "SELECT * FROM inventory_batches WHERE batch_number = 'P2-BATCH-1'"
    ).fetchone()
    assert batch["facility_id"] == 1
    assert batch["quantity_remaining"] == 45

    tx = db.execute(
        "SELECT * FROM inventory_transactions WHERE batch_id = ?", (batch["id"],)
    ).fetchone()
    assert tx["transaction_type"] == "batch_created"
    assert tx["quantity_change"] == 45
    assert tx["previous_quantity"] == 0
    assert tx["new_quantity"] == 45
    assert tx["notes"] == "Initial stock count"


def test_admin_can_add_batch_for_any_facility(login, db):
    client = login("admin")
    res = client.post("/inventory/batches/add", data={
        "facility_id": "2",
        "medicine_id": "2",
        "batch_number": "ADM-BATCH-1",
        "quantity": "60",
        "expiry_date": FUTURE_LATE,
    })
    assert res.status_code == 302
    row = db.execute(
        "SELECT * FROM inventory_batches WHERE batch_number = 'ADM-BATCH-1'"
    ).fetchone()
    assert row["facility_id"] == 2
    assert row["quantity_received"] == 60


def test_batch_detail_and_edit_metadata_validation(login, db):
    client = login("manager.a")
    batch = db.execute(
        "SELECT * FROM inventory_batches WHERE facility_id = 1 ORDER BY id LIMIT 1"
    ).fetchone()
    detail_html = client.get(f"/inventory/batches/{batch['id']}").get_data(as_text=True)
    assert batch["batch_number"] in detail_html
    assert "Batch transaction history" in detail_html

    # Invalid edits rejected
    assert client.post(f"/inventory/batches/{batch['id']}/edit", data={
        "batch_number": "!",
        "received_date": batch["received_date"],
        "expiry_date": FUTURE_LATE,
    }).status_code == 400
    assert client.post(f"/inventory/batches/{batch['id']}/edit", data={
        "batch_number": batch["batch_number"],
        "received_date": TOMORROW,  # future received date
        "expiry_date": FUTURE_LATE,
    }).status_code == 400
    assert client.post(f"/inventory/batches/{batch['id']}/edit", data={
        "batch_number": batch["batch_number"],
        "received_date": FUTURE_MID,
        "expiry_date": FUTURE_SOON,  # expiry <= received
    }).status_code == 400

    # Received date after recorded consumption must be rejected
    assert client.post(f"/inventory/batches/{batch['id']}/edit", data={
        "batch_number": batch["batch_number"],
        "received_date": TODAY,
        "expiry_date": FUTURE_LATE,
    }).status_code == 400

    # Valid edit updates metadata without touching quantities and logs audit entry
    ok = client.post(f"/inventory/batches/{batch['id']}/edit", data={
        "batch_number": "RENAMED-LOT-1",
        "received_date": batch["received_date"],
        "expiry_date": FUTURE_LATE,
        "notes": "Label corrected",
    })
    assert ok.status_code == 302
    updated = db.execute("SELECT * FROM inventory_batches WHERE id = ?", (batch["id"],)).fetchone()
    assert updated["batch_number"] == "RENAMED-LOT-1"
    assert updated["quantity_remaining"] == batch["quantity_remaining"]
    assert updated["quantity_received"] == batch["quantity_received"]

    tx = db.execute(
        "SELECT * FROM inventory_transactions WHERE batch_id = ? AND transaction_type = 'batch_updated'",
        (batch["id"],),
    ).fetchone()
    assert tx is not None
    assert tx["quantity_change"] == 0


def test_stock_adjustments_enforce_bounds_and_audit(login, db):
    client = login("manager.a")
    # Create a batch with 50 units
    client.post("/inventory/new", data={
        "medicine_id": "1",
        "batch_number": "ADJ-LOT-1",
        "quantity": "50",
        "expiry_date": FUTURE_LATE,
    })
    batch = db.execute(
        "SELECT * FROM inventory_batches WHERE batch_number = 'ADJ-LOT-1'"
    ).fetchone()

    # Cannot increase above quantity_received (50)
    over = client.post(f"/inventory/batches/{batch['id']}/adjust", data={
        "adjustment_type": "increase",
        "quantity": "5",
        "notes": "Recount surplus",
    })
    assert over.status_code == 400

    # Cannot decrease below 0
    under = client.post(f"/inventory/batches/{batch['id']}/adjust", data={
        "adjustment_type": "decrease",
        "quantity": "51",
        "notes": "Damaged units",
    })
    assert under.status_code == 400

    # Missing reason rejected
    no_reason = client.post(f"/inventory/batches/{batch['id']}/adjust", data={
        "adjustment_type": "decrease",
        "quantity": "10",
        "notes": "",
    })
    assert no_reason.status_code == 400

    # Valid decrease (50 -> 38)
    dec = client.post(f"/inventory/batches/{batch['id']}/adjust", data={
        "adjustment_type": "decrease",
        "quantity": "12",
        "notes": "Damaged ampoules",
    })
    assert dec.status_code == 302
    assert db.execute(
        "SELECT quantity_remaining FROM inventory_batches WHERE id = ?", (batch["id"],)
    ).fetchone()[0] == 38

    # Valid increase back within received (38 -> 42)
    inc = client.post(f"/inventory/batches/{batch['id']}/adjust", data={
        "adjustment_type": "increase",
        "quantity": "4",
        "notes": "Found unopened pack",
    })
    assert inc.status_code == 302
    assert db.execute(
        "SELECT quantity_remaining FROM inventory_batches WHERE id = ?", (batch["id"],)
    ).fetchone()[0] == 42

    txs = db.execute(
        "SELECT * FROM inventory_transactions WHERE batch_id = ? AND transaction_type = 'adjustment'"
        " ORDER BY id",
        (batch["id"],),
    ).fetchall()
    assert [(t["quantity_change"], t["previous_quantity"], t["new_quantity"]) for t in txs] == [
        (-12, 50, 38),
        (4, 38, 42),
    ]


# -- 3. FEFO consumption -------------------------------------------------------

def test_fefo_consumption_across_multiple_batches_and_skips_expired(login, db):
    # Add a new medicine with no pre-seeded batches at Facility A
    admin = login("admin")
    admin.post("/admin/medicines", data={
        "code": "MED-FEFO",
        "name": "FEFO Test Med",
        "generic_name": "Test",
        "category": "Test",
        "unit": "tablet",
        "low_stock_threshold": "10",
    })
    med_id = db.execute("SELECT id FROM medicines WHERE code = 'MED-FEFO'").fetchone()[0]

    # Insert 3 batches at Facility A: 1 expired (20 units), 1 soon (15 units), 1 later (30 units)
    db.execute(
        "INSERT INTO inventory_batches (facility_id, medicine_id, batch_number,"
        " quantity_received, quantity_remaining, received_date, expiry_date)"
        " VALUES (1, ?, 'FEFO-EXP', 20, 20, '2024-01-01', '2025-01-01')",
        (med_id,),
    )
    db.execute(
        "INSERT INTO inventory_batches (facility_id, medicine_id, batch_number,"
        " quantity_received, quantity_remaining, received_date, expiry_date)"
        " VALUES (1, ?, 'FEFO-1', 15, 15, ?, ?)",
        (med_id, TODAY, FUTURE_SOON),
    )
    db.execute(
        "INSERT INTO inventory_batches (facility_id, medicine_id, batch_number,"
        " quantity_received, quantity_remaining, received_date, expiry_date)"
        " VALUES (1, ?, 'FEFO-2', 30, 30, ?, ?)",
        (med_id, TODAY, FUTURE_LATE),
    )
    db.commit()

    manager = login("manager.a")
    res = manager.post("/inventory/consume", data={
        "medicine_id": str(med_id),
        "quantity": "25",
        "consumption_date": TODAY,
        "notes": "Ward aggregate dispensing",
    })
    assert res.status_code == 302

    batches = {
        r["batch_number"]: r["quantity_remaining"]
        for r in db.execute(
            "SELECT batch_number, quantity_remaining FROM inventory_batches WHERE medicine_id = ?",
            (med_id,),
        )
    }
    # Expired batch untouched, earliest valid batch emptied, second batch reduced by 10.
    assert batches == {"FEFO-EXP": 20, "FEFO-1": 0, "FEFO-2": 20}

    # Consumption records match exact split (15 from FEFO-1, 10 from FEFO-2)
    cons_rows = db.execute(
        "SELECT b.batch_number, c.quantity FROM consumption c"
        " JOIN inventory_batches b ON b.id = c.batch_id"
        " WHERE c.medicine_id = ? ORDER BY b.expiry_date",
        (med_id,),
    ).fetchall()
    assert [(r["batch_number"], r["quantity"]) for r in cons_rows] == [
        ("FEFO-1", 15),
        ("FEFO-2", 10),
    ]

    # Audit rows linked to consumption
    txs = db.execute(
        "SELECT b.batch_number, t.quantity_change, t.previous_quantity, t.new_quantity,"
        " t.consumption_id FROM inventory_transactions t"
        " JOIN inventory_batches b ON b.id = t.batch_id"
        " WHERE t.medicine_id = ? AND t.transaction_type = 'consumption' ORDER BY t.id",
        (med_id,),
    ).fetchall()
    assert len(txs) == 2
    assert all(t["consumption_id"] is not None for t in txs)
    assert [(t["batch_number"], t["quantity_change"], t["previous_quantity"], t["new_quantity"])
            for t in txs] == [("FEFO-1", -15, 15, 0), ("FEFO-2", -10, 30, 20)]


def test_insufficient_stock_rolls_back_completely(login, db):
    # Paracetamol 500 mg at Panaji has 8 usable units across its batches.
    manager = login("manager.a")
    med_id = db.execute("SELECT id FROM medicines WHERE name = 'Paracetamol 500 mg'").fetchone()[0]
    before_batches = [
        dict(r) for r in db.execute(
            "SELECT id, quantity_remaining FROM inventory_batches"
            " WHERE facility_id = 1 AND medicine_id = ? ORDER BY id",
            (med_id,),
        )
    ]
    before_cons = db.execute(
        "SELECT COUNT(*) FROM consumption WHERE facility_id = 1 AND medicine_id = ?",
        (med_id,),
    ).fetchone()[0]
    before_tx = db.execute("SELECT COUNT(*) FROM inventory_transactions").fetchone()[0]

    # Request 9 units (> 8 available): must fail cleanly with zero partial changes.
    res = manager.post("/inventory/consume", data={
        "medicine_id": str(med_id),
        "quantity": "9",
        "consumption_date": TODAY,
    })
    assert res.status_code == 400
    assert b"Insufficient usable stock" in res.data

    after_batches = [
        dict(r) for r in db.execute(
            "SELECT id, quantity_remaining FROM inventory_batches"
            " WHERE facility_id = 1 AND medicine_id = ? ORDER BY id",
            (med_id,),
        )
    ]
    assert after_batches == before_batches
    assert db.execute(
        "SELECT COUNT(*) FROM consumption WHERE facility_id = 1 AND medicine_id = ?",
        (med_id,),
    ).fetchone()[0] == before_cons
    assert db.execute("SELECT COUNT(*) FROM inventory_transactions").fetchone()[0] == before_tx


def test_consumption_validation_rejects_future_date_and_zero_qty(login):
    manager = login("manager.a")
    assert manager.post("/inventory/consume", data={
        "medicine_id": "1",
        "quantity": "1",
        "consumption_date": TOMORROW,
    }).status_code == 400
    assert manager.post("/inventory/consume", data={
        "medicine_id": "1",
        "quantity": "0",
        "consumption_date": TODAY,
    }).status_code == 400


# -- 4. Incoming deliveries ----------------------------------------------------

def test_pending_delivery_not_counted_until_received_and_prevents_double_receipt(login, db):
    manager = login("manager.a")
    before_units = db.execute(
        "SELECT SUM(quantity_remaining) FROM inventory_batches WHERE facility_id = 1"
    ).fetchone()[0]

    # Schedule a new delivery for Facility A
    sched = manager.post("/inventory/deliveries/new", data={
        "medicine_id": "1",
        "supplier_name": "Northwind Medical Supplies",
        "quantity": "100",
        "expected_date": FUTURE_SOON,
        "status": "scheduled",
        "notes": "Urgent replenishment",
    })
    assert sched.status_code == 302
    del_id = db.execute("SELECT MAX(id) FROM deliveries").fetchone()[0]

    # Usable units have NOT changed while delivery is pending.
    assert db.execute(
        "SELECT SUM(quantity_remaining) FROM inventory_batches WHERE facility_id = 1"
    ).fetchone()[0] == before_units

    # Receive partial actual quantity (95 instead of 100) into a new batch.
    recv = manager.post(f"/inventory/deliveries/{del_id}/receive", data={
        "received_quantity": "95",
        "delivered_date": TODAY,
        "batch_mode": "new",
        "batch_number": "DELIV-NEW-95",
        "expiry_date": FUTURE_LATE,
        "notes": "5 units short on truck",
    })
    assert recv.status_code == 302

    delivery = db.execute("SELECT * FROM deliveries WHERE id = ?", (del_id,)).fetchone()
    assert delivery["status"] == "delivered"
    assert delivery["received_quantity"] == 95
    assert delivery["delivered_date"] == TODAY
    assert delivery["batch_id"] is not None

    batch = db.execute(
        "SELECT * FROM inventory_batches WHERE id = ?", (delivery["batch_id"],)
    ).fetchone()
    assert batch["batch_number"] == "DELIV-NEW-95"
    assert batch["quantity_remaining"] == 95

    assert db.execute(
        "SELECT SUM(quantity_remaining) FROM inventory_batches WHERE facility_id = 1"
    ).fetchone()[0] == before_units + 95

    tx = db.execute(
        "SELECT * FROM inventory_transactions WHERE delivery_id = ?", (del_id,)
    ).fetchone()
    assert tx["transaction_type"] == "delivery_receipt"
    assert tx["quantity_change"] == 95

    # Duplicate receipt must be rejected with 400 and make zero changes.
    dup = manager.post(f"/inventory/deliveries/{del_id}/receive", data={
        "received_quantity": "95",
        "delivered_date": TODAY,
        "batch_mode": "new",
        "batch_number": "DELIV-DUP-95",
        "expiry_date": FUTURE_LATE,
    })
    assert dup.status_code == 400
    assert db.execute(
        "SELECT COUNT(*) FROM inventory_batches WHERE batch_number = 'DELIV-DUP-95'"
    ).fetchone()[0] == 0


def test_receive_delivery_into_existing_batch_and_cancelled_rejection(login, db):
    manager = login("manager.a")
    # Pick a non-expired batch at Facility A for Medicine X (id=1)
    existing = db.execute(
        "SELECT * FROM inventory_batches WHERE facility_id = 1 AND medicine_id = 1"
        " AND expiry_date >= ? ORDER BY expiry_date DESC LIMIT 1",
        (TODAY,),
    ).fetchone()

    # Pick an upcoming delivery for Facility A Medicine X (seeded in UPCOMING_DELIVERIES)
    del_row = db.execute(
        "SELECT id FROM deliveries WHERE facility_id = 1 AND medicine_id = 1"
        " AND status IN ('scheduled', 'in_transit', 'delayed') LIMIT 1"
    ).fetchone()
    assert del_row is not None

    res = manager.post(f"/inventory/deliveries/{del_row['id']}/receive", data={
        "received_quantity": "40",
        "delivered_date": TODAY,
        "batch_mode": "existing",
        "existing_batch_id": str(existing["id"]),
    })
    assert res.status_code == 302
    after = db.execute(
        "SELECT * FROM inventory_batches WHERE id = ?", (existing["id"],)
    ).fetchone()
    assert after["quantity_received"] == existing["quantity_received"] + 40
    assert after["quantity_remaining"] == existing["quantity_remaining"] + 40

    # Schedule another incoming delivery for Facility 1, then cancel it and verify receipt fails.
    manager.post("/inventory/deliveries/new", data={
        "medicine_id": "1",
        "supplier_name": "Panaji Central Pharmacy (Demo)",
        "quantity": "50",
        "expected_date": FUTURE_SOON,
        "status": "scheduled",
    })
    other = db.execute(
        "SELECT id FROM deliveries WHERE facility_id = 1"
        " AND status IN ('scheduled', 'in_transit', 'delayed') ORDER BY id DESC LIMIT 1"
    ).fetchone()
    cancel = manager.post(f"/inventory/deliveries/{other['id']}/status", data={
        "status": "cancelled",
        "notes": "Supplier cancelled order",
    })
    assert cancel.status_code == 302
    assert manager.post(f"/inventory/deliveries/{other['id']}/receive", data={
        "received_quantity": "10",
        "delivered_date": TODAY,
        "batch_mode": "new",
        "batch_number": "SHOULD-FAIL",
        "expiry_date": FUTURE_LATE,
    }).status_code == 400


# -- 5. Role-based permissions & facility isolation ----------------------------

def test_supply_coordinator_is_read_only(login, db):
    coord = login("coordinator")
    # Can view network-wide inventory, batch details, deliveries, history
    assert coord.get("/inventory/").status_code == 200
    assert coord.get("/inventory/batches/1").status_code == 200
    assert coord.get("/inventory/deliveries/").status_code == 200
    assert coord.get("/inventory/deliveries/1").status_code == 200
    assert coord.get("/inventory/history").status_code == 200

    del_id = db.execute(
        "SELECT id FROM deliveries WHERE status IN ('scheduled', 'in_transit', 'delayed') LIMIT 1"
    ).fetchone()[0]

    # Forbidden from all inventory-modifying endpoints
    for method, path, data in [
        ("get", "/inventory/new", None),
        ("post", "/inventory/new", {"medicine_id": "1", "batch_number": "X1", "quantity": "5", "expiry_date": FUTURE_LATE}),
        ("get", "/inventory/batches/add", None),
        ("get", "/inventory/batches/1/edit", None),
        ("post", "/inventory/batches/1/edit", {"batch_number": "X1", "received_date": TODAY, "expiry_date": FUTURE_LATE}),
        ("get", "/inventory/batches/1/adjust", None),
        ("post", "/inventory/batches/1/adjust", {"adjustment_type": "decrease", "quantity": "1", "notes": "test"}),
        ("get", "/inventory/consume", None),
        ("post", "/inventory/consume", {"facility_id": "1", "medicine_id": "1", "quantity": "1", "consumption_date": TODAY}),
        ("get", "/inventory/deliveries/new", None),
        ("post", f"/inventory/deliveries/{del_id}/receive", {"received_quantity": "1", "delivered_date": TODAY, "batch_mode": "new", "batch_number": "C1", "expiry_date": FUTURE_LATE}),
        ("post", f"/inventory/deliveries/{del_id}/status", {"status": "delayed"}),
    ]:
        resp = getattr(coord, method)(path, data=data) if data is not None else getattr(coord, method)(path)
        assert resp.status_code == 403, (method, path)


def test_facility_manager_isolated_to_own_facility(login, db):
    manager_a = login("manager.a")
    fac_b_batch = db.execute(
        "SELECT id FROM inventory_batches WHERE facility_id = 2 LIMIT 1"
    ).fetchone()[0]
    fac_b_delivery = db.execute(
        "SELECT id FROM deliveries WHERE facility_id != 1 AND status != 'delivered' LIMIT 1"
    ).fetchone()[0]

    # Cannot view or mutate Facility B via URL/POST
    assert manager_a.get(f"/inventory/batches/{fac_b_batch}").status_code == 403
    assert manager_a.get(f"/inventory/batches/{fac_b_batch}/edit").status_code == 403
    assert manager_a.get(f"/inventory/batches/{fac_b_batch}/adjust").status_code == 403
    assert manager_a.get(f"/inventory/deliveries/?facility_id=2").status_code == 403
    assert manager_a.get(f"/inventory/deliveries/{fac_b_delivery}").status_code == 403
    assert manager_a.post(f"/inventory/deliveries/{fac_b_delivery}/receive", data={
        "received_quantity": "10", "delivered_date": TODAY, "batch_mode": "new",
        "batch_number": "HACK-1", "expiry_date": FUTURE_LATE,
    }).status_code == 403
    assert manager_a.post(f"/inventory/deliveries/{fac_b_delivery}/status", data={
        "status": "cancelled",
    }).status_code == 403
    assert manager_a.get("/inventory/history?facility_id=2").status_code == 403

    # Spoofed facility_id=2 on consume or new delivery is ignored; forced to facility 1.
    res = manager_a.post("/inventory/deliveries/new", data={
        "facility_id": "2",
        "medicine_id": "1",
        "supplier_name": "Northwind Medical Supplies",
        "quantity": "25",
        "expected_date": FUTURE_SOON,
        "status": "scheduled",
    })
    assert res.status_code == 302
    created_fac = db.execute(
        "SELECT facility_id FROM deliveries ORDER BY id DESC LIMIT 1"
    ).fetchone()[0]
    assert created_fac == 1


# -- 6. Audit history immutability & Phase 1 migration -------------------------

def test_audit_history_is_append_only_and_filterable(login, db):
    tx_id = db.execute("SELECT id FROM inventory_transactions LIMIT 1").fetchone()[0]
    with pytest.raises(sqlite3.DatabaseError):
        db.execute("UPDATE inventory_transactions SET quantity_change = 999 WHERE id = ?", (tx_id,))
    with pytest.raises(sqlite3.DatabaseError):
        db.execute("DELETE FROM inventory_transactions WHERE id = ?", (tx_id,))

    coord = login("coordinator")
    assert coord.get("/inventory/history?type=consumption&facility_id=1").status_code == 200
    assert coord.get("/inventory/history?type=bogus").status_code == 400


def test_phase1_database_upgrades_cleanly_preserving_records(tmp_path):
    """Simulate a Phase 1 database (without inventory_transactions or new delivery columns)
    and verify create_tables() upgrades it and backfills matching audit history.
    """
    legacy_path = tmp_path / "phase1.db"
    conn = connect(legacy_path)
    conn.executescript("""
        CREATE TABLE facilities (
            id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL, facility_type TEXT NOT NULL, district TEXT NOT NULL,
            is_active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE,
            full_name TEXT NOT NULL, password_hash TEXT NOT NULL, role TEXT NOT NULL,
            facility_id INTEGER REFERENCES facilities(id) ON DELETE RESTRICT,
            is_active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE medicines (
            id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL, generic_name TEXT NOT NULL, category TEXT NOT NULL,
            unit TEXT NOT NULL, low_stock_threshold INTEGER NOT NULL DEFAULT 0,
            is_active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE inventory_batches (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            facility_id INTEGER NOT NULL REFERENCES facilities(id) ON DELETE RESTRICT,
            medicine_id INTEGER NOT NULL REFERENCES medicines(id) ON DELETE RESTRICT,
            batch_number TEXT NOT NULL, quantity_received INTEGER NOT NULL,
            quantity_remaining INTEGER NOT NULL, received_date TEXT NOT NULL,
            expiry_date TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE consumption (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            facility_id INTEGER NOT NULL REFERENCES facilities(id) ON DELETE RESTRICT,
            medicine_id INTEGER NOT NULL REFERENCES medicines(id) ON DELETE RESTRICT,
            batch_id INTEGER REFERENCES inventory_batches(id) ON DELETE RESTRICT,
            quantity INTEGER NOT NULL, consumption_date TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE deliveries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            facility_id INTEGER NOT NULL REFERENCES facilities(id) ON DELETE RESTRICT,
            medicine_id INTEGER NOT NULL REFERENCES medicines(id) ON DELETE RESTRICT,
            batch_id INTEGER REFERENCES inventory_batches(id) ON DELETE RESTRICT,
            supplier_name TEXT NOT NULL, quantity INTEGER NOT NULL,
            expected_date TEXT NOT NULL, delivered_date TEXT,
            status TEXT NOT NULL DEFAULT 'scheduled',
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        INSERT INTO facilities (code, name, facility_type, district)
            VALUES ('FAC-1', 'Legacy Clinic', 'clinic', 'North');
        INSERT INTO medicines (code, name, generic_name, category, unit, low_stock_threshold)
            VALUES ('MED-1', 'Legacy Med', 'Med', 'General', 'tablet', 10);
        INSERT INTO inventory_batches (facility_id, medicine_id, batch_number,
            quantity_received, quantity_remaining, received_date, expiry_date)
            VALUES (1, 1, 'LEG-01', 100, 85, '2026-01-01', '2027-01-01');
        INSERT INTO deliveries (facility_id, medicine_id, batch_id, supplier_name,
            quantity, expected_date, delivered_date, status)
            VALUES (1, 1, 1, 'Legacy Supplier', 100, '2026-01-01', '2026-01-01', 'delivered');
        INSERT INTO consumption (facility_id, medicine_id, batch_id, quantity, consumption_date)
            VALUES (1, 1, 1, 15, '2026-01-10');
    """)
    conn.commit()

    # Run Phase 2 schema initialization / upgrade on the existing Phase 1 DB
    create_tables(conn)

    # Existing records preserved, new columns populated, and audit history backfilled
    delivery = conn.execute("SELECT * FROM deliveries WHERE id = 1").fetchone()
    assert delivery["received_quantity"] == 100

    txs = conn.execute(
        "SELECT transaction_type, quantity_change, previous_quantity, new_quantity"
        " FROM inventory_transactions WHERE batch_id = 1 ORDER BY id"
    ).fetchall()
    assert [(t["transaction_type"], t["quantity_change"], t["previous_quantity"], t["new_quantity"])
            for t in txs] == [
        ("delivery_receipt", 100, 0, 100),
        ("consumption", -15, 100, 85),
    ]
    conn.close()
