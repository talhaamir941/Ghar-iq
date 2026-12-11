"""Public pages: browse/search approved ads and ad detail."""
import math

from flask import Blueprint, abort, render_template, request
from flask_login import current_user
from sqlalchemy import or_

from extensions import db
from models import CITIES, PROPERTY_TYPES, PURPOSES, REPORT_REASONS, SIZE_UNITS, Property, to_sqft
from utils import favourite_ids

bp = Blueprint("listings", __name__, url_prefix="/listings")

PER_PAGE = 12
SORTS = {
    "newest": ("Newest first", Property.created_at.desc()),
    "price_low": ("Price: low to high", Property.price.asc()),
    "price_high": ("Price: high to low", Property.price.desc()),
    "size_high": ("Size: large to small", Property.size_sqft.desc()),
}


def _int(name, low=0, high=10**11):
    value = request.args.get(name, type=int)
    return value if value is not None and low <= value <= high else None


def _float(name):
    value = request.args.get(name, type=float)
    return value if value is not None and math.isfinite(value) and 0 < value <= 1_000_000 else None


def search_ads():
    """Read the filters from the URL, ignore anything invalid, return (query, clean_args)."""
    args = {}
    q = request.args.get("q", "").strip()[:100]
    if q:
        args["q"] = q
    for key, allowed in (("purpose", PURPOSES), ("city", CITIES), ("property_type", PROPERTY_TYPES)):
        value = request.args.get(key, "")
        if value in allowed:
            args[key] = value

    query = Property.query.filter_by(status="approved")          # only live ads are public
    if "q" in args:
        query = query.filter(or_(Property.title.contains(q, autoescape=True),
                                 Property.area.contains(q, autoescape=True)))
    for key in ("purpose", "city", "property_type"):
        if key in args:
            query = query.filter(getattr(Property, key) == args[key])

    min_price, max_price = _int("min_price"), _int("max_price")
    if min_price is not None:
        args["min_price"] = min_price
        query = query.filter(Property.price >= min_price)
    if max_price is not None:
        args["max_price"] = max_price
        query = query.filter(Property.price <= max_price)

    beds = _int("bedrooms", 1, 10)
    if beds:
        args["bedrooms"] = beds
        query = query.filter(Property.bedrooms >= beds)

    unit = request.args.get("size_unit", "marla")
    unit = unit if unit in SIZE_UNITS else "marla"
    min_size, max_size = _float("min_size"), _float("max_size")
    if min_size or max_size:
        args["size_unit"] = unit
    if min_size:
        args["min_size"] = min_size
        query = query.filter(Property.size_sqft >= to_sqft(min_size, unit))
    if max_size:
        args["max_size"] = max_size
        query = query.filter(Property.size_sqft <= to_sqft(max_size, unit))

    sort = request.args.get("sort", "newest")
    sort = sort if sort in SORTS else "newest"
    if sort != "newest":
        args["sort"] = sort
    return query.order_by(SORTS[sort][1], Property.id.desc()), args


@bp.route("/")
def index():
    query, args = search_ads()
    page = max(request.args.get("page", 1, type=int) or 1, 1)
    pagination = query.paginate(page=page, per_page=PER_PAGE, error_out=False)
    return render_template("listings/index.html", pagination=pagination, args=args,
                           cities=CITIES, types=PROPERTY_TYPES, units=SIZE_UNITS, fav_ids=favourite_ids(),
                           sorts={k: v[0] for k, v in SORTS.items()})


@bp.route("/<int:ad_id>")
def detail(ad_id):
    prop = db.get_or_404(Property, ad_id)
    is_owner = current_user.is_authenticated and current_user.id == prop.owner_id
    is_admin = current_user.is_authenticated and current_user.is_admin
    if prop.status != "approved" and not (is_owner or is_admin):
        abort(404)                                # only live ads are public
    if prop.status == "approved" and not is_owner:
        prop.views += 1
        db.session.commit()
    return render_template("listings/detail.html", prop=prop, is_owner=is_owner,
                           is_fav=prop.id in favourite_ids(), report_reasons=REPORT_REASONS)
