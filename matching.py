"""Requirement matching: understand a typed requirement ("10 marla house DHA Lahore up to 5 crore"),
score the dealer's inventory against it, and explain every score. Works offline, no API key needed."""
import re
from dataclasses import dataclass, field

import parsers
from formatting import format_pkr
from models import CITIES, ACTIVE_PIPELINE, Client, InventoryItem, Requirement, to_sqft

CITY_ALIASES = {"lhr": "Lahore", "isb": "Islamabad", "khi": "Karachi", "pindi": "Rawalpindi", "rwp": "Rawalpindi",
                "fsd": "Faisalabad", **{c.lower(): c for c in CITIES if c != "Other"}}
POPULAR_AREAS = ["DHA", "Bahria Town", "Bahria Enclave", "Bahria Orchard", "Gulberg", "Johar Town", "Model Town",
                 "Wapda Town", "Valencia", "Askari", "Cantt", "Clifton", "Gulshan-e-Iqbal", "North Nazimabad",
                 "Defence", "Lake City", "Park View", "Faisal Town", "Garden Town", "Iqbal Town", "Township",
                 "Pak Arab", "Canal Road", "Raiwind Road", "Sabzazar", "Allama Iqbal Town", "Satellite Town",
                 "F-6", "F-7", "F-8", "F-10", "F-11", "G-9", "G-10", "G-11", "E-11", "I-8", "I-10", "D-12", "PWD", "Gulraiz",
                 "Chaklala", "Saddar", "Scheme 33", "Gulistan-e-Johar", "PECHS", "Korangi"]
TYPE_WORDS = [("farmhouse", r"farm\s*house|farmhouse"),
              ("house", r"houses?|homes?|kothi|kothis|bungalows?|villas?|ghar|makan"),
              ("flat", r"flats?|apartments?|apts?"),
              ("plot", r"plots?|land|zameen"),
              ("shop", r"shops?|offices?|commercial|showroom|plaza|dukan")]
RENT_WORDS = r"\b(rent|rental|kiraya|kiraye|lease|rented)\b"
BUY_WORDS = r"\b(buy|purchase|sale|sell|kharid\w*|khareed\w*)\b"
MAX_WORDS = r"\b(under|below|upto|up to|max|maximum|within|less than|not more than|at most|atmost|budget|tak|se kam)\b"
MIN_WORDS = r"\b(above|over|min|minimum|atleast|at least|from|starting|more than|se zyada|se upar)\b"
APPROX_WORDS = r"\b(around|approx|approximately|about|roughly|qareeb|ke aas paas)\b"
STOP_TOKENS = {"the", "a", "an", "with", "for", "and", "or", "ya", "aur", "ka", "ki", "ke", "wala", "wali", "chahiye",
               "chahie", "hai", "hain", "me", "mein", "main", "in", "near", "at", "of", "to", "ho", "i", "need", "want",
               "looking", "required", "requirement", "client", "wants", "ko", "se", "bhi", "koi", "acha", "achi"}

PRICE = re.compile(r"(\d+(?:\.\d+)?)\s*(crores?|cr|karor|lakhs?|lacs?|lac|million|mn|hazaar|hazar|thousand|k)\b")
SIZE = re.compile(r"(\d+(?:\.\d+)?)(?:\s*(?:to|-|\u2013)\s*(\d+(?:\.\d+)?))?\s*(\+)?\s*"
                  r"(marlas?|marlay|kanals?|sq\.?\s?ft|sqft|sft|square\s*feet|sq\.?\s?yd|sqyd|square\s*yards?|gaz|yards?)\b")
BEDS = re.compile(r"(\d+)\s*(\+)?\s*(?:bedrooms?|beds?|br|bhk|kamr[ea]n?|kamron)\b")
BARE_PRICE = re.compile(r"(?<![\d.])(\d{5,12})(?![\d.])")
RS_PRICE = re.compile(r"(?:rs\.?|pkr)\s*(\d{4,12})")


@dataclass
class Parsed:
    fields: dict
    warnings: list = field(default_factory=list)

    @property
    def understood(self):
        f = self.fields
        return bool(f["property_type"] or f["city"] or f["areas"] or f["budget_min"] or f["budget_max"]
                    or f["size_min"] or f["size_max"] or f["bedrooms_min"])

    @property
    def summary(self):
        return Requirement(**self.fields).summary


def _norm_area(text):
    return re.sub(r"\s+", " ", text.lower().replace("-", " ").replace("_", " ")).strip()


