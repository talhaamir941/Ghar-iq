"""Small shared helpers."""
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from flask_login import current_user

from extensions import db
from models import AgentProfile, Favourite


def safe_next(target, fallback):
    """Only allow redirects to pages on this site (prevents open-redirect attacks)."""
    if target and target.startswith("/") and not target.startswith("//") and not urlparse(target).netloc:
        return target
    return fallback


def favourite_ids():
    """IDs of ads the signed-in user has saved (empty set for visitors)."""
    if not current_user.is_authenticated:
        return set()
    rows = db.session.query(Favourite.property_id).filter_by(user_id=current_user.id).all()
    return {r[0] for r in rows}


PK_TZ = timezone(timedelta(hours=5))               # Pakistan time (no daylight saving)


def today_pk():
    return datetime.now(PK_TZ).date()


def get_profile(user):
    """The dealer's profile; created with sensible defaults on first use."""
    profile = user.agent_profile
    if profile is None:
        profile = AgentProfile(user_id=user.id, whatsapp=user.phone or "")
        db.session.add(profile)
        db.session.commit()
    return profile


def phone_digits_of(phone):
    """Last 10 digits, used to spot the same phone number written in different ways."""
    import re
    return re.sub(r"\D", "", phone or "")[-10:]
