"""Web forms with validation (Flask-WTF)."""
from flask_wtf import FlaskForm
from wtforms import (BooleanField, DateField, FloatField, IntegerField, PasswordField, SelectField,
                     StringField, TextAreaField)
from wtforms.validators import (DataRequired, Email, EqualTo, InputRequired, Length,
                                NumberRange, Optional, Regexp, ValidationError)

from models import (ACTIVITY_KINDS, CITIES, CLIENT_KINDS, CLIENT_SOURCES, MANDATES, PAYMENT_OPTIONS,
                    PIPELINE, PROPERTY_TYPES, SIZE_UNITS, URGENCIES, User)

PHONE_RULE = Regexp(r"^[0-9+\-\s]{7,20}$", message="Enter a valid phone number.")


class RegisterForm(FlaskForm):
    name = StringField("Full name", validators=[DataRequired(), Length(2, 100)])
    email = StringField("Email", validators=[DataRequired(), Email(), Length(max=120)])
    phone = StringField("Phone (optional)", validators=[Optional(), PHONE_RULE])
    role = SelectField("I want to", choices=[("buyer", "Buy or rent a property"),
                                             ("seller", "Post my own property ads (owner / seller)"),
                                             ("agent", "Work as a property dealer (clients, inventory, ads)")])
    password = PasswordField("Password", validators=[DataRequired(), Length(8, 128)])
    confirm = PasswordField("Confirm password",
                            validators=[DataRequired(), EqualTo("password", "Passwords do not match.")])

    def validate_email(self, field):
        if User.query.filter_by(email=field.data.strip().lower()).first():
            raise ValidationError("An account with this email already exists.")


class LoginForm(FlaskForm):
    email = StringField("Email", validators=[DataRequired(), Email()])
    password = PasswordField("Password", validators=[DataRequired()])
    remember = BooleanField("Keep me signed in")


class ProfileForm(FlaskForm):
    name = StringField("Full name", validators=[DataRequired(), Length(2, 100)])
    phone = StringField("Phone", validators=[Optional(), PHONE_RULE])


class PasswordForm(FlaskForm):
    current = PasswordField("Current password", validators=[DataRequired()])
    new = PasswordField("New password", validators=[DataRequired(), Length(8, 128)])
    confirm = PasswordField("Confirm new password",
                            validators=[DataRequired(), EqualTo("new", "Passwords do not match.")])


class PropertyForm(FlaskForm):
    title = StringField("Ad title", validators=[DataRequired(), Length(10, 120)])
    purpose = SelectField("Purpose", choices=[("sale", "For sale"), ("rent", "For rent")])
    property_type = SelectField("Property type", choices=[(t, t.title()) for t in PROPERTY_TYPES])
    city = SelectField("City", choices=[(c, c) for c in CITIES])
    area = StringField("Area / society", validators=[DataRequired(), Length(2, 100)])
    address = StringField("Street address (optional)", validators=[Optional(), Length(max=200)])
    price = IntegerField("Price (PKR)", validators=[InputRequired(), NumberRange(1000, 100_000_000_000)])
    size_value = FloatField("Size", validators=[InputRequired(), NumberRange(0.5, 1_000_000)])
    size_unit = SelectField("Unit", choices=[(u, u) for u in SIZE_UNITS])
    bedrooms = IntegerField("Bedrooms", validators=[Optional(), NumberRange(0, 20)])
    bathrooms = IntegerField("Bathrooms", validators=[Optional(), NumberRange(0, 20)])
    description = TextAreaField("Description", validators=[DataRequired(), Length(20, 3000)])
    contact_phone = StringField("Contact phone", validators=[DataRequired(), PHONE_RULE])


class InquiryForm(FlaskForm):
    message = TextAreaField("Message", validators=[DataRequired(), Length(10, 1000)])


class ReportForm(FlaskForm):
    from models import REPORT_REASONS as _REASONS
    reason = SelectField("Reason", choices=_REASONS)
    details = TextAreaField("Details (optional)", validators=[Optional(), Length(max=500)])


class AgentProfileForm(FlaskForm):
    agency_name = StringField("Agency / office name", validators=[Optional(), Length(max=100)])
    city = SelectField("Main city", choices=[("", "Select")] + [(c, c) for c in CITIES])
    whatsapp = StringField("WhatsApp / phone shown on your public ads", validators=[Optional(), PHONE_RULE])
    default_commission = FloatField("Default commission (% per side)", validators=[InputRequired(), NumberRange(0, 20)])


class InventoryForm(FlaskForm):
    title = StringField("Title", validators=[DataRequired(), Length(5, 120)])
    purpose = SelectField("Purpose", choices=[("sale", "For sale"), ("rent", "For rent")])
    property_type = SelectField("Type", choices=[(t, t.title()) for t in PROPERTY_TYPES])
    city = SelectField("City", choices=[(c, c) for c in CITIES])
    area = StringField("Area / society", validators=[DataRequired(), Length(2, 100)])
    address = StringField("Street address (optional)", validators=[Optional(), Length(max=200)])
    size_value = FloatField("Size", validators=[InputRequired(), NumberRange(0.5, 1_000_000)])
    size_unit = SelectField("Unit", choices=[(u, u) for u in SIZE_UNITS])
    bedrooms = IntegerField("Bedrooms", validators=[Optional(), NumberRange(0, 20)])
    bathrooms = IntegerField("Bathrooms", validators=[Optional(), NumberRange(0, 20)])
    asking_price = IntegerField("Asking price (PKR)", validators=[InputRequired(), NumberRange(1000, 100_000_000_000)])
    min_price = IntegerField("Lowest price owner accepts (private)", validators=[Optional(), NumberRange(1000, 100_000_000_000)])
    owner_name = StringField("Owner name (private)", validators=[DataRequired(), Length(2, 100)])
    owner_phone = StringField("Owner phone (private)", validators=[DataRequired(), PHONE_RULE])
    commission_pct = FloatField("Commission (%)", validators=[Optional(), NumberRange(0, 20)])
    mandate = SelectField("Mandate", choices=list(MANDATES))
    description = TextAreaField("Public description (used if you publish an ad)", validators=[Optional(), Length(max=3000)])
    notes = TextAreaField("Private notes", validators=[Optional(), Length(max=2000)])

    def validate_min_price(self, field):
        if field.data and self.asking_price.data and field.data > self.asking_price.data:
            raise ValidationError("The lowest accepted price cannot be above the asking price.")


