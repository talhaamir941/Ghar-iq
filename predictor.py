"""AI price estimator: loads the trained model (home_price_model.pkl) and turns a form into a price.

The model comes from the Home-price-predictor project. It is a saved scikit-learn model that takes a
table with these exact columns (spelling and spaces matter):
    TYPE, AREA, PURPOSE, LOCATION, BUILD IN YEAR, BEDROOMS, BATHROOMS, PARKING SPACES
Put the file at  ml/home_price_model.pkl  (or set PRICE_MODEL_PATH in .env).
"""
import os
import threading

from flask import current_app

FEATURE_COLUMNS = ["TYPE", "AREA", "PURPOSE", "LOCATION", "BUILD IN YEAR", "BEDROOMS", "BATHROOMS", "PARKING SPACES"]
PURPOSE_TEXT = {"sale": "for sale", "rent": "for rent"}     # words the model was trained with
TYPES = ["House", "Flat", "Upper Portion", "Lower Portion", "Farm House"]   # property types in the training data
SQFT_PER = {"sq ft": 1, "sq yd": 9, "marla": 225, "kanal": 4500}             # the training data counts 1 marla = 225 sq ft

_lock = threading.Lock()
_cache = {"path": None, "mtime": None, "model": None, "features": None, "error": None}


class EstimatorUnavailable(Exception):
    """The model file is missing or could not be opened."""


def _load():
    path = current_app.config["PRICE_MODEL_PATH"]
    mtime = os.path.getmtime(path) if os.path.exists(path) else None
    with _lock:
        if _cache["path"] == path and _cache["mtime"] == mtime and (_cache["model"] or _cache["error"]):
            return _cache
        _cache.update(path=path, mtime=mtime, model=None, features=None, error=None)
        if mtime is None:
            _cache["error"] = f"The model file was not found at {path}."
            return _cache
        try:
            import joblib
            loaded = joblib.load(path)
            # The notebook saves (model, feature_names); accept a bare model too.
            model, features = loaded if isinstance(loaded, (tuple, list)) and len(loaded) == 2 else (loaded, None)
            _cache.update(model=model, features=list(features) if features is not None else None)
        except Exception as exc:               # wrong scikit-learn version, damaged file...
            current_app.logger.exception("Could not load the price model")
            _cache["error"] = f"The model file could not be opened ({type(exc).__name__}). {exc}"
        return _cache


def status():
    """(ready, message) - used by the page to explain what is missing."""
    state = _load()
    return (state["model"] is not None), state["error"]


def known_locations():
    """Location names the model has seen, when they can be read from it (used for the suggestions list)."""
    state = _load()
    model = state["model"]
    if model is None:
        return []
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


def area_for_model(size_value, size_unit):
    """The model's AREA column is square feet, with 1 marla = 225 sq ft (checked against the dataset:
    5 marla = 1125, 10 marla = 2250, 1 kanal = 4500). This is separate from MARLA_SQFT used elsewhere."""
    return round(size_value * SQFT_PER[size_unit], 2)


def predict_price(*, property_type, size_value, size_unit, purpose, location, built_year, bedrooms, bathrooms, parking):
    """Estimated price in PKR (monthly rent if purpose is 'rent')."""
    import pandas as pd
    state = _load()
    if state["model"] is None:
        raise EstimatorUnavailable(state["error"])
    row = {"TYPE": property_type, "AREA": area_for_model(size_value, size_unit), "PURPOSE": PURPOSE_TEXT[purpose],
           "LOCATION": location.strip(), "BUILD IN YEAR": int(built_year), "BEDROOMS": int(bedrooms),
           "BATHROOMS": int(bathrooms), "PARKING SPACES": int(parking)}
    frame = pd.DataFrame([row])
    wanted = state["features"]
    if wanted and all(c in frame.columns for c in wanted):
        frame = frame[wanted]                      # same column order the model was trained with
    value = float(state["model"].predict(frame)[0])
    return max(0, int(round(value)))
