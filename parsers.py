"""Small, pure helpers that understand how Pakistani dealers write prices, sizes and phone numbers.
Used by the bulk import now and by the requirement matching later."""
import re
from datetime import date, datetime

CRORE, LAKH = 10_000_000, 100_000
PRICE_UNITS = {"crore": CRORE, "crores": CRORE, "cr": CRORE, "karor": CRORE, "kror": CRORE,
               "lakh": LAKH, "lakhs": LAKH, "lac": LAKH, "lacs": LAKH, "lack": LAKH,
               "million": 1_000_000, "mil": 1_000_000, "mn": 1_000_000, "m": 1_000_000,
               "thousand": 1_000, "hazar": 1_000, "hazaar": 1_000, "k": 1_000}
UNIT_ALIASES = {"marla": "marla", "marlas": "marla", "marlay": "marla", "kanal": "kanal", "kanals": "kanal",
                "sqft": "sq ft", "sft": "sq ft", "squarefeet": "sq ft", "squarefoot": "sq ft", "feet": "sq ft", "ft": "sq ft",
                "sqyd": "sq yd", "sqy": "sq yd", "yard": "sq yd", "yards": "sq yd", "gaz": "sq yd",
                "squareyard": "sq yd", "squareyards": "sq yd"}
SIZE_LIKE = re.compile(r"^\s*\d+(\.\d+)?\s*(marla|marlay|kanal|sq|sft|gaz|yard|square)", re.I)

TYPE_ALIASES = {"house": "house", "home": "house", "kothi": "house", "bungalow": "house", "villa": "house", "ghar": "house",
                "flat": "flat", "apartment": "flat", "apt": "flat",
                "plot": "plot", "land": "plot", "file": "plot",
                "shop": "shop", "office": "shop", "commercial": "shop", "showroom": "shop", "plaza": "shop",
                "farmhouse": "farmhouse", "farm": "farmhouse"}
PURPOSE_ALIASES = {"sale": "sale", "sell": "sale", "forsale": "sale", "sold": "sale", "buy": "sale", "purchase": "sale",
                   "rent": "rent", "rental": "rent", "forrent": "rent", "lease": "rent", "kiraya": "rent", "kiray": "rent"}
INVENTORY_STATUS_ALIASES = {"available": "available", "active": "available", "open": "available", "onhold": "on_hold",
                            "hold": "on_hold", "booked": "on_hold", "sold": "sold", "withdrawn": "withdrawn",
                            "closed": "withdrawn", "cancelled": "withdrawn"}
CLIENT_KIND_ALIASES = {"buyer": "buyer", "buy": "buyer", "seller": "seller", "sell": "seller", "landlord": "seller",
                       "owner": "seller", "tenant": "tenant", "renter": "tenant", "rent": "tenant", "investor": "investor"}
CLIENT_STATUS_ALIASES = {"new": "new", "followingup": "following_up", "followup": "following_up", "following": "following_up",
                         "visit": "visit", "visitplanned": "visit", "negotiating": "negotiating", "negotiation": "negotiating",
                         "closed": "closed", "dealdone": "closed", "done": "closed", "lost": "lost"}


def _key(text):
    return re.sub(r"[^a-z]", "", str(text).lower())


def _is_blank(value):
    return value is None or (isinstance(value, str) and not value.strip())


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def parse_price(value):
    """'5 crore' -> 50000000, '1 crore 50 lakh' -> 15000000, '45,000,000' -> 45000000."""
    if _is_number(value):
        return int(round(value))
    text = str(value).lower().replace(",", "")
    text = re.sub(r"\b(pkr|rs|rupees|rupee|only|approx|around)\b\.?", " ", text)
    found = re.findall(r"(\d+(?:\.\d+)?)\s*([a-z]+)?", text)
    if not found:
        raise ValueError(f"'{value}' is not a number")
    with_unit = [(float(n), u) for n, u in found if u in PRICE_UNITS]
    if with_unit:
        return int(round(sum(n * PRICE_UNITS[u] for n, u in with_unit)))
    if len(found) == 1 and not found[0][1]:
        return int(round(float(found[0][0])))
    raise ValueError(f"'{value}' is not a clear price")


def normalize_unit(text):
    return UNIT_ALIASES.get(_key(text))


def parse_size(value, default_unit=None, unit_hint=None):
    """Returns (number, unit). Accepts 10, '10 marla', '1 kanal 5 marla', '1200 sqft'."""
    unit_hint = normalize_unit(unit_hint) if unit_hint else None
    if _is_number(value):
        unit = unit_hint or default_unit
        if not unit:
            raise ValueError("size has no unit (marla, kanal, sq ft or sq yd)")
        return float(value), unit
    text = str(value).strip().lower()
    mixed = re.findall(r"(\d+(?:\.\d+)?)\s*(marla|marlay|marlas|kanal|kanals)\b", text)
    if len(mixed) >= 2:
        return sum(float(n) * (20 if normalize_unit(u) == "kanal" else 1) for n, u in mixed), "marla"
    m = re.match(r"^(\d+(?:\.\d+)?)\s*([a-z. ]*)$", text)
    if not m:
        raise ValueError(f"'{value}' is not a size")
    unit = normalize_unit(m.group(2)) if m.group(2).strip() else (unit_hint or default_unit)
    if not unit:
        raise ValueError(f"'{value}' has no unit (marla, kanal, sq ft or sq yd)" if m.group(2).strip() == ""
                         else f"unknown size unit '{m.group(2).strip()}'")
    return float(m.group(1)), unit


def clean_phone(value):
    """Excel often turns 0300 1234567 into the number 3001234567; put the 0 back."""
    if _is_blank(value):
        return None
    if _is_number(value):
        digits = str(int(value))
        return "0" + digits if len(digits) == 10 and digits.startswith("3") else digits
    text = re.sub(r"[^0-9+\-\s]", "", str(value)).strip()
    if re.fullmatch(r"3\d{9}", text):
        text = "0" + text
    return text if re.fullmatch(r"[0-9+\-\s]{7,20}", text) else None


def phone_digits(phone):
    digits = re.sub(r"\D", "", phone or "")
    return digits[-10:]                               # compare numbers by their last 10 digits


def parse_int(value, low=0, high=20):
    if _is_blank(value):
        return None
    if _is_number(value):
        number = int(value)
    else:
        m = re.search(r"\d+", str(value))
        if not m:
            raise ValueError(f"'{value}' is not a number")
        number = int(m.group())
    if not low <= number <= high:
        raise ValueError(f"{number} is outside {low} to {high}")
    return number


def parse_percent(value):
    if _is_blank(value):
        return None
    if _is_number(value):
        number = float(value)                         # a plain 2 or 1.5 means percent
    else:
        m = re.search(r"\d+(?:\.\d+)?", str(value))
        if not m:
            raise ValueError(f"'{value}' is not a percentage")
        number = float(m.group())
    if not 0 <= number <= 20:
        raise ValueError("commission should be between 0 and 20 percent")
    return number


DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d %b %Y", "%d %B %Y", "%d/%m/%y", "%d-%b-%Y")


def parse_date(value):
    if _is_blank(value):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    raise ValueError(f"'{value}' is not a date (use DD/MM/YYYY)")


def map_choice(value, aliases):
    return aliases.get(_key(value))


def map_city(value, cities):
    text = str(value).strip().lower()
    for city in cities:
        if city.lower() == text:
            return city, False
    return "Other", True                              # (city, was_unknown)
