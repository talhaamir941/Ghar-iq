"""Tests for favourites, inquiries and reports (Stage 4)."""
import unittest
from datetime import datetime, timedelta, timezone

from extensions import db
from models import Favourite, Inquiry, Property, Report, to_sqft
from test_base import BaseTests


class EngageTests(BaseTests):
    def setUp(self):
        super().setUp()
        self.seller = self.make_user(email="s@example.com", role="seller", name="Sara Seller", phone="0300 1")
        self.seller2 = self.make_user(email="s2@example.com", role="seller")
        self.buyer = self.make_user(email="b@example.com", name="Bilal Buyer", phone="0311 2223334")
        self.buyer2 = self.make_user(email="b2@example.com", name="Zain Buyer")
        self.make_user(email="admin@example.com", role="admin")
        self.ad = self.add("Live house in DHA")

    def add(self, title, status="approved", owner=None):
        with self.app.app_context():
            p = Property(owner_id=owner or self.seller, title=title, purpose="sale", property_type="house",
                         city="Lahore", area="DHA", price=20_000_000, size_value=10, size_unit="marla",
                         size_sqft=to_sqft(10, "marla"), bedrooms=3, bathrooms=2,
                         description="A fine property with all facilities.", contact_phone="0300 1",
                         status=status)
            db.session.add(p); db.session.commit()
            return p.id

    def rows(self, model):
        with self.app.app_context():
            return model.query.count()

    def switch(self, email):
        self.client.post("/auth/logout"); self.login(email)

    # ------------------------------------------------------------ favourites
    def test_favourites_flow(self):
        self.assertEqual(self.client.post(f"/favourites/{self.ad}/toggle").status_code, 302)   # anonymous
        self.assertEqual(self.rows(Favourite), 0)
        self.login("b@example.com")
        self.client.post(f"/favourites/{self.ad}/toggle")
        self.assertIn(b"Live house in DHA", self.client.get("/favourites/").data)
        self.assertIn(b"ad-fav", self.client.get("/listings/").data)                           # heart on card
        self.assertIn(b"Saved (click to remove)", self.client.get(f"/listings/{self.ad}").data)
        self.client.post(f"/favourites/{self.ad}/toggle")                                      # remove
        self.assertEqual(self.rows(Favourite), 0)
        self.assertIn(b"haven't saved", self.client.get("/favourites/").data)

    def test_favourite_rules(self):
        pending = self.add("Pending one", status="pending")
        self.login("b@example.com")
        self.assertEqual(self.client.post(f"/favourites/{pending}/toggle").status_code, 404)
        self.assertEqual(self.client.post("/favourites/999/toggle").status_code, 404)
        self.switch("s@example.com")
        self.client.post(f"/favourites/{self.ad}/toggle")                                      # own ad
        self.assertEqual(self.rows(Favourite), 0)
        self.switch("b@example.com")
        r = self.client.post(f"/favourites/{self.ad}/toggle", data={"next": "https://evil.example/x"})
        self.assertTrue(r.headers["Location"].endswith(f"/listings/{self.ad}"))                # no open redirect

    def test_unavailable_favourites_are_hidden(self):
        self.login("b@example.com"); self.client.post(f"/favourites/{self.ad}/toggle")
        with self.app.app_context():
            db.session.get(Property, self.ad).status = "sold"; db.session.commit()
        self.assertNotIn(b"Live house in DHA", self.client.get("/favourites/").data)

    # ------------------------------------------------------------ inquiries
    def send(self, message="Is this still available? I want to visit.", ad=None):
        return self.client.post(f"/inquiries/send/{ad or self.ad}", data={"message": message})

    def test_send_and_seller_inbox(self):
        self.assertEqual(self.send().status_code, 302)                                         # anonymous -> login
        self.assertEqual(self.rows(Inquiry), 0)
        self.login("b@example.com")
        self.send()
        self.assertEqual(self.rows(Inquiry), 1)
        self.assertIn(b"Is this still available", self.client.get("/my-inquiries").data)
        self.switch("s@example.com")
        inbox = self.client.get("/inbox").data.decode()
        for expected in ("Bilal Buyer", "b@example.com", "0311 2223334", "Is this still available", "New"):
            self.assertIn(expected, inbox)
        self.assertIn('class="nav-badge">1<', self.client.get("/dashboard").data.decode())    # unread badge
        self.client.post("/inbox/1/toggle-read")
        self.assertNotIn('class="nav-badge"', self.client.get("/dashboard").data.decode())
        self.client.post("/inbox/1/toggle-read")
        self.client.post("/inbox/mark-all-read")
        with self.app.app_context():
            self.assertTrue(Inquiry.query.one().is_read)

    def test_inquiry_rules(self):
        self.login("b@example.com")
        self.send("short"); self.assertEqual(self.rows(Inquiry), 0)                            # too short
        self.send("x" * 1001); self.assertEqual(self.rows(Inquiry), 0)                         # too long
        self.send(); self.send()                                                               # duplicate within 1 hour
        self.assertEqual(self.rows(Inquiry), 1)
        with self.app.app_context():                                                           # after an hour it is allowed
            Inquiry.query.one().created_at = datetime.now(timezone.utc) - timedelta(hours=2); db.session.commit()
        self.send(); self.assertEqual(self.rows(Inquiry), 2)
        pending = self.add("Pending one", status="pending")
        self.assertEqual(self.send(ad=pending).status_code, 404)
        self.switch("s@example.com")
        self.assertEqual(self.send().status_code, 404)                                         # own ad

    def test_inbox_permissions(self):
        self.login("b@example.com"); self.send()
        self.assertEqual(self.client.get("/inbox").status_code, 403)                           # buyer
        self.switch("s2@example.com")
        self.assertEqual(self.client.post("/inbox/1/toggle-read").status_code, 404)            # someone else's message
        self.assertNotIn(b"Is this still available", self.client.get("/inbox").data)

    def test_message_is_escaped(self):
        self.login("b@example.com"); self.send("<script>alert(1)</script> please call me")
        self.switch("s@example.com")
        self.assertNotIn(b"<script>alert(1)</script>", self.client.get("/inbox").data)

    def test_detail_page_forms(self):
        anon = self.client.get(f"/listings/{self.ad}").data.decode()
        self.assertIn("Sign in to save", anon); self.assertNotIn("Send a message", anon)
        self.login("b@example.com")
        buyer_page = self.client.get(f"/listings/{self.ad}").data.decode()
        self.assertIn("Send a message", buyer_page); self.assertIn("Report this ad", buyer_page)
        self.switch("s@example.com")
        owner_page = self.client.get(f"/listings/{self.ad}").data.decode()
        self.assertNotIn("Send a message", owner_page); self.assertNotIn("Report this ad", owner_page)

    # ------------------------------------------------------------ reports
    def report(self, reason="spam", details="Looks fake", ad=None):
        return self.client.post(f"/reports/{ad or self.ad}", data={"reason": reason, "details": details})

    def test_report_rules(self):
        self.assertEqual(self.report().status_code, 302); self.assertEqual(self.rows(Report), 0)   # anonymous
        self.login("b@example.com")
        self.report(reason="not-a-reason"); self.assertEqual(self.rows(Report), 0)
        self.report(); self.report()                                                           # second is blocked
        self.assertEqual(self.rows(Report), 1)
        self.switch("b2@example.com"); self.report("duplicate", ""); self.assertEqual(self.rows(Report), 2)
        self.switch("s@example.com")
        self.assertEqual(self.report().status_code, 404)                                       # own ad

    def test_admin_handles_reports(self):
        self.login("b@example.com"); self.report("wrong_info", "Price is wrong")
        self.switch("b2@example.com"); self.report("spam", "Fake")
        self.switch("s@example.com")
        self.assertEqual(self.client.get("/admin/reports").status_code, 403)
        self.assertEqual(self.client.post("/admin/reports/1/dismiss").status_code, 403)
        self.switch("admin@example.com")
        page = self.client.get("/admin/reports").data.decode()
        self.assertIn("Price is wrong", page); self.assertIn("Bilal Buyer", page)
        self.assertIn('class="nav-badge">2<', page)
        self.client.post("/admin/reports/1/dismiss")
        with self.app.app_context():
            self.assertEqual(db.session.get(Report, 1).status, "dismissed")
        self.client.post("/admin/reports/2/takedown")
        with self.app.app_context():
            ad = db.session.get(Property, self.ad)
            self.assertEqual(ad.status, "rejected")
            self.assertIn("Spam or fake ad", ad.rejection_reason)
            self.assertEqual(db.session.get(Report, 2).status, "resolved")
        self.client.post("/auth/logout")
        self.assertEqual(self.client.get(f"/listings/{self.ad}").status_code, 404)             # no longer public

    # ------------------------------------------------------------ cleanup + dashboards
    def test_deleting_ad_removes_related_rows(self):
        self.login("b@example.com")
        self.client.post(f"/favourites/{self.ad}/toggle"); self.send(); self.report()
        self.switch("s@example.com")
        self.client.post(f"/ads/{self.ad}/delete")
        self.assertEqual((self.rows(Favourite), self.rows(Inquiry), self.rows(Report)), (0, 0, 0))

    def test_dashboard_numbers(self):
        self.login("b@example.com"); self.client.post(f"/favourites/{self.ad}/toggle"); self.send()
        page = self.client.get("/dashboard").data.decode()
        self.assertIn('>1</div><div class="stat-label">Saved properties', page)
        self.assertIn('>1</div><div class="stat-label">Messages sent', page)
        self.report()
        self.switch("admin@example.com")
        self.assertIn('>1</div><div class="stat-label">Open reports', self.client.get("/dashboard").data.decode())
        self.assertEqual(self.client.get("/inquiries/send/1").status_code, 405)


if __name__ == "__main__":
    unittest.main()
