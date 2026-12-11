"""Tests for property ads (Stage 2). Run:  python -W ignore -m unittest -v"""
import io
import os
import unittest

from PIL import Image

from extensions import db
from models import Property
from test_base import BaseTests


def png(color="red"):
    buf = io.BytesIO()
    Image.new("RGB", (60, 40), color).save(buf, "PNG")
    buf.seek(0)
    return buf


class AdTests(BaseTests):
    def setUp(self):
        super().setUp()
        self.seller = self.make_user(email="s@example.com", role="seller", phone="0300 1112223")
        self.make_user(email="s2@example.com", role="seller")
        self.make_user(email="b@example.com", role="buyer")
        self.make_user(email="admin@example.com", role="admin")

    def ad_data(self, **over):
        data = {"title": "10 Marla house in DHA Phase 5", "purpose": "sale", "property_type": "house",
                "city": "Lahore", "area": "DHA Phase 5", "address": "", "price": "45000000",
                "size_value": "10", "size_unit": "marla", "bedrooms": "4", "bathrooms": "3",
                "description": "Beautiful house with a garden and parking space.",
                "contact_phone": "0300 1112223"}
        data.update(over)
        return data

    def post_ad(self, n_images=1, **over):
        data = self.ad_data(**over)
        data["images"] = [(png(), f"photo{i}.png") for i in range(n_images)]
        return self.client.post("/ads/new", data=data, content_type="multipart/form-data")

    def count(self):
        with self.app.app_context():
            return Property.query.count()

    def files(self):
        return os.listdir(self.uploads)

    def ad(self, ad_id=1):
        with self.app.app_context():
            p = db.session.get(Property, ad_id)
            return p and (p.status, p.rejection_reason, p.bedrooms, p.size_sqft, len(p.images), p.views)

    def force_status(self, status, ad_id=1):
        with self.app.app_context():
            db.session.get(Property, ad_id).status = status
            db.session.commit()

    # ---- posting
    def test_access_rules(self):
        self.assertEqual(self.client.get("/ads/new").status_code, 302)           # anonymous
        self.login("b@example.com")
        self.assertEqual(self.client.get("/ads/new").status_code, 403)           # buyer
        self.client.post("/auth/logout")
        self.login("s@example.com")
        page = self.client.get("/ads/new")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"0300 1112223", page.data)                                # phone prefilled

    def test_post_ad_saves_pending_with_photo(self):
        self.login("s@example.com")
        r = self.post_ad(n_images=2)
        self.assertEqual(r.status_code, 302)
        status, _, beds, sqft, imgs, _ = self.ad()
        self.assertEqual((status, beds, imgs), ("pending", 4, 2))
        self.assertEqual(sqft, 2722.5)                                           # 10 marla x 272.25
        self.assertEqual(len(self.files()), 2)
        self.assertTrue(all(f.endswith(".jpg") for f in self.files()))

    def test_validation_failures_save_nothing(self):
        self.login("s@example.com")
        self.assertEqual(self.post_ad(n_images=0).status_code, 400)              # no photo
        self.assertEqual(self.post_ad(price="0").status_code, 400)
        self.assertEqual(self.post_ad(title="short").status_code, 400)
        self.assertEqual(self.post_ad(n_images=9).status_code, 400)              # too many photos
        bad = self.client.post("/ads/new", data={**self.ad_data(), "images": (io.BytesIO(b"not an image"), "x.jpg")},
                               content_type="multipart/form-data")
        self.assertEqual(bad.status_code, 400)
        script = self.client.post("/ads/new", data={**self.ad_data(), "images": (io.BytesIO(b"<?php"), "x.php")},
                                  content_type="multipart/form-data")
        self.assertEqual(script.status_code, 400)
        self.assertEqual(self.count(), 0)
        self.assertEqual(self.files(), [])                                       # no stray files

    def test_plot_ignores_bedrooms(self):
        self.login("s@example.com")
        self.post_ad(property_type="plot", bedrooms="5", bathrooms="2")
        self.assertEqual(self.ad()[2], 0)

    # ---- ownership, edit, delete, sold
    def test_my_ads_and_ownership(self):
        self.login("s@example.com"); self.post_ad()
        self.assertIn(b"10 Marla house", self.client.get("/ads/").data)
        self.client.post("/auth/logout"); self.login("s2@example.com")
        self.assertNotIn(b"10 Marla house", self.client.get("/ads/").data)
        self.assertEqual(self.client.get("/ads/1/edit").status_code, 404)
        self.assertEqual(self.client.post("/ads/1/delete").status_code, 404)
        self.assertEqual(self.count(), 1)

    def test_edit_resets_to_pending_and_swaps_photos(self):
        self.login("s@example.com"); self.post_ad()
        self.force_status("approved")
        with self.app.app_context():
            old_id = Property.query.one().images[0].id
        data = {**self.ad_data(title="Updated title for the DHA house"), "remove_images": str(old_id),
                "images": (png("blue"), "new.png")}
        r = self.client.post("/ads/1/edit", data=data, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.ad()[:1] + self.ad()[4:5], ("pending", 1))
        self.assertEqual(len(self.files()), 1)                                   # old file removed
        # removing the only photo with nothing new is refused
        with self.app.app_context():
            only = Property.query.one().images[0].id
        r = self.client.post("/ads/1/edit", data={**self.ad_data(), "remove_images": str(only)},
                             content_type="multipart/form-data")
        self.assertEqual(r.status_code, 400)

    def test_mark_sold_and_delete(self):
        self.login("s@example.com"); self.post_ad()
        self.client.post("/ads/1/sold")
        self.assertEqual(self.ad()[0], "pending")                                # not live yet
        self.force_status("approved")
        self.client.post("/ads/1/sold")
        self.assertEqual(self.ad()[0], "sold")
        self.assertEqual(self.client.get("/ads/1/edit").status_code, 302)        # sold can't be edited
        self.client.post("/ads/1/delete")
        self.assertEqual(self.count(), 0)
        self.assertEqual(self.files(), [])

    # ---- admin approval
    def test_admin_approval_flow(self):
        self.login("s@example.com"); self.post_ad()
        self.assertEqual(self.client.get("/admin/ads").status_code, 403)         # seller blocked
        self.client.post("/auth/logout"); self.login("admin@example.com")
        self.assertIn(b"10 Marla house", self.client.get("/admin/ads").data)
        self.client.post("/admin/ads/1/reject", data={"reason": "no"})
        self.assertEqual(self.ad()[0], "pending")                                # reason too short
        self.client.post("/admin/ads/1/reject", data={"reason": "Photos do not match the text"})
        self.assertEqual(self.ad()[:2], ("rejected", "Photos do not match the text"))
        self.client.post("/admin/ads/1/approve")
        self.assertEqual(self.ad()[:2], ("approved", ""))

    # ---- public detail page
    def test_detail_visibility_and_phone(self):
        self.login("s@example.com"); self.post_ad()
        self.assertEqual(self.client.get("/listings/1").status_code, 200)        # owner sees pending
        self.client.post("/auth/logout")
        self.assertEqual(self.client.get("/listings/1").status_code, 404)        # public cannot
        self.force_status("approved")
        page = self.client.get("/listings/1")
        self.assertEqual(page.status_code, 200)
        self.assertNotIn(b"0300 1112223", page.data)                             # phone hidden
        self.assertIn(b"Sign in to see the phone", page.data)
        self.assertEqual(self.ad()[5], 1)                                        # view counted
        self.login("b@example.com")
        self.assertIn(b"0300 1112223", self.client.get("/listings/1").data)      # phone for signed-in
        self.assertEqual(self.client.get("/listings/999").status_code, 404)

    def test_dashboard_counts_and_price_format(self):
        self.login("s@example.com"); self.post_ad()
        page = self.client.get("/dashboard").data.decode()
        self.assertIn('>1</div><div class="stat-label">Pending review', page)
        self.assertIn("PKR 4.5 Crore", self.client.get("/ads/").data.decode())
        self.client.post("/auth/logout"); self.login("admin@example.com")
        self.assertIn('>1</div><div class="stat-label">Ads to review', self.client.get("/dashboard").data.decode())

    def test_xss_in_ad_title_is_escaped(self):
        self.login("s@example.com")
        self.post_ad(title="<script>alert(1)</script> house for sale")
        self.assertNotIn(b"<script>alert(1)</script>", self.client.get("/ads/").data)
        self.assertNotIn(b"<script>alert(1)</script>", self.client.get("/listings/1").data)


if __name__ == "__main__":
    unittest.main()
