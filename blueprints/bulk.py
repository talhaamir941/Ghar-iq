"""Bulk import for dealers: upload Excel/CSV (+ optional photo ZIP), preview, then confirm."""
import os
import shutil
import zipfile
from datetime import datetime, timedelta, timezone

from flask import (Blueprint, Response, abort, current_app, flash, redirect, render_template, request,
                   send_file, url_for)
from flask_login import current_user
from sqlalchemy.exc import SQLAlchemyError

import importer
import uploads
from decorators import role_required
from extensions import db
from models import (CITIES, SIZE_UNITS, Client, ImportBatch, InventoryImage, InventoryItem, Requirement)
from utils import get_profile, phone_digits_of

bp = Blueprint("bulk", __name__, url_prefix="/agent/import")
KINDS = ("inventory", "clients")
MAX_PREVIEW_ROWS = 200


def _folder(batch_id):
    return os.path.join(current_app.config["IMPORT_FOLDER"], str(batch_id))


def _remove_files(batch_id):
    shutil.rmtree(_folder(batch_id), ignore_errors=True)


def _own_batch(batch_id):
    batch = db.get_or_404(ImportBatch, batch_id)
    if batch.agent_id != current_user.id:
        abort(404)
    return batch


def _paths(batch):
    folder = _folder(batch.id)
    data = next((os.path.join(folder, n) for n in ("data.xlsx", "data.csv") if os.path.exists(os.path.join(folder, n))), None)
    photos = os.path.join(folder, "photos.zip")
    return data, (photos if os.path.exists(photos) else None)


def _defaults(batch):
    return {"city": batch.default_city or "", "purpose": batch.default_purpose or "sale",
            "unit": batch.default_unit or "marla",
            "commission": get_profile(current_user).default_commission}


def _analyse(batch):
    data_path, zip_path = _paths(batch)
    if not data_path:
        return None
    ext = os.path.splitext(data_path)[1]
    defaults = _defaults(batch)
    if batch.kind == "inventory":
        existing = {importer.inventory_key(i) for i in InventoryItem.query.filter_by(agent_id=current_user.id)}
        return importer.analyse_inventory(data_path, ext, defaults, existing, zip_path)
    phones = {phone_digits_of(c.phone) for c in Client.query.filter_by(agent_id=current_user.id)}
    return importer.analyse_clients(data_path, ext, defaults, phones)


def _size_mb(storage):
    storage.stream.seek(0, os.SEEK_END)
    size = storage.stream.tell()
    storage.stream.seek(0)
    return size / (1024 * 1024)


def _expire_old_previews():
    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=24)
    for old in ImportBatch.query.filter(ImportBatch.agent_id == current_user.id, ImportBatch.status == "previewed",
                                        ImportBatch.created_at < cutoff):
        old.status = "discarded"
        _remove_files(old.id)
    db.session.commit()


@bp.route("/")
@role_required("agent")
def index():
    _expire_old_previews()
    batches = (ImportBatch.query.filter_by(agent_id=current_user.id)
               .order_by(ImportBatch.created_at.desc()).limit(10).all())
    return render_template("agent/import_home.html", batches=batches, cities=CITIES, units=SIZE_UNITS,
                           max_rows=current_app.config["MAX_IMPORT_ROWS"],
                           max_file=current_app.config["IMPORT_MAX_FILE_MB"],
                           max_zip=current_app.config["IMPORT_MAX_ZIP_MB"])


