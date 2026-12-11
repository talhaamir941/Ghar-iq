"""Database models. More tables (properties, images, favourites...) come in later steps."""
from datetime import datetime, timezone

from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from extensions import db
from formatting import format_pkr

ROLES = ("buyer", "seller", "agent", "admin")


def _now():
    return datetime.now(timezone.utc)


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    phone = db.Column(db.String(20), default="")
    role = db.Column(db.String(10), nullable=False, default="buyer")
    is_blocked = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, nullable=False, default=_now)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    @property
    def is_active(self):  # Flask-Login: blocked users cannot stay logged in
        return not self.is_blocked

    @property
    def is_admin(self):
        return self.role == "admin"

    @property
    def is_agent(self):
        return self.role == "agent"

    @property
    def is_seller(self):  # agents can post public ads too
        return self.role in ("seller", "agent")

    @property
    def joined_display(self):
        return self.created_at.strftime("%d %b %Y")


# ---------------------------------------------------------------- property ads
PURPOSES = ("sale", "rent")
PROPERTY_TYPES = ("house", "flat", "plot", "shop", "farmhouse")
CITIES = ("Lahore", "Karachi", "Islamabad", "Rawalpindi", "Faisalabad",
          "Multan", "Peshawar", "Quetta", "Other")
SIZE_UNITS = ("marla", "kanal", "sq ft", "sq yd")
STATUSES = ("pending", "approved", "rejected", "sold")


def to_sqft(value, unit):
    """Convert any size to square feet (needed later by the price model)."""
    from flask import current_app
    marla = current_app.config["MARLA_SQFT"]
    factor = {"sq ft": 1, "sq yd": 9, "marla": marla, "kanal": marla * 20}[unit]
    return round(value * factor, 2)


class Property(db.Model):
    __tablename__ = "properties"

    id = db.Column(db.Integer, primary_key=True)
    owner_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    title = db.Column(db.String(120), nullable=False)
    purpose = db.Column(db.String(10), nullable=False)          # sale / rent
    property_type = db.Column(db.String(20), nullable=False)
    city = db.Column(db.String(50), nullable=False, index=True)
    area = db.Column(db.String(100), nullable=False)
    address = db.Column(db.String(200), default="")
    price = db.Column(db.BigInteger, nullable=False)            # PKR (monthly rent if purpose = rent)
    size_value = db.Column(db.Float, nullable=False)
    size_unit = db.Column(db.String(10), nullable=False)
    size_sqft = db.Column(db.Float, nullable=False)
    bedrooms = db.Column(db.Integer, default=0)
    bathrooms = db.Column(db.Integer, default=0)
    description = db.Column(db.Text, nullable=False)
    contact_phone = db.Column(db.String(20), nullable=False)
    status = db.Column(db.String(10), nullable=False, default="pending", index=True)
    rejection_reason = db.Column(db.String(255), default="")
    views = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime, nullable=False, default=_now)
    updated_at = db.Column(db.DateTime, nullable=False, default=_now, onupdate=_now)

    owner = db.relationship("User", backref="properties")
    images = db.relationship("PropertyImage", backref="property", cascade="all, delete-orphan",
                             order_by="PropertyImage.sort_order")

    @property
    def cover(self):
        return self.images[0] if self.images else None

    @property
    def type_label(self):
        return self.property_type.title()

    @property
    def created_display(self):
        return self.created_at.strftime("%d %b %Y")


class PropertyImage(db.Model):
    __tablename__ = "property_images"

    id = db.Column(db.Integer, primary_key=True)
    property_id = db.Column(db.Integer, db.ForeignKey("properties.id"), nullable=False, index=True)
    filename = db.Column(db.String(60), nullable=False)
    sort_order = db.Column(db.Integer, nullable=False, default=0)


# ------------------------------------------------- favourites, inquiries, reports
REPORT_REASONS = [("spam", "Spam or fake ad"), ("wrong_info", "Wrong price or details"),
                  ("duplicate", "Duplicate ad"), ("sold", "Property already sold"), ("other", "Other")]
REPORT_LABELS = dict(REPORT_REASONS)
REPORT_STATUSES = ("open", "resolved", "dismissed")


class Favourite(db.Model):
    __tablename__ = "favourites"
    __table_args__ = (db.UniqueConstraint("user_id", "property_id", name="uq_favourite"),)

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    property_id = db.Column(db.Integer, db.ForeignKey("properties.id"), nullable=False, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=_now)
    ad = db.relationship("Property", backref=db.backref("favourites", cascade="all, delete-orphan"))


class Inquiry(db.Model):
    __tablename__ = "inquiries"

    id = db.Column(db.Integer, primary_key=True)
    property_id = db.Column(db.Integer, db.ForeignKey("properties.id"), nullable=False, index=True)
    sender_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    message = db.Column(db.Text, nullable=False)
    is_read = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, nullable=False, default=_now)
    ad = db.relationship("Property", backref=db.backref("inquiries", cascade="all, delete-orphan"))
    sender = db.relationship("User")

    @property
    def created_display(self):
        return self.created_at.strftime("%d %b %Y, %H:%M") + " UTC"


