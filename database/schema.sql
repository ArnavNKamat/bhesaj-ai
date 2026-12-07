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
                     'primary_health_centre', 'clinic', 'pharmacy')),
    district      TEXT NOT NULL CHECK (length(district) BETWEEN 2 AND 80),
    town          TEXT CHECK (town IS NULL OR length(town) BETWEEN 2 AND 80),
    latitude      REAL,
    longitude     REAL,
    address       TEXT CHECK (address IS NULL OR length(address) <= 240),
    phone         TEXT CHECK (phone IS NULL OR length(phone) <= 40),
    email         TEXT CHECK (email IS NULL OR length(email) <= 120),
    image_url     TEXT CHECK (image_url IS NULL OR length(image_url) <= 240),
    is_24_hours   INTEGER NOT NULL DEFAULT 0 CHECK (is_24_hours IN (0, 1)),
    open_hour     INTEGER NOT NULL DEFAULT 8 CHECK (open_hour BETWEEN 0 AND 23),
    close_hour    INTEGER NOT NULL DEFAULT 20 CHECK (close_hour BETWEEN 0 AND 24),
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
    strength            TEXT CHECK (strength IS NULL OR length(strength) <= 60),
    dosage_form         TEXT CHECK (dosage_form IS NULL OR length(dosage_form) <= 60),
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
    manufacturing_date TEXT CHECK (manufacturing_date IS NULL OR (date(manufacturing_date) IS NOT NULL AND date(manufacturing_date) = manufacturing_date)),
    supplier_name      TEXT CHECK (supplier_name IS NULL OR length(supplier_name) <= 120),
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

