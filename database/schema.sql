-- BHESAJ AI database schema (SQLite)
--
-- Conventions
--   * Dates are stored as ISO text "YYYY-MM-DD"; timestamps as "YYYY-MM-DD HH:MM:SS" (UTC).
--   * Foreign keys use ON DELETE RESTRICT so history is never silently removed.
--   * No patient information is stored anywhere: consumption is aggregate, per day.

PRAGMA foreign_keys = ON;

-- 1. Facilities ---------------------------------------------------------------
CREATE TABLE IF NOT EXISTS facilities (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    code          TEXT NOT NULL UNIQUE CHECK (length(code) BETWEEN 2 AND 20),
    name          TEXT NOT NULL CHECK (length(name) BETWEEN 2 AND 120),
    facility_type TEXT NOT NULL CHECK (facility_type IN
                    ('district_hospital', 'community_health_centre',
                     'primary_health_centre', 'clinic')),
    district      TEXT NOT NULL CHECK (length(district) BETWEEN 2 AND 80),
    is_active     INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 2. Users --------------------------------------------------------------------
-- Facility managers must belong to exactly one facility; the other roles must not.
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE CHECK (length(username) BETWEEN 3 AND 50),
    full_name     TEXT NOT NULL CHECK (length(full_name) BETWEEN 2 AND 100),
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL CHECK (role IN
                    ('admin', 'facility_manager', 'supply_coordinator')),
    facility_id   INTEGER REFERENCES facilities(id) ON DELETE RESTRICT,
    is_active     INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_at    TEXT NOT NULL DEFAULT (datetime('now')),
    CHECK (
        (role = 'facility_manager' AND facility_id IS NOT NULL)
        OR (role <> 'facility_manager' AND facility_id IS NULL)
    )
);
CREATE INDEX IF NOT EXISTS idx_users_facility ON users(facility_id);

