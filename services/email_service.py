"""Transactional email dispatch helper with fail-safe local outbox logging."""

from datetime import datetime
from email.message import EmailMessage
import logging
import smtplib

from flask import current_app, has_app_context

from config import Config

logger = logging.getLogger("bhesaj.email")


def _cfg(key, default=None):
    if has_app_context() and key in current_app.config:
        return current_app.config[key]
    return getattr(Config, key, default)


def send_email(db, recipient_email, subject, body, related_type=None, related_id=None):
    """Send an email via configured SMTP or record cleanly in email_outbox if SMTP is unset."""
    recipient = (recipient_email or "").strip()
    clean_subject = (subject or "BHESAJ Notification").strip()[:200]
    clean_body = (body or "").strip()

    smtp_host = (_cfg("SMTP_HOST", "") or "").strip()
    smtp_port = int(_cfg("SMTP_PORT", 587) or 587)
    smtp_user = (_cfg("SMTP_USER", "") or "").strip()
    smtp_password = _cfg("SMTP_PASSWORD", "") or ""
    smtp_from = (_cfg("SMTP_FROM", "noreply@bhesaj.goa.in") or "noreply@bhesaj.goa.in").strip()
    smtp_use_tls = bool(_cfg("SMTP_USE_TLS", True))
    is_testing = bool(_cfg("TESTING", False))

    delivery_status = "logged_local"
    error_detail = None

    if smtp_host and recipient and not is_testing:
        msg = EmailMessage()
        msg["Subject"] = clean_subject
        msg["From"] = smtp_from
        msg["To"] = recipient
        msg.set_content(clean_body)
        try:
            with smtplib.SMTP(smtp_host, smtp_port, timeout=8) as server:
                if smtp_use_tls:
                    server.starttls()
                if smtp_user:
                    server.login(smtp_user, smtp_password)
                server.send_message(msg)
            delivery_status = "sent"
        except (OSError, smtplib.SMTPException) as exc:
            logger.warning("SMTP dispatch failed for %s: %s", recipient, exc)
            delivery_status = "failed"
            error_detail = str(exc)[:300]

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cur = db.execute(
        """
        INSERT INTO email_outbox (
            recipient_email, subject, body, delivery_status,
            error_detail, related_type, related_id, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            recipient or "admin@bhesaj.goa.in",
            clean_subject,
            clean_body,
            delivery_status,
            error_detail,
            related_type,
            related_id,
            now_str,
        ),
    )
    db.commit()
    return {
        "id": cur.lastrowid,
        "recipient_email": recipient or "admin@bhesaj.goa.in",
        "subject": clean_subject,
        "delivery_status": delivery_status,
        "error_detail": error_detail,
        "created_at": now_str,
    }
