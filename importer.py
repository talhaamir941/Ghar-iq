"""Bulk import engine: read an Excel/CSV file, understand its columns, check every row,
match photos (from a ZIP or pasted into Excel) and build the records."""
import csv
import io
import re
import zipfile
from dataclasses import dataclass, field

from flask import current_app
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

import parsers
from models import (CITIES, CLIENT_SOURCES, INVENTORY_STATUSES, PIPELINE, PROPERTY_TYPES, SIZE_UNITS,
                    to_sqft)

IMAGE_EXT = re.compile(r"[^,;|\n]+?\.(?:jpe?g|png|webp)", re.I)
IGNORED_PREFIX = ("example",)

INVENTORY_FIELDS = {
    "title": ("Title", {"title", "name", "propertyname", "heading", "listing"}),
    "purpose": ("Purpose", {"purpose", "for", "saleorrent", "saleandrent", "dealtype"}),
    "property_type": ("Property Type", {"propertytype", "type", "category", "kind"}),
    "city": ("City", {"city", "town"}),
    "location": ("Area / Society", {"area", "areasociety", "society", "location", "locality", "scheme", "sector", "neighbourhood", "neighborhood"}),
    "address": ("Address", {"address", "streetaddress", "street", "houseno", "plotno"}),
    "size": ("Size", {"size", "areasize", "plotsize", "landarea", "coveredarea", "sizeofproperty"}),
    "unit": ("Unit", {"unit", "sizeunit", "unitofarea", "areaunit"}),
    "bedrooms": ("Bedrooms", {"bedrooms", "beds", "bedroom", "bed", "br"}),
    "bathrooms": ("Bathrooms", {"bathrooms", "baths", "bathroom", "bath"}),
    "price": ("Asking Price", {"price", "askingprice", "demand", "amount", "cost", "expectedprice", "rate", "priceinpkr", "pricepkr", "demandpkr"}),
    "min_price": ("Lowest Price", {"minprice", "minimumprice", "lowestprice", "finalprice", "lastprice", "bottomprice", "floorprice", "minimum"}),
    "owner_name": ("Owner Name", {"owner", "ownername", "ownersname", "seller", "sellername", "contactperson", "party"}),
    "owner_phone": ("Owner Phone", {"ownerphone", "ownerphoneno", "ownernumber", "phone", "phoneno", "mobile", "mobileno", "contact", "contactno", "contactnumber", "cell", "whatsapp", "number"}),
    "commission": ("Commission %", {"commission", "comm", "commissionpercent", "commissionpct"}),
    "mandate": ("Mandate", {"mandate", "exclusive", "sole"}),
    "status": ("Status", {"status", "availability"}),
    "description": ("Description", {"description", "publicdescription", "details", "about"}),
    "notes": ("Notes", {"notes", "note", "privatenotes", "remarks", "comments", "comment"}),
    "photos": ("Photos", {"photos", "pictures", "images", "photo", "picture", "image", "imagenames", "photonames", "photofilenames"}),
}
INVENTORY_REQUIRED = {"price": "Asking Price (or Demand)", "size": "Size", "location": "Area / Society",
                      "property_type": "Property Type", "owner_name": "Owner Name", "owner_phone": "Owner Phone"}

