"""Train the price model and save it as ml/home_price_model.pkl.

Same method as model_train(2).ipynb in the Home-price-predictor project (OneHotEncoder + RandomForest),
so it can be re-run on this PC with the scikit-learn version this project uses:

    python train_model.py

Data: ml/FINAL_DATASET.csv (Islamabad listings only: sale prices and monthly rents).
"""
import os
import sys

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import mean_absolute_error, r2_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "ml", "FINAL_DATASET.csv")
OUT = os.path.join(HERE, "ml", "home_price_model.pkl")
CAT_COLS = ["TYPE", "PURPOSE", "LOCATION"]


def main():
    df = pd.read_csv(DATA)
    df.dropna(subset=["PRICE", "AREA"], inplace=True)
    X, y = df.drop(columns=["PRICE"]), df["PRICE"]

    pre = ColumnTransformer([("cat", OneHotEncoder(handle_unknown="ignore"), CAT_COLS)], remainder="passthrough")
    model = Pipeline([("preprocess", pre), ("regressor", RandomForestRegressor(n_estimators=int(os.getenv("MODEL_TREES", "100")), min_samples_leaf=int(os.getenv("MODEL_MIN_LEAF", "1")), random_state=42, n_jobs=-1))])

    X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.2, random_state=42)
    model.fit(X_train, y_train)
    pred = model.predict(X_test)
    print(f"Test R2: {r2_score(y_test, pred):.3f}   Test MAE: {mean_absolute_error(y_test, pred):,.0f} PKR")

    model.fit(X, y)                                   # final model learns from every row
    joblib.dump((model, list(X.columns)), OUT, compress=3)
    print(f"Saved {OUT} ({os.path.getsize(OUT) / 1e6:.1f} MB) with {len(X)} rows. Columns: {list(X.columns)}")


if __name__ == "__main__":
    sys.exit(main())
