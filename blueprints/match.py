"""Find matching properties for a typed requirement, a saved requirement, or the other way round."""
from urllib.parse import quote

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user

import matching
from decorators import role_required
from extensions import db
from forms import RequirementForm
from models import Client, InventoryItem, Requirement
from blueprints.clients import _apply_req

bp = Blueprint("match", __name__, url_prefix="/agent/match")
EXAMPLES = ["10 marla house DHA Lahore up to 5 crore, 4 bedrooms",
            "Lahore mein 5 marla ka ghar, 2 crore tak, 3 bedroom wala",
            "2 bed flat for rent in Clifton Karachi around 80k",
            "1 kanal plot Bahria Town Islamabad between 3 crore and 4 crore"]


def _client_or_none(client_id):
    client = db.session.get(Client, client_id) if client_id else None
    return client if client and client.agent_id == current_user.id else None


def _link_for(item):
    ad = item.public_ad
    return url_for("listings.detail", ad_id=ad.id, _external=True) if ad and ad.status == "approved" else None


def _render(req, client=None, parsed=None, q="", hold=False, saved_req=None):
    matches = matching.find_matches(req, current_user.id, include_on_hold=hold)
    draft = matching.whatsapp_draft(client.name if client else "", matches, _link_for) if matches else ""
    wa_base = f"https://wa.me/{matching.wa_number(client.phone)}?text=" if client else "https://wa.me/?text="
    clients = Client.query.filter_by(agent_id=current_user.id).order_by(Client.name).all()
    total = InventoryItem.query.filter_by(agent_id=current_user.id).count()
    return render_template("agent/match.html", q=q, parsed=parsed, req=req, matches=matches[:30], match_count=len(matches),
                           client=client, clients=clients, draft=draft, wa_base=wa_base, wa_link=wa_base + quote(draft),
                           hold=hold, saved_req=saved_req, examples=EXAMPLES, inventory_total=total)


@bp.route("/")
@role_required("agent")
def index():
    q = request.args.get("q", "").strip()[:500]
    client = _client_or_none(request.args.get("client", type=int))
    if not q:
        clients = Client.query.filter_by(agent_id=current_user.id).order_by(Client.name).all()
        return render_template("agent/match.html", q="", parsed=None, req=None, matches=[], match_count=0, client=client,
                               clients=clients, draft="", wa_base="", wa_link="", hold=False, saved_req=None,
                               examples=EXAMPLES, inventory_total=InventoryItem.query.filter_by(agent_id=current_user.id).count())
    parsed = matching.parse_prompt(q, matching.known_areas_for(current_user.id))
    req = Requirement(**parsed.fields)
    return _render(req, client, parsed, q, hold=request.args.get("hold") == "1")


@bp.route("/requirement/<int:req_id>")
@role_required("agent")
def for_requirement(req_id):
    req = db.get_or_404(Requirement, req_id)
    if req.client.agent_id != current_user.id:
        abort(404)
    return _render(req, req.client, saved_req=req, hold=request.args.get("hold") == "1")


@bp.route("/save", methods=["POST"])
@role_required("agent")
def save():
    """Keep what was understood from a typed prompt as a requirement on a client."""
    client = _client_or_none(request.form.get("client_id", type=int))
    if not client:
        flash("Choose which client this requirement is for.", "danger")
        return redirect(url_for("match.index", q=request.form.get("q", "")))
    form = RequirementForm()
    if not form.validate_on_submit():
        flash("That requirement could not be saved. " + " ".join(e for errs in form.errors.values() for e in errs), "danger")
        return redirect(url_for("match.index", q=request.form.get("q", ""), client=client.id))
    req = Requirement(client_id=client.id)
    _apply_req(req, form)
    db.session.add(req)
    db.session.commit()
    flash(f"Requirement saved for {client.name}.", "success")
    return redirect(url_for("clients.detail", client_id=client.id))


@bp.route("/item/<int:item_id>")
@role_required("agent")
def for_item(item_id):
    item = db.get_or_404(InventoryItem, item_id)
    if item.agent_id != current_user.id:
        abort(404)
    return render_template("agent/match_item.html", item=item, rows=matching.clients_for_item(item, current_user.id))