def parse_prompt(text, known_areas=()):
    """Turn free text into requirement fields. Never guesses silently: doubts go into `warnings`."""
    original = re.sub(r"(?<=\d),(?=\d{3})", "", (text or "")[:500])
    t = " " + original.lower().replace("\u2013", "-") + " "
    warnings = []
    f = dict(purpose="sale", property_type="", city="", areas="", budget_min=None, budget_max=None, size_min=None,
             size_max=None, size_unit="marla", bedrooms_min=None, payment="any", urgency="normal", notes="")
    spans = []                                                    # parts of the text we understood

    def take(match_obj):
        spans.append(match_obj.span())
        return match_obj

    if re.search(RENT_WORDS, t):
        f["purpose"] = "rent"
    if re.search(r"\b(urgent|urgently|jaldi|asap)\b", t):
        f["urgency"] = "urgent"
    if re.search(r"\b(cash)\b", t):
        f["payment"] = "cash"
    elif re.search(r"\b(instal?ments?|installments?|qist|qiston|qisat)\b", t):
        f["payment"] = "instalments"

    for ptype, pattern in TYPE_WORDS:                              # property type: first one mentioned wins
        m = re.search(rf"\b(?:{pattern})\b", t)
        if m:
            f["property_type"] = ptype
            take(m)
            break

    for word, city in CITY_ALIASES.items():
        m = re.search(rf"\b{word}\b", t)
        if m:
            f["city"] = city
            take(m)
            break

    sizes = []                                                     # sizes first, so "10 marla" is not mistaken for a price
    for m in SIZE.finditer(t):
        sizes.append(m)
        take(m)
    if sizes:
        first = sizes[0]
        unit = parsers.normalize_unit(first.group(3 + 1)) or "marla"
        lo, hi, plus = float(first.group(1)), first.group(2), first.group(3)
        if len(sizes) >= 2 and unit == "kanal" and parsers.normalize_unit(sizes[1].group(4)) == "marla" \
                and sizes[1].start() - first.end() <= 6:
            lo, unit, hi, plus = lo * 20 + float(sizes[1].group(1)), "marla", None, None
        f["size_unit"] = unit
        ctx = t[max(0, first.start() - 16):first.start()]            # words right before the size only
        if hi:
            f["size_min"], f["size_max"] = sorted((lo, float(hi)))[0], sorted((lo, float(hi)))[1]
        elif plus or re.search(r"(above|over|min|minimum|atleast|at least|more than|from)\s*$", ctx):
            f["size_min"] = lo
        elif re.search(r"(under|below|upto|up to|max|maximum|within|less than|at most|atmost)\s*$", ctx) \
                or re.match(r"\s*(tak|se kam)\b", t[first.end():first.end() + 9]):
            f["size_max"] = lo
        else:
            f["size_min"] = f["size_max"] = lo                      # "10 marla" means about 10

    m = BEDS.search(t)
    if m:
        take(m)
        f["bedrooms_min"] = int(m.group(1))

    prices, last_unit = [], None                                   # prices = [(start, end, value)]
    consumed = list(spans)
    for m in PRICE.finditer(t):
        if any(s[0] <= m.start() < s[1] for s in consumed):
            continue
        unit = parsers.PRICE_UNITS[m.group(2)]
        value = float(m.group(1)) * unit
        # "1 crore 50 lakh" is one price (the unit gets smaller); "3 crore and 4 crore" are two prices
        if prices and last_unit and unit < last_unit and m.start() - prices[-1][1] <= 8 \
                and re.fullmatch(r"\s*(and|aur|,)?\s*", t[prices[-1][1]:m.start()]):
            prices[-1] = (prices[-1][0], m.end(), prices[-1][2] + value)
        else:
            prices.append((m.start(), m.end(), value))
        last_unit = unit
    minimum = 10_000 if f["purpose"] == "rent" else 100_000
    for pattern in (RS_PRICE, BARE_PRICE):
        for m in pattern.finditer(t):
            value = float(m.group(1))
            if value >= (1000 if pattern is RS_PRICE else minimum) and not any(s[0] <= m.start() < s[1] for s in consumed + [(p[0], p[1]) for p in prices]):
                prices.append((m.start(), m.end(), value))
    prices.sort()
    if len(prices) >= 2:
        values = sorted(p[2] for p in prices[:2])
        f["budget_min"], f["budget_max"] = int(values[0]), int(values[1])
        spans.extend((p[0], p[1]) for p in prices[:2])
        if len(prices) > 2:
            warnings.append("More than two prices found; used the first two as the budget range.")
    elif prices:
        start, end, value = prices[0]
        spans.append((start, end))
        before, after = t[max(0, start - 20):start], t[end:end + 14]
        if re.search(APPROX_WORDS, before + " " + after):
            f["budget_min"], f["budget_max"] = int(value * 0.9), int(value * 1.1)
            warnings.append(f"'around {format_pkr(value)}' was read as {format_pkr(value * 0.9)} to {format_pkr(value * 1.1)}.")
        elif re.match(r"\s*(tak|se kam)\b", after) or (not re.match(r"\s*(se zyada|se upar)\b", after) and re.search(MAX_WORDS, before)):
            f["budget_max"] = int(value)
        elif re.match(r"\s*(se zyada|se upar|\+)", after) or re.search(MIN_WORDS, before):
            f["budget_min"] = int(value)
        else:
            f["budget_max"] = int(value)
            warnings.append(f"Read {format_pkr(value)} as the maximum budget.")

    known = {_norm_area(a): a for a in list(known_areas) + POPULAR_AREAS if a}
    norm_t = _norm_area(t)
    areas = []
    taken = []
    for norm in sorted(known, key=len, reverse=True):              # longest names first ("bahria town" before "bahria")
        m = re.search(rf"(?<![a-z0-9]){re.escape(norm)}(?![a-z0-9])(\s+(?:phase|ph|sector)\s*\w+)?", norm_t)
        if m and not any(a <= m.start() < b for a, b in taken):
            taken.append(m.span())
            extra = (m.group(1) or "").strip()
            areas.append(known[norm] + (" " + extra.title().replace("Ph ", "Phase ") if extra else ""))
    if not areas:                                                   # unknown place name after "in / mein / near"
        residue = t
        for a, b in sorted(spans, reverse=True):
            residue = residue[:a] + " | " + residue[b:]
        m = re.search(r"\b(?:in|mein|main|near)\s+([a-z][a-z\-]*(?:\s+[a-z][a-z\-]*){0,2})", residue)
        if m:
            words = [w for w in m.group(1).split() if w not in STOP_TOKENS]
            guess = " ".join(words).strip()
            if len(guess) >= 3 and not re.search(RENT_WORDS + "|" + BUY_WORDS, guess):
                areas.append(guess.title())
                warnings.append(f"Area '{guess.title()}' was guessed from your words. Check it is right.")
    f["areas"] = ", ".join(areas)

    if not (f["property_type"] or f["city"] or f["areas"] or f["budget_min"] or f["budget_max"] or f["size_min"]
            or f["size_max"] or f["bedrooms_min"]):
        warnings.append("I could not find a property type, place, budget, size or bedrooms in that text.")
    else:
        if not f["city"] and not f["areas"]:
            warnings.append("No city or area found: properties from every city are considered.")
        if not f["budget_min"] and not f["budget_max"]:
            warnings.append("No budget found: price is not used for ranking.")
    return Parsed(fields=f, warnings=warnings)


