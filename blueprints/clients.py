"""Agent clients: contact details, pipeline status, follow-ups, requirements and timeline."""
from datetime import datetime, timezone

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user
from sqlalchemy import or_

from decorators import role_required
from extensions import db
from forms import ClientForm, ClientLogForm, RequirementForm
from models import (ACTIVE_PIPELINE, PIPELINE, PIPELINE_LABELS, Client, ClientActivity, Requirement)
import matching
from utils import today_pk

bp = Blueprint("clients", __name__, url_prefix="/agent/clients")


def _own(client_id):
    client = db.get_or_404(Client, client_id)
    if client.agent_id != current_user.id:
        abort(404)
    return client


def _own_req(client, req_id):
    req = db.get_or_404(Requirement, req_id)
    if req.client_id != client.id:
        abort(404)
    return req


def _touch(client):
    client.updated_at = datetime.now(timezone.utc)


@bp.route("/")
@role_required("agent")
def index():
    status = request.args.get("status", "active")
    q = request.args.get("q", "").strip()[:100]
    base = Client.query.filter_by(agent_id=current_user.id)
    counts = {key: base.filter_by(status=key).count() for key, _ in PIPELINE}
    counts["active"] = sum(counts[k] for k in ACTIVE_PIPELINE)
    counts["all"] = sum(counts[k] for k, _ in PIPELINE)
    query = base
    if status == "active":
        query = query.filter(Client.status.in_(ACTIVE_PIPELINE))
    elif status in PIPELINE_LABELS:
        query = query.filter_by(status=status)
    else:
        status = "all"
    if q:
        query = query.filter(or_(Client.name.contains(q, autoescape=True), Client.phone.contains(q, autoescape=True)))
    clients = query.order_by(Client.updated_at.desc()).all()
    return render_template("agent/clients_list.html", clients=clients, status=status, q=q, counts=counts,
                           pipeline=PIPELINE, today=today_pk())


@bp.route("/new", methods=["GET", "POST"])
@role_required("agent")
def new():
    form = ClientForm()
    if form.validate_on_submit():
        client = Client(agent_id=current_user.id)
        form.populate_obj(client)
        client.name, client.phone = client.name.strip(), client.phone.strip()
        client.email, client.notes = (client.email or "").strip().lower(), (client.notes or "").strip()
        db.session.add(client)
        db.session.commit()
        flash("Client added. Now add what they are looking for.", "success")
        return redirect(url_for("clients.detail", client_id=client.id))
    return render_template("agent/client_form.html", form=form, client=None), (400 if form.errors else 200)


@bp.route("/<int:client_id>")
@role_required("agent")
def detail(client_id):
    client = _own(client_id)
    counts = {r.id: len(matching.find_matches(r, current_user.id)) for r in client.requirements if r.is_active}
    return render_template("agent/client_detail.html", client=client, today=today_pk(),
                           log_form=ClientLogForm(), pipeline=PIPELINE, match_counts=counts)


@bp.route("/<int:client_id>/edit", methods=["GET", "POST"])
@role_required("agent")
def edit(client_id):
    client = _own(client_id)
    form = ClientForm(obj=client)
    if form.validate_on_submit():
        form.populate_obj(client)
        client.name, client.phone = client.name.strip(), client.phone.strip()
        client.email, client.notes = (client.email or "").strip().lower(), (client.notes or "").strip()
        if client.status in ("closed", "lost"):
            client.next_followup = None
        _touch(client)
        db.session.commit()
        flash("Client updated.", "success")
        return redirect(url_for("clients.detail", client_id=client.id))
    return render_template("agent/client_form.html", form=form, client=client), (400 if form.errors else 200)


@bp.route("/<int:client_id>/delete", methods=["POST"])
@role_required("agent")
def delete(client_id):
    db.session.delete(_own(client_id))
    db.session.commit()
    flash("Client deleted.", "success")
    return redirect(url_for("clients.index"))


