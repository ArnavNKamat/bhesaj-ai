"""Incoming delivery workflows (transactional receipt, status updates, audit)."""

import sqlite3
from datetime import date

from database.db import transaction
from models import delivery as delivery_model
from models import inventory as inventory_model
from models import transaction as transaction_model


class DeliveryError(Exception):
    """Domain error during delivery processing."""

    def __init__(self, message, field=None):
        super().__init__(message)
        self.message = message
        self.field = field


def receive_delivery(db, delivery_id, user_id, received_quantity, delivered_date,
                     batch_mode, batch_number=None, expiry_date=None,
                     existing_batch_id=None, notes=None, today=None):
    """Receive an incoming delivery, create or update its batch, and record audit history.

    Runs inside one database transaction so duplicate receipts and partial updates
    are impossible.
    """
    today_text = (today or date.today()).isoformat()

    with transaction(db):
        delivery = delivery_model.get_delivery(db, delivery_id)
        if delivery is None:
            raise DeliveryError("Delivery not found.")

        if delivery["status"] == "delivered" or delivery["delivered_date"] is not None \
                or delivery["batch_id"] is not None:
            raise DeliveryError("This delivery has already been received.")
        if delivery["status"] == "cancelled":
            raise DeliveryError("Cancelled deliveries cannot be received.")

        facility_id = delivery["facility_id"]
        medicine_id = delivery["medicine_id"]

        if batch_mode == "existing":
            batch = inventory_model.get_batch(db, existing_batch_id)
            if batch is None or batch["facility_id"] != facility_id \
                    or batch["medicine_id"] != medicine_id:
                raise DeliveryError(
                    "Choose an active batch for the same facility and medicine.",
                    field="existing_batch_id",
                )
            if batch["expiry_date"] < today_text:
                raise DeliveryError(
                    "Cannot add received stock to an expired batch.",
                    field="existing_batch_id",
                )
            prev_qty = batch["quantity_remaining"]
            target_batch_id = batch["id"]
            inventory_model.add_to_batch(db, target_batch_id, received_quantity, commit=False)
            new_qty = prev_qty + received_quantity
        else:
            if not expiry_date or expiry_date <= delivered_date:
                raise DeliveryError(
                    "Expiry date must be after the delivered date.",
                    field="expiry_date",
                )
            prev_qty = 0
            new_qty = received_quantity
            try:
                target_batch_id = inventory_model.create_batch(
                    db, facility_id, medicine_id, batch_number,
                    received_quantity, delivered_date, expiry_date, commit=False,
                )
            except sqlite3.IntegrityError as exc:
                raise DeliveryError(
                    "That batch number already exists for this medicine at this facility. "
                    "Use a new batch number or add to the existing batch.",
                    field="batch_number",
                ) from exc

        updated = delivery_model.mark_received(
            db, delivery_id, target_batch_id, received_quantity,
            delivered_date, user_id, notes=notes, commit=False,
        )
        if updated != 1:
            raise DeliveryError("This delivery has already been received or cannot be updated.")

        audit_note = (notes or "").strip() or (
            f"Delivery #{delivery_id} received from {delivery['supplier_name']} "
            f"(expected {delivery['quantity']}, received {received_quantity})"
        )
        transaction_model.record_transaction(
            db, facility_id, medicine_id, target_batch_id, user_id,
            transaction_type="delivery_receipt",
            quantity_change=received_quantity,
            previous_quantity=prev_qty,
            new_quantity=new_qty,
            delivery_id=delivery_id,
            notes=audit_note[:500],
            commit=False,
        )

    return target_batch_id


def change_delivery_status(db, delivery_id, new_status, notes=None):
    """Update status of an incoming delivery (scheduled, in_transit, delayed, cancelled)."""
    with transaction(db):
        delivery = delivery_model.get_delivery(db, delivery_id)
        if delivery is None:
            raise DeliveryError("Delivery not found.")
        if delivery["status"] == "delivered":
            raise DeliveryError("Delivered shipments cannot change status.")
        if delivery["status"] == "cancelled":
            raise DeliveryError("Cancelled deliveries cannot change status.")

        updated = delivery_model.update_status(
            db, delivery_id, new_status, notes=notes, commit=False
        )
        if updated != 1:
            raise DeliveryError("Delivery status could not be updated.")