CLIENT_FIELDS = {
    "name": ("Name", {"name", "clientname", "customer", "customername", "party", "fullname"}),
    "phone": ("Phone", {"phone", "phoneno", "mobile", "mobileno", "contact", "contactno", "contactnumber", "cell", "whatsapp", "number"}),
    "email": ("Email", {"email", "emailaddress", "mail"}),
    "kind": ("Client Type", {"clienttype", "kind", "type", "category"}),
    "source": ("Source", {"source", "reference", "referral", "howfound"}),
    "status": ("Status", {"status", "stage", "pipeline"}),
    "followup": ("Next Follow-up", {"nextfollowup", "followup", "followupdate", "nextcall", "nextdate"}),
    "notes": ("Notes", {"notes", "note", "remarks", "comments", "comment"}),
    "purpose": ("Looking To", {"lookingto", "purpose", "for", "requirement", "buyorrent"}),
    "property_type": ("Property Type", {"propertytype", "wants", "looking", "propertywanted"}),
    "city": ("City", {"city", "town"}),
    "areas": ("Areas", {"areas", "area", "location", "preferredareas", "society"}),
    "budget_min": ("Budget Min", {"budgetmin", "minbudget", "budgetfrom", "minprice"}),
    "budget_max": ("Budget Max", {"budgetmax", "maxbudget", "budget", "budgetupto", "maxprice", "upto"}),
    "size_min": ("Size From", {"sizefrom", "minsize", "sizemin"}),
    "size_max": ("Size To", {"sizeto", "maxsize", "sizemax", "size"}),
    "unit": ("Unit", {"unit", "sizeunit"}),
    "bedrooms": ("Bedrooms", {"bedrooms", "beds", "bedroom", "minbedrooms"}),
}
CLIENT_REQUIRED = {"name": "Name", "phone": "Phone"}


# --------------------------------------------------------------------- data classes
@dataclass
class RowResult:
    row: int
    cells: list
    label: str = ""
    data: dict = None
    requirement: dict = None
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    duplicate: bool = False
    photo_names: list = field(default_factory=list)
    embedded: list = field(default_factory=list)      # [(bytes, extension)]
    photos_found: int = 0

    @property
    def ready(self):
        return not self.errors and not self.duplicate

    @property
    def status(self):
        return "error" if self.errors else "duplicate" if self.duplicate else "ready"


@dataclass
class Analysis:
    kind: str
    header_cells: list = field(default_factory=list)
    mapped: list = field(default_factory=list)        # [(header text, label)]
    ignored: list = field(default_factory=list)
    results: list = field(default_factory=list)
    file_errors: list = field(default_factory=list)

    @property
    def ready(self):
        return [r for r in self.results if r.ready]

    @property
    def problems(self):
        return [r for r in self.results if not r.ready]


# --------------------------------------------------------------------- reading files
def _norm(text):
    return re.sub(r"[^a-z0-9]", "", str(text or "").lower())


def check_zip_safety(path, max_members=3000, max_unpacked_mb=300):
    """Refuse 'zip bombs': huge or endless archives."""
    with zipfile.ZipFile(path) as zf:
        infos = zf.infolist()
        if len(infos) > max_members:
            raise ValueError("the archive has too many files")
        if sum(i.file_size for i in infos) > max_unpacked_mb * 1024 * 1024:
            raise ValueError("the archive is too large once unpacked")


