"""Cross-site request forgery (CSRF) protection and safe-redirect helper."""

import hmac
import secrets

from flask import abort, current_app, request, session


def get_csrf_token():
    """Return this session's CSRF token, creating it on first use."""
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    return session["csrf_token"]


def check_csrf():
    """Abort with 400 if a state-changing request lacks the correct CSRF token."""
    if not current_app.config.get("CSRF_ENABLED", True):
        return
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return
    expected = session.get("csrf_token", "")
    submitted = request.form.get("csrf_token") or request.headers.get("X-CSRFToken", "")
    if not expected or not isinstance(submitted, str) or not hmac.compare_digest(expected, submitted):
        abort(400, description="Your form expired or was invalid. Please go back and try again.")


def is_safe_redirect_target(target):
    """Allow only local paths (e.g. "/inventory"), never other websites."""
    return bool(target) and target.startswith("/") and not target.startswith("//") \
        and "\\" not in target