-- 3. Medicines (the shared catalogue) -----------------------------------------
-- low_stock_threshold: a facility holding fewer units than this is flagged "low".
CREATE TABLE IF NOT EXISTS medicines (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    code                TEXT NOT NULL UNIQUE CHECK (length(code) BETWEEN 2 AND 20),
    name                TEXT NOT NULL CHECK (length(name) BETWEEN 2 AND 120),
    generic_name        TEXT NOT NULL CHECK (length(generic_name) BETWEEN 2 AND 120),
    category            TEXT NOT NULL CHECK (length(category) BETWEEN 2 AND 60),
    unit                TEXT NOT NULL CHECK (unit IN
                          ('tablet', 'capsule', 'vial', 'sachet', 'inhaler',
                           'bottle', 'ampoule', 'tube')),
    low_stock_threshold INTEGER NOT NULL DEFAULT 0 CHECK (low_stock_threshold >= 0),
    is_active           INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_at          TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 4. Inventory batches --------------------------------------------------------
-- Stock is stored per batch so every batch keeps its own expiry date.
CREATE TABLE IF NOT EXISTS inventory_batches (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    facility_id        INTEGER NOT NULL REFERENCES facilities(id) ON DELETE RESTRICT,
    medicine_id        INTEGER NOT NULL REFERENCES medicines(id) ON DELETE RESTRICT,
    batch_number       TEXT NOT NULL CHECK (length(batch_number) BETWEEN 2 AND 40),
    quantity_received  INTEGER NOT NULL CHECK (quantity_received > 0),
    quantity_remaining INTEGER NOT NULL CHECK (quantity_remaining >= 0),
    received_date      TEXT NOT NULL CHECK (date(received_date) IS NOT NULL AND date(received_date) = received_date),
    expiry_date        TEXT NOT NULL CHECK (date(expiry_date) IS NOT NULL AND date(expiry_date) = expiry_date),
    created_at         TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (facility_id, medicine_id, batch_number),
    CHECK (quantity_remaining <= quantity_received),
    CHECK (expiry_date > received_date)
);
CREATE INDEX IF NOT EXISTS idx_batches_facility_medicine
    ON inventory_batches(facility_id, medicine_id);
CREATE INDEX IF NOT EXISTS idx_batches_expiry ON inventory_batches(expiry_date);

-- 5. Consumption (daily, aggregate - never per patient) -----------------------
CREATE TABLE IF NOT EXISTS consumption (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    facility_id      INTEGER NOT NULL REFERENCES facilities(id) ON DELETE RESTRICT,
    medicine_id      INTEGER NOT NULL REFERENCES medicines(id) ON DELETE RESTRICT,
    batch_id         INTEGER REFERENCES inventory_batches(id) ON DELETE RESTRICT,
    quantity         INTEGER NOT NULL CHECK (quantity > 0),
    consumption_date TEXT NOT NULL CHECK (date(consumption_date) IS NOT NULL AND date(consumption_date) = consumption_date),
    created_at       TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_consumption_lookup
    ON consumption(facility_id, medicine_id, consumption_date);
CREATE INDEX IF NOT EXISTS idx_consumption_batch ON consumption(batch_id);

-- 6. Deliveries (stock arriving from suppliers) -------------------------------
CREATE TABLE IF NOT EXISTS deliveries (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    facility_id    INTEGER NOT NULL REFERENCES facilities(id) ON DELETE RESTRICT,
    medicine_id    INTEGER NOT NULL REFERENCES medicines(id) ON DELETE RESTRICT,
    batch_id       INTEGER REFERENCES inventory_batches(id) ON DELETE RESTRICT,
    supplier_name  TEXT NOT NULL CHECK (length(supplier_name) BETWEEN 2 AND 120),
    quantity       INTEGER NOT NULL CHECK (quantity > 0),
    expected_date  TEXT NOT NULL CHECK (date(expected_date) IS NOT NULL AND date(expected_date) = expected_date),
    delivered_date TEXT CHECK (delivered_date IS NULL OR date(delivered_date) IS NOT NULL AND date(delivered_date) = delivered_date),
    status         TEXT NOT NULL DEFAULT 'scheduled' CHECK (status IN
                     ('scheduled', 'in_transit', 'delayed', 'delivered', 'cancelled')),
    created_at     TEXT NOT NULL DEFAULT (datetime('now')),
    -- Added in Phase 2 (existing databases get these via database/db.py upgrade_schema):
    received_quantity INTEGER CHECK (received_quantity IS NULL OR received_quantity > 0),
    received_by       INTEGER REFERENCES users(id) ON DELETE RESTRICT,
    notes             TEXT CHECK (notes IS NULL OR length(notes) <= 500),
    CHECK ((status = 'delivered') = (delivered_date IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS idx_deliveries_status_date ON deliveries(status, expected_date);
CREATE INDEX IF NOT EXISTS idx_deliveries_facility ON deliveries(facility_id);

-- 7. Transfers (facility-to-facility supply proposals; used in a later phase) --
CREATE TABLE IF NOT EXISTS transfers (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    medicine_id      INTEGER NOT NULL REFERENCES medicines(id) ON DELETE RESTRICT,
    from_facility_id INTEGER NOT NULL REFERENCES facilities(id) ON DELETE RESTRICT,
    to_facility_id   INTEGER NOT NULL REFERENCES facilities(id) ON DELETE RESTRICT,
    quantity         INTEGER NOT NULL CHECK (quantity > 0),
    status           TEXT NOT NULL DEFAULT 'proposed' CHECK (status IN
                       ('proposed', 'approved', 'in_transit', 'completed',
                        'rejected', 'cancelled')),
    reason           TEXT,
    proposed_by      INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    approved_by      INTEGER REFERENCES users(id) ON DELETE RESTRICT,
    created_at       TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at       TEXT NOT NULL DEFAULT (datetime('now')),
    CHECK (from_facility_id <> to_facility_id)
);
CREATE INDEX IF NOT EXISTS idx_transfers_status ON transfers(status);
CREATE INDEX IF NOT EXISTS idx_transfers_medicine ON transfers(medicine_id);

-- 8. Procurement (purchase requests for new stock; used in a later phase) -----
CREATE TABLE IF NOT EXISTS procurement (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    facility_id        INTEGER NOT NULL REFERENCES facilities(id) ON DELETE RESTRICT,
    medicine_id        INTEGER NOT NULL REFERENCES medicines(id) ON DELETE RESTRICT,
    quantity_requested INTEGER NOT NULL CHECK (quantity_requested > 0),
    status             TEXT NOT NULL DEFAULT 'draft' CHECK (status IN
                         ('draft', 'submitted', 'approved', 'ordered',
                          'received', 'cancelled')),
    requested_by       INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    notes              TEXT,
    created_at         TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at         TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_procurement_status ON procurement(status);
CREATE INDEX IF NOT EXISTS idx_procurement_facility ON procurement(facility_id, medicine_id);

-- 9. Alerts (shortage / expiry / delivery notifications; used in a later phase) -
CREATE TABLE IF NOT EXISTS alerts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    facility_id INTEGER REFERENCES facilities(id) ON DELETE RESTRICT,
    medicine_id INTEGER REFERENCES medicines(id) ON DELETE RESTRICT,
    batch_id    INTEGER REFERENCES inventory_batches(id) ON DELETE RESTRICT,
    alert_type  TEXT NOT NULL CHECK (alert_type IN
                  ('low_stock', 'expiry_risk', 'stockout_risk', 'surplus',
                   'delivery_delay', 'system')),
    severity    TEXT NOT NULL DEFAULT 'info' CHECK (severity IN ('info', 'warning', 'critical')),
    message     TEXT NOT NULL CHECK (length(message) BETWEEN 1 AND 500),
    is_resolved INTEGER NOT NULL DEFAULT 0 CHECK (is_resolved IN (0, 1)),
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    resolved_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_alerts_open ON alerts(is_resolved, severity);
CREATE INDEX IF NOT EXISTS idx_alerts_facility ON alerts(facility_id);

-- 10. Inventory transactions (audit trail; added in Phase 2) ------------------
-- One row for every change to a batch's quantity (or its details). Rows are
-- append-only: the triggers below refuse UPDATE and DELETE, so history cannot be
-- rewritten. user_id is NULL only for history derived from synthetic sample data.
CREATE TABLE IF NOT EXISTS inventory_transactions (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    facility_id       INTEGER NOT NULL REFERENCES facilities(id) ON DELETE RESTRICT,
    medicine_id       INTEGER NOT NULL REFERENCES medicines(id) ON DELETE RESTRICT,
    batch_id          INTEGER NOT NULL REFERENCES inventory_batches(id) ON DELETE RESTRICT,
    user_id           INTEGER REFERENCES users(id) ON DELETE RESTRICT,
    transaction_type  TEXT NOT NULL CHECK (transaction_type IN
                        ('batch_created', 'delivery_receipt', 'consumption',
                         'adjustment', 'batch_updated')),
    quantity_change   INTEGER NOT NULL,
    previous_quantity INTEGER NOT NULL CHECK (previous_quantity >= 0),
    new_quantity      INTEGER NOT NULL CHECK (new_quantity >= 0),
    consumption_id    INTEGER REFERENCES consumption(id) ON DELETE RESTRICT,
    delivery_id       INTEGER REFERENCES deliveries(id) ON DELETE RESTRICT,
    notes             TEXT CHECK (notes IS NULL OR length(notes) <= 500),
    created_at        TEXT NOT NULL DEFAULT (datetime('now')),
    CHECK (new_quantity = previous_quantity + quantity_change)
);
CREATE INDEX IF NOT EXISTS idx_transactions_batch ON inventory_transactions(batch_id);
CREATE INDEX IF NOT EXISTS idx_transactions_facility_time
    ON inventory_transactions(facility_id, created_at);
CREATE INDEX IF NOT EXISTS idx_transactions_type ON inventory_transactions(transaction_type);

CREATE TRIGGER IF NOT EXISTS trg_inventory_transactions_no_update
BEFORE UPDATE ON inventory_transactions
BEGIN
    SELECT RAISE(ABORT, 'inventory_transactions is append-only');
END;

CREATE TRIGGER IF NOT EXISTS trg_inventory_transactions_no_delete
BEFORE DELETE ON inventory_transactions
BEGIN
    SELECT RAISE(ABORT, 'inventory_transactions is append-only');
END;