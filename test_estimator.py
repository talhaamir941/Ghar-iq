"""Checks for the AI price estimator. Uses a small stand-in model saved the same way as the real one
(joblib of (pipeline, feature_names)), so no real data is needed. Run:  python -W ignore -m unittest -v"""
import os
import unittest

import joblib
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import LinearRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder

import predictor
from test_base import BaseTests

COLS = predictor.FEATURE_COLUMNS
FORM = {"purpose": "sale", "property_type": "House", "location": "F-8, Islamabad, Islamabad Capital",
        "size_value": "1", "size_unit": "kanal", "built_year": "2020", "bedrooms": "5", "bathrooms": "6", "parking": "3"}


def make_model(path):
    rows = [["House", 4500, "for sale", "F-8, Islamabad, Islamabad Capital", 2018, 4, 4, 2],
            ["House", 9000, "for sale", "DHA Phase 5, Lahore, Punjab", 2015, 5, 5, 3],
            ["Flat", 900, "for rent", "F-8, Islamabad, Islamabad Capital", 2020, 2, 2, 1],
            ["House", 2250, "for sale", "DHA Phase 5, Lahore, Punjab", 2019, 3, 3, 1],
            ["Flat", 1200, "for sale", "F-8, Islamabad, Islamabad Capital", 2021, 3, 2, 1]]
    X = pd.DataFrame(rows, columns=COLS)
    y = [90_000_000, 120_000_000, 80_000, 45_000_000, 30_000_000]
    pre = ColumnTransformer([("cat", OneHotEncoder(handle_unknown="error"), ["TYPE", "PURPOSE", "LOCATION"])],
                            remainder="passthrough")
    model = Pipeline([("pre", pre), ("reg", LinearRegression())]).fit(X, y)
    joblib.dump((model, COLS), path)


class EstimatorTests(BaseTests):
    def setUp(self):
        super().setUp()
        self.model_path = os.path.join(self.uploads, "home_price_model.pkl")
        self.app.config["PRICE_MODEL_PATH"] = self.model_path
        self.make_user()
        self.login()

    def test_requires_login(self):
        self.client.post("/auth/logout")
        r = self.client.get("/estimator/")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/auth/login", r.headers["Location"])

    def test_page_explains_missing_model(self):
        r = self.client.get("/estimator/")
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"not set up yet", r.data)
        r = self.client.post("/estimator/", data=FORM)           # button is disabled, but a direct post must not crash
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"not set up yet", r.data)

    def test_estimate_with_model(self):
        make_model(self.model_path)
        r = self.client.post("/estimator/", data=FORM)
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"Estimated price", r.data)
        self.assertIn(b"PKR", r.data)

    def test_rent_is_labelled_monthly(self):
        make_model(self.model_path)
        r = self.client.post("/estimator/", data={**FORM, "purpose": "rent", "property_type": "Flat", "size_value": "900", "size_unit": "sq ft"})
        self.assertIn(b"monthly rent", r.data)

    def test_unknown_location_is_rejected(self):
        make_model(self.model_path)
        r = self.client.post("/estimator/", data={**FORM, "location": "Nowhere Town, Mars"})
        self.assertEqual(r.status_code, 400)
        self.assertIn(b"Choose a location from the suggestions", r.data)
        self.assertNotIn(b"Estimated", r.data)

    def test_validation(self):
        make_model(self.model_path)
        for bad in ({"size_value": "0"}, {"built_year": "1800"}, {"bedrooms": ""}, {"location": ""}):
            self.assertEqual(self.client.post("/estimator/", data={**FORM, **bad}).status_code, 400, bad)

    def test_locations_read_from_model(self):
        make_model(self.model_path)
        with self.app.app_context():
            self.assertEqual(predictor.known_locations(),
                             ["DHA Phase 5, Lahore, Punjab", "F-8, Islamabad, Islamabad Capital"])

    def test_area_sent_to_model_is_sq_ft_with_225_per_marla(self):
        with self.app.app_context():
            self.assertEqual(predictor.area_for_model(10, "marla"), 2250)    # same as the training data
            self.assertEqual(predictor.area_for_model(1, "kanal"), 4500)
            self.assertEqual(predictor.area_for_model(500, "sq yd"), 4500)
            self.assertEqual(predictor.area_for_model(1200, "sq ft"), 1200)


if __name__ == "__main__":
    unittest.main()
