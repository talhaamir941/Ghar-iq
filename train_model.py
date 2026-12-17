"""Train a price model and save it in ml/.

    python train_model.py                  # Islamabad: ml/FINAL_DATASET.csv  -> ml/home_price_model.pkl
    python train_model.py --city lahore    # Lahore:    ml/LAHORE_DATASET.csv -> ml/lahore_price_model.pkl

Islamabad uses the same method as model_train(2).ipynb in the Home-price-predictor project (OneHotEncoder +
RandomForest) on Islamabad sale prices and monthly rents.

Lahore uses the Kaggle "Lahore House Listings from Zameen.com (2025)" data, cleaned by prepare_lahore.py.
That data only has houses for sale and no parking column, so the Lahore model learns from size, location,
build year, bedrooms and bathrooms, and predicts log(price) (prices run from under 1 crore to over 30 crore,
and learning the log keeps cheap houses from being swamped by expensive ones).
"""
import os
import sys

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer, TransformedTargetRegressor
from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import mean_absolute_error, r2_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder

HERE = os.path.dirname(os.path.abspath(__file__))
CITIES = {
    "islamabad": {"data": "FINAL_DATASET.csv", "out": "home_price_model.pkl", "cat": ["TYPE", "PURPOSE", "LOCATION"],
                  "drop": [], "log": False, "leaf": 1},
    "lahore": {"data": "LAHORE_DATASET.csv", "out": "lahore_price_model.pkl", "cat": ["LOCATION"],
               "drop": ["TYPE", "PURPOSE"], "log": True, "leaf": 2},
}


def main(argv):
    city = argv[argv.index("--city") + 1].lower() if "--city" in argv else "islamabad"
    if city not in CITIES:
        print(f"Unknown city {city!r}. Choose from: {', '.join(CITIES)}")
        return 1
    cfg = CITIES[city]
    data, out = os.path.join(HERE, "ml", cfg["data"]), os.path.join(HERE, "ml", cfg["out"])

    df = pd.read_csv(data)
    df = df.dropna(subset=["PRICE", "AREA"])
    X, y = df.drop(columns=["PRICE"] + cfg["drop"]), df["PRICE"]

    pre = ColumnTransformer([("cat", OneHotEncoder(handle_unknown="ignore"), cfg["cat"])], remainder="passthrough")
    forest = RandomForestRegressor(n_estimators=int(os.getenv("MODEL_TREES", "100")),
                                   min_samples_leaf=int(os.getenv("MODEL_MIN_LEAF", cfg["leaf"])), random_state=42, n_jobs=-1)
    regressor = TransformedTargetRegressor(forest, func=np.log, inverse_func=np.exp) if cfg["log"] else forest
    model = Pipeline([("preprocess", pre), ("regressor", regressor)])

    X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, random_state=42)
    model.fit(X_train, y_train)
    pred = model.predict(X_test)
    off = np.abs(pred - y_test) / y_test
    print(f"{city.title()}  Test R2: {r2_score(y_test, pred):.3f}   Test MAE: {mean_absolute_error(y_test, pred):,.0f} PKR   "
          f"median error: {np.median(off) * 100:.1f}%   within 20%: {np.mean(off < 0.2) * 100:.0f}%")

    model.fit(X, y)                                   # final model learns from every row
    joblib.dump((model, list(X.columns)), out, compress=3)
    print(f"Saved {out} ({os.path.getsize(out) / 1e6:.1f} MB) with {len(X)} rows. Columns: {list(X.columns)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
