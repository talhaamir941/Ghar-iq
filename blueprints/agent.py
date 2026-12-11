"""Agent Desk home (today's follow-ups, numbers) and dealer profile."""
from datetime import timedelta

from flask import Blueprint, flash, redirect, render_template, url_for
from flask_login import current_user
from sqlalchemy import func

from decorators import role_required
from extensions import db
from forms import AgentProfileForm
from models import (ACTIVE_PIPELINE, INVENTORY_STATUSES, PIPELINE, Client, InventoryItem, Requirement)
from utils import get_profile, today_pk

bp = Blueprint("agent", __name__, url_prefix="/agent")


@bp.route("/")
@role_required("agent")
def desk():
    uid, today = current_user.id, today_pk()
    active = Client.query.filter(Client.agent_id == uid, Client.status.in_(ACTIVE_PIPELINE))
    soon = (active.filter(Client.next_followup.isnot(None), Client.next_followup <= today + timedelta(days=7))
            .order_by(Client.next_followup).all())
    overdue = [c for c in soon if c.next_followup < today]
    due_today = [c for c in soon if c.next_followup == today]
    upcoming = [c for c in soon if c.next_followup > today]

    by_status = dict(db.session.query(Client.status, func.count(Client.id))
                     .filter(Client.agent_id == uid).group_by(Client.status).all())
    pipeline = [(label, by_status.get(key, 0), key) for key, label in PIPELINE]
    inv = dict(db.session.query(InventoryItem.status, func.count(InventoryItem.id))
               .filter(InventoryItem.agent_id == uid).group_by(InventoryItem.status).all())
    stats = {
        "active_clients": active.count(),
        "followups_due": len(overdue) + len(due_today),
        "available": inv.get("available", 0),
        "requirements": (Requirement.query.join(Client).filter(
            Client.agent_id == uid, Client.status.in_(ACTIVE_PIPELINE), Requirement.is_active.is_(True)).count()),
    }
    inventory = [(s.replace("_", " ").title(), inv.get(s, 0)) for s in INVENTORY_STATUSES]
    return render_template("agent/desk.html", stats=stats, overdue=overdue, due_today=due_today,
                           upcoming=upcoming, pipeline=pipeline, inventory=inventory, today=today,
                           profile=get_profile(current_user))


@bp.route("/profile", methods=["GET", "POST"])
@role_required("agent")
def profile():
    prof = get_profile(current_user)
    form = AgentProfileForm(obj=prof)
    if form.validate_on_submit():
        prof.agency_name = (form.agency_name.data or "").strip()
        prof.city = form.city.data
        prof.whatsapp = (form.whatsapp.data or "").strip()
        prof.default_commission = form.default_commission.data
        db.session.commit()
        flash("Agent profile saved.", "success")
        return redirect(url_for("agent.desk"))
    return render_template("agent/profile.html", form=form), (400 if form.errors else 200)