class ClientForm(FlaskForm):
    name = StringField("Client name", validators=[DataRequired(), Length(2, 100)])
    phone = StringField("Phone", validators=[DataRequired(), PHONE_RULE])
    email = StringField("Email (optional)", validators=[Optional(), Email(), Length(max=120)])
    kind = SelectField("Client is a", choices=[(k, k.title()) for k in CLIENT_KINDS])
    source = SelectField("How did they find you?", choices=[(s, s.title()) for s in CLIENT_SOURCES])
    status = SelectField("Pipeline status", choices=PIPELINE)
    next_followup = DateField("Next follow-up date (optional)", validators=[Optional()])
    notes = TextAreaField("Notes", validators=[Optional(), Length(max=2000)])


class RequirementForm(FlaskForm):
    purpose = SelectField("Looking to", choices=[("sale", "Buy"), ("rent", "Rent")])
    property_type = SelectField("Property type", choices=[("", "Any")] + [(t, t.title()) for t in PROPERTY_TYPES])
    city = SelectField("City", choices=[("", "Any")] + [(c, c) for c in CITIES])
    areas = StringField("Preferred areas (comma separated)", validators=[Optional(), Length(max=200)])
    budget_min = IntegerField("Budget from (PKR)", validators=[Optional(), NumberRange(0, 100_000_000_000)])
    budget_max = IntegerField("Budget up to (PKR)", validators=[Optional(), NumberRange(1, 100_000_000_000)])
    size_min = FloatField("Size from", validators=[Optional(), NumberRange(0.1, 1_000_000)])
    size_max = FloatField("Size up to", validators=[Optional(), NumberRange(0.1, 1_000_000)])
    size_unit = SelectField("Unit", choices=[(u, u) for u in SIZE_UNITS])
    bedrooms_min = IntegerField("Minimum bedrooms", validators=[Optional(), NumberRange(0, 20)])
    payment = SelectField("Payment", choices=list(PAYMENT_OPTIONS))
    urgency = SelectField("Urgency", choices=list(URGENCIES))
    notes = StringField("Notes (optional)", validators=[Optional(), Length(max=500)])

    def validate_budget_max(self, field):
        if field.data and self.budget_min.data and self.budget_min.data > field.data:
            raise ValidationError("Budget 'from' cannot be above budget 'up to'.")

    def validate_size_max(self, field):
        if field.data and self.size_min.data and self.size_min.data > field.data:
            raise ValidationError("Size 'from' cannot be above size 'up to'.")

    def validate(self, extra_validators=None):
        ok = super().validate(extra_validators)
        if ok and not (self.budget_max.data or self.budget_min.data or self.city.data
                       or self.areas.data or self.property_type.data):
            self.budget_max.errors = list(self.budget_max.errors) + ["Add at least a budget, city, area or type."]
            return False
        return ok


class ClientLogForm(FlaskForm):
    kind = SelectField("Type", choices=ACTIVITY_KINDS)
    text = StringField("What happened?", validators=[Optional(), Length(max=500)])
    status = SelectField("Move to", choices=[("", "Keep current status")] + PIPELINE)
    next_followup = DateField("Next follow-up", validators=[Optional()])
    clear_followup = BooleanField("Clear follow-up date")


class EstimatorForm(FlaskForm):
    purpose = SelectField("Purpose", choices=[("sale", "For sale"), ("rent", "For rent (monthly)")])
    property_type = SelectField("Property type", choices=[(t, t) for t in ("House", "Flat", "Upper Portion", "Lower Portion", "Farm House")])
    location = StringField("Location", validators=[DataRequired(), Length(3, 150)])
    size_value = FloatField("Size", validators=[InputRequired(), NumberRange(0.5, 1_000_000)])
    size_unit = SelectField("Unit", choices=[(u, u) for u in SIZE_UNITS])
    built_year = IntegerField("Year built", validators=[InputRequired(), NumberRange(1950, 2026)])
    bedrooms = IntegerField("Bedrooms", validators=[InputRequired(), NumberRange(0, 20)])
    bathrooms = IntegerField("Bathrooms", validators=[InputRequired(), NumberRange(0, 20)])
    parking = IntegerField("Parking spaces", validators=[InputRequired(), NumberRange(0, 20)])

    def validate_location(self, field):
        """The model ignores places it has not seen (and would quietly guess), so only accept known ones."""
        import predictor
        known = predictor.known_locations()
        if known and field.data.strip() not in set(known):
            raise ValidationError("Choose a location from the suggestions. The estimator only knows the Islamabad and Lahore areas in its data.")
