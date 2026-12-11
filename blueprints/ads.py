"""Seller area: post, edit, delete and manage property ads."""
from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user
from sqlalchemy.exc import SQLAlchemyError

import uploads
from decorators import role_required
from extensions import db
from forms import PropertyForm
from models import Property, PropertyImage, to_sqft

bp = Blueprint("ads", __name__, url_prefix="/ads")


def _own_ad_or_404(ad_id):
    prop = db.get_or_404(Property, ad_id)
    if prop.owner_id != current_user.id:
        abort(404)                                # don't reveal other sellers' ads
    return prop


def _new_files():
    return [f for f in request.files.getlist("images") if f and f.filename]


def _apply(prop, form):
    """Copy validated form data onto the property."""
    prop.title = form.title.data.strip()
    prop.purpose = form.purpose.data
    prop.property_type = form.property_type.data
    prop.city = form.city.data
    prop.area = form.area.data.strip()
    prop.address = (form.address.data or "").strip()
    prop.price = form.price.data
    prop.size_value = form.size_value.data
    prop.size_unit = form.size_unit.data
    prop.size_sqft = to_sqft(form.size_value.data, form.size_unit.data)
    is_plot = form.property_type.data == "plot"
    prop.bedrooms = 0 if is_plot else (form.bedrooms.data or 0)
    prop.bathrooms = 0 if is_plot else (form.bathrooms.data or 0)
    prop.description = form.description.data.strip()
    prop.contact_phone = form.contact_phone.data.strip()


def _form_page(form, prop=None, status=200):
    return render_template("ads/form.html", form=form, prop=prop,
                           max_images=current_app.config["MAX_IMAGES_PER_AD"]), status


@bp.route("/")
@role_required("seller", "agent")
def my_ads():
    ads = Property.query.filter_by(owner_id=current_user.id).order_by(Property.created_at.desc()).all()
    return render_template("ads/my_ads.html", ads=ads)


@bp.route("/new", methods=["GET", "POST"])
@role_required("seller", "agent")
def new_ad():
    form = PropertyForm()
    if request.method == "GET":
        form.contact_phone.data = current_user.phone
        return _form_page(form)
    if not form.validate_on_submit():
        return _form_page(form, status=400)

    files, limit = _new_files(), current_app.config["MAX_IMAGES_PER_AD"]
    if not files:
        flash("Please add at least one photo.", "danger")
        return _form_page(form, status=400)
    if len(files) > limit:
        flash(f"You can upload up to {limit} photos.", "danger")
        return _form_page(form, status=400)
    try:
        saved = uploads.save_images(files)
    except uploads.UploadError as exc:
        flash(str(exc), "danger")
        return _form_page(form, status=400)

    prop = Property(owner_id=current_user.id, status="pending")
    _apply(prop, form)
    prop.images = [PropertyImage(filename=n, sort_order=i) for i, n in enumerate(saved)]
    try:
        db.session.add(prop)
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        uploads.delete_images(saved)
        current_app.logger.exception("Could not save ad")
        flash("Could not save your ad. Please try again.", "danger")
        return _form_page(form, status=500)
    flash("Your ad was submitted. It will appear once an admin approves it.", "success")
    return redirect(url_for("ads.my_ads"))


@bp.route("/<int:ad_id>/edit", methods=["GET", "POST"])
@role_required("seller", "agent")
def edit_ad(ad_id):
    prop = _own_ad_or_404(ad_id)
    if prop.status == "sold":
        flash("Sold ads can't be edited.", "danger")
        return redirect(url_for("ads.my_ads"))
    form = PropertyForm(obj=prop)
    if request.method == "GET" or not form.validate_on_submit():
        return _form_page(form, prop, 400 if request.method == "POST" else 200)

    remove_ids = set(request.form.getlist("remove_images", type=int))
    removed = [i for i in prop.images if i.id in remove_ids]
    keep_count = len(prop.images) - len(removed)
    files, limit = _new_files(), current_app.config["MAX_IMAGES_PER_AD"]
    if keep_count + len(files) < 1:
        flash("An ad needs at least one photo.", "danger")
        return _form_page(form, prop, 400)
    if keep_count + len(files) > limit:
        flash(f"An ad can have up to {limit} photos.", "danger")
        return _form_page(form, prop, 400)
    try:
        saved = uploads.save_images(files)
    except uploads.UploadError as exc:
        flash(str(exc), "danger")
        return _form_page(form, prop, 400)

    removed_files = [i.filename for i in removed]
    try:
        for img in removed:
            db.session.delete(img)
        start = max([i.sort_order for i in prop.images] + [-1]) + 1
        for n, name in enumerate(saved):
            prop.images.append(PropertyImage(filename=name, sort_order=start + n))
        _apply(prop, form)
        prop.status, prop.rejection_reason = "pending", ""     # edited ads are re-checked
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        uploads.delete_images(saved)
        current_app.logger.exception("Could not update ad")
        flash("Could not update your ad. Please try again.", "danger")
        return _form_page(form, prop, 500)
    uploads.delete_images(removed_files)
    flash("Ad updated and sent for approval again.", "success")
    return redirect(url_for("ads.my_ads"))


@bp.route("/<int:ad_id>/sold", methods=["POST"])
@role_required("seller", "agent")
def mark_sold(ad_id):
    prop = _own_ad_or_404(ad_id)
    if prop.status != "approved":
        flash("Only live (approved) ads can be marked as sold.", "danger")
    else:
        prop.status = "sold"
        db.session.commit()
        flash("Ad marked as sold.", "success")
    return redirect(url_for("ads.my_ads"))


@bp.route("/<int:ad_id>/delete", methods=["POST"])
@role_required("seller", "agent")
def delete_ad(ad_id):
    prop = _own_ad_or_404(ad_id)
    names = [i.filename for i in prop.images]
    try:
        db.session.delete(prop)
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Could not delete ad")
        flash("Could not delete the ad. Please try again.", "danger")
        return redirect(url_for("ads.my_ads"))
    uploads.delete_images(names)
    flash("Ad deleted.", "success")
    return redirect(url_for("ads.my_ads"))
