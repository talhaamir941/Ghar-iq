"""Clean the Kaggle "Lahore House Listings from Zameen.com (2025)" CSV into ml/LAHORE_DATASET.csv.

    python prepare_lahore.py path\\to\\lahore_house_listings_zameen.csv
    python train_model.py --city lahore

The source file is for educational and research use only, so neither it nor the cleaned copy is kept in git
(see .gitignore). Only the trained model (ml/lahore_price_model.pkl) is committed.

What the cleaning does:
  * price text ("2.1 Crore", "85 Lakh", "1.2 Arab") -> PKR; rows without a unit are dropped
  * size text ("10 Marla", "1 Kanal") -> square feet, 1 marla = 225 sq ft (same as the Islamabad model)
  * location "DHA Phase 6 - Block F, DHA Phase 6, DHA Defence, Lahore, Punjab" -> "DHA Phase 6, Lahore, Punjab"
    (the society/phase level; blocks are too thin to learn from). Places with fewer than MIN_PER_PLACE
    listings are dropped, so the estimator only offers places it has real data for.
  * missing bedrooms/bathrooms dropped; impossible build years (before 1950, after this year) blanked and
    filled with the median; duplicate ads removed; the 1% cheapest and dearest per square foot removed.
"""
import os
import sys
from datetime import date

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "ml", "LAHORE_DATASET.csv")
MIN_PER_PLACE = 5
UNIT_PKR = {"Crore": 10_000_000, "Lakh": 100_000, "Arab": 1_000_000_000}
UNIT_SQFT = {"Marla": 225, "Kanal": 4500}


def _money(text):
    parts = str(text).split()
    if len(parts) != 2 or parts[1] not in UNIT_PKR:
        return None
    try:
        return float(parts[0]) * UNIT_PKR[parts[1]]
    except ValueError:
        return None


def _sqft(text):
    parts = str(text).split()
    if len(parts) != 2 or parts[1] not in UNIT_SQFT:
        return None
    try:
        return float(parts[0]) * UNIT_SQFT[parts[1]]
    except ValueError:
        return None


def _place(location):
    """Society/phase level: Zameen writes  [block,] area, [parent,] Lahore, Punjab."""
    parts = [p.strip() for p in str(location).split(",") if p.strip() not in ("Lahore", "Punjab", "")]
    if not parts:
        return None
    name = parts[-2] if len(parts) >= 2 else parts[0]
    return f"{name}, Lahore, Punjab"


def clean(src):
    raw = pd.read_csv(src)
    df = raw.drop_duplicates(subset=["Title", "Location", "Price", "Area", "Bedrooms", "Bathrooms"]).copy()
    df = df[(df["Type"] == "House") & (df["Purpose"] == "For Sale")]

    out = pd.DataFrame({
        "TYPE": "House",
        "AREA": df["Area"].map(_sqft),
        "PRICE": df["Price"].map(_money),
        "PURPOSE": "for sale",
        "LOCATION": df["Location"].map(_place),
        "BUILD IN YEAR": pd.to_numeric(df["Built Year"], errors="coerce"),
        "BEDROOMS": pd.to_numeric(df["Bedrooms"], errors="coerce"),
        "BATHROOMS": pd.to_numeric(df["Bathrooms"], errors="coerce"),
    })
    out = out.dropna(subset=["AREA", "PRICE", "LOCATION", "BEDROOMS", "BATHROOMS"])
    out = out[out["AREA"] > 0]

    year = out["BUILD IN YEAR"]
    out.loc[(year < 1950) | (year > date.today().year), "BUILD IN YEAR"] = None
    out["BUILD IN YEAR"] = out["BUILD IN YEAR"].fillna(out["BUILD IN YEAR"].median()).astype(int)
    out[["BEDROOMS", "BATHROOMS"]] = out[["BEDROOMS", "BATHROOMS"]].astype(int)

    per_sqft = out["PRICE"] / out["AREA"]
    low, high = per_sqft.quantile([0.01, 0.99])
    out = out[(per_sqft >= low) & (per_sqft <= high)]

    counts = out["LOCATION"].value_counts()
    out = out[out["LOCATION"].isin(counts[counts >= MIN_PER_PLACE].index)]
    return raw, out


def main(argv):
    if len(argv) != 2:
        print(__doc__)
        return 1
    raw, out = clean(argv[1])
    out.to_csv(OUT, index=False)
    print(f"Read {len(raw):,} listings, kept {len(out):,} in {out['LOCATION'].nunique()} places -> {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
