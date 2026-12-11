"""Users report suspicious ads; admins handle them in blueprints/admin.py."""
from flask import Blueprint, abort, flash, redirect, url_for
from flask_login import current_user, login_required

from extensions import db
from forms import ReportForm
from models import Property, Report

bp = Blueprint("reports", __name__, url_prefix="/reports")


@bp.route("/<int:ad_id>", methods=["POST"])
@login_required
def submit(ad_id):
    prop = db.get_or_404(Property, ad_id)
    if prop.status != "approved" or prop.owner_id == current_user.id:
        abort(404)
    back = redirect(url_for("listings.detail", ad_id=ad_id))
    form = ReportForm()
    if not form.validate_on_submit():
        flash("Please choose a reason (details can be up to 500 characters).", "danger")
        return back
    if Report.query.filter_by(property_id=ad_id, reporter_id=current_user.id, status="open").first():
        flash("You have already reported this ad. Our team will review it.", "info")
        return back
    db.session.add(Report(property_id=ad_id, reporter_id=current_user.id, reason=form.reason.data,
                          details=(form.details.data or "").strip()))
    db.session.commit()
    flash("Thank you. The ad was reported and an admin will review it.", "success")
    return back
