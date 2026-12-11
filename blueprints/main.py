"""Landing page, dashboard and profile."""
from flask import Blueprint, flash, redirect, render_template, url_for
from flask_login import current_user, login_required

from extensions import db
from forms import PasswordForm, ProfileForm
from sqlalchemy import func

from models import CITIES, PROPERTY_TYPES, STATUSES, Favourite, Inquiry, Property, Report, User
from utils import favourite_ids

bp = Blueprint("main", __name__)


@bp.route("/")
def index():
    live = Property.query.filter_by(status="approved")
    latest = live.order_by(Property.created_at.desc(), Property.id.desc()).limit(6).all()
    city_counts = (db.session.query(Property.city, func.count(Property.id))
                   .filter(Property.status == "approved").group_by(Property.city)
                   .order_by(func.count(Property.id).desc()).limit(8).all())
    return render_template("main/index.html", latest=latest, city_counts=city_counts,
                           total_live=live.count(), cities=CITIES, types=PROPERTY_TYPES,
                           fav_ids=favourite_ids())


@bp.route("/dashboard")
@login_required
def dashboard():
    if current_user.is_agent:                      # dealers live in the Agent Desk
        return redirect(url_for("agent.desk"))
    stats = ad_counts = None
    saved = Favourite.query.filter_by(user_id=current_user.id).count()
    sent = Inquiry.query.filter_by(sender_id=current_user.id).count()
    if current_user.is_admin:  # real numbers from the database
        stats = {"users": User.query.count(),
                 "buyers": User.query.filter_by(role="buyer").count(),
                 "sellers": User.query.filter(User.role.in_(["seller", "agent"])).count(),
                 "blocked": User.query.filter_by(is_blocked=True).count(),
                 "pending_ads": Property.query.filter_by(status="pending").count(),
                 "open_reports": Report.query.filter_by(status="open").count()}
    elif current_user.is_seller:
        ad_counts = {s: Property.query.filter_by(owner_id=current_user.id, status=s).count()
                     for s in STATUSES}
    return render_template("main/dashboard.html", stats=stats, ad_counts=ad_counts, saved=saved, sent=sent)


@bp.route("/profile")
@login_required
def profile():
    return render_template("main/profile.html",
                           profile_form=ProfileForm(obj=current_user), password_form=PasswordForm())


@bp.route("/profile", methods=["POST"])
@login_required
def update_profile():
    form = ProfileForm()
    if form.validate_on_submit():
        current_user.name = form.name.data.strip()
        current_user.phone = (form.phone.data or "").strip()
        db.session.commit()
        flash("Profile updated.", "success")
        return redirect(url_for("main.profile"))
    return render_template("main/profile.html", profile_form=form, password_form=PasswordForm()), 400


@bp.route("/profile/password", methods=["POST"])
@login_required
def change_password():
    form = PasswordForm()
    if form.validate_on_submit():
        if not current_user.check_password(form.current.data):
            flash("Your current password is incorrect.", "danger")
        else:
            current_user.set_password(form.new.data)
            db.session.commit()
            flash("Password changed.", "success")
            return redirect(url_for("main.profile"))
    return render_template("main/profile.html", profile_form=ProfileForm(obj=current_user),
                           password_form=form), 400
