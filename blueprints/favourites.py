"""Save and unsave ads."""
from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from extensions import db
from models import Favourite, Property
from utils import safe_next

bp = Blueprint("favourites", __name__, url_prefix="/favourites")


@bp.route("/")
@login_required
def index():
    ads = (Property.query.join(Favourite, Favourite.property_id == Property.id)
           .filter(Favourite.user_id == current_user.id, Property.status == "approved")
           .order_by(Favourite.created_at.desc()).all())
    return render_template("favourites/index.html", ads=ads)


@bp.route("/<int:ad_id>/toggle", methods=["POST"])
@login_required
def toggle(ad_id):
    prop = db.get_or_404(Property, ad_id)
    fallback = url_for("listings.detail", ad_id=ad_id)
    existing = Favourite.query.filter_by(user_id=current_user.id, property_id=ad_id).first()
    if existing:
        db.session.delete(existing)
        db.session.commit()
        flash("Removed from your favourites.", "info")
    elif prop.status != "approved":
        abort(404)
    elif prop.owner_id == current_user.id:
        flash("You can't save your own ad.", "danger")
    else:
        db.session.add(Favourite(user_id=current_user.id, property_id=ad_id))
        db.session.commit()
        flash("Saved to your favourites.", "success")
    return redirect(safe_next(request.form.get("next"), fallback))