-- 11. User preferences (persisted workspace theme, notifications, widgets) ----
CREATE TABLE IF NOT EXISTS user_preferences (
    user_id                    INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    theme                      TEXT NOT NULL DEFAULT 'light'
                                 CHECK (theme IN ('light', 'dark', 'system')),
    density                    TEXT NOT NULL DEFAULT 'comfortable'
                                 CHECK (density IN ('comfortable', 'compact')),
    default_landing            TEXT NOT NULL DEFAULT 'dashboard'
                                 CHECK (default_landing IN ('dashboard', 'inventory', 'forecasting',
                                        'stockout', 'expiry', 'facilities', 'redistribution')),
    preferred_days             INTEGER NOT NULL DEFAULT 21
                                 CHECK (preferred_days IN (7, 14, 21, 30)),
    sidebar_collapsed          INTEGER NOT NULL DEFAULT 0 CHECK (sidebar_collapsed IN (0, 1)),
    notify_critical_stockout   INTEGER NOT NULL DEFAULT 1 CHECK (notify_critical_stockout IN (0, 1)),
    notify_high_stockout       INTEGER NOT NULL DEFAULT 1 CHECK (notify_high_stockout IN (0, 1)),
    notify_expiry_warning      INTEGER NOT NULL DEFAULT 1 CHECK (notify_expiry_warning IN (0, 1)),
    notify_delayed_delivery    INTEGER NOT NULL DEFAULT 1 CHECK (notify_delayed_delivery IN (0, 1)),
    notify_redistribution      INTEGER NOT NULL DEFAULT 1 CHECK (notify_redistribution IN (0, 1)),
    notify_procurement         INTEGER NOT NULL DEFAULT 1 CHECK (notify_procurement IN (0, 1)),
    notify_in_app_toasts       INTEGER NOT NULL DEFAULT 1 CHECK (notify_in_app_toasts IN (0, 1)),
    widgets_json               TEXT NOT NULL DEFAULT '{"ai_summary":true,"priority_actions":true,"analytics":true,"network_activity":true,"redistribution_preview":true,"deliveries_preview":true}',
    updated_at                 TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 12. Medicine requests (realtime open dispatch & closed-facility night queue) -
CREATE TABLE IF NOT EXISTS medicine_requests (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    source_facility_id   INTEGER NOT NULL REFERENCES facilities(id) ON DELETE RESTRICT,
    target_facility_id   INTEGER REFERENCES facilities(id) ON DELETE RESTRICT,
    medicine_id          INTEGER NOT NULL REFERENCES medicines(id) ON DELETE RESTRICT,
    quantity             INTEGER NOT NULL CHECK (quantity > 0),
    requested_by         INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    status               TEXT NOT NULL CHECK (status IN
                           ('dispatched', 'queued_until_open', 'ready_for_pickup', 'received', 'cancelled')),
    source_was_open      INTEGER NOT NULL CHECK (source_was_open IN (0, 1)),
    scheduled_release_at TEXT,
    received_at          TEXT,
    notes                TEXT CHECK (notes IS NULL OR length(notes) <= 500),
    created_at           TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at           TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_medicine_requests_status ON medicine_requests(status, scheduled_release_at);
CREATE INDEX IF NOT EXISTS idx_medicine_requests_source ON medicine_requests(source_facility_id);

-- 13. Pharmacy & facility contact inquiries (phone / email / in-app dispatch) -
CREATE TABLE IF NOT EXISTS pharmacy_inquiries (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    facility_id     INTEGER NOT NULL REFERENCES facilities(id) ON DELETE RESTRICT,
    medicine_id     INTEGER REFERENCES medicines(id) ON DELETE RESTRICT,
    sender_user_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    contact_method  TEXT NOT NULL CHECK (contact_method IN ('email', 'phone', 'message')),
    subject         TEXT NOT NULL CHECK (length(subject) BETWEEN 2 AND 160),
    message         TEXT NOT NULL CHECK (length(message) BETWEEN 2 AND 1000),
    contact_target  TEXT,
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_pharmacy_inquiries_facility ON pharmacy_inquiries(facility_id, id DESC);

-- 14. Public messages sent to Administrator email ---------------------------
CREATE TABLE IF NOT EXISTS admin_messages (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    sender_name     TEXT NOT NULL CHECK (length(sender_name) BETWEEN 2 AND 100),
    sender_email    TEXT NOT NULL CHECK (length(sender_email) BETWEEN 3 AND 120),
    sender_phone    TEXT CHECK (sender_phone IS NULL OR length(sender_phone) <= 40),
    subject         TEXT NOT NULL CHECK (length(subject) BETWEEN 2 AND 160),
    message         TEXT NOT NULL CHECK (length(message) BETWEEN 2 AND 1500),
    recipient_email TEXT NOT NULL,
    email_status    TEXT NOT NULL DEFAULT 'logged_local'
                      CHECK (email_status IN ('sent', 'logged_local', 'failed')),
    is_resolved     INTEGER NOT NULL DEFAULT 0 CHECK (is_resolved IN (0, 1)),
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 15. Public Manager Access Applications & New Unlisted Pharmacy Requests ---
CREATE TABLE IF NOT EXISTS manager_requests (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    applicant_name        TEXT NOT NULL CHECK (length(applicant_name) BETWEEN 2 AND 100),
    desired_username      TEXT NOT NULL CHECK (length(desired_username) BETWEEN 3 AND 50),
    applicant_email       TEXT NOT NULL CHECK (length(applicant_email) BETWEEN 3 AND 120),
    applicant_phone       TEXT CHECK (applicant_phone IS NULL OR length(applicant_phone) <= 40),
    request_type          TEXT NOT NULL CHECK (request_type IN ('existing_location', 'new_pharmacy')),
    facility_id           INTEGER REFERENCES facilities(id) ON DELETE RESTRICT,
    proposed_name         TEXT,
    proposed_facility_type TEXT,
    proposed_district     TEXT,
    proposed_town         TEXT,
    proposed_address      TEXT,
    proposed_phone        TEXT,
    proposed_email        TEXT,
    proposed_is_24_hours  INTEGER NOT NULL DEFAULT 0 CHECK (proposed_is_24_hours IN (0, 1)),
    proposed_open_hour    INTEGER NOT NULL DEFAULT 8 CHECK (proposed_open_hour BETWEEN 0 AND 23),
    proposed_close_hour   INTEGER NOT NULL DEFAULT 20 CHECK (proposed_close_hour BETWEEN 0 AND 24),
    proposed_latitude     REAL,
    proposed_longitude    REAL,
    license_number        TEXT,
    notes                 TEXT,
    status                TEXT NOT NULL DEFAULT 'pending'
                            CHECK (status IN ('pending', 'approved', 'rejected')),
    reviewed_by           INTEGER REFERENCES users(id) ON DELETE RESTRICT,
    reviewed_at           TEXT,
    admin_notes           TEXT,
    created_facility_id   INTEGER REFERENCES facilities(id) ON DELETE RESTRICT,
    created_user_id       INTEGER REFERENCES users(id) ON DELETE RESTRICT,
    created_at            TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_manager_requests_status ON manager_requests(status, id DESC);

-- 16. Outgoing transactional email audit log --------------------------------
CREATE TABLE IF NOT EXISTS email_outbox (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    recipient_email TEXT NOT NULL,
    subject         TEXT NOT NULL,
    body            TEXT NOT NULL,
    delivery_status TEXT NOT NULL CHECK (delivery_status IN ('sent', 'logged_local', 'failed')),
    error_detail    TEXT,
    related_type    TEXT,
    related_id      INTEGER,
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_email_outbox_created ON email_outbox(id DESC);
