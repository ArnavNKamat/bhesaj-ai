"""Login, logout and the home redirect."""

from flask import (Blueprint, flash, g, redirect, render_template, request, session,
                   url_for)

from database.db import get_db
from models import preferences as preferences_model
from services import auth_service
from services.access_control import login_required
from services.security import is_safe_redirect_target
from services.validation import validate_login

bp = Blueprint("auth", __name__)


@bp.route("/")
def home():
    """Send visitors to the dashboard (which sends anonymous users on to login)."""
    return redirect(url_for("dashboard.index"))


@bp.route("/login", methods=["GET", "POST"])
def login():
    if g.user is not None:
        return redirect(url_for("dashboard.index"))

    next_url = request.values.get("next", "")
    if not is_safe_redirect_target(next_url):
        next_url = ""

    if request.method == "POST":
        clean, errors = validate_login(request.form)
        if errors:
            return render_template("login.html", errors=errors, username=clean["username"],
                                   next_url=next_url), 400

        user = auth_service.authenticate(get_db(), clean["username"], clean["password"])
        if user is None:
            # One generic message: never reveal which part was wrong.
            flash("Incorrect username or password.", "error")
            return render_template("login.html", errors={}, username=clean["username"],
                                   next_url=next_url), 401

        session.clear()  # drop any old session data (prevents session fixation)
        session["user_id"] = user["id"]
        session.permanent = True
        prefs = preferences_model.get_user_preferences(get_db(), user["id"])
        landing_endpoint = preferences_model.VALID_LANDINGS.get(
            prefs["default_landing"], ("Overview", "dashboard.index")
        )[1]
        return redirect(next_url or url_for(landing_endpoint))

    return render_template("login.html", errors={}, username="", next_url=next_url)


@bp.route("/logout", methods=["POST"])
@login_required
def logout():
    session.clear()
    flash("You have been signed out.", "success")
    return redirect(url_for("auth.login"))