class Report(db.Model):
    __tablename__ = "reports"

    id = db.Column(db.Integer, primary_key=True)
    property_id = db.Column(db.Integer, db.ForeignKey("properties.id"), nullable=False, index=True)
    reporter_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    reason = db.Column(db.String(20), nullable=False)
    details = db.Column(db.String(500), default="")
    status = db.Column(db.String(10), nullable=False, default="open", index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=_now)
    ad = db.relationship("Property", backref=db.backref("reports", cascade="all, delete-orphan"))
    reporter = db.relationship("User")

    @property
    def reason_label(self):
        return REPORT_LABELS.get(self.reason, self.reason)

    @property
    def created_display(self):
        return self.created_at.strftime("%d %b %Y, %H:%M") + " UTC"


# ------------------------------------------------------------ Agent Desk (dealers)
INVENTORY_STATUSES = ("available", "on_hold", "sold", "withdrawn")
INVENTORY_LABELS = {"available": "Available", "on_hold": "On hold", "sold": "Sold", "withdrawn": "Withdrawn"}
MANDATES = (("open", "Open (other dealers may also sell)"), ("sole", "Sole (only I sell it)"))
CLIENT_KINDS = ("buyer", "seller", "tenant", "investor")
CLIENT_SOURCES = ("walk-in", "phone call", "referral", "social media", "property portal", "other")
PIPELINE = [("new", "New"), ("following_up", "Following up"), ("visit", "Visit planned"),
            ("negotiating", "Negotiating"), ("closed", "Closed (deal done)"), ("lost", "Lost")]
PIPELINE_LABELS = dict(PIPELINE)
ACTIVE_PIPELINE = ("new", "following_up", "visit", "negotiating")
ACTIVITY_KINDS = [("call", "Phone call"), ("whatsapp", "WhatsApp"), ("visit", "Visit / meeting"), ("note", "Note")]
PAYMENT_OPTIONS = (("any", "Any"), ("cash", "Cash"), ("instalments", "Instalments"))
URGENCIES = (("normal", "Normal"), ("urgent", "Urgent"), ("low", "Not in a hurry"))


class AgentProfile(db.Model):
    __tablename__ = "agent_profiles"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), unique=True, nullable=False)
    agency_name = db.Column(db.String(100), default="")
    city = db.Column(db.String(50), default="")
    whatsapp = db.Column(db.String(20), default="")
    default_commission = db.Column(db.Float, nullable=False, default=2.0)   # % per side
    user = db.relationship("User", backref=db.backref("agent_profile", uselist=False))


class InventoryItem(db.Model):
    """A property the dealer can sell or rent. Private to the dealer unless published."""
    __tablename__ = "inventory_items"

    id = db.Column(db.Integer, primary_key=True)
    agent_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    title = db.Column(db.String(120), nullable=False)
    purpose = db.Column(db.String(10), nullable=False)
    property_type = db.Column(db.String(20), nullable=False)
    city = db.Column(db.String(50), nullable=False, index=True)
    area = db.Column(db.String(100), nullable=False)
    address = db.Column(db.String(200), default="")
    size_value = db.Column(db.Float, nullable=False)
    size_unit = db.Column(db.String(10), nullable=False)
    size_sqft = db.Column(db.Float, nullable=False)
    bedrooms = db.Column(db.Integer, default=0)
    bathrooms = db.Column(db.Integer, default=0)
    asking_price = db.Column(db.BigInteger, nullable=False)
    min_price = db.Column(db.BigInteger)                      # lowest price the owner accepts (private)
    owner_name = db.Column(db.String(100), nullable=False)    # private
    owner_phone = db.Column(db.String(20), nullable=False)    # private
    commission_pct = db.Column(db.Float, default=2.0)
    mandate = db.Column(db.String(10), nullable=False, default="open")
    status = db.Column(db.String(10), nullable=False, default="available", index=True)
    description = db.Column(db.Text, default="")              # public text used when publishing
    notes = db.Column(db.Text, default="")                    # private notes
    public_ad_id = db.Column(db.Integer, db.ForeignKey("properties.id"))
    created_at = db.Column(db.DateTime, nullable=False, default=_now)
    updated_at = db.Column(db.DateTime, nullable=False, default=_now, onupdate=_now)

    agent = db.relationship("User")
    public_ad = db.relationship("Property", backref="inventory_items")
    images = db.relationship("InventoryImage", backref="item", cascade="all, delete-orphan",
                             order_by="InventoryImage.sort_order")

    @property
    def cover(self):
        return self.images[0] if self.images else None

    @property
    def status_label(self):
        return INVENTORY_LABELS.get(self.status, self.status)

    @property
    def type_label(self):
        return self.property_type.title()


class InventoryImage(db.Model):
    __tablename__ = "inventory_images"

    id = db.Column(db.Integer, primary_key=True)
    item_id = db.Column(db.Integer, db.ForeignKey("inventory_items.id"), nullable=False, index=True)
    filename = db.Column(db.String(60), nullable=False)
    sort_order = db.Column(db.Integer, nullable=False, default=0)