@bp.route("/template/<kind>.xlsx")
@role_required("agent")
def template(kind):
    if kind not in KINDS:
        abort(404)
    return send_file(importer.build_template(kind), as_attachment=True,
                     download_name=f"ghariq-{kind}-template.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@bp.route("/<kind>/preview", methods=["POST"])
@role_required("agent")
def preview(kind):
    if kind not in KINDS:
        abort(404)
    back = redirect(url_for("bulk.index"))
    cfg = current_app.config
    upload = request.files.get("file")
    if not upload or not upload.filename:
        flash("Please choose an Excel (.xlsx) or CSV file.", "danger")
        return back
    ext = os.path.splitext(upload.filename)[1].lower()
    if ext not in (".xlsx", ".csv"):
        flash("Only .xlsx and .csv files are accepted. In Excel use File > Save As > Excel Workbook.", "danger")
        return back
    if _size_mb(upload) > cfg["IMPORT_MAX_FILE_MB"]:
        flash(f"The file is larger than {cfg['IMPORT_MAX_FILE_MB']} MB.", "danger")
        return back
    if ext == ".xlsx" and upload.stream.read(2) != b"PK":
        flash("That file is not a real Excel (.xlsx) file.", "danger")
        return back
    upload.stream.seek(0)

    photos = request.files.get("photos") if kind == "inventory" else None
    has_zip = bool(photos and photos.filename)
    if has_zip:
        if not photos.filename.lower().endswith(".zip") or not zipfile.is_zipfile(photos.stream):
            flash("The photos must be a .zip file.", "danger")
            return back
        photos.stream.seek(0)
        if _size_mb(photos) > cfg["IMPORT_MAX_ZIP_MB"]:
            flash(f"The photo ZIP is larger than {cfg['IMPORT_MAX_ZIP_MB']} MB. Split it into smaller imports.", "danger")
            return back

    get_profile(current_user)                       # creates the profile now, so it cannot commit a half-made batch later
    city = request.form.get("default_city", "")
    purpose = request.form.get("default_purpose", "sale")
    unit = request.form.get("default_unit", "marla")
    batch = ImportBatch(agent_id=current_user.id, kind=kind, original_name=os.path.basename(upload.filename)[:120],
                        has_photos=has_zip, default_city=city if city in CITIES else "",
                        default_purpose=purpose if purpose in ("sale", "rent") else "sale",
                        default_unit=unit if unit in SIZE_UNITS else "marla")
    db.session.add(batch)
    db.session.flush()
    os.makedirs(_folder(batch.id), exist_ok=True)
    upload.save(os.path.join(_folder(batch.id), "data" + ext))
    if has_zip:
        photos.save(os.path.join(_folder(batch.id), "photos.zip"))
        try:
            importer.check_zip_safety(os.path.join(_folder(batch.id), "photos.zip"))
        except (ValueError, zipfile.BadZipFile) as exc:
            db.session.rollback()
            _remove_files(batch.id)
            flash(f"The photo ZIP was refused: {exc}.", "danger")
            return back
    analysis = _analyse(batch)
    if analysis is None or analysis.file_errors:
        db.session.rollback()
        _remove_files(batch.id)
        for message in (analysis.file_errors if analysis else ["The file could not be read."]):
            flash(message, "danger")
        return back
    batch.total_rows = len(analysis.results)
    db.session.commit()
    return redirect(url_for("bulk.batch", batch_id=batch.id))


@bp.route("/batch/<int:batch_id>")
@role_required("agent")
def batch(batch_id):
    b = _own_batch(batch_id)
    if b.status != "previewed":
        return render_template("agent/import_preview.html", batch=b, analysis=None)
    analysis = _analyse(b)
    if analysis is None or analysis.file_errors:
        b.status = "discarded"
        db.session.commit()
        flash("This import has expired. Please upload the file again.", "info")
        return redirect(url_for("bulk.index"))
    return render_template("agent/import_preview.html", batch=b, analysis=analysis,
                           shown=analysis.results[:MAX_PREVIEW_ROWS])


@bp.route("/batch/<int:batch_id>/discard", methods=["POST"])
@role_required("agent")
def discard(batch_id):
    b = _own_batch(batch_id)
    if b.status == "previewed":
        b.status = "discarded"
        db.session.commit()
        _remove_files(b.id)
        flash("Import cancelled. Nothing was saved.", "info")
    return redirect(url_for("bulk.index"))


@bp.route("/batch/<int:batch_id>/errors.csv")
@role_required("agent")
def errors_csv(batch_id):
    b = _own_batch(batch_id)
    text = importer.problems_csv(_analyse(b)) if b.status == "previewed" and _analyse(b) else b.report_csv
    return Response(text or "No problems", mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename=ghariq-import-{b.id}-problems.csv"})


@bp.route("/batch/<int:batch_id>/confirm", methods=["POST"])
@role_required("agent")
def confirm(batch_id):
    b = _own_batch(batch_id)
    if b.status != "previewed":
        return redirect(url_for("bulk.batch", batch_id=b.id))
    analysis = _analyse(b)
    if analysis is None or analysis.file_errors:
        flash("This import has expired. Please upload the file again.", "info")
        return redirect(url_for("bulk.index"))
    ready = analysis.ready
    saved_files, photo_count = [], 0
    try:
        if b.kind == "inventory":
            photo_count = _import_inventory(b, ready, saved_files)
        else:
            _import_clients(ready)
        b.status, b.imported_rows = "imported", len(ready)
        b.skipped_rows, b.photos_saved = len(analysis.problems), photo_count
        b.report_csv = importer.problems_csv(analysis) if analysis.problems else ""
        db.session.commit()
    except uploads.UploadError as exc:
        db.session.rollback()
        uploads.delete_images(saved_files)
        flash(f"{exc} Nothing was imported. You can confirm again.", "danger")
        return redirect(url_for("bulk.batch", batch_id=b.id))
    except SQLAlchemyError:
        db.session.rollback()
        uploads.delete_images(saved_files)
        current_app.logger.exception("Bulk import failed")
        flash("The import failed and nothing was saved. Please try again.", "danger")
        return redirect(url_for("bulk.batch", batch_id=b.id))
    _remove_files(b.id)
    flash(f"Imported {len(ready)} {'properties' if b.kind == 'inventory' else 'clients'}.", "success")
    return redirect(url_for("bulk.batch", batch_id=b.id))


def _import_inventory(b, ready, saved_files):
    """Create the properties and store their photos. Returns how many photos were saved."""
    _data_path, zip_path = _paths(b)
    zf = zipfile.ZipFile(zip_path) if zip_path else None
    index = importer._zip_index(zip_path) if zip_path else {}
    limit_images = current_app.config["MAX_IMPORT_IMAGES"]
    per_item = current_app.config["MAX_IMAGES_PER_AD"]
    max_bytes = current_app.config["MAX_IMAGE_MB"] * 1024 * 1024
    plan, items = [], []                              # plan = [(result, item, bytes, name)]
    try:
        for res in ready:
            item = InventoryItem(agent_id=current_user.id, **res.data)
            items.append(item)
            sources = [(data, f"embedded.{ext}") for data, ext in res.embedded]
            for name in res.photo_names:
                member = index.get(name.lower())
                if zf and member:
                    if zf.getinfo(member).file_size <= max_bytes:
                        sources.append((zf.read(member), name))
                    else:
                        res.warnings.append(f"Photo '{name}' is larger than {current_app.config['MAX_IMAGE_MB']} MB and was skipped")
            for data, name in sources[:per_item]:
                if len(plan) >= limit_images:
                    res.warnings.append("Photo limit for one import reached; add the remaining photos by editing the property")
                    break
                plan.append((res, item, data, name))
    finally:
        if zf:
            zf.close()
    stored = uploads.save_many([(data, name) for _res, _item, data, name in plan])   # may raise UploadError
    total = 0
    for (res, item, _data, name), (key, error) in zip(plan, stored):
        if key is None:
            res.warnings.append(f"Photo '{name}' skipped: {error}")
            continue
        saved_files.append(key)                      # remembered so a later failure can clean up
        item.images.append(InventoryImage(filename=key, sort_order=len(item.images)))
        total += 1
    db.session.add_all(items)
    return total


def _import_clients(ready):
    for res in ready:
        client = Client(agent_id=current_user.id, **res.data)
        if res.requirement:
            client.requirements.append(Requirement(**res.requirement))
        db.session.add(client)