def read_table(path, ext, kind):
    """Returns (rows, embedded). rows = [(excel_row_number, [cells])]; embedded = {row: [(bytes, ext)]}."""
    if ext == ".csv":
        with open(path, "rb") as fh:
            raw = fh.read()
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp1252", errors="replace")
        try:
            dialect = csv.Sniffer().sniff(text[:2048], delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        return [(i, list(r)) for i, r in enumerate(csv.reader(io.StringIO(text), dialect), 1)], {}
    check_zip_safety(path, max_unpacked_mb=150)
    wb = load_workbook(path, data_only=True)
    wanted = "Properties" if kind == "inventory" else "Clients"
    ws = wb[wanted] if wanted in wb.sheetnames else wb.worksheets[0]
    rows = [(i, list(r)) for i, r in enumerate(ws.iter_rows(max_row=min(ws.max_row or 1, 5000), values_only=True), 1)]
    embedded = {}
    for img in getattr(ws, "_images", []):               # pictures pasted into cells
        try:
            row = img.anchor._from.row + 1
            embedded.setdefault(row, []).append((img._data(), (getattr(img, "format", None) or "png").lower()))
        except Exception:
            continue
    return rows, embedded


def _map_columns(cells, fields):
    """column index -> field name (first matching column wins)."""
    lookup = {syn: name for name, (_label, syns) in fields.items() for syn in syns}
    mapped, seen = {}, set()
    for idx, cell in enumerate(cells):
        name = lookup.get(_norm(cell))
        if name and name not in seen:
            mapped[idx] = name
            seen.add(name)
    return mapped


def _find_header(rows, fields):
    for pos, (_num, cells) in enumerate(rows[:10]):
        mapped = _map_columns(cells, fields)
        if len(mapped) >= 2:
            return pos, mapped
    return None, {}


def _blank(value):
    return value is None or (isinstance(value, str) and not value.strip())


def _text(value):
    return "" if value is None else str(value).strip()


def _zip_index(zip_path):
    """lower-case file name -> member name (first one wins)."""
    if not zip_path:
        return None
    index = {}
    with zipfile.ZipFile(zip_path) as zf:
        for info in zf.infolist():
            base = info.filename.replace("\\", "/").rsplit("/", 1)[-1]
            if info.is_dir() or not base or base.startswith(".") or "__MACOSX" in info.filename:
                continue
            index.setdefault(base.lower(), info.filename)
    return index


def _prepare(kind, path, ext, fields, required, analysis):
    """Shared first half: read the file, find the header, report missing columns."""
    try:
        rows, embedded = read_table(path, ext, kind)
    except Exception:
        analysis.file_errors.append("The file could not be read. Save it as .xlsx or .csv and try again.")
        return None
    pos, mapped = _find_header(rows, fields)
    if pos is None:
        analysis.file_errors.append("Could not find the column headings. Use the template: the first row must "
                                    "hold names like Title, Price, Size, Owner Phone.")
        return None
    header_row = rows[pos][1]
    analysis.header_cells = [_text(c) for c in header_row]
    return rows, embedded, pos, mapped, header_row


def _describe_columns(analysis, mapped, header_row, fields):
    for idx, name in mapped.items():
        analysis.mapped.append((_text(header_row[idx]), fields[name][0]))
    analysis.ignored = [_text(c) for i, c in enumerate(header_row) if i not in mapped and not _blank(c)]


# --------------------------------------------------------------------- inventory
def analyse_inventory(path, ext, defaults, existing_keys, zip_path=None):
    a = Analysis("inventory")
    prepared = _prepare("inventory", path, ext, INVENTORY_FIELDS, INVENTORY_REQUIRED, a)
    if not prepared:
        return a
    rows, embedded, pos, mapped, header_row = prepared
    body = rows[pos + 1:]

    # Dealers often call the SIZE column "Area". If most of its values look like sizes, treat it as Size.
    original = list(header_row)
    header_row = list(header_row)
    for idx, cell in enumerate(header_row):
        if _norm(cell) == "area":
            values = [r[idx] for _n, r in body[:30] if idx < len(r) and not _blank(r[idx])]
            if values and sum(bool(parsers.SIZE_LIKE.match(str(v))) for v in values) / len(values) >= 0.6:
                header_row[idx] = "Size"
    mapped = _map_columns(header_row, INVENTORY_FIELDS)
    _describe_columns(a, mapped, original, INVENTORY_FIELDS)
    present = set(mapped.values())
    missing = [label for key, label in INVENTORY_REQUIRED.items() if key not in present]
    if "city" not in present and not defaults.get("city"):
        missing.append("City (or choose a default city below)")
    if missing:
        a.file_errors.append("Missing column(s): " + ", ".join(missing) + ".")
        return a
    col = {name: idx for idx, name in mapped.items()}
    zindex = _zip_index(zip_path) if zip_path else None
    max_rows = current_app.config["MAX_IMPORT_ROWS"]
    seen_keys = set(existing_keys)

    def get(row, name):
        i = col.get(name)
        return row[i] if i is not None and i < len(row) else None

    for rownum, cells in body:
        if all(_blank(c) for c in cells) or _text(cells[0]).lower().startswith(IGNORED_PREFIX) \
                or _text(get(cells, "title")).lower().startswith(IGNORED_PREFIX):
            continue                                               # blank rows and the template examples
        if len(a.results) >= max_rows:
            a.file_errors.append(f"This file has more than {max_rows} properties. Split it into smaller files.")
            return a
        res = RowResult(row=rownum, cells=[_text(c) for c in cells])
        a.results.append(res)
        _check_inventory_row(res, get, cells, defaults, zindex, embedded.get(rownum, []), seen_keys)
    if not a.results and not a.file_errors:
        a.file_errors.append("No property rows were found under the headings.")
    return a


def _check_inventory_row(res, get, cells, defaults, zindex, embedded, seen_keys):
    err, warn = res.errors.append, res.warnings.append

    def attempt(label, func, *args):
        try:
            return func(*args)
        except ValueError as exc:
            err(f"{label}: {exc}")

    ptype_raw = get(cells, "property_type")
    ptype = parsers.map_choice(ptype_raw, parsers.TYPE_ALIASES) if not _blank(ptype_raw) else None
    if not ptype:
        err(f"Property Type: '{_text(ptype_raw)}' is not one of {', '.join(PROPERTY_TYPES)}" if not _blank(ptype_raw)
            else "Property Type is missing")
    purpose_raw = get(cells, "purpose")
    purpose = parsers.map_choice(purpose_raw, parsers.PURPOSE_ALIASES) if not _blank(purpose_raw) else defaults["purpose"]
    if not purpose:
        err(f"Purpose: '{_text(purpose_raw)}' should be sale or rent")

    city_raw = get(cells, "city")
    if _blank(city_raw):
        city = defaults.get("city")
        if not city:
            err("City is missing")
    else:
        city, unknown = parsers.map_city(city_raw, CITIES)
        if unknown:
            warn(f"City '{_text(city_raw)}' is not in the list, saved as Other")
    area = _text(get(cells, "location"))
    if len(area) < 2:
        err("Area / Society is missing")
    area = area[:100]

    size = None
    size_raw = get(cells, "size")
    if _blank(size_raw):
        err("Size is missing")
    else:
        size = attempt("Size", parsers.parse_size, size_raw, defaults["unit"], get(cells, "unit"))
        if size and not 0.5 <= size[0] <= 1_000_000:
            err("Size looks wrong")
            size = None

    price = None
    if _blank(get(cells, "price")):
        err("Asking Price is missing")
    else:
        price = attempt("Asking Price", parsers.parse_price, get(cells, "price"))
        if price is not None and not 1000 <= price <= 100_000_000_000:
            err(f"Asking Price {price:,} looks wrong (write it like 5 crore or 50000000)")
            price = None
    min_price = None
    if not _blank(get(cells, "min_price")):
        min_price = attempt("Lowest Price", parsers.parse_price, get(cells, "min_price"))
        if min_price is not None and price and min_price > price:
            err("Lowest Price is above the Asking Price")

    owner_name = _text(get(cells, "owner_name"))
    if len(owner_name) < 2:
        err("Owner Name is missing")
    phone = parsers.clean_phone(get(cells, "owner_phone"))
    if not phone:
        err("Owner Phone is missing or not a valid number" if not _blank(get(cells, "owner_phone")) else "Owner Phone is missing")

    beds = baths = 0
    if ptype != "plot":
        beds = attempt("Bedrooms", parsers.parse_int, get(cells, "bedrooms")) or 0
        baths = attempt("Bathrooms", parsers.parse_int, get(cells, "bathrooms")) or 0
    commission = attempt("Commission", parsers.parse_percent, get(cells, "commission"))
    if commission is None:
        commission = defaults["commission"]
    mandate = "sole" if "sole" in _text(get(cells, "mandate")).lower() or _text(get(cells, "mandate")).lower() in ("yes", "exclusive") else "open"
    status_raw = get(cells, "status")
    status = "available"
    if not _blank(status_raw):
        status = parsers.map_choice(status_raw, parsers.INVENTORY_STATUS_ALIASES)
        if not status:
            err(f"Status: '{_text(status_raw)}' should be one of {', '.join(INVENTORY_STATUSES)}")

    title = _text(get(cells, "title"))
    if size and ptype and area and len(title) < 5:
        title = f"{size[0]:g} {size[1].title() if size[1] in ('marla', 'kanal') else size[1]} {ptype.title()} in {area}"
        title += " for Rent" if purpose == "rent" else ""
        warn("No title given, one was created")
    res.label = title[:120] or f"Row {res.row}"
    if len(title) > 120:
        title = title[:120]

    names = IMAGE_EXT.findall(_text(get(cells, "photos")))
    res.photo_names = [n.strip() for n in names]
    res.embedded = list(embedded)
    for name in res.photo_names:
        if zindex is None:
            warn(f"Photo '{name}' is listed but no photo ZIP was uploaded")
        elif name.lower() not in zindex:
            warn(f"Photo '{name}' was not found in the ZIP")
        else:
            res.photos_found += 1
    res.photos_found += len(res.embedded)

    if res.errors:
        return
    res.data = dict(title=title, purpose=purpose, property_type=ptype, city=city, area=area,
                    address=_text(get(cells, "address"))[:200], size_value=size[0], size_unit=size[1],
                    size_sqft=to_sqft(size[0], size[1]), bedrooms=beds, bathrooms=baths, asking_price=price,
                    min_price=min_price, owner_name=owner_name[:100], owner_phone=phone, commission_pct=commission,
                    mandate=mandate, status=status, description=_text(get(cells, "description"))[:3000],
                    notes=_text(get(cells, "notes"))[:2000])
    key = (title.lower(), city, area.lower(), price, parsers.phone_digits(phone))
    if key in seen_keys:
        res.duplicate = True
    seen_keys.add(key)


def inventory_key(item):
    return (item.title.lower(), item.city, item.area.lower(), item.asking_price, parsers.phone_digits(item.owner_phone))


# --------------------------------------------------------------------- clients
def analyse_clients(path, ext, defaults, existing_phones):
    a = Analysis("clients")
    prepared = _prepare("clients", path, ext, CLIENT_FIELDS, CLIENT_REQUIRED, a)
    if not prepared:
        return a
    rows, _embedded, pos, mapped, header_row = prepared
    _describe_columns(a, mapped, header_row, CLIENT_FIELDS)
    present = set(mapped.values())
    missing = [label for key, label in CLIENT_REQUIRED.items() if key not in present]
    if missing:
        a.file_errors.append("Missing column(s): " + ", ".join(missing) + ".")
        return a
    col = {name: idx for idx, name in mapped.items()}
    max_rows = current_app.config["MAX_IMPORT_ROWS"]
    seen = set(existing_phones)

    def get(row, name):
        i = col.get(name)
        return row[i] if i is not None and i < len(row) else None

    for rownum, cells in rows[pos + 1:]:
        if all(_blank(c) for c in cells) or _text(get(cells, "name")).lower().startswith(IGNORED_PREFIX):
            continue
        if len(a.results) >= max_rows:
            a.file_errors.append(f"This file has more than {max_rows} clients. Split it into smaller files.")
            return a
        res = RowResult(row=rownum, cells=[_text(c) for c in cells])
        a.results.append(res)
        _check_client_row(res, get, cells, defaults, seen)
    if not a.results and not a.file_errors:
        a.file_errors.append("No client rows were found under the headings.")
    return a


def _check_client_row(res, get, cells, defaults, seen_phones):
    err, warn = res.errors.append, res.warnings.append

    def attempt(label, func, *args):
        try:
            return func(*args)
        except ValueError as exc:
            err(f"{label}: {exc}")

    name = _text(get(cells, "name"))
    if len(name) < 2:
        err("Name is missing")
    res.label = name or f"Row {res.row}"
    phone = parsers.clean_phone(get(cells, "phone"))
    if not phone:
        err("Phone is missing or not a valid number" if not _blank(get(cells, "phone")) else "Phone is missing")
    email = _text(get(cells, "email")).lower()
    if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        warn(f"Email '{email}' looks wrong and was left out")
        email = ""
    kind = parsers.map_choice(get(cells, "kind"), parsers.CLIENT_KIND_ALIASES) if not _blank(get(cells, "kind")) else "buyer"
    if not kind:
        warn(f"Client type '{_text(get(cells, 'kind'))}' not understood, saved as buyer")
        kind = "buyer"
    source = _text(get(cells, "source")).lower()
    source = source if source in CLIENT_SOURCES else "other"
    status = "new"
    if not _blank(get(cells, "status")):
        status = parsers.map_choice(get(cells, "status"), parsers.CLIENT_STATUS_ALIASES)
        if not status:
            err(f"Status: '{_text(get(cells, 'status'))}' should be one of {', '.join(label for _k, label in PIPELINE)}")
    followup = attempt("Next Follow-up", parsers.parse_date, get(cells, "followup"))
    if status in ("closed", "lost"):
        followup = None

    purpose_raw = get(cells, "purpose")
    purpose = parsers.map_choice(purpose_raw, parsers.PURPOSE_ALIASES) if not _blank(purpose_raw) else defaults["purpose"]
    if not purpose:
        err(f"Looking To: '{_text(purpose_raw)}' should be Buy or Rent")
    ptype = ""
    if not _blank(get(cells, "property_type")):
        ptype = parsers.map_choice(get(cells, "property_type"), parsers.TYPE_ALIASES)
        if not ptype:
            err(f"Property Type: '{_text(get(cells, 'property_type'))}' is not one of {', '.join(PROPERTY_TYPES)}")
    city = ""
    if not _blank(get(cells, "city")):
        city, unknown = parsers.map_city(get(cells, "city"), CITIES)
        if unknown:
            warn(f"City '{_text(get(cells, 'city'))}' is not in the list, saved as Other")
    areas = ", ".join(a.strip() for a in _text(get(cells, "areas")).split(",") if a.strip())[:200]
    bmin = attempt("Budget Min", parsers.parse_price, get(cells, "budget_min")) if not _blank(get(cells, "budget_min")) else None
    bmax = attempt("Budget Max", parsers.parse_price, get(cells, "budget_max")) if not _blank(get(cells, "budget_max")) else None
    if bmin and bmax and bmin > bmax:
        err("Budget Min is above Budget Max")
    unit_hint = get(cells, "unit")
    smin = smax = None
    unit = defaults["unit"]
    for label, column in (("Size From", "size_min"), ("Size To", "size_max")):
        if not _blank(get(cells, column)):
            parsed = attempt(label, parsers.parse_size, get(cells, column), defaults["unit"], unit_hint)
            if parsed:
                unit = parsed[1]
                smin, smax = (parsed[0], smax) if column == "size_min" else (smin, parsed[0])
    if smin and smax and smin > smax:
        err("Size From is above Size To")
    beds = attempt("Bedrooms", parsers.parse_int, get(cells, "bedrooms"))

    digits = parsers.phone_digits(phone) if phone else ""
    if res.errors:
        return
    res.data = dict(name=name[:100], phone=phone, email=email[:120], kind=kind, source=source, status=status,
                    next_followup=followup, notes=_text(get(cells, "notes"))[:2000])
    if any((bmin, bmax, city, areas, ptype)):
        res.requirement = dict(purpose=purpose, property_type=ptype, city=city, areas=areas, budget_min=bmin,
                               budget_max=bmax, size_min=smin, size_max=smax, size_unit=unit, bedrooms_min=beds)
    if digits in seen_phones:
        res.duplicate = True
    seen_phones.add(digits)


# --------------------------------------------------------------------- reports and templates
def _safe_cell(value):
    text = str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text      # stop spreadsheet formula tricks


def problems_csv(analysis):
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["Excel row", "Problem"] + analysis.header_cells)
    for r in analysis.problems:
        reason = "; ".join(r.errors) if r.errors else "Duplicate: already in your list"
        writer.writerow([r.row, _safe_cell(reason)] + [_safe_cell(c) for c in r.cells])
    return out.getvalue()