class Client(db.Model):
    __tablename__ = "clients"

    id = db.Column(db.Integer, primary_key=True)
    agent_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    name = db.Column(db.String(100), nullable=False)
    phone = db.Column(db.String(20), nullable=False)
    email = db.Column(db.String(120), default="")
    kind = db.Column(db.String(10), nullable=False, default="buyer")
    source = db.Column(db.String(20), default="walk-in")
    status = db.Column(db.String(15), nullable=False, default="new", index=True)
    next_followup = db.Column(db.Date)
    notes = db.Column(db.Text, default="")
    created_at = db.Column(db.DateTime, nullable=False, default=_now)
    updated_at = db.Column(db.DateTime, nullable=False, default=_now)

    requirements = db.relationship("Requirement", backref="client", cascade="all, delete-orphan",
                                   order_by="Requirement.created_at.desc()")
    activities = db.relationship("ClientActivity", backref="client", cascade="all, delete-orphan",
                                 order_by="ClientActivity.created_at.desc(), ClientActivity.id.desc()")

    @property
    def status_label(self):
        return PIPELINE_LABELS.get(self.status, self.status)

    @property
    def active_requirements(self):
        return [r for r in self.requirements if r.is_active]


class Requirement(db.Model):
    """What a client is looking for. Matching against inventory is built on this."""
    __tablename__ = "requirements"

    id = db.Column(db.Integer, primary_key=True)
    client_id = db.Column(db.Integer, db.ForeignKey("clients.id"), nullable=False, index=True)
    purpose = db.Column(db.String(10), nullable=False, default="sale")
    property_type = db.Column(db.String(20), default="")      # "" = any
    city = db.Column(db.String(50), default="")               # "" = any
    areas = db.Column(db.String(200), default="")             # comma separated
    budget_min = db.Column(db.BigInteger)
    budget_max = db.Column(db.BigInteger)
    size_min = db.Column(db.Float)
    size_max = db.Column(db.Float)
    size_unit = db.Column(db.String(10), default="marla")
    bedrooms_min = db.Column(db.Integer)
    payment = db.Column(db.String(12), default="any")
    urgency = db.Column(db.String(10), default="normal")
    notes = db.Column(db.String(500), default="")
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=_now)

    @property
    def summary(self):
        parts = ["Buy" if self.purpose == "sale" else "Rent"]
        if self.property_type:
            parts.append(self.property_type.title())
        place = self.city or ""
        if self.areas:
            place = f"{place} ({self.areas})" if place else self.areas
        if place:
            parts.append(place)
        if self.budget_min and self.budget_max:
            parts.append(f"{format_pkr(self.budget_min)} to {format_pkr(self.budget_max)}")
        elif self.budget_max:
            parts.append(f"up to {format_pkr(self.budget_max)}")
        elif self.budget_min:
            parts.append(f"from {format_pkr(self.budget_min)}")
        if self.size_min or self.size_max:
            lo, hi = (f"{v:g}" if v else None for v in (self.size_min, self.size_max))
            size = (lo if lo == hi else f"{lo} to {hi}") if lo and hi else (f"{lo}+" if lo else f"up to {hi}")
            parts.append(f"{size} {self.size_unit}")
        if self.bedrooms_min:
            parts.append(f"{self.bedrooms_min}+ bed")
        return " \u00b7 ".join(parts)


class ClientActivity(db.Model):
    __tablename__ = "client_activities"

    id = db.Column(db.Integer, primary_key=True)
    client_id = db.Column(db.Integer, db.ForeignKey("clients.id"), nullable=False, index=True)
    kind = db.Column(db.String(10), nullable=False, default="note")
    text = db.Column(db.String(500), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=_now)

    @property
    def created_display(self):
        return self.created_at.strftime("%d %b %Y, %H:%M") + " UTC"


class ImportBatch(db.Model):
    """One Excel/CSV import: first previewed, then confirmed (or discarded)."""
    __tablename__ = "import_batches"

    id = db.Column(db.Integer, primary_key=True)
    agent_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    kind = db.Column(db.String(10), nullable=False)             # inventory / clients
    original_name = db.Column(db.String(120), default="")
    has_photos = db.Column(db.Boolean, nullable=False, default=False)
    default_city = db.Column(db.String(50), default="")
    default_purpose = db.Column(db.String(10), default="sale")
    default_unit = db.Column(db.String(10), default="marla")
    status = db.Column(db.String(10), nullable=False, default="previewed")   # previewed / imported / discarded
    total_rows = db.Column(db.Integer, default=0)
    imported_rows = db.Column(db.Integer, default=0)
    skipped_rows = db.Column(db.Integer, default=0)
    photos_saved = db.Column(db.Integer, default=0)
    report_csv = db.Column(db.Text, default="")                 # skipped rows with the reason
    created_at = db.Column(db.DateTime, nullable=False, default=_now)

    @property
    def created_display(self):
        return self.created_at.strftime("%d %b %Y, %H:%M") + " UTC"
