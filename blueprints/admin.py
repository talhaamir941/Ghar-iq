"""Admin area (users list, block/unblock). Ad moderation comes in a later step."""
from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user

from decorators import role_required
from extensions import db
from models import User

bp = Blueprint("admin", __name__, url_prefix="/admin")


@bp.route("/users")
@role_required("admin")
def users():
    q = request.args.get("q", "").strip()[:100]
    query = User.query
    if q:
        query = query.filter(User.name.contains(q, autoescape=True) | User.email.contains(q, autoescape=True))
    return render_template("admin/users.html", users=query.order_by(User.created_at.desc()).all(), q=q)


@bp.route("/users/<int:user_id>/toggle-block", methods=["POST"])
@role_required("admin")
def toggle_block(user_id):
    user = db.get_or_404(User, user_id)
    if user.id == current_user.id:
        flash("You cannot block your own account.", "danger")
    elif user.is_admin:
        flash("Admin accounts cannot be blocked here.", "danger")
    else:
        user.is_blocked = not user.is_blocked
        db.session.commit()
        flash(f"{user.name} has been {'blocked' if user.is_blocked else 'unblocked'}.", "success")
    return redirect(url_for("admin.users"))


# ---------------------------------------------------------------- ad approvals
from models import Property, STATUSES  # noqa: E402


@bp.route("/ads")
@role_required("admin")
def ads():
    status = request.args.get("status", "pending")
    if status not in STATUSES:
        status = "pending"
    items = Property.query.filter_by(status=status).order_by(Property.created_at.desc()).all()
    counts = {s: Property.query.filter_by(status=s).count() for s in STATUSES}
    return render_template("admin/ads.html", ads=items, status=status, counts=counts, statuses=STATUSES)


@bp.route("/ads/<int:ad_id>/approve", methods=["POST"])
@role_required("admin")
def approve_ad(ad_id):
    prop = db.get_or_404(Property, ad_id)
    if prop.status == "sold":
        flash("Sold ads can't be changed.", "danger")
    else:
        prop.status, prop.rejection_reason = "approved", ""
        db.session.commit()
        flash("Ad approved and now live.", "success")
    return redirect(url_for("admin.ads", status="pending"))


@bp.route("/ads/<int:ad_id>/reject", methods=["POST"])
@role_required("admin")
def reject_ad(ad_id):
    prop = db.get_or_404(Property, ad_id)
    reason = request.form.get("reason", "").strip()[:255]
    if prop.status == "sold":
        flash("Sold ads can't be changed.", "danger")
    elif len(reason) < 5:
        flash("Please give the seller a reason (at least 5 characters).", "danger")
    else:
        prop.status, prop.rejection_reason = "rejected", reason
        db.session.commit()
        flash("Ad rejected. The seller can see your reason.", "success")
    return redirect(url_for("admin.ads", status="pending"))


# ---------------------------------------------------------------- reported ads
from models import REPORT_STATUSES, Report  # noqa: E402


@bp.route("/reports")
@role_required("admin")
def reports():
    status = request.args.get("status", "open")
    if status not in REPORT_STATUSES:
        status = "open"
    items = Report.query.filter_by(status=status).order_by(Report.created_at.desc()).all()
    counts = {s: Report.query.filter_by(status=s).count() for s in REPORT_STATUSES}
    return render_template("admin/reports.html", items=items, status=status, counts=counts,
                           statuses=REPORT_STATUSES)


@bp.route("/reports/<int:report_id>/dismiss", methods=["POST"])
@role_required("admin")
def dismiss_report(report_id):
    report = db.get_or_404(Report, report_id)
    report.status = "dismissed"
    db.session.commit()
    flash("Report dismissed. The ad stays live.", "success")
    return redirect(url_for("admin.reports"))


@bp.route("/reports/<int:report_id>/takedown", methods=["POST"])
@role_required("admin")
def takedown(report_id):
    report = db.get_or_404(Report, report_id)
    prop = report.ad
    if prop.status != "sold":
        prop.status = "rejected"
        prop.rejection_reason = f"Removed after a user report: {report.reason_label}"[:255]
    for other in Report.query.filter_by(property_id=prop.id, status="open"):
        other.status = "resolved"                   # every open report on this ad is now handled
    db.session.commit()
    flash("Ad taken down. The seller can see the reason and can edit and resubmit.", "success")
    return redirect(url_for("admin.reports"))
