"""Reporting views and permission-checked CSV exports."""

from flask import Blueprint, Response, abort, render_template, request

from database.db import get_db
from routes.inventory import resolve_facility_scope
from services.access_control import login_required
from services.reports_service import REPORT_META, build_report_data, export_report_csv

bp = Blueprint("reports", __name__, url_prefix="/reports")


@bp.route("/")
@login_required
def index():
    db = get_db()
    facility_id, facilities = resolve_facility_scope(db)
    report_type = request.args.get("type", "inventory_summary").strip()
    if report_type not in REPORT_META:
        abort(400, description="Unknown report type.")

    report = build_report_data(db, report_type, facility_id=facility_id)
    return render_template(
        "reports.html",
        report=report,
        report_meta=REPORT_META,
        facilities=facilities,
        selected_facility_id=facility_id,
    )


@bp.route("/export/<report_type>.csv")
@login_required
def export_csv(report_type):
    if report_type not in REPORT_META:
        abort(404)
    db = get_db()
    facility_id, _ = resolve_facility_scope(db)
    csv_body = export_report_csv(db, report_type, facility_id=facility_id)
    filename = f"bhesaj-{report_type}.csv"
    return Response(
        csv_body,
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