# ---------------------------------------------------------------------------- scoring
@dataclass
class Match:
    item: object
    score: int
    label: str
    reasons: list = field(default_factory=list)       # [("ok" | "warn", text)]
    tags: list = field(default_factory=list)          # "stretch", "negotiable"


def _unit_amount(sqft, unit):
    return round(sqft / to_sqft(1, unit), 2)


def score_item(req, item):
    """Return a Match, or None when the property cannot suit the requirement at all."""
    if item.purpose != req.purpose:
        return None
    if req.property_type and item.property_type != req.property_type:
        return None
    if req.city and item.city != req.city:
        return None
    reasons, tags, earned, possible, area_missed = [], [], 0.0, 0.0, False

    lo, hi, price = req.budget_min, req.budget_max, item.asking_price
    if lo or hi:
        possible += 35
        if hi and price > hi:
            over = (price - hi) / hi
            if item.min_price and item.min_price <= hi:
                earned += 28
                tags.append("negotiable")
                reasons.append(("ok", f"Asking {format_pkr(price)} is above budget, but the owner accepts {format_pkr(item.min_price)}"))
            elif over <= 0.15:
                earned += 18 if over <= 0.10 else 8
                tags.append("stretch")
                reasons.append(("warn", f"{over:.0%} over budget ({format_pkr(price)})"))
            else:
                return None
        elif lo and price < lo:
            earned += 30
            reasons.append(("ok", f"{format_pkr(price)} is below the budget range"))
        else:
            earned += 35
            reasons.append(("ok", f"Within budget ({format_pkr(price)})"))

    areas = [_norm_area(a) for a in (req.areas or "").split(",") if a.strip()]
    if areas:
        possible += 25
        where = _norm_area(item.area)
        if any(a in where or where in a for a in areas):
            earned += 25
            reasons.append(("ok", f"Area matches ({item.area})"))
        else:
            area_missed = True
            reasons.append(("warn", f"Different area ({item.area})"))

    if req.size_min or req.size_max:
        possible += 20
        unit = req.size_unit or "marla"
        size = _unit_amount(item.size_sqft, unit)
        low, high = req.size_min or 0, req.size_max or float("inf")
        if low and high == low:
            low, high = low * 0.95, high * 1.05                      # "10 marla" accepts 9.5 to 10.5
        if low <= size <= high:
            earned += 20
            reasons.append(("ok", f"Size fits ({size:g} {unit})"))
        else:
            bound = low if size < low else high
            gap = abs(size - bound) / bound if bound else 1
            word = "smaller" if size < low else "larger"
            if gap <= 0.15:
                earned += 12
            elif gap <= 0.30:
                earned += 5
            reasons.append(("warn", f"{abs(size - bound):.1f} {unit} {word} than wanted ({size:g} {unit})"))

    if req.bedrooms_min and item.property_type in ("house", "flat", "farmhouse"):
        possible += 15
        have, need = item.bedrooms or 0, req.bedrooms_min
        if have >= need:
            earned += 15
            reasons.append(("ok", f"{have} bedrooms"))
        elif have == need - 1:
            earned += 7
            reasons.append(("warn", f"1 bedroom fewer ({have})"))
        else:
            reasons.append(("warn", f"Only {have} bedrooms"))

    score = round(earned / possible * 100) if possible else 100
    if area_missed:
        score = min(score, 60)                                        # the wrong area can never be a "good" match
    if score < 40:
        return None
    label = "Excellent match" if score >= 85 else "Good match" if score >= 65 else "Possible match"
    return Match(item=item, score=score, label=label, reasons=reasons, tags=tags)