@bp.route("/<int:client_id>/log", methods=["POST"])
@role_required("agent")
def log(client_id):
    """One form for the dealer's daily routine: what happened, new status, next follow-up."""
    client = _own(client_id)
    form = ClientLogForm()
    back = redirect(url_for("clients.detail", client_id=client.id))
    if not form.validate_on_submit():
        flash("Please check the form (note up to 500 characters, date as YYYY-MM-DD).", "danger")
        return back
    changed = False
    text = (form.text.data or "").strip()
    if text:
        db.session.add(ClientActivity(client_id=client.id, kind=form.kind.data, text=text))
        changed = True
    new_status = form.status.data
    if new_status and new_status != client.status:
        db.session.add(ClientActivity(client_id=client.id, kind="status", text="Status changed: "
                       f"{PIPELINE_LABELS[client.status]} to {PIPELINE_LABELS[new_status]}"))
        client.status = new_status
        changed = True
    if form.clear_followup.data:
        client.next_followup, changed = None, True
    elif form.next_followup.data:
        client.next_followup, changed = form.next_followup.data, True
    if client.status in ("closed", "lost"):
        client.next_followup = None                  # nothing left to follow up
    if not changed:
        flash("Nothing to save. Add a note, a new status or a follow-up date.", "info")
        return back
    _touch(client)
    db.session.commit()
    flash("Saved.", "success")
    return back


# ---------------------------------------------------------------- requirements
def _apply_req(req, form):
    req.purpose, req.property_type, req.city = form.purpose.data, form.property_type.data, form.city.data
    req.areas = ", ".join(a.strip() for a in (form.areas.data or "").split(",") if a.strip())
    req.budget_min, req.budget_max = form.budget_min.data, form.budget_max.data
    req.size_min, req.size_max, req.size_unit = form.size_min.data, form.size_max.data, form.size_unit.data
    req.bedrooms_min, req.payment, req.urgency = form.bedrooms_min.data, form.payment.data, form.urgency.data
    req.notes = (form.notes.data or "").strip()


@bp.route("/<int:client_id>/requirements/new", methods=["GET", "POST"])
@role_required("agent")
def req_new(client_id):
    client = _own(client_id)
    form = RequirementForm()
    if form.validate_on_submit():
        req = Requirement(client_id=client.id)
        _apply_req(req, form)
        db.session.add(req)
        _touch(client)
        db.session.commit()
        flash("Requirement saved.", "success")
        return redirect(url_for("clients.detail", client_id=client.id))
    return render_template("agent/requirement_form.html", form=form, client=client, req=None), (400 if form.errors else 200)


@bp.route("/<int:client_id>/requirements/<int:req_id>/edit", methods=["GET", "POST"])
@role_required("agent")
def req_edit(client_id, req_id):
    client = _own(client_id)
    req = _own_req(client, req_id)
    form = RequirementForm(obj=req)
    if form.validate_on_submit():
        _apply_req(req, form)
        _touch(client)
        db.session.commit()
        flash("Requirement updated.", "success")
        return redirect(url_for("clients.detail", client_id=client.id))
    return render_template("agent/requirement_form.html", form=form, client=client, req=req), (400 if form.errors else 200)


@bp.route("/<int:client_id>/requirements/<int:req_id>/toggle", methods=["POST"])
@role_required("agent")
def req_toggle(client_id, req_id):
    client = _own(client_id)
    req = _own_req(client, req_id)
    req.is_active = not req.is_active
    db.session.commit()
    flash("Requirement is now " + ("active." if req.is_active else "paused."), "success")
    return redirect(url_for("clients.detail", client_id=client.id))


@bp.route("/<int:client_id>/requirements/<int:req_id>/delete", methods=["POST"])
@role_required("agent")
def req_delete(client_id, req_id):
    client = _own(client_id)
    db.session.delete(_own_req(client, req_id))
    db.session.commit()
    flash("Requirement deleted.", "success")
    return redirect(url_for("clients.detail", client_id=client.id))
