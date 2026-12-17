"""AI price estimator: loads the trained model (home_price_model.pkl) and turns a form into a price.

The model comes from the Home-price-predictor project. It is a saved scikit-learn model that takes a
table with these exact columns (spelling and spaces matter):
    TYPE, AREA, PURPOSE, LOCATION, BUILD IN YEAR, BEDROOMS, BATHROOMS, PARKING SPACES
Put the file at  ml/home_price_model.pkl  (or set PRICE_MODEL_PATH in .env).
Lahore has its own model, ml/lahore_price_model.pkl (LAHORE_MODEL_PATH), with fewer columns; each model
gets only the columns it was trained with.
"""
import os
import threading

from flask import current_app

FEATURE_COLUMNS = ["TYPE", "AREA", "PURPOSE", "LOCATION", "BUILD IN YEAR", "BEDROOMS", "BATHROOMS", "PARKING SPACES"]
PURPOSE_TEXT = {"sale": "for sale", "rent": "for rent"}     # words the model was trained with
TYPES = ["House", "Flat", "Upper Portion", "Lower Portion", "Farm House"]   # property types in the training data
SQFT_PER = {"sq ft": 1, "sq yd": 9, "marla": 225, "kanal": 4500}             # the training data counts 1 marla = 225 sq ft

# Each city has its own model file (config key). Islamabad covers sale + rent of all TYPES; Lahore was
# trained on 2025 Zameen listings of houses for sale only (see train_model.py), so it only prices those.
MODELS = {"Islamabad": "PRICE_MODEL_PATH", "Lahore": "LAHORE_MODEL_PATH"}
LIMITS = {"Lahore": {"purpose": "sale", "property_type": "House"}}

_lock = threading.Lock()
_caches = {}


class EstimatorUnavailable(Exception):
    """The model file is missing or could not be opened."""


class NotCovered(Exception):
    """The city's model was not trained on this kind of property (e.g. Lahore rent)."""


def _load(city="Islamabad"):
    path = current_app.config.get(MODELS[city])
    mtime = os.path.getmtime(path) if path and os.path.exists(path) else None
    with _lock:
        cache = _caches.setdefault(city, {"path": None, "mtime": None, "model": None, "features": None,
                                          "error": None, "locations": None})
        if cache["path"] == path and cache["mtime"] == mtime and (cache["model"] or cache["error"]):
            return cache
        cache.update(path=path, mtime=mtime, model=None, features=None, error=None, locations=None)
        if mtime is None:
            cache["error"] = f"The {city} model file was not found at {path}."
            return cache
        try:
            import joblib
            loaded = joblib.load(path)
            # The notebook saves (model, feature_names); accept a bare model too.
            model, features = loaded if isinstance(loaded, (tuple, list)) and len(loaded) == 2 else (loaded, None)
            cache.update(model=model, features=list(features) if features is not None else None)
            cache["locations"] = _locations_in(model)
        except Exception as exc:               # wrong scikit-learn version, damaged file...
            current_app.logger.exception("Could not load the %s price model", city)
            cache["error"] = f"The {city} model file could not be opened ({type(exc).__name__}). {exc}"
        return cache


def status():
    """(ready, message) - ready when at least one city's model works; the message explains what is missing."""
    states = {city: _load(city) for city in MODELS}
    if not any(s["model"] is not None for s in states.values()):
        return False, " ".join(s["error"] for s in states.values() if s["error"])
    return True, None


def cities():
    """Cities whose model is loaded, e.g. ["Islamabad", "Lahore"]."""
    return [city for city in MODELS if _load(city)["model"] is not None]


def _locations_in(model):
    """Location names a model has seen, read from its one-hot encoder."""
    try:
        steps = getattr(model, "named_steps", None)
        encoders = []
        for step in (steps.values() if steps else [model]):
            encoders.append(step)
            encoders.extend(t[1] for t in getattr(step, "transformers_", []) or [])
        for enc in encoders:
            for sub in ([enc] + [s[1] for s in getattr(enc, "steps", [])]):
                names = getattr(sub, "feature_names_in_", None)
                cats = getattr(sub, "categories_", None)
                if names is not None and cats is not None and "LOCATION" in list(names):
                    return sorted(str(c) for c in cats[list(names).index("LOCATION")])
    except Exception:
        pass
    return []


def known_locations():
    """Every location any loaded model has seen (used for the suggestions list and validation)."""
    names = set()
    for city in MODELS:
        names.update(_load(city)["locations"] or [])
    return sorted(names)


def city_for(location):
    """Which city's model knows this location: the city named in it first ("..., Lahore, Punjab" -> Lahore),
    then any model that has seen it (Islamabad first), or None."""
    location = location.strip()
    for city in MODELS:
        if f", {city}," in f"{location}," and location in (_load(city)["locations"] or []):
            return city
    for city in MODELS:
        if location in (_load(city)["locations"] or []):
            return city
    return None


def area_for_model(size_value, size_unit):
    """The model's AREA column is square feet, with 1 marla = 225 sq ft (checked against the dataset:
    5 marla = 1125, 10 marla = 2250, 1 kanal = 4500). This is separate from MARLA_SQFT used elsewhere."""
    return round(size_value * SQFT_PER[size_unit], 2)


def predict_price(*, property_type, size_value, size_unit, purpose, location, built_year, bedrooms, bathrooms, parking):
    """Estimated price in PKR (monthly rent if purpose is 'rent'), from the model of the location's city."""
    import pandas as pd
    city = city_for(location) or "Islamabad"
    state = _load(city)
    if state["model"] is None:
        raise EstimatorUnavailable(state["error"])
    limits = LIMITS.get(city, {})
    if (limits.get("purpose", purpose) != purpose) or (limits.get("property_type", property_type) != property_type):
        raise NotCovered(f"{city} estimates are only available for houses for sale (that is all the {city} data covers).")
    row = {"TYPE": property_type, "AREA": area_for_model(size_value, size_unit), "PURPOSE": PURPOSE_TEXT[purpose],
           "LOCATION": location.strip(), "BUILD IN YEAR": int(built_year), "BEDROOMS": int(bedrooms),
           "BATHROOMS": int(bathrooms), "PARKING SPACES": int(parking)}
    frame = pd.DataFrame([row])
    wanted = state["features"]
    if wanted and all(c in frame.columns for c in wanted):
        frame = frame[wanted]                      # same columns, same order the model was trained with
    value = float(state["model"].predict(frame)[0])
    return max(0, int(round(value)))