def find_matches(req, agent_id, include_on_hold=False):
    statuses = ["available"] + (["on_hold"] if include_on_hold else [])
    items = InventoryItem.query.filter(InventoryItem.agent_id == agent_id, InventoryItem.status.in_(statuses)).all()
    found = [m for m in (score_item(req, i) for i in items) if m]
    return sorted(found, key=lambda m: (-m.score, m.item.asking_price))


def known_areas_for(agent_id):
    return sorted({a for (a,) in InventoryItem.query.with_entities(InventoryItem.area).filter_by(agent_id=agent_id)})


def clients_for_item(item, agent_id, limit=None):
    """Which of the dealer's active clients would this property suit? Best requirement per client."""
    if item.status != "available":
        return []
    reqs = (Requirement.query.join(Client).filter(Client.agent_id == agent_id, Client.status.in_(ACTIVE_PIPELINE),
                                                  Requirement.is_active.is_(True)).all())
    best = {}
    for req in reqs:
        m = score_item(req, item)
        if m and (req.client_id not in best or m.score > best[req.client_id][1].score):
            best[req.client_id] = (req, m)
    rows = sorted(best.values(), key=lambda pair: -pair[1].score)
    return [(req.client, req, m) for req, m in rows][:limit]


# ---------------------------------------------------------------------------- WhatsApp
def wa_number(phone):
    """03215556667 or +92 321 5556667 -> 923215556667 (what wa.me expects)."""
    digits = re.sub(r"\D", "", phone or "")
    if digits.startswith("00"):
        digits = digits[2:]
    if digits.startswith("0"):
        digits = "92" + digits[1:]
    return digits


def whatsapp_draft(client_name, matches, link_for):
    """A friendly message with the top 3 properties. Only public facts: never owner details or lowest price."""
    lines = [f"Assalam o Alaikum {client_name or ''}".strip() + ",",
             "Here are properties that match your requirement:", ""]
    for n, m in enumerate(matches[:3], 1):
        i = m.item
        unit_text = f"{i.size_value:g} {i.size_unit}"
        price = format_pkr(i.asking_price) + ("/month" if i.purpose == "rent" else "")
        line = f"{n}. {i.title}\n   {i.area}, {i.city} | {unit_text} | {price}"
        if i.property_type != "plot" and i.bedrooms:
            line += f" | {i.bedrooms} bed"
        link = link_for(i)
        if link:
            line += f"\n   {link}"
        lines.append(line)
    lines += ["", "Let me know which one you would like to visit."]
    return "\n".join(lines)
