"""Agent inventory: the properties a dealer can sell or rent (private by default)."""
from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user
from sqlalchemy import or_
from sqlalchemy.exc import SQLAlchemyError

import matching
import uploads
from decorators import role_required
from extensions import db
from forms import InventoryForm
from models import (INVENTORY_LABELS, INVENTORY_STATUSES, InventoryImage, InventoryItem, Property,
                    PropertyImage, to_sqft)
from utils import get_profile

bp = Blueprint("inventory", __name__, url_prefix="/agent/inventory")


def _own(item_id):
    item = db.get_or_404(InventoryItem, item_id)
    if item.agent_id != current_user.id:
        abort(404)                                   # never reveal another dealer's data
    return item


def _new_files():
    return [f for f in request.files.getlist("images") if f and f.filename]


def _apply(item, form):
    item.title = form.title.data.strip()
    item.purpose, item.property_type = form.purpose.data, form.property_type.data
    item.city, item.area = form.city.data, form.area.data.strip()
    item.address = (form.address.data or "").strip()
    item.size_value, item.size_unit = form.size_value.data, form.size_unit.data
    item.size_sqft = to_sqft(form.size_value.data, form.size_unit.data)
    is_plot = form.property_type.data == "plot"
    item.bedrooms = 0 if is_plot else (form.bedrooms.data or 0)
    item.bathrooms = 0 if is_plot else (form.bathrooms.data or 0)
    item.asking_price, item.min_price = form.asking_price.data, form.min_price.data
    item.owner_name, item.owner_phone = form.owner_name.data.strip(), form.owner_phone.data.strip()
    item.commission_pct = (form.commission_pct.data if form.commission_pct.data is not None
                           else get_profile(current_user).default_commission)
    item.mandate = form.mandate.data
    item.description = (form.description.data or "").strip()
    item.notes = (form.notes.data or "").strip()


def _form_page(form, item=None, status=200):
    return render_template("agent/inventory_form.html", form=form, item=item,
                           max_images=current_app.config["MAX_IMAGES_PER_AD"]), status


@bp.route("/")
@role_required("agent")
def index():
    status = request.args.get("status", "available")
    q = request.args.get("q", "").strip()[:100]
    base = InventoryItem.query.filter_by(agent_id=current_user.id)
    counts = {s: base.filter_by(status=s).count() for s in INVENTORY_STATUSES}
    counts["all"] = sum(counts.values())
    query = base
    if status in INVENTORY_STATUSES:
        query = query.filter_by(status=status)
    else:
        status = "all"
    if q:
        query = query.filter(or_(InventoryItem.title.contains(q, autoescape=True),
                                 InventoryItem.area.contains(q, autoescape=True),
                                 InventoryItem.owner_name.contains(q, autoescape=True)))
    items = query.order_by(InventoryItem.updated_at.desc()).all()
    return render_template("agent/inventory_list.html", items=items, status=status, q=q, counts=counts,
                           labels=INVENTORY_LABELS, statuses=INVENTORY_STATUSES)


@bp.route("/new", methods=["GET", "POST"])
@role_required("agent")
def new():
    form = InventoryForm()
    if request.method == "GET":
        form.commission_pct.data = get_profile(current_user).default_commission
        return _form_page(form)
    if not form.validate_on_submit():
        return _form_page(form, status=400)
    files, limit = _new_files(), current_app.config["MAX_IMAGES_PER_AD"]
    if len(files) > limit:
        flash(f"You can upload up to {limit} photos.", "danger")
        return _form_page(form, status=400)
    try:
        saved = uploads.save_images(files)
    except uploads.UploadError as exc:
        flash(str(exc), "danger")
        return _form_page(form, status=400)
    item = InventoryItem(agent_id=current_user.id)
    _apply(item, form)
    item.images = [InventoryImage(filename=n, sort_order=i) for i, n in enumerate(saved)]
    try:
        db.session.add(item)
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        uploads.delete_images(saved)
        current_app.logger.exception("Could not save inventory item")
        flash("Could not save the property. Please try again.", "danger")
        return _form_page(form, status=500)
    flash("Property added to your inventory.", "success")
    return redirect(url_for("inventory.detail", item_id=item.id))


@bp.route("/<int:item_id>")
@role_required("agent")
def detail(item_id):
    item = _own(item_id)
    return render_template("agent/inventory_detail.html", item=item, statuses=INVENTORY_STATUSES,
                           labels=INVENTORY_LABELS, suited=matching.clients_for_item(item, current_user.id))