def build_template(kind):
    wb = Workbook()
    ws = wb.active
    if kind == "inventory":
        ws.title = "Properties"
        fields, example_rows = INVENTORY_FIELDS, [
            ["EXAMPLE 10 Marla house DHA (delete this row)", "sale", "house", "Lahore", "DHA Phase 5", "Street 12", 10, "marla", 4, 3,
             "4.5 crore", "4.2 crore", "Mr Owner", "0300 1234567", 2, "open", "available", "Corner house with garden.", "Owner is flexible", "house1.jpg, house1b.jpg"],
            ["EXAMPLE 1 Kanal plot Bahria (delete this row)", "sale", "plot", "Rawalpindi", "Bahria Town Phase 8", "", "1 kanal", "", "", "",
             "9 crore", "", "Mrs Owner", "0345 7654321", 1.5, "sole", "available", "", "", ""]]
        lists = {"B": "sale,rent", "C": ",".join(PROPERTY_TYPES), "D": ",".join(CITIES), "H": ",".join(SIZE_UNITS),
                 "P": "open,sole", "Q": ",".join(INVENTORY_STATUSES)}
        notes = ["HOW TO FILL THIS SHEET",
                 "One property per row. Delete the two EXAMPLE rows (or leave them: rows starting with EXAMPLE are skipped).",
                 "Required: Property Type, Area / Society, Size, Asking Price, Owner Name, Owner Phone (City too, unless you pick a default city while importing).",
                 "Prices can be written like 4.5 crore, 75 lakh or 45000000.",
                 "Size can be a number with the Unit column, or text like '10 marla', '1 kanal 5 marla', '1200 sq ft'.",
                 "Photos: type the file names (house1.jpg, house1b.jpg) and upload a ZIP with those files, OR paste the pictures into the Excel row.",
                 "Up to 300 properties per file. Maximum 8 photos per property.",
                 "Pictures are never fetched from web links for safety. Put the image files in the ZIP instead."]
    else:
        ws.title = "Clients"
        fields, example_rows = CLIENT_FIELDS, [
            ["EXAMPLE Kamran (delete this row)", "0321 5556667", "kamran@example.com", "buyer", "referral", "following up", "15/12/2026",
             "Wants to buy before March", "buy", "house", "Lahore", "DHA, Bahria", "3 crore", "5 crore", 8, 12, "marla", 3]]
        lists = {"D": "buyer,seller,tenant,investor", "E": ",".join(CLIENT_SOURCES), "F": ",".join(k for k, _ in PIPELINE),
                 "I": "buy,rent", "J": ",".join(PROPERTY_TYPES), "K": ",".join(CITIES), "Q": ",".join(SIZE_UNITS)}
        notes = ["HOW TO FILL THIS SHEET",
                 "One client per row. Required: Name and Phone. Phone numbers that are already in your clients are skipped.",
                 "The requirement columns (Looking To ... Bedrooms) are optional. If you fill any of them, a requirement is created for that client.",
                 "Dates as DD/MM/YYYY. Budgets like 3 crore or 75 lakh.",
                 "Up to 300 clients per file."]
    header_fill = PatternFill("solid", fgColor="0B1B3A")
    for i, (label, _syn) in enumerate(fields.values(), 1):
        cell = ws.cell(row=1, column=i, value=label)
        cell.font, cell.fill = Font(bold=True, color="FFFFFF"), header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.column_dimensions[cell.column_letter].width = max(14, len(label) + 4)
    for r in example_rows:
        ws.append(r)
    ws.freeze_panes = "A2"
    for column, options in lists.items():
        dv = DataValidation(type="list", formula1=f'"{options}"', allow_blank=True)
        ws.add_data_validation(dv)
        dv.add(f"{column}2:{column}301")
    guide = wb.create_sheet("Instructions")
    guide.column_dimensions["A"].width = 120
    for line in notes:
        guide.append([line])
    guide["A1"].font = Font(bold=True, size=13)
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf
