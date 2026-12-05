"""Dashboard page."""

from flask import Blueprint, g, render_template

from database.db import get_db
from services.access_control import login_required
from services.dashboard_service import get_dashboard_data

bp = Blueprint("dashboard", __name__)


@bp.route("/dashboard")
@login_required
def index():
    data = get_dashboard_data(get_db(), g.user)
    return render_template("dashboard.html", data=data)