@bp.route("/<int:item_id>/edit", methods=["GET", "POST"])
@role_required("agent")
def edit(item_id):
    item = _own(item_id)
    form = InventoryForm(obj=item)
    if request.method == "GET" or not form.validate_on_submit():
        return _form_page(form, item, 400 if request.method == "POST" else 200)
    remove_ids = set(request.form.getlist("remove_images", type=int))
    removed = [i for i in item.images if i.id in remove_ids]
    files, limit = _new_files(), current_app.config["MAX_IMAGES_PER_AD"]
    if len(item.images) - len(removed) + len(files) > limit:
        flash(f"An item can have up to {limit} photos.", "danger")
        return _form_page(form, item, 400)
    try:
        saved = uploads.save_images(files)
    except uploads.UploadError as exc:
        flash(str(exc), "danger")
        return _form_page(form, item, 400)
    removed_files = [i.filename for i in removed]
    try:
        for img in removed:
            db.session.delete(img)
        start = max([i.sort_order for i in item.images] + [-1]) + 1
        for n, name in enumerate(saved):
            item.images.append(InventoryImage(filename=name, sort_order=start + n))
        _apply(item, form)
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        uploads.delete_images(saved)
        current_app.logger.exception("Could not update inventory item")
        flash("Could not save changes. Please try again.", "danger")
        return _form_page(form, item, 500)
    uploads.delete_images(removed_files)
    flash("Property updated.", "success")
    return redirect(url_for("inventory.detail", item_id=item.id))


@bp.route("/<int:item_id>/status", methods=["POST"])
@role_required("agent")
def set_status(item_id):
    item = _own(item_id)
    status = request.form.get("status")
    if status not in INVENTORY_STATUSES:
        abort(400)
    item.status = status
    if status == "sold" and item.public_ad and item.public_ad.status == "approved":
        item.public_ad.status = "sold"               # keep the public ad honest
    db.session.commit()
    flash(f"Marked as {INVENTORY_LABELS[status].lower()}.", "success")
    return redirect(url_for("inventory.detail", item_id=item.id))


@bp.route("/<int:item_id>/publish", methods=["POST"])
@role_required("agent")
def publish(item_id):
    """One click: copy the public details into a normal ad (owner details never leave the Agent Desk)."""
    item = _own(item_id)
    back = redirect(url_for("inventory.detail", item_id=item.id))
    if item.public_ad:
        flash("This property already has a public ad. Manage it in My Ads.", "info")
        return back
    phone = (get_profile(current_user).whatsapp or current_user.phone or "").strip()
    problems = []
    if item.status != "available":
        problems.append("only Available properties can be published")
    if len(item.description or "") < 20:
        problems.append("add a public description of at least 20 characters")
    if not item.images:
        problems.append("add at least one photo")
    if not phone:
        problems.append("add a WhatsApp/phone number in your agent profile")
    if problems:
        flash("Before publishing: " + "; ".join(problems) + ".", "danger")
        return back
    try:
        names = uploads.copy_images([i.filename for i in item.images])
    except uploads.UploadError as exc:
        flash(str(exc), "danger")
        return back
    ad = Property(owner_id=current_user.id, status="pending", title=item.title, purpose=item.purpose,
                  property_type=item.property_type, city=item.city, area=item.area, address=item.address,
                  price=item.asking_price, size_value=item.size_value, size_unit=item.size_unit,
                  size_sqft=item.size_sqft, bedrooms=item.bedrooms, bathrooms=item.bathrooms,
                  description=item.description, contact_phone=phone)
    ad.images = [PropertyImage(filename=n, sort_order=i) for i, n in enumerate(names)]
    try:
        db.session.add(ad)
        db.session.flush()
        item.public_ad_id = ad.id
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        uploads.delete_images(names)
        current_app.logger.exception("Could not publish inventory item")
        flash("Could not publish. Please try again.", "danger")
        return back
    flash("Public ad created. It will go live after admin approval.", "success")
    return back


@bp.route("/<int:item_id>/delete", methods=["POST"])
@role_required("agent")
def delete(item_id):
    item = _own(item_id)
    names = [i.filename for i in item.images]
    db.session.delete(item)
    db.session.commit()
    uploads.delete_images(names)
    flash("Property removed from your inventory.", "success")
    return redirect(url_for("inventory.index"))
