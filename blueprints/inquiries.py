"""Buyer-to-seller messages: send, seller inbox, buyer's sent list."""
from datetime import datetime, timedelta, timezone

from flask import Blueprint, abort, flash, redirect, render_template, url_for
from flask_login import current_user, login_required

from decorators import role_required
from extensions import db
from forms import InquiryForm
from models import Inquiry, Property

bp = Blueprint("inquiries", __name__)


@bp.route("/inquiries/send/<int:ad_id>", methods=["POST"])
@login_required
def send(ad_id):
    prop = db.get_or_404(Property, ad_id)
    if prop.status != "approved" or prop.owner_id == current_user.id:
        abort(404)
    back = redirect(url_for("listings.detail", ad_id=ad_id))
    form = InquiryForm()
    if not form.validate_on_submit():
        flash("Please write a message of 10 to 1000 characters.", "danger")
        return back
    since = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=1)
    if Inquiry.query.filter(Inquiry.sender_id == current_user.id, Inquiry.property_id == ad_id,
                            Inquiry.created_at >= since).first():
        flash("You already messaged this seller about this ad in the last hour.", "danger")
        return back
    db.session.add(Inquiry(property_id=ad_id, sender_id=current_user.id, message=form.message.data.strip()))
    db.session.commit()
    flash("Your message was sent to the seller.", "success")
    return back


@bp.route("/inbox")
@role_required("seller", "agent")
def inbox():
    items = (Inquiry.query.join(Property).filter(Property.owner_id == current_user.id)
             .order_by(Inquiry.created_at.desc()).all())
    return render_template("inquiries/inbox.html", items=items)


def _own_inquiry_or_404(inquiry_id):
    inquiry = db.get_or_404(Inquiry, inquiry_id)
    if inquiry.ad.owner_id != current_user.id:
        abort(404)
    return inquiry


@bp.route("/inbox/<int:inquiry_id>/toggle-read", methods=["POST"])
@role_required("seller", "agent")
def toggle_read(inquiry_id):
    inquiry = _own_inquiry_or_404(inquiry_id)
    inquiry.is_read = not inquiry.is_read
    db.session.commit()
    return redirect(url_for("inquiries.inbox"))


@bp.route("/inbox/mark-all-read", methods=["POST"])
@role_required("seller", "agent")
def mark_all_read():
    ids = [i.id for i in Inquiry.query.join(Property)
           .filter(Property.owner_id == current_user.id, Inquiry.is_read.is_(False))]
    if ids:
        Inquiry.query.filter(Inquiry.id.in_(ids)).update({"is_read": True}, synchronize_session=False)
        db.session.commit()
    flash("All messages marked as read.", "success")
    return redirect(url_for("inquiries.inbox"))


@bp.route("/my-inquiries")
@login_required
def mine():
    items = Inquiry.query.filter_by(sender_id=current_user.id).order_by(Inquiry.created_at.desc()).all()
    return render_template("inquiries/mine.html", items=items)
